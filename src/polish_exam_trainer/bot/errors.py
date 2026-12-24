"""Admin alerts about the bot itself: it started, or a handler failed.

Alerts never include what the user wrote: only the error type and the kind of update.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.types import ErrorEvent

from polish_exam_trainer.bot.admin_alerts import send_admin_alert
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.locales.i18n import Translator

logger = logging.getLogger(__name__)

REPEAT_AFTER = timedelta(minutes=10)


class ErrorThrottle:
    """Lets the same error type through at most once per REPEAT_AFTER."""

    def __init__(self, *, clock: Callable[[], datetime] = utcnow) -> None:
        self._clock = clock
        self._last_sent: dict[str, datetime] = {}

    def should_send(self, key: str) -> bool:
        now = self._clock()
        last = self._last_sent.get(key)
        if last is not None and now - last < REPEAT_AFTER:
            return False
        self._last_sent[key] = now
        return True


async def handle_error(
    event: ErrorEvent,
    bot: Bot,
    settings: Settings,
    translator: Translator,
    error_throttle: ErrorThrottle,
) -> bool:
    """aiogram error handler: log the error, tell the admins (without user data)."""
    error = type(event.exception).__name__
    kind = event.update.event_type
    # exc_info keeps the traceback in the server log; the message holds no user text.
    logger.error("Error %s while handling %s", error, kind, exc_info=event.exception)
    if error_throttle.should_send(f"{error}:{kind}"):
        text = translator.t(
            settings.default_admin_language,
            "admin_error",
            error=error,
            kind=kind,
            update_id=event.update.update_id,
        )
        await send_admin_alert(bot, settings.admin_ids, text)
    return True  # handled: aiogram does not re-raise it


async def notify_startup(bot: Bot, settings: Settings, translator: Translator) -> None:
    """Sent at every start: after an update, a server reboot or a crash with restart."""
    text = translator.t(
        settings.default_admin_language, "admin_bot_started", environment=settings.environment
    )
    await send_admin_alert(bot, settings.admin_ids, text)
