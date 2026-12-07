from typing import List
import random
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models import Menu, MenuItem, MenuItemMember, MenuStatus, Recipe, FamilyMember, utcnow
from app.integrations.miveralta.access import (
    legacy_recipe_read_clause,
    principal_for_kitchen_user,
)
from app.schemas import (
    MenuCreate,
    MenuOut,
    MenuItemCreate,
    MenuItemUpdate,
    AutoFillRequest,
    MemberAssignmentCreate,
    MenuKbjuSummary,
    MenuKbjuTotals,
    MenuKbjuByDay,
    MenuKbjuByMember,
)
from app.auth import get_current_user

router = APIRouter()

ALLOWED_MEAL_TYPES = {"breakfast", "lunch", "dinner"}


def _validate_day_and_meal(day_of_week: int | None, meal_type: str | None) -> None:
    if day_of_week is not None and not (1 <= day_of_week <= 7):
        raise HTTPException(status_code=400, detail="day_of_week должен быть от 1 до 7")
    if meal_type is not None and meal_type not in ALLOWED_MEAL_TYPES:
        raise HTTPException(status_code=400, detail="meal_type должен быть breakfast/lunch/dinner")


def _ensure_unique_member_assignments(assignments: List[MemberAssignmentCreate]) -> None:
    seen: set[int] = set()
    for asn in assignments:
        if asn.member_id in seen:
            raise HTTPException(status_code=400, detail="Дублирующиеся member_id в назначениях")
        seen.add(asn.member_id)


def _menu_options():
    """Reusable eager-load chain for Menu queries."""
    return [
        selectinload(Menu.items).selectinload(MenuItem.recipe),
        selectinload(Menu.items)
            .selectinload(MenuItem.member_assignments)
            .selectinload(MenuItemMember.recipe),
        selectinload(Menu.items)
            .selectinload(MenuItem.member_assignments)
            .selectinload(MenuItemMember.member),
    ]


def _kbju_tuple(recipe: Recipe | None) -> tuple[float, float, float, float]:
    if not recipe:
        return 0.0, 0.0, 0.0, 0.0
    return (
        float(recipe.calories or 0.0),
        float(recipe.proteins or 0.0),
        float(recipe.fats or 0.0),
        float(recipe.carbs or 0.0),
    )


def _add_to_bucket(bucket: dict[str, float], kbju: tuple[float, float, float, float]) -> None:
    bucket["calories"] += kbju[0]
    bucket["proteins"] += kbju[1]
    bucket["fats"] += kbju[2]
    bucket["carbs"] += kbju[3]


def _menu_kbju_summary(menu: Menu) -> MenuKbjuSummary:
    total = {"calories": 0.0, "proteins": 0.0, "fats": 0.0, "carbs": 0.0}
    by_day: dict[int | None, dict[str, float]] = {}
    by_member: dict[int, dict[str, float | int | str | None]] = {}

    for item in menu.items:
        day_key = item.day_of_week
        if day_key not in by_day:
            by_day[day_key] = {"calories": 0.0, "proteins": 0.0, "fats": 0.0, "carbs": 0.0}

        # Per-member assignments override shared recipe for this slot.
        if item.member_assignments:
            for asn in item.member_assignments:
                kbju = _kbju_tuple(asn.recipe)
                _add_to_bucket(total, kbju)
                _add_to_bucket(by_day[day_key], kbju)

                if asn.member_id not in by_member:
                    by_member[asn.member_id] = {
                        "member_id": asn.member_id,
                        "member_name": asn.member.name if asn.member else f"#{asn.member_id}",
                        "member_color": asn.member.color if asn.member else None,
                        "calories": 0.0,
                        "proteins": 0.0,
                        "fats": 0.0,
                        "carbs": 0.0,
                    }
                _add_to_bucket(by_member[asn.member_id], kbju)
        else:
            kbju = _kbju_tuple(item.recipe)
            _add_to_bucket(total, kbju)
            _add_to_bucket(by_day[day_key], kbju)

    day_items = [
        MenuKbjuByDay(day_of_week=day, **vals)
        for day, vals in sorted(by_day.items(), key=lambda x: (x[0] is None, x[0] or 0))
    ]
    member_items = [
        MenuKbjuByMember(**vals)
        for _, vals in sorted(by_member.items(), key=lambda x: str(x[1]["member_name"]))
    ]

    return MenuKbjuSummary(
        total=MenuKbjuTotals(**total),
        by_day=day_items,
        by_member=member_items,
    )


def _menu_to_out(menu: Menu) -> MenuOut:
    out = MenuOut.model_validate(menu)
    out.kbju_summary = _menu_kbju_summary(menu)
    return out


async def _authorized_menu_out(menu: Menu, db: AsyncSession, user) -> MenuOut:
    principal = await principal_for_kitchen_user(db, user.id) if user is not None else None
    recipe_ids = {
        recipe_id
        for item in menu.items
        for recipe_id in (
            [item.recipe_id] if item.recipe_id is not None else []
        ) + [assignment.recipe_id for assignment in item.member_assignments]
    }
    if recipe_ids:
        result = await db.execute(
            select(Recipe.id).where(
                Recipe.id.in_(recipe_ids),
                legacy_recipe_read_clause(principal),
            )
        )
        visible_ids = set(result.scalars().all())
    else:
        visible_ids = set()

    for item in menu.items:
        if item.recipe_id is not None and item.recipe_id not in visible_ids:
            item.recipe_id = None
            item.recipe = None
        item.member_assignments = [
            assignment
            for assignment in item.member_assignments
            if assignment.recipe_id in visible_ids
        ]
    out = _menu_to_out(menu)
    from app.api.recipes import _build_recipe_out

    output_items = {item.id: item for item in out.items}
    for item in menu.items:
        output_item = output_items[item.id]
        if item.recipe is not None:
            output_item.recipe = _build_recipe_out(item.recipe, {}, principal)
        output_assignments = {
            assignment.id: assignment for assignment in output_item.member_assignments
        }
        for assignment in item.member_assignments:
            output_assignment = output_assignments.get(assignment.id)
            if output_assignment is not None and assignment.recipe is not None:
                output_assignment.recipe = _build_recipe_out(assignment.recipe, {}, principal)
    return out


@router.get("/", response_model=List[MenuOut])
async def list_menus(db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    result = await db.execute(
        select(Menu)
        .options(*_menu_options())
        .order_by(Menu.created_at.desc())
    )
    return [await _authorized_menu_out(m, db, _) for m in result.scalars().all()]


@router.get("/active", response_model=MenuOut)
async def get_active_menu(db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    result = await db.execute(
        select(Menu)
        .options(*_menu_options())
        .where(Menu.status == MenuStatus.active)
        .order_by(Menu.created_at.desc())
    )
    menu = result.scalars().first()
    if not menu:
        raise HTTPException(status_code=404, detail="No active menu")
    return await _authorized_menu_out(menu, db, _)


@router.post("/", response_model=MenuOut)
async def create_menu(data: MenuCreate, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    result = await db.execute(select(Menu).where(Menu.status == MenuStatus.active))
    existing = result.scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Уже есть активное меню. Закройте его перед созданием нового.")

    menu = Menu(title=data.title, weeks=data.weeks)
    db.add(menu)
    await db.commit()
    await db.refresh(menu)

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu.id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.get("/{menu_id}", response_model=MenuOut)
async def get_menu(menu_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    menu = result.scalar_one_or_none()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    return await _authorized_menu_out(menu, db, _)


@router.post("/{menu_id}/items", response_model=MenuOut)
async def add_menu_item(
    menu_id: int,
    data: MenuItemCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    principal = await principal_for_kitchen_user(db, _.id) if _ is not None else None
    recipe_access = legacy_recipe_read_clause(principal)
    result = await db.execute(select(Menu).where(Menu.id == menu_id))
    menu = result.scalar_one_or_none()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    if menu.status != MenuStatus.active:
        raise HTTPException(status_code=400, detail="Меню уже закрыто")

    _validate_day_and_meal(data.day_of_week, data.meal_type)
    _ensure_unique_member_assignments(data.member_assignments)

    if data.recipe_id is None and not data.member_assignments:
        raise HTTPException(status_code=400, detail="Нужно указать recipe_id или member_assignments")

    if data.recipe_id is not None:
        rr = await db.execute(
            select(Recipe.id).where(Recipe.id == data.recipe_id, recipe_access)
        )
        if not rr.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Recipe not found")

    for asn in data.member_assignments:
        mr = await db.execute(select(FamilyMember).where(FamilyMember.id == asn.member_id))
        if not mr.scalar_one_or_none():
            raise HTTPException(status_code=404, detail=f"Member {asn.member_id} not found")
        rr = await db.execute(
            select(Recipe.id).where(Recipe.id == asn.recipe_id, recipe_access)
        )
        if not rr.scalar_one_or_none():
            raise HTTPException(status_code=404, detail=f"Recipe {asn.recipe_id} not found")

    items_result = await db.execute(select(MenuItem).where(MenuItem.menu_id == menu_id))
    max_pos = max((i.position for i in items_result.scalars().all()), default=-1)

    item = MenuItem(
        menu_id=menu_id,
        recipe_id=data.recipe_id,
        position=max_pos + 1,
        week_number=min(max(data.week_number, 1), menu.weeks),
        day_of_week=data.day_of_week,
        meal_type=data.meal_type,
        note=data.note,
    )
    db.add(item)
    await db.flush()

    for asn in data.member_assignments:
        db.add(MenuItemMember(menu_item_id=item.id, member_id=asn.member_id, recipe_id=asn.recipe_id))

    await db.commit()

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.patch("/{menu_id}/items/{item_id}", response_model=MenuOut)
async def update_menu_item(
    menu_id: int,
    item_id: int,
    data: MenuItemUpdate,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    result = await db.execute(
        select(MenuItem).where(MenuItem.id == item_id, MenuItem.menu_id == menu_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    _validate_day_and_meal(data.day_of_week, data.meal_type)

    if data.is_cooked is not None:
        item.is_cooked = data.is_cooked
    if data.note is not None:
        item.note = data.note
    if data.position is not None:
        item.position = data.position
    if data.meal_type is not None:
        item.meal_type = data.meal_type
    if data.day_of_week is not None:
        item.day_of_week = data.day_of_week

    await db.commit()

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.put("/{menu_id}/items/{item_id}/assignments", response_model=MenuOut)
async def set_item_assignments(
    menu_id: int,
    item_id: int,
    assignments: List[MemberAssignmentCreate],
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """Replace all per-member recipe assignments for a menu slot."""
    principal = await principal_for_kitchen_user(db, _.id) if _ is not None else None
    recipe_access = legacy_recipe_read_clause(principal)
    result = await db.execute(
        select(MenuItem).where(MenuItem.id == item_id, MenuItem.menu_id == menu_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    _ensure_unique_member_assignments(assignments)

    existing = await db.execute(
        select(MenuItemMember).where(MenuItemMember.menu_item_id == item_id)
    )
    for a in existing.scalars().all():
        await db.delete(a)

    for asn in assignments:
        mr = await db.execute(select(FamilyMember).where(FamilyMember.id == asn.member_id))
        if not mr.scalar_one_or_none():
            raise HTTPException(status_code=404, detail=f"Member {asn.member_id} not found")
        rr = await db.execute(
            select(Recipe.id).where(Recipe.id == asn.recipe_id, recipe_access)
        )
        if not rr.scalar_one_or_none():
            raise HTTPException(status_code=404, detail=f"Recipe {asn.recipe_id} not found")
        db.add(MenuItemMember(menu_item_id=item_id, member_id=asn.member_id, recipe_id=asn.recipe_id))

    await db.commit()

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.delete("/{menu_id}/items/{item_id}", response_model=MenuOut)
async def remove_menu_item(
    menu_id: int,
    item_id: int,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    result = await db.execute(
        select(MenuItem).where(MenuItem.id == item_id, MenuItem.menu_id == menu_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    await db.delete(item)
    await db.commit()

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.post("/{menu_id}/close", response_model=MenuOut)
async def close_menu(menu_id: int, db: AsyncSession = Depends(get_db), _=Depends(get_current_user)):
    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    menu = result.scalar_one_or_none()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    menu.status = MenuStatus.closed
    menu.closed_at = utcnow()
    await db.commit()

    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    return await _authorized_menu_out(result.scalar_one(), db, _)


@router.post("/{menu_id}/auto-fill")
async def auto_fill_menu(
    menu_id: int,
    data: AutoFillRequest,
    db: AsyncSession = Depends(get_db),
    _=Depends(get_current_user),
):
    """
    Automatically populate a menu.

    Two modes:
    - use_meal_slots=False (default): flat list, one recipe per slot.
    - use_meal_slots=True: structured slots (week × day × meal).
      Each slot gets per-member recipes when family members are configured
      and have distinct preferences; otherwise a single shared recipe.

    Priority algorithm per recipe (applies both to shared and per-member picks):
      T1: preferred by member (or anyone)
      T2: neutral (not disliked by anyone)
      T3: last resort

    Within each tier, recipes from the most-recent closed menu are pushed to the end.
    """
    # ── Load menu ──────────────────────────────────────────────────────────────
    result = await db.execute(
        select(Menu).options(*_menu_options()).where(Menu.id == menu_id)
    )
    menu = result.scalar_one_or_none()
    if not menu:
        raise HTTPException(status_code=404, detail="Menu not found")
    if menu.status != MenuStatus.active:
        raise HTTPException(status_code=400, detail="Меню уже закрыто")
    if menu.items:
        raise HTTPException(status_code=400, detail="Меню уже содержит блюда. Очистите его перед авто-подбором.")

    # ── Load recipes ───────────────────────────────────────────────────────────
    principal = await principal_for_kitchen_user(db, _.id) if _ is not None else None
    recipes_result = await db.execute(
        select(Recipe).where(legacy_recipe_read_clause(principal))
    )
    all_recipes: list[Recipe] = list(recipes_result.scalars().all())
    if not all_recipes:
        raise HTTPException(status_code=400, detail="Нет рецептов для подбора")

    # ── Load family members ────────────────────────────────────────────────────
    members_result = await db.execute(
        select(FamilyMember).options(
            selectinload(FamilyMember.preferred_recipes),
            selectinload(FamilyMember.disliked_recipes),
        )
    )
    members: list[FamilyMember] = list(members_result.scalars().all())

    # Global preferred / disliked sets (union across all members)
    global_preferred_ids: set[int] = set()
    global_disliked_ids: set[int] = set()
    for m in members:
        for r in m.preferred_recipes:
            global_preferred_ids.add(r.id)
        for r in m.disliked_recipes:
            global_disliked_ids.add(r.id)
    global_actually_disliked = global_disliked_ids - global_preferred_ids

    # Per-member preferred / disliked
    member_preferred: dict[int, set[int]] = {m.id: {r.id for r in m.preferred_recipes} for m in members}
    member_disliked: dict[int, set[int]] = {m.id: {r.id for r in m.disliked_recipes} for m in members}

    # ── Load last closed menu for variety ─────────────────────────────────────
    recent_result = await db.execute(
        select(Menu)
        .options(
            selectinload(Menu.items),
            selectinload(Menu.items).selectinload(MenuItem.member_assignments),
        )
        .where(Menu.status == MenuStatus.closed)
        .order_by(Menu.closed_at.desc())
    )
    recent_menu = recent_result.scalars().first()
    recent_ids: set[int] = set()
    if recent_menu:
        for it in recent_menu.items:
            if it.recipe_id:
                recent_ids.add(it.recipe_id)
            for asn in it.member_assignments:
                if asn.recipe_id:
                    recent_ids.add(asn.recipe_id)

    def build_pool(
        preferred_set: set[int],
        disliked_set: set[int],
        exclude: set[int] | None = None,
    ) -> list[Recipe]:
        actually_bad = disliked_set - preferred_set
        t1, t2, t3 = [], [], []
        for r in all_recipes:
            if exclude and r.id in exclude:
                continue
            if r.id in preferred_set:
                t1.append(r)
            elif r.id not in actually_bad:
                t2.append(r)
            else:
                t3.append(r)

        def deprio(tier: list[Recipe]) -> list[Recipe]:
            fresh = [r for r in tier if r.id not in recent_ids]
            old = [r for r in tier if r.id in recent_ids]
            random.shuffle(fresh)
            random.shuffle(old)
            return fresh + old

        return deprio(t1) + deprio(t2) + deprio(t3)

    def choose_recipe(
        preferred_set: set[int],
        disliked_set: set[int],
        exclude: set[int] | None = None,
    ) -> Recipe | None:
        preferred_pool = build_pool(preferred_set, disliked_set, exclude=exclude)
        if preferred_pool:
            return preferred_pool[0]
        fallback_pool = build_pool(preferred_set, disliked_set)
        return fallback_pool[0] if fallback_pool else None

    # Flat mode: previous behavior
    if not data.use_meal_slots:
        pool = build_pool(global_preferred_ids, global_disliked_ids)
        total_slots = menu.weeks * data.recipes_per_week
        selected = pool[:total_slots]

        added = 0
        for idx, recipe in enumerate(selected):
            week_number = (idx // data.recipes_per_week) + 1
            db.add(MenuItem(
                menu_id=menu_id,
                recipe_id=recipe.id,
                position=idx,
                week_number=week_number,
            ))
            added += 1

        await db.commit()
        result = await db.execute(select(Menu).options(*_menu_options()).where(Menu.id == menu_id))
        return {
            "added": added,
            "menu": await _authorized_menu_out(result.scalar_one(), db, _),
        }

    # Meal-slot mode: week x day x meal, with per-member choices
    all_meals = ["breakfast", "lunch", "dinner"]
    all_days = list(range(1, 8))

    target_days = [d for d in (data.days or all_days) if 1 <= d <= 7]
    target_meals = [m for m in (data.meals or all_meals) if m in all_meals]
    if not target_days:
        target_days = all_days
    if not target_meals:
        target_meals = all_meals

    position = 0
    added = 0
    member_used: dict[int, set[int]] = {m.id: set() for m in members}
    shared_used: set[int] = set()

    for week in range(1, menu.weeks + 1):
        for day in target_days:
            for meal in target_meals:
                if members:
                    member_picks: dict[int, Recipe] = {}

                    for m in members:
                        pick = choose_recipe(
                            member_preferred.get(m.id, set()),
                            member_disliked.get(m.id, set()),
                            exclude=member_used[m.id],
                        )
                        if pick:
                            member_picks[m.id] = pick
                            member_used[m.id].add(pick.id)

                    unique_recipe_ids = {r.id for r in member_picks.values()}
                    all_same = len(unique_recipe_ids) == 1 and len(member_picks) > 0

                    if all_same:
                        one_recipe = next(iter(member_picks.values()))
                        shared_used.add(one_recipe.id)
                        db.add(MenuItem(
                            menu_id=menu_id,
                            recipe_id=one_recipe.id,
                            position=position,
                            week_number=week,
                            day_of_week=day,
                            meal_type=meal,
                        ))
                        added += 1
                    elif member_picks:
                        slot = MenuItem(
                            menu_id=menu_id,
                            recipe_id=None,
                            position=position,
                            week_number=week,
                            day_of_week=day,
                            meal_type=meal,
                        )
                        db.add(slot)
                        await db.flush()
                        for member_id, recipe in member_picks.items():
                            db.add(MenuItemMember(
                                menu_item_id=slot.id,
                                member_id=member_id,
                                recipe_id=recipe.id,
                            ))
                        added += 1
                else:
                    pick = choose_recipe(global_preferred_ids, global_disliked_ids, exclude=shared_used)
                    if pick:
                        shared_used.add(pick.id)
                        db.add(MenuItem(
                            menu_id=menu_id,
                            recipe_id=pick.id,
                            position=position,
                            week_number=week,
                            day_of_week=day,
                            meal_type=meal,
                        ))
                        added += 1

                position += 1

    await db.commit()
    result = await db.execute(select(Menu).options(*_menu_options()).where(Menu.id == menu_id))
    return {
        "added": added,
        "menu": await _authorized_menu_out(result.scalar_one(), db, _),
    }
