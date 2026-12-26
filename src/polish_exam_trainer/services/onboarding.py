"""/start flow: first contact, data-processing consent, source and referral tracking.

Before consent the bot stores no user row. The `start` event is saved without a user,
so the funnel still counts people who never gave consent.
"""

import secrets
import string
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import User
from polish_exam_trainer.db.repositories import EventRepository, UserRepository
from polish_exam_trainer.domain.start_payload import StartPayload, parse_start_payload

REFERRAL_CODE_ALPHABET = string.ascii_letters + string.digits
REFERRAL_CODE_LENGTH = 8


@dataclass(frozen=True)
class StartResult:
    is_registered: bool
    language: str | None
    payload: StartPayload


def generate_referral_code() -> str:
    return "".join(secrets.choice(REFERRAL_CODE_ALPHABET) for _ in range(REFERRAL_CODE_LENGTH))


class OnboardingService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._events = EventRepository(session)

    async def register_start(self, telegram_id: int, raw_payload: str | None) -> StartResult:
        payload = parse_start_payload(raw_payload)
        user = await self._users.get_by_telegram_id(telegram_id)

        if user is None:
            await self._events.add("start", source=payload.source)
            await self._session.commit()

        is_registered = user is not None and user.data_consent_at is not None
        language = user.language if user is not None else None
        return StartResult(is_registered=is_registered, language=language, payload=payload)

    async def accept_consent(
        self, telegram_id: int, *, language: str, payload: StartPayload
    ) -> User:
        user = await self._get_or_create(telegram_id)
        user.language = language
        is_first_consent = user.data_consent_at is None
        if is_first_consent:
            user.data_consent_at = utcnow()

        # The first source and inviter win; later links never overwrite them.
        if user.source is None:
            user.source = payload.source
        if user.referred_by_id is None and payload.referral_code:
            inviter = await self._users.get_by_referral_code(payload.referral_code)
            if inviter is not None and inviter.id != user.id:
                user.referred_by_id = inviter.id

        # Repeated /start inflates `start`; the funnel counts conversion from this event.
        if is_first_consent:
            await self._events.add("consent_given", user_id=user.id, source=user.source)

        await self._session.commit()
        return user

    async def change_language(self, telegram_id: int, language: str) -> User | None:
        """Switch the interface language of a registered user. Nothing else changes:
        consent, subscriptions, purchases and a running quiz (its order is stored per attempt).
        """
        user = await self._users.get_by_telegram_id(telegram_id)
        if user is None or user.data_consent_at is None:
            return None
        user.language = language
        await self._session.commit()
        return user

    async def decline_consent(self, telegram_id: int) -> None:
        """A refusal stores nothing: neither the Telegram ID nor the date.

        A row without consent (left by the old rule, which kept refusals) is deleted.
        A user who has consented is not touched: withdrawing consent is /delete_me.
        """
        user = await self._users.get_by_telegram_id(telegram_id)
        if user is not None and user.data_consent_at is None:
            await self._session.delete(user)
            await self._session.commit()

    async def _get_or_create(self, telegram_id: int) -> User:
        user = await self._users.get_by_telegram_id(telegram_id)
        if user is None:
            user = await self._users.add(
                User(telegram_id=telegram_id, referral_code=generate_referral_code())
            )
        return user
