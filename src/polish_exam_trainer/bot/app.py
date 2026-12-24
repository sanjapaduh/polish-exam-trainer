from aiogram import Dispatcher
from aiogram.fsm.storage.base import BaseStorage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.handlers import account, dev, quiz, sharing, start
from polish_exam_trainer.bot.middlewares import DbSessionMiddleware
from polish_exam_trainer.config import Settings
from polish_exam_trainer.locales.i18n import Translator


def build_dispatcher(
    settings: Settings,
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
) -> Dispatcher:
    # `settings` and `translator` become available to every handler by name.
    dispatcher = Dispatcher(storage=storage, settings=settings, translator=Translator())
    dispatcher.update.middleware(DbSessionMiddleware(session_factory))
    dispatcher.include_routers(
        start.create_router(),
        quiz.create_router(),
        sharing.create_router(),
        account.create_router(),
    )
    if settings.environment == "development":
        dispatcher.include_router(dev.create_router())
    return dispatcher
