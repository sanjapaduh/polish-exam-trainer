"""Result cards are drawn in a queue: few at a time, never holding up the result text."""

import asyncio
import threading
import time
from datetime import UTC, datetime
from typing import Any

import pytest
from aiogram import Bot
from aiogram.methods import EditMessageText, SendMessage, SendPhoto, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, PhotoSize, Update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.services import result_card
from polish_exam_trainer.services.result_card import CardRenderer
from tests.factories import add_full_pool, make_settings
from tests.test_payment_handlers import (
    NOW,
    TG_ID,
    PaymentRecorder,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    user_of,
)


class PhotoRecorder(PaymentRecorder):
    """Answers sendPhoto with a message that has a photo, like Telegram does."""

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109  (signature required by aiogram)
    ) -> Any:
        if isinstance(method, SendPhoto):
            self.requests.append(method)
            return Message(
                message_id=12,
                date=datetime.now(UTC),
                chat=Chat(id=TG_ID, type="private"),
                photo=[PhotoSize(file_id="card-1", file_unique_id="u1", width=1080, height=1350)],
            )
        return await super().make_request(bot, method, timeout)


def press(update_id: int, data: str) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(),
            chat_instance="chat",
            data=data,
            message=Message(message_id=1, date=NOW, chat=Chat(id=TG_ID, type="private")),
        ),
    )


def buttons(method: Any) -> list[str]:
    markup = getattr(method, "reply_markup", None)
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


async def finish_quiz(session_factory: async_sessionmaker[AsyncSession]) -> PhotoRecorder:  # noqa: F811
    # 35 answers in a row: lift the per-user limit of 20 actions per 10 seconds.
    dispatcher, _, _ = await start(session_factory, rate_limit_updates=1000)
    recorder = PhotoRecorder()
    bot = Bot("123456:TEST", session=recorder)
    async with session_factory() as session:
        await add_full_pool(session)
    await dispatcher.feed_update(bot, command(1, "/quiz"))
    await dispatcher.feed_update(bot, press(2, "quiz:start"))
    for n in range(60):
        last = next(m for m in reversed(recorder.requests) if buttons(m))
        answers = [b for b in buttons(last) if b.startswith("ans:")]
        if not answers:
            break
        await dispatcher.feed_update(bot, press(3 + n, answers[0]))
    return recorder


def result_index(recorder: PhotoRecorder) -> int:
    """The result message: the one with the "try again" button."""
    return next(
        i
        for i, m in enumerate(recorder.requests)
        if isinstance(m, EditMessageText | SendMessage) and "quiz:intro" in buttons(m)
    )


async def test_cards_are_drawn_one_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    running = 0
    most = 0
    lock = threading.Lock()

    def slow_render(result: Any, texts: Any) -> bytes:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return b"png"

    monkeypatch.setattr(result_card, "render_result_card", slow_render)
    renderer = CardRenderer(limit=1)
    cards = await asyncio.gather(*(renderer.render(None, None) for _ in range(5)))  # type: ignore[arg-type]
    assert cards == [b"png"] * 5
    assert most == 1  # the others waited in the queue


def test_the_limit_is_a_setting() -> None:
    assert make_settings().card_render_limit == 1
    dispatcher = build_dispatcher(
        make_settings(card_render_limit=2),
        None,
        None,  # type: ignore[arg-type]
    )
    assert dispatcher["card_renderer"].limit == 2


async def test_the_result_text_comes_first_and_the_card_after(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    recorder = await finish_quiz(session_factory)
    photos = [i for i, m in enumerate(recorder.requests) if isinstance(m, SendPhoto)]
    assert len(photos) == 1
    assert result_index(recorder) < photos[0]


async def test_a_failed_card_does_not_lose_the_result(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_render(result: Any, texts: Any) -> bytes:
        raise OSError("font file is missing")

    monkeypatch.setattr(result_card, "render_result_card", broken_render)
    recorder = await finish_quiz(session_factory)  # no exception reaches Telegram
    result = result_index(recorder)
    assert not recorder.sent(SendPhoto)
    # The mistakes review still follows the result.
    assert any(isinstance(m, SendMessage) for m in recorder.requests[result + 1 :])
