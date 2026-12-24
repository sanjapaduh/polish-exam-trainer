"""Result cards for sharing: remember the uploaded image, count shares."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Attempt, User
from polish_exam_trainer.db.repositories import EventRepository


class SharingService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._events = EventRepository(session)

    async def save_card(self, attempt: Attempt, file_id: str) -> None:
        """Keep Telegram's file_id, so sharing reuses the image instead of uploading it again."""
        attempt.card_file_id = file_id
        await self._session.commit()

    async def latest_card(self, user: User) -> str | None:
        """The card of the latest finished full quiz. Dev quiz cards are never shared."""
        result = await self._session.execute(
            select(Attempt.card_file_id)
            .where(
                Attempt.user_id == user.id,
                Attempt.is_dev.is_(False),
                Attempt.finished_at.is_not(None),
                Attempt.card_file_id.is_not(None),
            )
            .order_by(Attempt.finished_at.desc(), Attempt.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def record_share(self, user: User) -> None:
        await self._events.add("result_shared", user_id=user.id, source=user.source)
        await self._session.commit()
