"""B1 trainer in the bot: menu, buttons, typed words, restart, closed trainer, /grant, paywall."""

from datetime import UTC, datetime
from typing import Any

from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from tests.b1_helpers import add_tasks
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

FAST = {"rate_limit_updates": 1000}  # answer many tasks in a row in a test


def press(update_id: int, data: str, telegram_id: int = TG_ID) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(telegram_id),
            chat_instance="chat",
            data=data,
            message=Message(message_id=1, date=NOW, chat=Chat(id=telegram_id, type="private")),
        ),
    )


def typed(update_id: int, text: str) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=datetime.now(UTC),
            chat=Chat(id=TG_ID, type="private"),
            from_user=user_of(),
            text=text,
        ),
    )


def callbacks(recorder: PaymentRecorder) -> list[str]:
    """Buttons of the last message that has any."""
    for method in reversed(recorder.requests):
        markup = getattr(method, "reply_markup", None)
        if markup is not None and getattr(markup, "inline_keyboard", None):
            return [
                b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data
            ]
    return []


def texts(recorder: PaymentRecorder) -> list[str]:
    return [m.text for m in recorder.sent(SendMessage)]


def starts_with(key: str, **params: Any) -> str:
    return T.t("ru", key, **params)[:25]


async def open_trainer(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    **settings: Any,
) -> tuple[Any, Bot, PaymentRecorder]:
    return await start(session_factory, **{**FAST, **settings})


async def test_an_admin_trains_with_buttons_and_gets_explanations(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    async with session_factory() as session:
        tasks = await add_tasks(session, "grammar", 3)

    await dispatcher.feed_update(bot, command(1, "/trainer"))
    menu = callbacks(recorder)
    assert any(c.startswith("b1:start") for c in menu) and "b1:progress:all" in menu

    await dispatcher.feed_update(bot, press(2, "b1:start:grammar"))
    options = [c for c in callbacks(recorder) if c.startswith("b1a:")]
    assert len(options) == 3

    task_message = texts(recorder)[-1]
    shown = next(t for t in tasks if t.content["prompt"] in task_message)
    await dispatcher.feed_update(bot, press(3, options[1]))  # wrong: option 0 is right
    sent = "\n".join(texts(recorder))
    assert shown.content["explanation"]["ru"] in sent
    assert shown.content["options"][0] in sent  # the right answer is shown
    assert len([c for c in callbacks(recorder) if c.startswith("b1a:")]) == 3  # next task


async def test_a_gap_is_answered_by_typing_a_word(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    async with session_factory() as session:
        await add_tasks(session, "grammar", 1, kind="gap")
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    await dispatcher.feed_update(bot, press(2, "b1:start:all"))
    await dispatcher.feed_update(bot, typed(3, "Dobrze!"))
    assert any(t.startswith(starts_with("b1_correct")) for t in texts(recorder))
    assert any(t.startswith(starts_with("b1_summary", correct=1, total=1)) for t in texts(recorder))


async def test_other_text_is_ignored_without_a_gap_task(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    await dispatcher.feed_update(bot, typed(1, "hello"))
    assert texts(recorder) == []


async def test_a_training_continues_after_a_crash(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    async with session_factory() as session:
        await add_tasks(session, "grammar", 5)
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    await dispatcher.feed_update(bot, press(2, "b1:start:all"))
    await dispatcher.feed_update(bot, press(3, callbacks(recorder)[0]))
    before = [c for c in callbacks(recorder) if c.startswith("b1a:")]

    del dispatcher, bot  # the process is gone; Redis may be empty too
    recorder_after = PaymentRecorder()
    bot_after = Bot("123456:TEST", session=recorder_after)
    dispatcher_after = build_dispatcher(
        make_settings(admin_ids=[TG_ID], **FAST),
        MemoryStorage(),
        session_factory,
        clock=lambda: NOW,
    )
    await dispatcher_after.feed_update(bot_after, command(10, "/trainer"))
    assert [c for c in callbacks(recorder_after) if c.startswith("b1a:")] == before


async def test_a_closed_trainer_shows_the_offer_to_ordinary_users(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory)
    async with session_factory() as session:
        await add_tasks(session, "grammar", 3)
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    assert any(t.startswith(starts_with("trainer_closed")) for t in texts(recorder))
    assert not any(c.startswith("b1:start") for c in callbacks(recorder))


async def test_grant_is_for_admins_only_and_opens_the_trainer(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory)  # admin is ADMIN_ID
    async with session_factory() as session:
        await add_tasks(session, "grammar", 3)

    await dispatcher.feed_update(bot, command(1, f"/grant {TG_ID} 7"))  # TG_ID is no admin
    assert texts(recorder) == []

    from tests.test_payment_handlers import ADMIN_ID

    async with session_factory() as session:
        from polish_exam_trainer.domain.start_payload import StartPayload
        from polish_exam_trainer.services.onboarding import OnboardingService

        await OnboardingService(session).accept_consent(
            ADMIN_ID, language="ru", payload=StartPayload(source="test")
        )
    await dispatcher.feed_update(bot, command(2, f"/grant {TG_ID} 7", telegram_id=ADMIN_ID))
    assert any(
        t.startswith(starts_with("admin_grant_done", telegram_id=TG_ID, until="")[:15])
        for t in texts(recorder)
    )

    await dispatcher.feed_update(bot, command(3, "/trainer"))
    assert any(c.startswith("b1:start") for c in callbacks(recorder))

    await dispatcher.feed_update(bot, command(4, f"/revoke {TG_ID}", telegram_id=ADMIN_ID))
    recorder.requests.clear()
    await dispatcher.feed_update(bot, command(5, "/trainer"))
    assert any(t.startswith(starts_with("trainer_closed")) for t in texts(recorder))


async def test_after_five_free_tasks_the_paywall_follows(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, trainer_enabled=True)
    async with session_factory() as session:
        await add_tasks(session, "grammar", 20)
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    await dispatcher.feed_update(bot, press(2, "b1:start:all"))
    for n in range(5):
        await dispatcher.feed_update(
            bot, press(3 + n, next(c for c in callbacks(recorder) if c.startswith("b1a:")))
        )
    assert any(t.startswith(starts_with("b1_free_used")) for t in texts(recorder))
    assert "offer" in callbacks(recorder)

    recorder.requests.clear()
    await dispatcher.feed_update(bot, press(20, "b1:start:all"))
    assert any(t.startswith(starts_with("b1_free_used")) for t in texts(recorder))


async def test_progress_shows_sections(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    async with session_factory() as session:
        await add_tasks(session, "grammar", 2)
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    await dispatcher.feed_update(bot, press(2, "b1:start:all"))
    for n in range(2):
        await dispatcher.feed_update(
            bot, press(3 + n, next(c for c in callbacks(recorder) if c.startswith("b1a:")))
        )
    await dispatcher.feed_update(bot, press(9, "b1:progress:all"))
    assert any(t.startswith(starts_with("b1_progress_title")) for t in texts(recorder))


async def test_the_free_quiz_still_works_during_a_training(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await open_trainer(session_factory, admin_ids=[TG_ID])
    async with session_factory() as session:
        await add_tasks(session, "grammar", 3)
        await add_full_pool(session)
    await dispatcher.feed_update(bot, command(1, "/trainer"))
    await dispatcher.feed_update(bot, press(2, "b1:start:all"))
    await dispatcher.feed_update(bot, command(3, "/quiz"))
    await dispatcher.feed_update(bot, press(4, "quiz:start"))
    assert any(c.startswith("ans:") for c in callbacks(recorder))
