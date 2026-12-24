"""/delete_me through the real dispatcher: nothing is deleted until the user confirms."""

from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import EditMessageText, GetMe, SendMessage, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, MessageEntity, Update
from aiogram.types import User as TelegramUser
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.keyboards import DeleteMeCallback
from polish_exam_trainer.db import models  # noqa: F401  (registers tables)
from polish_exam_trainer.db.base import Base
from polish_exam_trainer.db.models import Event, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.onboarding import OnboardingService
from tests.factories import make_settings

TG_ID = 1001
T = Translator()


class RecordingSession(BaseSession):
    """Answers Bot API calls locally and remembers them, so no request leaves the test."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []

    async def close(self) -> None:
        pass

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109  (signature required by aiogram)
    ) -> Any:
        self.requests.append(method)
        if isinstance(method, GetMe):
            return TelegramUser(id=42, is_bot=True, first_name="Bot", username="test_bot")
        if isinstance(method, SendMessage | EditMessageText):
            return Message(
                message_id=10,
                date=datetime.now(UTC),
                chat=Chat(id=TG_ID, type="private"),
                text=method.text,
            )
        return True

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,  # noqa: ASYNC109  (signature required by aiogram)
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        yield b""

    def texts(self) -> list[str]:
        return [m.text for m in self.requests if isinstance(m, SendMessage | EditMessageText)]


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def telegram_user() -> TelegramUser:
    return TelegramUser(id=TG_ID, is_bot=False, first_name="Alice", language_code="ru")


def command(update_id: int, text: str) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(UTC),
            chat=Chat(id=TG_ID, type="private"),
            from_user=telegram_user(),
            text=text,
            entities=[MessageEntity(type="bot_command", offset=0, length=len(text))],
        ),
    )


def button(update_id: int, confirm: bool) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=telegram_user(),
            chat_instance="chat",
            data=DeleteMeCallback(confirm=confirm).pack(),
            message=Message(
                message_id=10,
                date=datetime.now(UTC),
                chat=Chat(id=TG_ID, type="private"),
                text="confirm?",
            ),
        ),
    )


async def setup(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[Any, Bot, RecordingSession]:
    async with session_factory() as session:
        await OnboardingService(session).accept_consent(
            TG_ID, language="ru", payload=StartPayload(source="facebook_01")
        )
    recorder = RecordingSession()
    bot = Bot("123456:TEST", session=recorder)
    dispatcher = build_dispatcher(make_settings(), MemoryStorage(), session_factory)
    return dispatcher, bot, recorder


async def users(session_factory: async_sessionmaker[AsyncSession]) -> int:
    async with session_factory() as session:
        return int((await session.execute(select(func.count()).select_from(User))).scalar_one())


async def event_user_ids(session_factory: async_sessionmaker[AsyncSession]) -> list[int | None]:
    async with session_factory() as session:
        return list((await session.execute(select(Event.user_id))).scalars())


async def test_command_alone_deletes_nothing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await setup(session_factory)

    await dispatcher.feed_update(bot, command(1, "/delete_me"))

    assert await users(session_factory) == 1
    assert recorder.texts() == [T.t("ru", "delete_confirm")]
    [confirmation] = [m for m in recorder.requests if isinstance(m, SendMessage)]
    assert confirmation.reply_markup is not None


async def test_cancel_deletes_nothing(session_factory: async_sessionmaker[AsyncSession]) -> None:
    dispatcher, bot, recorder = await setup(session_factory)

    await dispatcher.feed_update(bot, command(1, "/delete_me"))
    await dispatcher.feed_update(bot, button(2, confirm=False))

    assert await users(session_factory) == 1
    assert recorder.texts()[-1] == T.t("ru", "delete_cancelled")


async def test_confirmation_deletes_the_user_and_unlinks_events(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await setup(session_factory)
    events_before = len(await event_user_ids(session_factory))

    await dispatcher.feed_update(bot, command(1, "/delete_me"))
    await dispatcher.feed_update(bot, button(2, confirm=True))

    assert await users(session_factory) == 0
    user_ids = await event_user_ids(session_factory)
    assert len(user_ids) == events_before > 0
    assert set(user_ids) == {None}
    assert recorder.texts()[-1] == T.t("ru", "deleted")


async def test_unknown_user_is_told_there_is_nothing_to_delete(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    recorder = RecordingSession()
    bot = Bot("123456:TEST", session=recorder)
    dispatcher = build_dispatcher(make_settings(), MemoryStorage(), session_factory)

    await dispatcher.feed_update(bot, command(1, "/delete_me"))

    assert recorder.texts() == [T.t("ru", "nothing_to_delete")]
