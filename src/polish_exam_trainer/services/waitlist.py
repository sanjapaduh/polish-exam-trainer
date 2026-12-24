"""Waiting list for the B1 trainer: a separate consent to one message when sales open."""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import User
from polish_exam_trainer.db.repositories import EventRepository


class WaitlistService:
    def __init__(self, session: AsyncSession, *, clock: Callable[[], datetime] = utcnow) -> None:
        self._session = session
        self._clock = clock
        self._events = EventRepository(session)

    async def join(self, user: User) -> bool:
        """True if the user was not on the list yet (then `waitlist_joined` is recorded)."""
        if user.waitlist_joined_at is not None:
            return False
        user.waitlist_joined_at = self._clock()
        await self._events.add("waitlist_joined", user_id=user.id, source=user.source)
        await self._session.commit()
        return True

    async def leave(self, user: User) -> bool:
        """Withdraw the consent. True if the user was on the list."""
        if user.waitlist_joined_at is None:
            return False
        user.waitlist_joined_at = None
        await self._session.commit()
        return True

    async def count(self) -> int:
        result = await self._session.execute(
            select(func.count()).where(User.waitlist_joined_at.is_not(None))
        )
        return int(result.scalar_one())
