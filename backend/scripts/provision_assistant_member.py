import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import async_session
from app.models import MiveraltaMemberMapping, User


async def provision(family_id: UUID, member_id: UUID, kitchen_user_id: int) -> None:
    async with async_session() as db:
        user = await db.get(User, kitchen_user_id)
        if user is None:
            raise ValueError(f"Kitchen user id {kitchen_user_id} does not exist")

        existing = await db.scalar(
            select(MiveraltaMemberMapping).where(
                MiveraltaMemberMapping.family_id == str(family_id),
                MiveraltaMemberMapping.member_id == str(member_id),
            )
        )
        if existing is not None:
            if existing.kitchen_user_id != kitchen_user_id:
                raise ValueError("This Assistant member is already mapped to a different Kitchen user")
            print("Mapping already exists")
            return

        db.add(
            MiveraltaMemberMapping(
                family_id=str(family_id),
                member_id=str(member_id),
                kitchen_user_id=kitchen_user_id,
            )
        )
        await db.commit()
        print("Mapping created")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Explicitly map an Assistant family/member UUID pair to a Kitchen user ID."
    )
    parser.add_argument("--family-id", required=True, type=UUID)
    parser.add_argument("--member-id", required=True, type=UUID)
    parser.add_argument("--kitchen-user-id", required=True, type=int)
    args = parser.parse_args()
    asyncio.run(provision(args.family_id, args.member_id, args.kitchen_user_id))


if __name__ == "__main__":
    main()
