from aiogram.types import User as TelegramUser
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import User
from polish_exam_trainer.db.repositories import UserRepository
from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES


async def registered_user(session: AsyncSession, telegram_id: int) -> User | None:
    """The user if they gave consent; otherwise None (they must go through /start)."""
    user = await UserRepository(session).get_by_telegram_id(telegram_id)
    if user is None or user.data_consent_at is None:
        return None
    return user


def pick_language(user: User | None, telegram_user: TelegramUser | None) -> str:
    """The saved language, or the Telegram app language if we support it."""
    candidates = [
        user.language if user is not None else None,
        telegram_user.language_code if telegram_user is not None else None,
    ]
    for language in candidates:
        if language is not None and language in SUPPORTED_LANGUAGES:
            return language
    return DEFAULT_LANGUAGE


def accepting_new_users(settings: Settings, telegram_id: int) -> bool:
    """In production new users are taken only once the privacy policy is published.

    Admins may still register (to check the bot); registered users are never affected.
    """
    if settings.environment != "production" or settings.privacy_policy_url:
        return True
    return telegram_id in settings.admin_ids
