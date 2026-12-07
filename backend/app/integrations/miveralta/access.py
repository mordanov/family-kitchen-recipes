from sqlalchemy import and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.integrations.miveralta.auth import MiveraltaPrincipal
from app.models import MiveraltaMemberMapping, Recipe


async def principal_for_kitchen_user(db: AsyncSession, kitchen_user_id: int) -> MiveraltaPrincipal | None:
    mapping = await db.scalar(
        select(MiveraltaMemberMapping).where(
            MiveraltaMemberMapping.kitchen_user_id == kitchen_user_id
        )
    )
    if mapping is None:
        return None
    from uuid import UUID

    return MiveraltaPrincipal(
        family_id=UUID(mapping.family_id),
        member_id=UUID(mapping.member_id),
        kitchen_user_id=mapping.kitchen_user_id,
    )


def scoped_recipe_read_clause(principal: MiveraltaPrincipal):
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


def legacy_recipe_read_clause(principal: MiveraltaPrincipal | None):
    clauses = [Recipe.family_id.is_(None)]
    if principal is not None:
        clauses.append(scoped_recipe_read_clause(principal))
    return or_(*clauses)


def legacy_recipe_write_clause(principal: MiveraltaPrincipal | None):
    clauses = [Recipe.family_id.is_(None)]
    if principal is not None:
        clauses.append(
            and_(
                Recipe.family_id == str(principal.family_id),
                Recipe.owner_member_id == str(principal.member_id),
                Recipe.visibility.in_(("private", "family")),
            )
        )
    return or_(*clauses)
