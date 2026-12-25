"""After a crash the bot restarts by itself and running quizzes continue without losses."""

from pathlib import Path

import yaml
from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.db.models import Answer, Attempt
from tests.factories import add_full_pool, make_settings
from tests.test_payment_handlers import (
    NOW,
    TG_ID,
    PaymentRecorder,
    T,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    user_of,
)

ROOT = Path(__file__).resolve().parent.parent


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


def answer_buttons(recorder: PaymentRecorder) -> list[str]:
    for method in reversed(recorder.requests):
        markup = getattr(method, "reply_markup", None)
        if markup is not None:
            return [
                b.callback_data
                for row in markup.inline_keyboard
                for b in row
                if b.callback_data and b.callback_data.startswith("ans:")
            ]
    return []


def test_every_production_service_restarts_by_itself() -> None:
    for name in ("docker-compose.prod.yml", "docker-compose.micro.yml"):
        compose = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
        for service, config in compose["services"].items():
            if name == "docker-compose.prod.yml":
                assert config.get("restart") == "always", service
            else:  # the overlay must not weaken it
                assert "restart" not in config, service


async def test_a_quiz_survives_a_crash_and_continues_on_the_same_question(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    async with session_factory() as session:
        await add_full_pool(session)

    await dispatcher.feed_update(bot, command(1, "/quiz"))
    await dispatcher.feed_update(bot, press(2, "quiz:start"))
    for n in range(3):
        await dispatcher.feed_update(bot, press(3 + n, answer_buttons(recorder)[0]))
    next_before_crash = answer_buttons(recorder)

    # Crash: the process is gone without any cleanup. A new one starts with empty dialog
    # state (Redis keys may be lost too) but the same database.
    del dispatcher, bot
    recorder_after = PaymentRecorder()
    bot_after = Bot("123456:TEST", session=recorder_after)
    dispatcher_after = build_dispatcher(
        make_settings(), MemoryStorage(), session_factory, clock=lambda: NOW
    )

    await dispatcher_after.feed_update(bot_after, command(10, "/quiz"))
    resume = recorder_after.sent(SendMessage)[-1]
    assert resume.text.startswith(T.t("ru", "quiz_resume", minutes=0)[:20])

    await dispatcher_after.feed_update(bot_after, press(11, "quiz:start"))
    assert answer_buttons(recorder_after) == next_before_crash  # same question, same order

    async with session_factory() as session:
        attempts = int(
            (await session.execute(select(func.count()).select_from(Attempt))).scalar_one()
        )
        answered = int(
            (
                await session.execute(
                    select(func.count()).where(Answer.selected_option.is_not(None))
                )
            ).scalar_one()
        )
    assert attempts == 1  # not restarted from scratch
    assert answered == 3  # no answer lost
