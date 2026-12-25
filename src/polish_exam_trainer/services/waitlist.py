"""Waiting list for the B1 trainer: a separate consent to one message when sales open.

After joining, one optional question: what is hardest on B1. The answer is kept only while
the user is subscribed: /unsubscribe and /delete_me remove it.
"""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import User
from polish_exam_trainer.db.repositories import EventRepository

HARDEST_CHOICES = ("reading", "grammar", "writing", "listening", "speaking")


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
        user.waitlist_hardest = None  # the answer goes with the subscription
        await self._session.commit()
        return True

    async def save_hardest(self, user: User, choice: str) -> bool:
        """Keep the answer; False if not subscribed or not one of HARDEST_CHOICES."""
        if user.waitlist_joined_at is None or choice not in HARDEST_CHOICES:
            return False
        user.waitlist_hardest = choice
        await self._session.commit()
        return True

    async def hardest_counts(self) -> dict[str, int]:
        """Current subscribers by answer; "unanswered" for those who skipped or did not answer."""
        result = await self._session.execute(
            select(User.waitlist_hardest, func.count())
            .where(User.waitlist_joined_at.is_not(None))
            .group_by(User.waitlist_hardest)
        )
        return {choice or "unanswered": int(number) for choice, number in result}

    async def count(self) -> int:
        result = await self._session.execute(
            select(func.count()).where(User.waitlist_joined_at.is_not(None))
        )
        return int(result.scalar_one())
