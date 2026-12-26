"""Entry point: `python -m polish_exam_trainer` starts the bot with long polling."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.admin_alerts import (
    alert_task_failed,
    content_alerts_loop,
    reapply_deletions,
)
from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.commands import set_menu
from polish_exam_trainer.bot.errors import notify_startup
from polish_exam_trainer.bot.factory import create_bot
from polish_exam_trainer.bot.rate_limit import RedisCounter
from polish_exam_trainer.bot.storage import create_fsm_storage
from polish_exam_trainer.config import SAMPLE_CONTENT_DIR, Settings, production_problems
from polish_exam_trainer.db.session import create_engine, create_session_factory
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.logging_setup import configure_logging
from polish_exam_trainer.services.b1_content import b1_folders, load_tasks, sync_tasks
from polish_exam_trainer.services.content import load_questions, sync_questions

logger = logging.getLogger(__name__)


async def sync_content(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """Load questions and B1 tasks (repository samples and QUESTIONS_DIR) into the database."""
    folders = [SAMPLE_CONTENT_DIR]
    if settings.questions_dir is not None:
        folders.append(settings.questions_dir)
    questions = load_questions(folders)  # a broken file stops the start: fix it first
    async with session_factory() as session:
        report = await sync_questions(session, questions)
    logger.info(
        "Questions: %d in files, %d created, %d updated",
        len(questions),
        report.created,
        report.updated,
    )
    # B1 trainer tasks: content/b1 (samples) and <QUESTIONS_DIR>/b1 (the full base).
    tasks = load_tasks(b1_folders(SAMPLE_CONTENT_DIR, settings.questions_dir))
    async with session_factory() as session:
        task_report = await sync_tasks(session, tasks)
    logger.info(
        "B1 tasks: %d in files, %d created, %d updated",
        len(tasks),
        task_report.created,
        task_report.updated,
    )


async def run() -> None:
    settings = Settings()  # values come from the environment
    problems = production_problems(settings)
    if problems:
        for problem in problems:
            logger.critical("Refusing to start in production: %s", problem)
        raise SystemExit(1)
    # Never log message texts or payment data: only our own messages and aiogram's update ids.
    # Telegram IDs are masked in every line (logging_setup.py), SQL parameters are hidden.
    configure_logging(settings.log_level)
    if settings.environment == "development":
        logger.warning("ENVIRONMENT=development: /dev_quiz with draft questions is enabled")
    if settings.telegram_test_environment:
        logger.warning("Using Telegram's TEST environment: test accounts and test Stars only")

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    storage = create_fsm_storage(settings)
    bot = create_bot(settings)
    try:
        await sync_content(settings, session_factory)
        # After a restore from a copy: people who used /delete_me since then are deleted again.
        # A failure here must not stop the bot: it is logged and the admins are told.
        try:
            await reapply_deletions(bot, session_factory, settings, Translator())
        except Exception:
            logger.exception("Re-applying deletion marks failed")
            await alert_task_failed(bot, settings, Translator(), "deletion marks")
        dispatcher = build_dispatcher(
            settings, storage, session_factory, rate_counter=RedisCounter(storage.redis)
        )
        await notify_startup(bot, settings, Translator())
        await set_menu(bot, settings)  # errors are logged inside, the bot starts anyway
        alerts = asyncio.create_task(
            content_alerts_loop(bot, session_factory, settings, Translator())
        )
        try:
            await dispatcher.start_polling(bot)
        finally:
            alerts.cancel()
    finally:
        await bot.session.close()
        await storage.close()
        await engine.dispose()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
