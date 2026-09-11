import asyncio
import logging
import meilisearch

logger = logging.getLogger(__name__)
INDEX_NAME = "recipes"


def _index():
    from app.config import settings
    return meilisearch.Client(settings.MEILISEARCH_URL, settings.MEILISEARCH_KEY).index(INDEX_NAME)


def setup_index() -> None:
    from app.config import settings
    try:
        client = meilisearch.Client(settings.MEILISEARCH_URL, settings.MEILISEARCH_KEY)
        client.create_index(INDEX_NAME, {"primaryKey": "id"})
        client.index(INDEX_NAME).update_searchable_attributes(["title", "ingredients", "recipe"])
    except Exception as e:
        logger.warning("Meilisearch setup: %s", e)


def bg_index_recipe(recipe_id: int, title: str, ingredients: str, recipe_text: str) -> None:
    try:
        _index().add_documents([{
            "id": recipe_id,
            "title": title or "",
            "ingredients": ingredients or "",
            "recipe": recipe_text or "",
        }])
    except Exception as e:
        logger.warning("Meilisearch index error: %s", e)


def bg_delete_recipe(recipe_id: int) -> None:
    try:
        _index().delete_document(recipe_id)
    except Exception as e:
        logger.warning("Meilisearch delete error: %s", e)


def bg_reindex_all(recipes: list) -> None:
    try:
        docs = [
            {"id": r.id, "title": r.title or "", "ingredients": r.ingredients or "", "recipe": r.recipe or ""}
            for r in recipes
        ]
        if docs:
            _index().add_documents(docs)
    except Exception as e:
        logger.warning("Meilisearch reindex error: %s", e)


async def search_recipes(query: str) -> list[int]:
    def _search() -> list[int]:
        result = _index().search(query, {"attributesToRetrieve": ["id"], "limit": 200})
        return [hit["id"] for hit in result["hits"]]
    try:
        return await asyncio.to_thread(_search)
    except Exception as e:
        logger.warning("Meilisearch search error: %s", e)
        return []
