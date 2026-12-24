from collections.abc import Callable
from datetime import datetime

from aiogram import Dispatcher
from aiogram.fsm.storage.base import BaseStorage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.handlers import account, dev, payments, quiz, sharing, start
from polish_exam_trainer.bot.middlewares import DbSessionMiddleware
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.locales.i18n import Translator


def build_dispatcher(
    settings: Settings,
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    clock: Callable[[], datetime] = utcnow,
) -> Dispatcher:
    # `settings`, `translator` and `clock` become available to every handler by name.
    # Tests pass a fixed clock so date rules (sessions, refunds) do not depend on today.
    dispatcher = Dispatcher(
        storage=storage, settings=settings, translator=Translator(), clock=clock
    )
    dispatcher.update.middleware(DbSessionMiddleware(session_factory))
    dispatcher.include_routers(
        start.create_router(),
        quiz.create_router(),
        sharing.create_router(),
        payments.create_router(),
        account.create_router(),
    )
    if settings.environment == "development":
        dispatcher.include_router(dev.create_router())
    return dispatcher
