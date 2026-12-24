"""Messages to ADMIN_IDS about the question pool: at start and then once a day."""

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.domain.content_health import ContentWarning
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.content_health import ContentHealthService

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 24 * 60 * 60


def format_content_alert(t: Translator, language: str, warnings: list[ContentWarning]) -> str:
    lines = [t.t(language, "admin_content_alert_title")]
    for warning in warnings:
        section = t.t(language, f"section_{warning.section}")
        if warning.kind == "expiring":
            lines.append(
                t.t(
                    language,
                    "admin_question_expiring",
                    code=warning.code,
                    section=section,
                    date=warning.expires_at,
                )
            )
        else:
            lines.append(
                t.t(
                    language,
                    "admin_low_spare",
                    section=section,
                    available=warning.available,
                    needed=warning.needed,
                )
            )
    return "\n".join(lines)


async def send_admin_alert(bot: Bot, admin_ids: list[int], text: str) -> int:
    """Send `text` to every admin; return how many messages were delivered."""
    sent = 0
    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, text)
            sent += 1
        except TelegramAPIError:
            logger.warning("Could not deliver a content alert to one of the admins")
    return sent


async def check_content_once(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    translator: Translator,
) -> None:
    async with session_factory() as session:
        warnings = await ContentHealthService(session, settings).warnings(utcnow().date())
    if warnings and settings.admin_ids:
        text = format_content_alert(translator, settings.default_admin_language, warnings)
        await send_admin_alert(bot, settings.admin_ids, text)
    logger.info("Content check: %d warnings", len(warnings))


async def content_alerts_loop(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    translator: Translator,
) -> None:
    """Runs next to polling for the whole life of the bot."""
    while True:
        try:
            await check_content_once(bot, session_factory, settings, translator)
        except Exception:
            logger.exception("Content check failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
