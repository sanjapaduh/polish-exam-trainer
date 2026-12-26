"""Daily tasks at start and then once a day: alerts to ADMIN_IDS, automatic presale refunds."""

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.handlers.payments import fmt_date, telegram_refunder
from polish_exam_trainer.config import (
    OFFSITE_MAX_AGE,
    Settings,
    backups_fresh_for_sales,
    external_copied_at,
    offsite_pulled_at,
)
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.domain.content_health import ContentWarning
from polish_exam_trainer.domain.payment_rules import schedule_is_stale, warsaw_today
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.content_health import ContentHealthService
from polish_exam_trainer.services.deletion_marks import (
    ApplyReport,
    apply_deletion_marks,
    marks_from_settings,
)
from polish_exam_trainer.services.payments import PaymentService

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


async def run_daily_payment_tasks(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    translator: Translator,
    *,
    clock: Callable[[], datetime] = utcnow,
) -> None:
    """Remind admins about stale exam dates; refund presale if the trainer missed its start."""
    language = settings.default_admin_language
    now = clock()
    schedule = settings.exam_schedule
    if schedule_is_stale(schedule, warsaw_today(now), settings.schedule_max_age_days):
        text = translator.t(
            language,
            "admin_schedule_stale",
            date=fmt_date(schedule.verified_at),
            url=schedule.source_url,
        )
        await send_admin_alert(bot, settings.admin_ids, text)

    async with session_factory() as session:
        payments = PaymentService(session, settings, clock=clock)
        refunded = await payments.auto_refund_presale(telegram_refunder(bot))
        failed = [p.telegram_payment_charge_id for p in payments.failed_refunds]
    if failed:
        text = translator.t(
            language, "admin_refund_failed", count=len(failed), charges=", ".join(failed)
        )
        await send_admin_alert(bot, settings.admin_ids, text)
        logger.warning("Automatic presale refunds failed: %d, retry next run", len(failed))
    if refunded:
        text = translator.t(language, "admin_auto_refund", count=refunded)
        await send_admin_alert(bot, settings.admin_ids, text)
        logger.info("Automatic presale refunds: %d", refunded)


async def check_offsite_backup(
    bot: Bot,
    settings: Settings,
    translator: Translator,
    *,
    clock: Callable[[], datetime] = utcnow,
) -> None:
    """Warn admins when no backup was copied off the server for 3 days."""
    if settings.backup_dir is None:
        return  # local runs: no backups
    pulled = offsite_pulled_at(settings.backup_dir)
    if pulled is not None and clock() - pulled <= OFFSITE_MAX_AGE:
        return
    last = fmt_date(pulled.date()) if pulled else "—"
    text = translator.t(settings.default_admin_language, "admin_offsite_stale", date=last)
    await send_admin_alert(bot, settings.admin_ids, text)


def _mark_date(moment: datetime | None) -> str:
    return fmt_date(moment.date()) if moment else "—"


async def check_external_backup(
    bot: Bot,
    settings: Settings,
    translator: Translator,
    *,
    clock: Callable[[], datetime] = utcnow,
) -> None:
    """Warn admins when external storage is set up but got no copy for 3 days."""
    if settings.backup_dir is None or not settings.backup_rclone_remote:
        return
    copied = external_copied_at(settings.backup_dir)
    if copied is not None and clock() - copied <= OFFSITE_MAX_AGE:
        return
    text = translator.t(
        settings.default_admin_language, "admin_external_stale", date=_mark_date(copied)
    )
    await send_admin_alert(bot, settings.admin_ids, text)


async def check_sales_paused(
    bot: Bot,
    settings: Settings,
    translator: Translator,
    *,
    clock: Callable[[], datetime] = utcnow,
) -> None:
    """Tell admins that new sales are closed because backup copies are not fresh."""
    selling = settings.presale_enabled or settings.sales_enabled
    if not selling or settings.backup_dir is None or backups_fresh_for_sales(settings, clock()):
        return
    text = translator.t(
        settings.default_admin_language,
        "admin_sales_paused",
        offsite=_mark_date(offsite_pulled_at(settings.backup_dir)),
        external=_mark_date(external_copied_at(settings.backup_dir)),
    )
    await send_admin_alert(bot, settings.admin_ids, text)


async def check_deletion_key(bot: Bot, settings: Settings, translator: Translator) -> None:
    """Production without DELETION_HMAC_KEY: deleted people could come back after a restore."""
    if settings.environment != "production":
        return
    if settings.deletion_hmac_key is None or settings.deletion_marks_file is None:
        text = translator.t(settings.default_admin_language, "admin_deletion_key_missing")
        await send_admin_alert(bot, settings.admin_ids, text)
        return
    folder = settings.deletion_marks_file.parent
    if not (folder.is_dir() and os.access(folder, os.W_OK)):
        text = translator.t(settings.default_admin_language, "admin_deletion_dir_not_writable")
        await send_admin_alert(bot, settings.admin_ids, text)


async def reapply_deletions(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    translator: Translator,
) -> ApplyReport | None:
    """At start: delete again the people who used /delete_me after the restored copy."""
    marks = marks_from_settings(settings)
    if marks is None:
        return None
    async with session_factory() as session:
        report = await apply_deletion_marks(session, marks)
    logger.info("Deletion marks: %d profiles deleted again", report.deleted)
    if report.deleted:
        text = translator.t(
            settings.default_admin_language,
            "admin_deletions_reapplied",
            deleted=report.deleted,
            paid=report.paid_purchases,
        )
        await send_admin_alert(bot, settings.admin_ids, text)
    return report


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
            await alert_task_failed(bot, settings, translator, "content check")
        try:
            await run_daily_payment_tasks(bot, session_factory, settings, translator)
        except Exception:
            logger.exception("Daily payment tasks failed")
            await alert_task_failed(bot, settings, translator, "payments")
        checks = (check_offsite_backup, check_external_backup, check_sales_paused)
        for check in (*checks, check_deletion_key):
            try:
                await check(bot, settings, translator)
            except Exception:
                logger.exception("Backup check %s failed", check.__name__)
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)


async def alert_task_failed(
    bot: Bot, settings: Settings, translator: Translator, task: str
) -> None:
    text = translator.t(settings.default_admin_language, "admin_task_failed", task=task)
    try:
        await send_admin_alert(bot, settings.admin_ids, text)
    except Exception:
        logger.exception("Could not alert admins about a failed task")
