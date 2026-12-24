"""Database access. Repositories add and query rows; services decide when to commit."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, User


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        result = await self._session.execute(select(User).where(User.telegram_id == telegram_id))
        return result.scalar_one_or_none()

    async def get_by_referral_code(self, referral_code: str) -> User | None:
        result = await self._session.execute(
            select(User).where(User.referral_code == referral_code)
        )
        return result.scalar_one_or_none()

    async def add(self, user: User) -> User:
        self._session.add(user)
        await self._session.flush()  # assigns user.id
        return user


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self, name: str, *, user_id: int | None = None, source: str | None = None
    ) -> None:
        self._session.add(Event(name=name, user_id=user_id, source=source))
