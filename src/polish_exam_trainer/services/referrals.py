"""Credit an inviter when the invited user finishes the quiz for the first time."""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Attempt, User
from polish_exam_trainer.db.repositories import EventRepository


class ReferralService:
    def __init__(
        self, session: AsyncSession, settings: Settings, *, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._events = EventRepository(session)

    async def credit_invite(
        self, invitee: User, attempt: Attempt, *, completed: bool
    ) -> User | None:
        """Return the inviter if this finish credited them just now. The caller commits.

        Only the first quiz with every question answered counts; a time-out does not.
        The short dev quiz counts only in development, so the unlock can be tried without
        35 reviewed questions; it never writes analytics.
        """
        if not completed:
            return None
        if invitee.referred_by_id is None or invitee.invite_credited_at is not None:
            return None
        if attempt.is_dev and self._settings.environment != "development":
            return None
        inviter = await self._session.get(User, invitee.referred_by_id)
        if inviter is None:
            return None

        invitee.invite_credited_at = self._clock()
        if not attempt.is_dev:
            await self._events.add("referral_joined", user_id=inviter.id, source=inviter.source)
        return inviter
