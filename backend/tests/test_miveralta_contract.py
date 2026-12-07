from uuid import uuid4

import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.integrations.miveralta.recipes import router
from app.integrations.miveralta.schemas import (
    Ingredient,
    RecipeCreate,
    RecipeScope,
)


def test_v1_openapi_exposes_the_five_recipe_operations_and_required_scope_headers():
    app = FastAPI()
    app.include_router(router, prefix="/api/integrations/miveralta/v1/recipes")
    paths = app.openapi()["paths"]

    assert set(paths["/api/integrations/miveralta/v1/recipes"]) == {"get", "post"}
    assert set(paths["/api/integrations/miveralta/v1/recipes/{recipe_id}"]) == {
        "get",
        "patch",
        "delete",
    }

    create_parameters = paths["/api/integrations/miveralta/v1/recipes"]["post"]["parameters"]
    required_headers = {
        parameter["name"]
        for parameter in create_parameters
        if parameter["in"] == "header" and parameter["required"]
    }
    assert {"X-Miveralta-Family-ID", "X-Miveralta-Member-ID", "Idempotency-Key"} <= required_headers
    assert {"HTTPBearer": []} in paths["/api/integrations/miveralta/v1/recipes"]["post"]["security"]
    for method in ("patch", "delete"):
        parameters = paths["/api/integrations/miveralta/v1/recipes/{recipe_id}"][method]["parameters"]
        assert any(
            parameter["name"] == "If-Match"
            and parameter["in"] == "header"
            and parameter["required"]
            for parameter in parameters
        )


def test_application_openapi_publishes_the_versioned_recipe_contract():
    from app.main import app

    paths = app.openapi()["paths"]
    assert set(paths["/api/integrations/miveralta/v1/recipes"]) == {"get", "post"}
    assert set(paths["/api/integrations/miveralta/v1/recipes/{recipe_id}"]) == {
        "get",
        "patch",
        "delete",
    }


def test_recipe_create_requires_explicit_visibility_and_rejects_unknown_fields():
    payload = {
        "title": "Simple soup",
        "ingredients": [{"name": "water"}],
        "instructions": ["Boil water"],
        "visibility": "private",
    }

    recipe = RecipeCreate.model_validate(payload)

    assert recipe.visibility == "private"
    with pytest.raises(ValidationError):
        RecipeCreate.model_validate({**payload, "private_note": "unexpected"})
    with pytest.raises(ValidationError):
        RecipeCreate.model_validate({**payload, "visibility": "public"})


def test_recipe_contract_bounds_ingredients_and_text_fields():
    with pytest.raises(ValidationError):
        Ingredient(name="")
    with pytest.raises(ValidationError):
        RecipeCreate(
            title="Soup",
            ingredients=[{"name": "water"}] * 101,
            instructions=["Boil"],
            visibility="family",
        )
    with pytest.raises(ValidationError):
        RecipeCreate(
            title="Soup",
            ingredients=[{"name": "water"}],
            instructions=["Boil"],
            visibility="family",
            prep_minutes=1441,
        )


def test_recipe_scope_requires_uuid_family_and_member_ids():
    scope = RecipeScope(family_id=uuid4(), member_id=uuid4())

    assert scope.family_id
    with pytest.raises(ValidationError):
        RecipeScope(family_id="not-a-uuid", member_id=uuid4())
