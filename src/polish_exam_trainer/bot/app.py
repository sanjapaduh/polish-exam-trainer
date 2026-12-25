from collections.abc import Callable
from datetime import datetime

from aiogram import Dispatcher
from aiogram.fsm.storage.base import BaseStorage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.errors import ErrorThrottle, handle_error
from polish_exam_trainer.bot.handlers import (
    account,
    admin,
    dev,
    payments,
    profile,
    quiz,
    sharing,
    start,
    trainer,
)
from polish_exam_trainer.bot.latency import button_latency_middleware
from polish_exam_trainer.bot.middlewares import DbSessionMiddleware
from polish_exam_trainer.bot.rate_limit import (
    Counter,
    MemoryCounter,
    RateLimiter,
    RateLimitMiddleware,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.result_card import CardRenderer


def build_dispatcher(
    settings: Settings,
    storage: BaseStorage,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    clock: Callable[[], datetime] = utcnow,
    rate_counter: Counter | None = None,
) -> Dispatcher:
    # `settings`, `translator` and `clock` become available to every handler by name.
    # Tests pass a fixed clock so date rules (sessions, refunds) do not depend on today.
    translator = Translator()
    dispatcher = Dispatcher(
        storage=storage,
        settings=settings,
        translator=translator,
        clock=clock,
        error_throttle=ErrorThrottle(clock=clock),
        card_renderer=CardRenderer(settings.card_render_limit),
    )
    dispatcher.update.middleware(DbSessionMiddleware(session_factory))

    # Time every button press first, so the measure includes everything after it.
    dispatcher.callback_query.outer_middleware(
        button_latency_middleware(settings, translator, clock=clock)
    )

    # Rate limit messages, buttons and inline queries; payment updates are never limited.
    limiter = RateLimiter(
        rate_counter or MemoryCounter(clock=clock),
        limit=settings.rate_limit_updates,
        window_seconds=settings.rate_limit_window_seconds,
    )
    rate_limit = RateLimitMiddleware(limiter, translator)
    for observer in (dispatcher.message, dispatcher.callback_query, dispatcher.inline_query):
        observer.outer_middleware(rate_limit)

    dispatcher.errors.register(handle_error)

    dispatcher.include_routers(
        start.create_router(),
        quiz.create_router(),
        sharing.create_router(),
        payments.create_router(),
        account.create_router(),
        profile.create_router(),
        admin.create_router(),
        # Last: it also reads plain text (typed answers to B1 gap tasks).
        trainer.create_router(),
    )
    if settings.environment == "development":
        dispatcher.include_router(dev.create_router())
    return dispatcher
