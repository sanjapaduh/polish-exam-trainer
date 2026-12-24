"""Admins hear about starts and errors; alerts never contain what the user wrote."""

from datetime import UTC, datetime
from typing import Any

from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, ErrorEvent, Message, Update
from aiogram.types import User as TelegramUser
from sqlalchemy.ext.asyncio import async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.errors import ErrorThrottle, handle_error, notify_startup
from polish_exam_trainer.locales.i18n import Translator
from tests.factories import FakeClock, make_settings

ADMIN = 9999


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> None:
        self.messages.append((chat_id, text))


def error_event(exception: Exception) -> ErrorEvent:
    update = Update(
        update_id=7,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=1001, type="private"),
            from_user=TelegramUser(id=1001, is_bot=False, first_name="Alice"),
            text="my secret answer",
        ),
    )
    return ErrorEvent(update=update, exception=exception)


async def test_error_alert_names_the_error_but_not_the_users_text() -> None:
    bot = FakeBot()
    throttle = ErrorThrottle(clock=FakeClock())

    await handle_error(
        error_event(ValueError("my secret answer")),
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[ADMIN]),
        Translator(),
        throttle,
    )

    [(chat_id, text)] = bot.messages
    assert chat_id == ADMIN
    assert "ValueError" in text
    assert "message" in text  # the kind of update
    assert "secret" not in text


async def test_the_same_error_is_reported_at_most_every_10_minutes() -> None:
    bot = FakeBot()
    clock = FakeClock()
    throttle = ErrorThrottle(clock=clock)
    settings = make_settings(admin_ids=[ADMIN])

    for _ in range(3):
        await handle_error(error_event(KeyError("x")), bot, settings, Translator(), throttle)  # type: ignore[arg-type]
    await handle_error(error_event(ValueError("y")), bot, settings, Translator(), throttle)  # type: ignore[arg-type]
    clock.advance(minutes=10)
    await handle_error(error_event(KeyError("x")), bot, settings, Translator(), throttle)  # type: ignore[arg-type]

    kinds = ["KeyError" in text for _, text in bot.messages]
    assert kinds == [True, False, True]


async def test_startup_message_goes_to_admins() -> None:
    bot = FakeBot()

    await notify_startup(bot, make_settings(admin_ids=[ADMIN]), Translator())  # type: ignore[arg-type]

    [(chat_id, text)] = bot.messages
    assert chat_id == ADMIN
    assert text == Translator().t("ru", "admin_bot_started", environment="production")


def test_dispatcher_has_an_error_handler() -> None:
    dispatcher = build_dispatcher(make_settings(), MemoryStorage(), async_sessionmaker())

    assert dispatcher.errors.handlers
