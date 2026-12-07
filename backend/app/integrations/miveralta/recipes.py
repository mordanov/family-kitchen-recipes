import base64
import hashlib
import json
import os
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Response
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import get_db
from app.integrations.miveralta.auth import MiveraltaPrincipal, get_miveralta_principal
from app.integrations.miveralta.schemas import (
    Ingredient,
    RecipeCreate,
    RecipeListOut,
    RecipeOut,
    RecipeUpdate,
)
from app.models import (
    MiveraltaIdempotencyRecord,
    Recipe,
    utcnow,
)
from app.services import search as search_svc

router = APIRouter()
SCOPED_ASSETS_DIR = "/app/scoped-assets"


def _scope_clause(principal: MiveraltaPrincipal):
    return and_(
        Recipe.family_id == str(principal.family_id),
        or_(
            Recipe.visibility == "family",
            and_(
                Recipe.visibility == "private",
                Recipe.owner_member_id == str(principal.member_id),
            ),
        ),
    )


def _owner_clause(principal: MiveraltaPrincipal):
    return and_(
        Recipe.family_id == str(principal.family_id),
        Recipe.owner_member_id == str(principal.member_id),
        Recipe.visibility.in_(("private", "family")),
    )


def _remove_scoped_asset(path: str | None) -> None:
    prefix = "/scoped-assets/"
    if not path or not path.startswith(prefix):
        return
    filename = path[len(prefix):]
    if not filename or os.path.basename(filename) != filename:
        return
    root = os.path.realpath(SCOPED_ASSETS_DIR)
    file_path = os.path.realpath(os.path.join(root, filename))
    if os.path.commonpath((root, file_path)) == root and os.path.isfile(file_path):
        os.remove(file_path)


def _cursor_offset(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        decoded = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        offset = int(decoded.decode("ascii"))
        if offset < 0:
            raise ValueError
        return offset
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid cursor")


def _next_cursor(offset: int, count: int, has_more: bool) -> str | None:
    if not has_more:
        return None
    return base64.urlsafe_b64encode(str(offset + count).encode("ascii")).decode("ascii").rstrip("=")


def _decode_list(value: str | None) -> list:
    if not value:
        return []
    decoded = json.loads(value)
    if not isinstance(decoded, list):
        raise ValueError("Stored recipe value is not a list")
    return decoded


def _recipe_out(recipe: Recipe) -> RecipeOut:
    return RecipeOut(
        recipe_id=recipe.id,
        version=recipe.version,
        visibility=recipe.visibility,
        canonical_url=f"{settings.KITCHEN_PUBLIC_URL.rstrip('/')}/recipes/{recipe.id}"
        if settings.KITCHEN_PUBLIC_URL
        else f"/recipes/{recipe.id}",
        title=recipe.title,
        description=recipe.integration_description,
        ingredients=[Ingredient.model_validate(item) for item in _decode_list(recipe.ingredients)],
        instructions=_decode_list(recipe.recipe),
        prep_minutes=recipe.active_cooking_time_minutes,
        cook_minutes=recipe.cooking_time_minutes,
        categories=(
            _decode_list(recipe.integration_categories)
            if recipe.integration_categories is not None
            else [category.name for category in recipe.categories]
        ),
        source_url=recipe.source_url,
        attribution=recipe.attribution,
    )


async def _load_scoped_recipe(
    db: AsyncSession,
    recipe_id: int,
    principal: MiveraltaPrincipal,
    *,
    owner_only: bool = False,
) -> Recipe:
    clause = _owner_clause(principal) if owner_only else _scope_clause(principal)
    recipe = await db.scalar(
        select(Recipe)
        .options(selectinload(Recipe.categories))
        .where(Recipe.id == recipe_id, clause)
    )
    if recipe is None:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return recipe


def _request_hash(payload: RecipeCreate) -> str:
    normalized = json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


async def _existing_idempotency_record(
    db: AsyncSession, principal: MiveraltaPrincipal, idempotency_key: UUID
) -> MiveraltaIdempotencyRecord | None:
    return await db.scalar(
        select(MiveraltaIdempotencyRecord).where(
            MiveraltaIdempotencyRecord.family_id == str(principal.family_id),
            MiveraltaIdempotencyRecord.member_id == str(principal.member_id),
            MiveraltaIdempotencyRecord.idempotency_key == str(idempotency_key),
        )
    )


def _check_idempotent_retry(
    record: MiveraltaIdempotencyRecord, request_hash: str, response: Response
) -> RecipeOut:
    if record.request_hash != request_hash:
        raise HTTPException(status_code=409, detail="Idempotency key was already used with a different payload")
    response.status_code = 200
    return RecipeOut.model_validate_json(record.response_json)


@router.post("", response_model=RecipeOut, status_code=201)
async def create_recipe(
    payload: RecipeCreate,
    response: Response,
    background_tasks: BackgroundTasks,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    principal: MiveraltaPrincipal = Depends(get_miveralta_principal),
    db: AsyncSession = Depends(get_db),
):
    request_hash = _request_hash(payload)
    existing = await _existing_idempotency_record(db, principal, idempotency_key)
    if existing is not None:
        return _check_idempotent_retry(existing, request_hash, response)

    recipe = Recipe(
        title=payload.title,
        ingredients=json.dumps(
            [ingredient.model_dump(mode="json") for ingredient in payload.ingredients],
            ensure_ascii=False,
        ),
        recipe=json.dumps(payload.instructions, ensure_ascii=False),
        shopping_list="",
        servings=4,
        active_cooking_time_minutes=payload.prep_minutes,
        cooking_time_minutes=payload.cook_minutes,
        family_id=str(principal.family_id),
        owner_member_id=str(principal.member_id),
        visibility=payload.visibility,
        version=1,
        integration_description=payload.description,
        integration_categories=json.dumps(payload.categories, ensure_ascii=False),
        source_url=str(payload.source_url) if payload.source_url else None,
        attribution=payload.attribution,
    )
    db.add(recipe)
    await db.flush()
    recipe_out = _recipe_out(recipe)
    db.add(
        MiveraltaIdempotencyRecord(
            family_id=str(principal.family_id),
            member_id=str(principal.member_id),
            idempotency_key=str(idempotency_key),
            request_hash=request_hash,
            recipe_id=recipe.id,
            response_json=recipe_out.model_dump_json(),
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await _existing_idempotency_record(db, principal, idempotency_key)
        if existing is None:
            raise
        return _check_idempotent_retry(existing, request_hash, response)
    await db.refresh(recipe)
    background_tasks.add_task(
        search_svc.bg_index_recipe,
        recipe.id,
        recipe.title,
        recipe.ingredients or "",
        recipe.recipe or "",
        family_id=recipe.family_id,
        owner_member_id=recipe.owner_member_id,
        visibility=recipe.visibility,
    )
    return _recipe_out(recipe)


@router.get("", response_model=RecipeListOut)
async def list_recipes(
    q: str | None = Query(default=None, max_length=200),
    cursor: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    principal: MiveraltaPrincipal = Depends(get_miveralta_principal),
    db: AsyncSession = Depends(get_db),
):
    offset = _cursor_offset(cursor)
    cursor_count: int
    if q:
        candidate_ids = await search_svc.search_recipes(
            q,
            family_id=str(principal.family_id),
            owner_member_id=str(principal.member_id),
            legacy_shared=False,
            limit=limit + 1,
            offset=offset,
        )
        if not candidate_ids:
            return RecipeListOut(items=[], next_cursor=None)
        result = await db.execute(
            select(Recipe)
            .options(selectinload(Recipe.categories))
            .where(Recipe.id.in_(candidate_ids), _scope_clause(principal))
        )
        by_id = {recipe.id: recipe for recipe in result.scalars().all()}
        recipes = [by_id[recipe_id] for recipe_id in candidate_ids if recipe_id in by_id]
        has_more = len(candidate_ids) > limit
        cursor_count = len(candidate_ids)
    else:
        result = await db.execute(
            select(Recipe)
            .options(selectinload(Recipe.categories))
            .where(_scope_clause(principal))
            .order_by(Recipe.id)
            .offset(offset)
            .limit(limit + 1)
        )
        recipes = result.scalars().all()
        has_more = len(recipes) > limit
        cursor_count = len(recipes[:limit])

    page = recipes[:limit]
    return RecipeListOut(
        items=[_recipe_out(recipe) for recipe in page],
        next_cursor=_next_cursor(offset, cursor_count, has_more),
    )


@router.get("/{recipe_id}", response_model=RecipeOut)
async def get_recipe(
    recipe_id: int,
    principal: MiveraltaPrincipal = Depends(get_miveralta_principal),
    db: AsyncSession = Depends(get_db),
):
    recipe = await _load_scoped_recipe(db, recipe_id, principal)
    return _recipe_out(recipe)


@router.patch("/{recipe_id}", response_model=RecipeOut)
async def update_recipe(
    recipe_id: int,
    payload: RecipeUpdate,
    background_tasks: BackgroundTasks,
    if_match: str = Header(alias="If-Match"),
    principal: MiveraltaPrincipal = Depends(get_miveralta_principal),
    db: AsyncSession = Depends(get_db),
):
    if not if_match.isdecimal():
        raise HTTPException(status_code=400, detail="If-Match must be an integer version")
    expected_version = int(if_match)
    if not payload.model_fields_set:
        raise HTTPException(status_code=422, detail="At least one recipe field is required")
    recipe = await _load_scoped_recipe(db, recipe_id, principal, owner_only=True)
    if recipe.version != expected_version:
        raise HTTPException(status_code=409, detail="Recipe version conflict")

    updates = payload.model_dump(exclude_unset=True, mode="json")
    values = {"version": Recipe.version + 1, "updated_at": utcnow()}
    if "title" in updates:
        values["title"] = updates["title"]
    if "description" in updates:
        values["integration_description"] = updates["description"]
    if "prep_minutes" in updates:
        values["active_cooking_time_minutes"] = updates["prep_minutes"]
    if "cook_minutes" in updates:
        values["cooking_time_minutes"] = updates["cook_minutes"]
    if "visibility" in updates:
        values["visibility"] = updates["visibility"]
    if "source_url" in updates:
        values["source_url"] = updates["source_url"]
    if "attribution" in updates:
        values["attribution"] = updates["attribution"]
    if "ingredients" in updates:
        values["ingredients"] = json.dumps(updates["ingredients"], ensure_ascii=False)
    if "instructions" in updates:
        values["recipe"] = json.dumps(updates["instructions"], ensure_ascii=False)
    if "categories" in updates:
        values["integration_categories"] = json.dumps(
            updates["categories"] or [], ensure_ascii=False
        )

    result = await db.execute(
        update(Recipe)
        .where(
            Recipe.id == recipe_id,
            _owner_clause(principal),
            Recipe.version == expected_version,
        )
        .values(**values)
        .returning(Recipe.id)
    )
    if result.scalar_one_or_none() is None:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Recipe version conflict")
    await db.commit()
    recipe = await _load_scoped_recipe(db, recipe_id, principal, owner_only=True)
    background_tasks.add_task(
        search_svc.bg_index_recipe,
        recipe.id,
        recipe.title,
        recipe.ingredients or "",
        recipe.recipe or "",
        family_id=recipe.family_id,
        owner_member_id=recipe.owner_member_id,
        visibility=recipe.visibility,
    )
    return _recipe_out(recipe)


@router.delete("/{recipe_id}", response_model=RecipeOut)
async def delete_recipe(
    recipe_id: int,
    background_tasks: BackgroundTasks,
    if_match: str = Header(alias="If-Match"),
    principal: MiveraltaPrincipal = Depends(get_miveralta_principal),
    db: AsyncSession = Depends(get_db),
):
    if not if_match.isdecimal():
        raise HTTPException(status_code=400, detail="If-Match must be an integer version")
    expected_version = int(if_match)
    recipe = await _load_scoped_recipe(db, recipe_id, principal, owner_only=True)
    if recipe.version != expected_version:
        raise HTTPException(status_code=409, detail="Recipe version conflict")
    response = _recipe_out(recipe)
    deleted = await db.execute(
        Recipe.__table__.delete()
        .where(
            Recipe.id == recipe_id,
            _owner_clause(principal),
            Recipe.version == expected_version,
        )
        .returning(Recipe.id)
    )
    if deleted.scalar_one_or_none() is None:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Recipe version conflict")
    await db.commit()
    _remove_scoped_asset(recipe.image_path)
    _remove_scoped_asset(recipe.additional_material_path)
    background_tasks.add_task(search_svc.bg_delete_recipe, recipe_id)
    return response
