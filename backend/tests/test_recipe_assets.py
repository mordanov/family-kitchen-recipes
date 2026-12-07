import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import models
from app.auth import get_current_user
from app.database import get_db
from app.api import members, menus, recipes


app = FastAPI()
app.include_router(recipes.router, prefix="/api/recipes")
app.include_router(menus.router, prefix="/api/menus")
app.include_router(members.router, prefix="/api/members")


@pytest_asyncio.fixture
async def kitchen_client(session, scoped_users, monkeypatch, tmp_path):
    async def override_db():
        yield session

    async def user_from_test_header(request: Request):
        user_id = int(request.headers["X-Kitchen-User-ID"])
        return await session.get(models.User, user_id)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = user_from_test_header
    monkeypatch.setattr(recipes, "SCOPED_ASSETS_DIR", str(tmp_path))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def scoped_users(session):
    family_id = uuid4()
    owner_member = uuid4()
    peer_member = uuid4()
    foreign_family = uuid4()
    foreign_member = uuid4()
    users = [
        models.User(username=f"asset-owner-{uuid4()}", hashed_password="hash"),
        models.User(username=f"asset-peer-{uuid4()}", hashed_password="hash"),
        models.User(username=f"asset-foreign-{uuid4()}", hashed_password="hash"),
    ]
    session.add_all(users)
    await session.flush()
    for user, scope_family, scope_member in (
        (users[0], family_id, owner_member),
        (users[1], family_id, peer_member),
        (users[2], foreign_family, foreign_member),
    ):
        session.add(
            models.MiveraltaMemberMapping(
                family_id=str(scope_family),
                member_id=str(scope_member),
                kitchen_user_id=user.id,
            )
        )
    await session.commit()
    return {
        "family_id": family_id,
        "owner_member": owner_member,
        "peer_member": peer_member,
        "foreign_family": foreign_family,
        "foreign_member": foreign_member,
        "owner": users[0],
        "peer": users[1],
        "foreign": users[2],
    }


def _headers(user):
    return {"X-Kitchen-User-ID": str(user.id)}


@pytest.mark.asyncio
async def test_direct_and_search_reads_recheck_recipe_visibility(kitchen_client, session, scoped_users, monkeypatch):
    owner = scoped_users["owner"]
    family_peer = scoped_users["peer"]
    foreign = scoped_users["foreign"]
    private = models.Recipe(
        title="Private",
        ingredients="[]",
        recipe="[]",
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
    )
    family = models.Recipe(
        title="Family",
        ingredients="[]",
        recipe="[]",
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="family",
    )
    legacy = models.Recipe(title="Legacy", ingredients="water", shopping_list="water", servings=4)
    session.add_all([private, family, legacy])
    await session.commit()
    await session.refresh(private)
    await session.refresh(family)

    assert (await kitchen_client.get(f"/api/recipes/{private.id}", headers=_headers(owner))).status_code == 200
    assert (await kitchen_client.get(f"/api/recipes/{private.id}", headers=_headers(family_peer))).status_code == 404
    assert (await kitchen_client.get(f"/api/recipes/{private.id}", headers=_headers(foreign))).status_code == 404

    monkeypatch.setattr(
        recipes.search_svc,
        "search_recipes",
        lambda *args, **kwargs: _return_ids([private.id, family.id, legacy.id]),
    )
    listed = await kitchen_client.get("/api/recipes/?search=recipe", headers=_headers(family_peer))
    assert [item["title"] for item in listed.json()] == ["Family", "Legacy"]


async def _return_ids(ids):
    return ids


@pytest.mark.asyncio
async def test_scoped_image_and_pdf_assets_are_not_public_and_require_visibility(
    kitchen_client, session, scoped_users, tmp_path
):
    image = tmp_path / "image.png"
    pdf = tmp_path / "recipe.pdf"
    image.write_bytes(b"private-image")
    pdf.write_bytes(b"%PDF-private")
    recipe = models.Recipe(
        title="Scoped assets",
        ingredients="[]",
        recipe="[]",
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
        image_path="/scoped-assets/image.png",
        additional_material_path="/scoped-assets/recipe.pdf",
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    image_url = f"/api/recipes/{recipe.id}/assets/image"
    pdf_url = f"/api/recipes/{recipe.id}/assets/pdf"
    owner_headers = _headers(scoped_users["owner"])
    peer_headers = _headers(scoped_users["peer"])
    foreign_headers = _headers(scoped_users["foreign"])

    assert (await kitchen_client.get(image_url, headers=owner_headers)).content == b"private-image"
    assert (await kitchen_client.get(pdf_url, headers=owner_headers)).content == b"%PDF-private"
    for url in (image_url, pdf_url):
        assert (await kitchen_client.get(url, headers=peer_headers)).status_code == 404
        assert (await kitchen_client.get(url, headers=foreign_headers)).status_code == 404
    assert (await kitchen_client.get("/scoped-assets/image.png")).status_code == 404


@pytest.mark.asyncio
async def test_failed_image_replacement_preserves_existing_scoped_asset(
    kitchen_client, session, scoped_users, monkeypatch, tmp_path
):
    existing_file = tmp_path / "existing.png"
    existing_file.write_bytes(b"current-image")
    recipe = models.Recipe(
        title="Scoped image",
        ingredients="[]",
        recipe="[]",
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
        version=1,
        image_path="/scoped-assets/existing.png",
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    old_container_path = "/app/scoped-assets/existing.png"
    real_exists = recipes.os.path.exists
    real_remove = recipes.os.remove

    def exists(path):
        return True if path == old_container_path else real_exists(path)

    def remove(path):
        return real_remove(existing_file if path == old_container_path else path)

    async def failed_download(url, *, scoped=False):
        raise recipes.HTTPException(status_code=503, detail="Image download failed")

    monkeypatch.setattr(recipes.os.path, "exists", exists)
    monkeypatch.setattr(recipes.os, "remove", remove)
    monkeypatch.setattr(recipes, "_download_image_from_url", failed_download)

    response = await kitchen_client.post(
        f"/api/recipes/{recipe.id}/image-from-url",
        headers={**_headers(scoped_users["owner"]), "If-Match": "1"},
        json={"url": "https://images.example/replacement.png"},
    )

    assert response.status_code == 503
    assert existing_file.read_bytes() == b"current-image"
    await session.refresh(recipe)
    assert recipe.image_path == "/scoped-assets/existing.png"


@pytest.mark.asyncio
async def test_concurrent_image_replacements_with_same_version_conflict_and_clean_staged_image(
    session, scoped_users, monkeypatch, tmp_path
):
    previous_file = tmp_path / "previous.png"
    previous_file.write_bytes(b"previous")
    recipe = models.Recipe(
        title="Scoped image",
        ingredients="[]",
        recipe="[]",
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
        version=1,
        image_path="/scoped-assets/previous.png",
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    session_factory = async_sessionmaker(session.bind, expire_on_commit=False)
    loser_checked_version = asyncio.Event()
    release_loser = asyncio.Event()
    staged_paths = {}
    loser_session = None

    async def download(url, *, scoped=False):
        key = url.rsplit("/", 1)[-1]
        staged_file = tmp_path / f"{key}.png"
        staged_file.write_bytes(key.encode())
        staged_paths[key] = f"/scoped-assets/{key}.png"
        if key == "winner":
            await loser_checked_version.wait()
        else:
            await loser_session.commit()
            loser_checked_version.set()
            await release_loser.wait()
        return staged_paths[key]

    def remove_image(image_path):
        if image_path:
            staged_file = tmp_path / Path(image_path).name
            if staged_file.exists():
                staged_file.unlink()

    monkeypatch.setattr(recipes, "_download_image_from_url", download)
    monkeypatch.setattr(recipes, "_remove_recipe_image_file", remove_image)

    async with session_factory() as winner_db, session_factory() as loser_db:
        loser_session = loser_db
        winner_task = asyncio.create_task(
            recipes.image_from_url(
                recipe.id,
                recipes.ImageFromUrlRequest(url="https://images.example/winner"),
                if_match="1",
                db=winner_db,
                _=scoped_users["owner"],
            )
        )
        loser_task = asyncio.create_task(
            recipes.image_from_url(
                recipe.id,
                recipes.ImageFromUrlRequest(url="https://images.example/loser"),
                if_match="1",
                db=loser_db,
                _=scoped_users["owner"],
            )
        )
        await loser_checked_version.wait()
        winner_response = await winner_task
        release_loser.set()
        with pytest.raises(recipes.HTTPException) as conflict:
            await loser_task

    assert winner_response.version == 2
    assert conflict.value.status_code == 409
    await session.refresh(recipe)
    assert recipe.version == 2
    assert recipe.image_path == staged_paths["winner"]
    assert not previous_file.exists()
    assert (tmp_path / "winner.png").exists()
    assert not (tmp_path / "loser.png").exists()


@pytest.mark.asyncio
async def test_menu_projection_excludes_private_recipe_and_its_kbju_for_family_peer(
    kitchen_client, session, scoped_users
):
    private = models.Recipe(
        title="Private",
        ingredients="secret",
        recipe="instructions",
        shopping_list="secret",
        servings=1,
        calories=999,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
    )
    family = models.Recipe(
        title="Family",
        ingredients='[{"name":"shared","quantity":"1","unit":"cup"}]',
        recipe='["Cook it"]',
        shopping_list="",
        servings=1,
        calories=100,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="family",
        integration_categories='["Dinner"]',
    )
    menu = models.Menu(title="Week", weeks=1, status=models.MenuStatus.active)
    session.add_all([private, family, menu])
    await session.commit()
    await session.refresh(private)
    await session.refresh(family)
    await session.refresh(menu)
    session.add_all(
        [
            models.MenuItem(menu_id=menu.id, recipe_id=private.id, position=0, week_number=1),
            models.MenuItem(menu_id=menu.id, recipe_id=family.id, position=1, week_number=1),
        ]
    )
    await session.commit()

    response = await kitchen_client.get(f"/api/menus/{menu.id}", headers=_headers(scoped_users["peer"]))
    data = response.json()
    assert response.status_code == 200
    assert [item["recipe"]["title"] for item in data["items"] if item.get("recipe")] == ["Family"]
    assert data["kbju_summary"]["total"]["calories"] == 100
    visible_recipe = next(item["recipe"] for item in data["items"] if item.get("recipe"))
    assert visible_recipe["ingredients"] == "1 cup shared"
    assert visible_recipe["recipe"] == "Cook it"
    assert visible_recipe["categories"] == ["Dinner"]
    assert visible_recipe["can_edit"] is False
    assert visible_recipe["can_delete"] is False


@pytest.mark.asyncio
async def test_member_recipe_feedback_does_not_expose_or_assign_private_recipe_ids(
    kitchen_client, session, scoped_users
):
    private = models.Recipe(
        title="Private",
        ingredients="secret",
        recipe="secret",
        shopping_list="secret",
        servings=1,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
    )
    family = models.Recipe(
        title="Family",
        ingredients="shared",
        recipe="shared",
        shopping_list="shared",
        servings=1,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="family",
    )
    member = models.FamilyMember(name="Kitchen member")
    session.add_all([private, family, member])
    await session.commit()
    await session.refresh(private)
    await session.refresh(family)
    await session.refresh(member)
    member.preferred_recipes.extend([private, family])
    await session.commit()

    peer_view = await kitchen_client.get(
        f"/api/members/{member.id}", headers=_headers(scoped_users["peer"])
    )
    owner_view = await kitchen_client.get(
        f"/api/members/{member.id}", headers=_headers(scoped_users["owner"])
    )
    assert peer_view.json()["preferred_recipe_ids"] == [family.id]
    assert set(owner_view.json()["preferred_recipe_ids"]) == {private.id, family.id}

    denied = await kitchen_client.post(
        f"/api/members/{member.id}/disliked/{private.id}",
        headers=_headers(scoped_users["peer"]),
    )
    assert denied.status_code == 404


@pytest.mark.asyncio
async def test_legacy_owner_edit_of_scoped_recipe_requires_if_match_and_keeps_scope(
    kitchen_client, session, scoped_users, monkeypatch
):
    recipe = models.Recipe(
        title="Scoped",
        ingredients='[{"name":"water","quantity":"1","unit":"l"}]',
        recipe='["Boil water"]',
        shopping_list="",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
        integration_categories='["Soup"]',
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)
    monkeypatch.setattr(recipes, "run_kbju_calculation", lambda *args: None)
    monkeypatch.setattr(recipes.search_svc, "bg_index_recipe", lambda *args, **kwargs: None)
    path = f"/api/recipes/{recipe.id}"
    form = {
        "title": "Scoped update",
        "ingredients": "water 1 l\nsalt",
        "recipe": "Boil water\nAdd salt",
        "shopping_list": "water",
        "servings": "4",
        "freezer_friendly": "false",
        "is_dietary": "false",
        "scoped_categories": '["Soup", "Quick"]',
    }

    missing = await kitchen_client.put(path, data=form, headers=_headers(scoped_users["owner"]))
    assert missing.status_code == 428
    denied = await kitchen_client.put(
        path, data=form, headers=_headers(scoped_users["peer"]) | {"If-Match": "1"}
    )
    assert denied.status_code == 404

    updated = await kitchen_client.put(
        path, data=form, headers=_headers(scoped_users["owner"]) | {"If-Match": "1"}
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["visibility"] == "private"
    assert updated.json()["categories"] == ["Soup", "Quick"]
    assert updated.json()["ingredients"] == "water 1 l\nsalt"


@pytest.mark.asyncio
async def test_kitchen_scoped_visibility_changes_control_family_access(
    kitchen_client, session, scoped_users, monkeypatch
):
    recipe = models.Recipe(
        title="Scoped",
        ingredients='[{"name":"water"}]',
        recipe='["Boil water"]',
        shopping_list="water",
        servings=4,
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        visibility="private",
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)
    indexed = []
    monkeypatch.setattr(recipes, "run_kbju_calculation", lambda *args: None)
    monkeypatch.setattr(recipes.search_svc, "bg_index_recipe", lambda *args, **kwargs: indexed.append(kwargs))
    path = f"/api/recipes/{recipe.id}"
    form = {"title": "Scoped", "ingredients": "water", "recipe": "Boil water"}
    owner_headers = _headers(scoped_users["owner"])
    peer_headers = _headers(scoped_users["peer"])

    invalid = await kitchen_client.put(
        path, data={**form, "visibility": "public"}, headers=owner_headers | {"If-Match": "1"}
    )
    assert invalid.status_code == 422
    assert (await kitchen_client.get(path, headers=peer_headers)).status_code == 404

    changed = await kitchen_client.put(
        path, data={**form, "visibility": "family"}, headers=owner_headers | {"If-Match": "1"}
    )
    assert changed.status_code == 200
    assert changed.json()["visibility"] == "family"
    assert changed.json()["version"] == 2
    assert indexed[-1]["visibility"] == "family"
    assert (await kitchen_client.get(path, headers=peer_headers)).status_code == 200

    changed = await kitchen_client.put(
        path, data={**form, "visibility": "private"}, headers=owner_headers | {"If-Match": "2"}
    )
    assert changed.status_code == 200
    assert changed.json()["visibility"] == "private"
    assert changed.json()["version"] == 3
    assert indexed[-1]["visibility"] == "private"
    assert (await kitchen_client.get(path, headers=peer_headers)).status_code == 404
