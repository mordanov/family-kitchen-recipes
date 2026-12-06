import pytest
from fastapi import BackgroundTasks
from fastapi import HTTPException

from app.api.recipes import delete_additional_material, get_recipe, list_recipes, update_recipe
from app.models import FamilyMember, Recipe, RecipeCategory


@pytest.mark.asyncio
async def test_list_recipes_returns_member_feedback(session):
    soup = Recipe(
        title="Суп",
        ingredients="вода",
        shopping_list="вода",
        servings=2,
    )
    pie = Recipe(
        title="Пирог",
        ingredients="мука",
        shopping_list="мука",
        servings=4,
    )

    alice = FamilyMember(name="Алиса", color="#4ECDC4")
    boris = FamilyMember(name="Борис", color="#FF6B35")

    alice.preferred_recipes.append(soup)
    boris.disliked_recipes.append(soup)

    session.add_all([soup, pie, alice, boris])
    await session.commit()

    recipes = await list_recipes(db=session, _=None, search=None)
    by_title = {r.title: r for r in recipes}

    assert len(by_title["Суп"].member_feedback) == 2
    assert by_title["Пирог"].member_feedback == []
    assert by_title["Суп"].active_cooking_time_minutes is None
    assert by_title["Суп"].freezer_friendly is False
    assert by_title["Суп"].additional_material_original_name is None

    statuses = {(item.member_name, item.status, item.member_color) for item in by_title["Суп"].member_feedback}
    assert ("Алиса", "preferred", "#4ECDC4") in statuses
    assert ("Борис", "disliked", "#FF6B35") in statuses


@pytest.mark.asyncio
async def test_get_recipe_prefers_disliked_when_member_has_both(session):
    recipe = Recipe(
        title="Котлеты",
        ingredients="мясо",
        shopping_list="мясо",
        servings=3,
    )
    member = FamilyMember(name="Вера", color="#AA66CC")

    member.preferred_recipes.append(recipe)
    member.disliked_recipes.append(recipe)

    session.add_all([recipe, member])
    await session.commit()

    out = await get_recipe(recipe_id=recipe.id, db=session, _=None)

    assert len(out.member_feedback) == 1
    assert out.member_feedback[0].member_name == "Вера"
    assert out.member_feedback[0].status == "disliked"


@pytest.mark.asyncio
async def test_update_recipe_accepts_recipe_text(session):
    cat_meat = RecipeCategory(name="мясо")
    cat_drinks = RecipeCategory(name="напитки")
    session.add_all([cat_meat, cat_drinks])
    await session.commit()
    await session.refresh(cat_meat)
    await session.refresh(cat_drinks)

    recipe = Recipe(
        title="Котлеты",
        categories=[cat_meat],
        ingredients="мясо",
        shopping_list="мясо",
        servings=3,
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    out = await update_recipe(
        recipe_id=recipe.id,
        background_tasks=BackgroundTasks(),
        title="Котлеты домашние",
        categories=[cat_meat.id, cat_drinks.id],
        ingredients="мясо\nлук",
        recipe="Смешать фарш, сформировать котлеты и обжарить",
        shopping_list="мясо\nлук",
        cooking_method=None,
        servings=4,
        cooking_time_minutes=35,
        active_cooking_time_minutes=20,
        freezer_friendly=True,
        extra_info="",
        image=None,
        db=session,
        _=None,
    )

    assert out.title == "Котлеты домашние"
    assert out.shopping_list == "мясо\nлук"
    assert out.recipe == "Смешать фарш, сформировать котлеты и обжарить"
    assert out.categories == ["мясо", "напитки"]
    assert out.cooking_time_minutes == 35
    assert out.active_cooking_time_minutes == 20
    assert out.freezer_friendly is True


@pytest.mark.asyncio
async def test_update_recipe_rejects_active_time_greater_than_total(session):
    cat = RecipeCategory(name="мясо")
    session.add(cat)
    await session.commit()
    await session.refresh(cat)

    recipe = Recipe(
        title="Рагу",
        categories=[cat],
        ingredients="мясо",
        shopping_list="мясо",
        servings=2,
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    with pytest.raises(HTTPException) as exc_info:
        await update_recipe(
            recipe_id=recipe.id,
            background_tasks=BackgroundTasks(),
            title="Рагу",
            categories=[cat.id],
            ingredients="мясо",
            recipe="",
            shopping_list="мясо",
            cooking_method=None,
            servings=2,
            cooking_time_minutes=20,
            active_cooking_time_minutes=25,
            freezer_friendly=False,
            extra_info="",
            image=None,
            db=session,
            _=None,
        )

    assert exc_info.value.status_code == 422
    assert "Активное время приготовления" in exc_info.value.detail


@pytest.mark.asyncio
async def test_delete_additional_material_clears_path_and_original_name(session):
    recipe = Recipe(
        title="Паста",
        ingredients="макароны",
        shopping_list="макароны",
        servings=2,
        additional_material_path="/documents/test-material.pdf",
        additional_material_original_name="Паста-инструкция.pdf",
    )
    session.add(recipe)
    await session.commit()
    await session.refresh(recipe)

    out = await delete_additional_material(recipe_id=recipe.id, db=session, _=None)

    assert out.additional_material_path is None
    assert out.additional_material_original_name is None

