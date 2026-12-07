from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app import models
from app.auth import get_password_hash
from app.database import get_db
from app.integrations.miveralta.recipes import router
from app.services import search as search_svc


SERVICE_TOKEN = "miv17-test-token"
app = FastAPI()
app.include_router(router, prefix="/api/integrations/miveralta/v1/recipes")


@pytest.fixture
def scope_headers():
    return {
        "Authorization": f"Bearer {SERVICE_TOKEN}",
        "X-Miveralta-Family-ID": str(uuid4()),
        "X-Miveralta-Member-ID": str(uuid4()),
    }


@pytest.fixture
def recipe_payload():
    return {
        "title": "Simple soup",
        "description": "A test recipe",
        "ingredients": [{"name": "water", "quantity": "1", "unit": "l"}],
        "instructions": ["Boil water"],
        "prep_minutes": 5,
        "cook_minutes": 15,
        "categories": ["Soup"],
        "visibility": "private",
    }


@pytest_asyncio.fixture
async def scoped_client(session, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "MIVERALTA_SERVICE_TOKEN", SERVICE_TOKEN)

    async def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.pop(get_db, None)


@pytest_asyncio.fixture
async def scoped_users(session):
    family_id = uuid4()
    owner_member = uuid4()
    peer_member = uuid4()
    foreign_family = uuid4()
    foreign_member = uuid4()
    users = [
        models.User(username=f"miv-owner-{uuid4()}", hashed_password=get_password_hash("test")),
        models.User(username=f"miv-peer-{uuid4()}", hashed_password=get_password_hash("test")),
        models.User(username=f"miv-foreign-{uuid4()}", hashed_password=get_password_hash("test")),
    ]
    session.add_all(users)
    await session.flush()
    session.add_all(
        [
            models.MiveraltaMemberMapping(
                family_id=str(family_id), member_id=str(owner_member), kitchen_user_id=users[0].id
            ),
            models.MiveraltaMemberMapping(
                family_id=str(family_id), member_id=str(peer_member), kitchen_user_id=users[1].id
            ),
            models.MiveraltaMemberMapping(
                family_id=str(foreign_family), member_id=str(foreign_member), kitchen_user_id=users[2].id
            ),
        ]
    )
    await session.commit()
    return {
        "family_id": family_id,
        "owner_member": owner_member,
        "peer_member": peer_member,
        "foreign_family": foreign_family,
        "foreign_member": foreign_member,
    }


def _headers(family_id, member_id, token=SERVICE_TOKEN):
    return {
        "Authorization": f"Bearer {token}",
        "X-Miveralta-Family-ID": str(family_id),
        "X-Miveralta-Member-ID": str(member_id),
    }


@pytest.mark.asyncio
async def test_service_routes_reject_missing_or_invalid_service_credentials(scoped_client, scope_headers):
    headers = {key: value for key, value in scope_headers.items() if key != "Authorization"}
    response = await scoped_client.get("/api/integrations/miveralta/v1/recipes", headers=headers)
    assert response.status_code == 401

    headers["Authorization"] = "Bearer wrong"
    response = await scoped_client.get("/api/integrations/miveralta/v1/recipes", headers=headers)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_unmapped_scope_fails_closed(scoped_client, scope_headers):
    response = await scoped_client.get("/api/integrations/miveralta/v1/recipes", headers=scope_headers)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_missing_service_configuration_fails_closed(scoped_client, scope_headers, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "MIVERALTA_SERVICE_TOKEN", "")
    response = await scoped_client.get("/api/integrations/miveralta/v1/recipes", headers=scope_headers)
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_private_recipe_is_owner_only_and_family_recipe_is_family_readable(
    scoped_client, scoped_users, recipe_payload
):
    scope = scoped_users
    owner_headers = _headers(scope["family_id"], scope["owner_member"])
    create = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": str(uuid4())},
        json=recipe_payload,
    )
    assert create.status_code == 201
    recipe_id = create.json()["recipe_id"]

    peer_headers = _headers(scope["family_id"], scope["peer_member"])
    assert (await scoped_client.get(f"/api/integrations/miveralta/v1/recipes/{recipe_id}", headers=peer_headers)).status_code == 404
    assert (await scoped_client.get(f"/api/integrations/miveralta/v1/recipes/{recipe_id}", headers=owner_headers)).status_code == 200

    family_create = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": str(uuid4())},
        json={**recipe_payload, "visibility": "family"},
    )
    assert family_create.status_code == 201
    family_id = family_create.json()["recipe_id"]
    assert (await scoped_client.get(f"/api/integrations/miveralta/v1/recipes/{family_id}", headers=peer_headers)).status_code == 200
    foreign_headers = _headers(scope["foreign_family"], scope["foreign_member"])
    assert (await scoped_client.get(f"/api/integrations/miveralta/v1/recipes/{family_id}", headers=foreign_headers)).status_code == 404


@pytest.mark.asyncio
async def test_create_idempotency_replays_same_payload_and_conflicts_on_key_reuse(
    scoped_client, scoped_users, recipe_payload
):
    scope = scoped_users
    headers = _headers(scope["family_id"], scope["owner_member"])
    key = str(uuid4())
    create_headers = {**headers, "Idempotency-Key": key}

    first = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes", headers=create_headers, json=recipe_payload
    )
    retry = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes", headers=create_headers, json=recipe_payload
    )
    assert first.status_code == 201
    assert retry.status_code == 200
    assert retry.json() == first.json()

    conflict = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers=create_headers,
        json={**recipe_payload, "title": "Different payload"},
    )
    assert conflict.status_code == 409


@pytest.mark.asyncio
async def test_only_owner_can_edit_and_stale_versions_conflict(scoped_client, scoped_users, recipe_payload):
    scope = scoped_users
    owner_headers = _headers(scope["family_id"], scope["owner_member"])
    created = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": str(uuid4())},
        json={**recipe_payload, "visibility": "family"},
    )
    recipe_id = created.json()["recipe_id"]

    peer_headers = _headers(scope["family_id"], scope["peer_member"])
    path = f"/api/integrations/miveralta/v1/recipes/{recipe_id}"
    denied = await scoped_client.patch(path, headers={**peer_headers, "If-Match": "1"}, json={"title": "Peer edit"})
    assert denied.status_code == 404

    updated = await scoped_client.patch(
        path, headers={**owner_headers, "If-Match": "1"}, json={"title": "Owner edit"}
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    stale = await scoped_client.patch(path, headers={**owner_headers, "If-Match": "1"}, json={"title": "Stale edit"})
    assert stale.status_code == 409


@pytest.mark.asyncio
async def test_delete_requires_owner_and_current_version(scoped_client, scoped_users, recipe_payload):
    scope = scoped_users
    owner_headers = _headers(scope["family_id"], scope["owner_member"])
    created = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": str(uuid4())},
        json=recipe_payload,
    )
    recipe_id = created.json()["recipe_id"]
    path = f"/api/integrations/miveralta/v1/recipes/{recipe_id}"
    peer_headers = _headers(scope["family_id"], scope["peer_member"])
    assert (await scoped_client.delete(path, headers={**peer_headers, "If-Match": "1"})).status_code == 404
    assert (await scoped_client.delete(path, headers={**owner_headers, "If-Match": "2"})).status_code == 409
    deleted = await scoped_client.delete(path, headers={**owner_headers, "If-Match": "1"})
    assert deleted.status_code == 200
    assert deleted.json()["recipe_id"] == recipe_id
    assert (await scoped_client.get(path, headers=owner_headers)).status_code == 404


@pytest.mark.asyncio
async def test_visibility_change_and_delete_invalidate_scoped_reads(
    scoped_client, scoped_users, recipe_payload
):
    scope = scoped_users
    owner_headers = _headers(scope["family_id"], scope["owner_member"])
    peer_headers = _headers(scope["family_id"], scope["peer_member"])
    key = str(uuid4())
    created = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": key},
        json={**recipe_payload, "visibility": "family"},
    )
    recipe_id = created.json()["recipe_id"]
    path = f"/api/integrations/miveralta/v1/recipes/{recipe_id}"
    assert (await scoped_client.get(path, headers=peer_headers)).status_code == 200

    changed = await scoped_client.patch(
        path, headers={**owner_headers, "If-Match": "1"}, json={"visibility": "private"}
    )
    assert changed.json()["version"] == 2
    assert (await scoped_client.get(path, headers=peer_headers)).status_code == 404
    listed = await scoped_client.get("/api/integrations/miveralta/v1/recipes", headers=peer_headers)
    assert listed.json()["items"] == []

    assert (await scoped_client.delete(path, headers={**owner_headers, "If-Match": "2"})).status_code == 200
    assert (await scoped_client.get(path, headers=owner_headers)).status_code == 404
    retry = await scoped_client.post(
        "/api/integrations/miveralta/v1/recipes",
        headers={**owner_headers, "Idempotency-Key": key},
        json={**recipe_payload, "visibility": "family"},
    )
    assert retry.status_code == 200
    assert retry.json()["recipe_id"] == recipe_id


@pytest.mark.asyncio
async def test_meilisearch_applies_family_owner_filters_before_returning_hits(monkeypatch, scoped_users):
    captured = {}

    class FakeIndex:
        def search(self, query, options):
            captured.update(options)
            return {"hits": [{"id": 17}]}

    monkeypatch.setattr(search_svc, "_index", FakeIndex)
    ids = await search_svc.search_recipes(
        "soup",
        family_id=str(scoped_users["family_id"]),
        owner_member_id=str(scoped_users["owner_member"]),
        legacy_shared=False,
        limit=5,
        offset=10,
    )

    assert ids == [17]
    assert captured["limit"] == 5
    assert captured["offset"] == 10
    assert "visibility = \"family\"" in captured["filter"]
    assert f'owner_member_id = "{scoped_users["owner_member"]}"' in captured["filter"]
    assert "legacy_shared" not in captured["filter"]


@pytest.mark.asyncio
async def test_list_cursor_paginates_only_the_callers_family(scoped_client, scoped_users, recipe_payload):
    scope = scoped_users
    owner_headers = _headers(scope["family_id"], scope["owner_member"])
    for index in range(3):
        created = await scoped_client.post(
            "/api/integrations/miveralta/v1/recipes",
            headers={**owner_headers, "Idempotency-Key": str(uuid4())},
            json={**recipe_payload, "title": f"Recipe {index}"},
        )
        assert created.status_code == 201

    first = await scoped_client.get(
        "/api/integrations/miveralta/v1/recipes?limit=2", headers=owner_headers
    )
    assert len(first.json()["items"]) == 2
    assert first.json()["next_cursor"]
    second = await scoped_client.get(
        "/api/integrations/miveralta/v1/recipes?limit=2&cursor="
        + first.json()["next_cursor"],
        headers=owner_headers,
    )
    assert len(second.json()["items"]) == 1
    assert second.json()["next_cursor"] is None

    foreign = await scoped_client.get(
        "/api/integrations/miveralta/v1/recipes",
        headers=_headers(scope["foreign_family"], scope["foreign_member"]),
    )
    assert foreign.json()["items"] == []
