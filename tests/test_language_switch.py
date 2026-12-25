"""/language at any time: progress, consent and subscriptions stay; a running quiz continues."""

import random
from datetime import UTC, datetime

from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.keyboards import LanguageChangeCallback
from polish_exam_trainer.db.models import Answer, Attempt, User
from polish_exam_trainer.services.quiz import QuizService
from polish_exam_trainer.services.waitlist import WaitlistService
from tests.factories import FakeClock, add_full_pool, make_settings
from tests.test_payment_handlers import (
    TG_ID,
    T,
    buttons,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    user_of,
)

QUIZ_START = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


def choose(update_id: int, code: str) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(),
            chat_instance="chat",
            data=LanguageChangeCallback(code=code).pack(),
            message=Message(
                message_id=10, date=QUIZ_START, chat=Chat(id=TG_ID, type="private"), text="?"
            ),
        ),
    )


async def test_language_change_in_the_middle_of_a_quiz(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    clock = FakeClock(QUIZ_START)
    async with session_factory() as session:
        await add_full_pool(session)
        user = (await session.execute(select(User))).scalar_one()
        await WaitlistService(session).join(user)
        quiz = QuizService(session, make_settings(), clock=clock, rng=random.Random(9))
        attempt = await quiz.start_attempt(user)
        for _ in range(2):
            view = await quiz.next_question(attempt, "ru")
            assert view is not None
            await quiz.answer(user, view.answer_id, 0)
        before = await quiz.next_question(attempt, "ru")
        assert before is not None
        order_before = (await session.get_one(Answer, before.answer_id)).option_order

    await dispatcher.feed_update(bot, command(1, "/language"))
    prompt = recorder.sent(SendMessage)[-1]
    assert len(buttons(prompt.reply_markup)) == 2

    await dispatcher.feed_update(bot, choose(2, "uk"))
    assert recorder.texts()[-1].startswith(T.t("uk", "language_changed")[:15])

    async with session_factory() as session:
        user = (await session.execute(select(User))).scalar_one()
        assert user.language == "uk"
        assert user.data_consent_at is not None  # consent kept
        assert user.waitlist_joined_at is not None  # subscription kept
        quiz = QuizService(session, make_settings(), clock=clock)
        same = await quiz.get_active_attempt(user)
        assert same is not None and same.id == attempt.id  # not restarted
        after = await quiz.next_question(same, "uk")
        assert after is not None
        assert (after.answer_id, after.position) == (before.answer_id, before.position)
        assert (await session.get_one(Answer, after.answer_id)).option_order == order_before
        assert all(option.startswith("[uk]") for option in after.options)
        assert [o.removeprefix("[uk] ") for o in after.options] == [
            o.removeprefix("[ru] ") for o in before.options
        ]
        attempts = (await session.execute(select(Attempt))).scalars().all()
        assert len(attempts) == 1


async def test_language_needs_a_registered_user(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/language", telegram_id=4242))

    assert recorder.texts()[-1] == T.t("ru", "need_start")
