"""Who may see the detailed review (correct answers, explanations, sources)."""

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import User


class AccessService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def has_detailed_review(self, user: User) -> bool:
        """At least one invited friend finished the quiz. Paid access is added in stage 4."""
        credited_invitee = exists().where(
            User.referred_by_id == user.id, User.invite_credited_at.is_not(None)
        )
        return bool((await self._session.execute(select(credited_invitee))).scalar())
