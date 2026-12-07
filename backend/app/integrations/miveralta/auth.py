import secrets
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import MiveraltaMemberMapping

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class MiveraltaPrincipal:
    family_id: UUID
    member_id: UUID
    kitchen_user_id: int


async def get_miveralta_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    family_id: UUID = Header(alias="X-Miveralta-Family-ID"),
    member_id: UUID = Header(alias="X-Miveralta-Member-ID"),
    db: AsyncSession = Depends(get_db),
) -> MiveraltaPrincipal:
    expected_token = settings.MIVERALTA_SERVICE_TOKEN
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Miveralta service authentication is not configured",
        )
    supplied_token = credentials.credentials if credentials else ""
    if not supplied_token or not secrets.compare_digest(supplied_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid service credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    mapping = await db.scalar(
        select(MiveraltaMemberMapping).where(
            MiveraltaMemberMapping.family_id == str(family_id),
            MiveraltaMemberMapping.member_id == str(member_id),
        )
    )
    if mapping is None:
        raise HTTPException(status_code=403, detail="No Kitchen account is mapped to this family member")

    return MiveraltaPrincipal(
        family_id=family_id,
        member_id=member_id,
        kitchen_user_id=mapping.kitchen_user_id,
    )
