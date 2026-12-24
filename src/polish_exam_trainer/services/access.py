"""Who may see the full detailed review (correct answers, explanations, sources)."""

from collections.abc import Callable
from datetime import datetime

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User


class AccessService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock

    async def has_detailed_review(self, user: User) -> bool:
        """An invited friend answered the whole quiz, or the user has active paid access."""
        credited_invitee = exists().where(
            User.referred_by_id == user.id, User.invite_credited_at.is_not(None)
        )
        active_purchase = exists().where(
            Purchase.user_id == user.id,
            Purchase.status == PurchaseStatus.PAID,
            Purchase.access_until >= self._clock(),
        )
        result = await self._session.execute(select(credited_invitee | active_purchase))
        return bool(result.scalar())
