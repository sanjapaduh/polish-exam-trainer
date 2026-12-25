"""/delete_me: remove a user's personal data.

Deleted: the user row, quiz attempts and answers, B1 trainings, answers, repetitions and
admin grants.
Kept without a link to the person: analytics events (so funnel numbers stay correct).
Invited users keep their accounts; only their link to the deleted inviter is cleared.
Purchases stay without the link to the profile: Telegram needs the buyer's ID and the charge
id for a refund, and accounting needs the record (retention is an open legal question).
"""

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import (
    Answer,
    Attempt,
    B1Answer,
    B1Review,
    B1Training,
    Event,
    Purchase,
    TrainerGrant,
    User,
)
from polish_exam_trainer.db.repositories import UserRepository


class AccountService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)

    async def delete_user(self, telegram_id: int) -> bool:
        """Return False if there was nothing to delete."""
        user = await self._users.get_by_telegram_id(telegram_id)
        if user is None:
            return False

        attempt_ids = select(Attempt.id).where(Attempt.user_id == user.id)
        await self._session.execute(delete(Answer).where(Answer.attempt_id.in_(attempt_ids)))
        await self._session.execute(delete(Attempt).where(Attempt.user_id == user.id))
        # B1 trainer: answers before trainings (they refer to them).
        for model in (B1Answer, B1Review, B1Training, TrainerGrant):
            await self._session.execute(delete(model).where(model.user_id == user.id))
        await self._session.execute(
            update(Event).where(Event.user_id == user.id).values(user_id=None)
        )
        await self._session.execute(
            update(User).where(User.referred_by_id == user.id).values(referred_by_id=None)
        )
        await self._session.execute(
            update(Purchase).where(Purchase.user_id == user.id).values(user_id=None)
        )
        await self._session.delete(user)
        await self._session.commit()
        return True
