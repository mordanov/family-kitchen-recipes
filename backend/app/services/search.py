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
    client = meilisearch.Client(settings.MEILISEARCH_URL, settings.MEILISEARCH_KEY)
    try:
        client.create_index(INDEX_NAME, {"primaryKey": "id"})
    except Exception as e:
        logger.debug("Meilisearch index create: %s", e)
    try:
        index = client.index(INDEX_NAME)
        index.update_searchable_attributes(["title", "ingredients", "recipe"])
        index.update_filterable_attributes(
            ["family_id", "owner_member_id", "visibility", "legacy_shared"]
        )
    except Exception as e:
        logger.warning("Meilisearch setup: %s", e)


def bg_index_recipe(
    recipe_id: int,
    title: str,
    ingredients: str,
    recipe_text: str,
    *,
    family_id: str | None = None,
    owner_member_id: str | None = None,
    visibility: str | None = None,
) -> None:
    try:
        _index().add_documents([{
            "id": recipe_id,
            "title": title or "",
            "ingredients": ingredients or "",
            "recipe": recipe_text or "",
            "family_id": family_id or "",
            "owner_member_id": owner_member_id or "",
            "visibility": visibility or "shared",
            "legacy_shared": family_id is None,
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
            {
                "id": r.id,
                "title": r.title or "",
                "ingredients": r.ingredients or "",
                "recipe": r.recipe or "",
                "family_id": r.family_id or "",
                "owner_member_id": r.owner_member_id or "",
                "visibility": r.visibility or "shared",
                "legacy_shared": r.family_id is None,
            }
            for r in recipes
        ]
        if docs:
            _index().add_documents(docs)
    except Exception as e:
        logger.warning("Meilisearch reindex error: %s", e)


async def search_recipes(
    query: str,
    *,
    family_id: str | None = None,
    owner_member_id: str | None = None,
    legacy_shared: bool = True,
    limit: int = 200,
    offset: int = 0,
) -> list[int]:
    filters = []
    if legacy_shared:
        filters.append("legacy_shared = true")
    if family_id and owner_member_id:
        filters.append(
            f'(family_id = "{family_id}" AND '
            f'(visibility = "family" OR (visibility = "private" AND owner_member_id = "{owner_member_id}")))'
        )
    if not filters:
        return []

    def _search() -> list[int]:
        result = _index().search(
            query,
            {
                "attributesToRetrieve": ["id"],
                "filter": " OR ".join(filters),
                "limit": limit,
                "offset": offset,
            },
        )
        return [hit["id"] for hit in result["hits"]]
    try:
        return await asyncio.to_thread(_search)
    except Exception as e:
        logger.warning("Meilisearch search error: %s", e)
        return []
