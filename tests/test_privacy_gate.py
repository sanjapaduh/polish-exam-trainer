"""In production without PRIVACY_POLICY_URL no new users are taken and nothing is stored."""

from datetime import UTC, datetime

from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from aiogram.types import User as TelegramUser
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.keyboards import LanguageCallback
from polish_exam_trainer.db.models import Event, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService
from tests.factories import make_settings
from tests.test_payment_handlers import (
    ADMIN_ID,
    NOW,
    PaymentRecorder,
    T,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
)

NEW_USER = 5555


def dispatcher_for(factory: async_sessionmaker[AsyncSession], **settings: object) -> object:
    values: dict[str, object] = {"admin_ids": [ADMIN_ID]}
    values.update(settings)
    return build_dispatcher(make_settings(**values), MemoryStorage(), factory, clock=lambda: NOW)


async def count(factory: async_sessionmaker[AsyncSession], model: type[object]) -> int:
    async with factory() as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


def language_button(update_id: int, telegram_id: int) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=TelegramUser(id=telegram_id, is_bot=False, first_name="N"),
            chat_instance="chat",
            data=LanguageCallback(code="ru").pack(),
            message=Message(
                message_id=10,
                date=datetime.now(UTC),
                chat=Chat(id=telegram_id, type="private"),
                text="?",
            ),
        ),
    )


async def test_new_user_sees_bot_opening_soon_and_nothing_is_stored(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher = dispatcher_for(session_factory)
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)

    await dispatcher.feed_update(bot, command(1, "/start src_facebook_01", telegram_id=NEW_USER))  # type: ignore[attr-defined]
    await dispatcher.feed_update(bot, language_button(2, NEW_USER))  # type: ignore[attr-defined]

    assert recorder.texts()[0] == T.t("ru", "bot_opening_soon")
    assert await count(session_factory, User) == 0
    assert await count(session_factory, Event) == 0


async def test_admins_can_still_register(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher = dispatcher_for(session_factory)
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)

    await dispatcher.feed_update(bot, command(1, "/start", telegram_id=ADMIN_ID))  # type: ignore[attr-defined]

    assert T.t("ru", "choose_language") in recorder.texts()[0]


async def test_registered_users_keep_working(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    async with session_factory() as session:
        await OnboardingService(session).accept_consent(
            NEW_USER, language="ru", payload=StartPayload()
        )
    dispatcher = dispatcher_for(session_factory)
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)

    for n, text in enumerate(["/start", "/paysupport", "/delete_me"], start=1):
        await dispatcher.feed_update(bot, command(n, text, telegram_id=NEW_USER))  # type: ignore[attr-defined]

    texts = recorder.texts()
    assert texts[0] == T.t("ru", "welcome_back")
    assert T.t("ru", "paysupport_text") in texts[1]
    assert texts[2] == T.t("ru", "delete_confirm")
    assert len(recorder.sent(SendMessage)) == 3


async def test_with_a_policy_link_new_users_are_welcome(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher = dispatcher_for(session_factory, privacy_policy_url="https://example.org/p")
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)

    await dispatcher.feed_update(bot, command(1, "/start", telegram_id=NEW_USER))  # type: ignore[attr-defined]

    assert T.t("ru", "choose_language") in recorder.texts()[0]
    assert await count(session_factory, Event) == 1  # the anonymous start


async def test_development_runs_are_not_gated(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher = dispatcher_for(session_factory, environment="development")
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)

    await dispatcher.feed_update(bot, command(1, "/start", telegram_id=NEW_USER))  # type: ignore[attr-defined]

    assert T.t("ru", "choose_language") in recorder.texts()[0]
