"""After joining the waiting list: one optional question "what is hardest on B1?"."""

from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.keyboards import HardestCallback, WaitlistCallback
from polish_exam_trainer.db.models import User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.account import AccountService
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.waitlist import HARDEST_CHOICES, WaitlistService
from tests.test_payment_handlers import (
    ADMIN_ID,
    NOW,
    TG_ID,
    T,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    user_of,
)


def test_the_choices_are_the_agreed_ones() -> None:
    assert HARDEST_CHOICES == ("reading", "grammar", "writing", "listening", "speaking")


async def new_user(session: AsyncSession, telegram_id: int) -> User:
    return await OnboardingService(session).accept_consent(
        telegram_id, language="ru", payload=StartPayload(source="t")
    )


async def test_the_answer_is_kept_only_with_the_subscription(session: AsyncSession) -> None:
    waitlist = WaitlistService(session)
    user = await new_user(session, 1)
    assert await waitlist.save_hardest(user, "writing") is False  # not subscribed
    assert user.waitlist_hardest is None

    await waitlist.join(user)
    assert await waitlist.save_hardest(user, "writing") is True
    assert user.waitlist_hardest == "writing"
    assert await waitlist.save_hardest(user, "cooking") is False  # not a choice
    assert user.waitlist_hardest == "writing"

    await waitlist.leave(user)  # /unsubscribe
    assert user.waitlist_hardest is None


async def test_counts_cover_current_subscribers_only(session: AsyncSession) -> None:
    waitlist = WaitlistService(session)
    for telegram_id, choice in ((1, "writing"), (2, "writing"), (3, "grammar"), (4, None)):
        user = await new_user(session, telegram_id)
        await waitlist.join(user)
        if choice:
            await waitlist.save_hardest(user, choice)
    gone = await new_user(session, 5)
    await waitlist.join(gone)
    await waitlist.save_hardest(gone, "listening")
    await waitlist.leave(gone)

    assert await waitlist.hardest_counts() == {"writing": 2, "grammar": 1, "unanswered": 1}


async def test_delete_me_removes_the_answer(session: AsyncSession) -> None:
    user = await new_user(session, 1)
    await WaitlistService(session).join(user)
    await WaitlistService(session).save_hardest(user, "speaking")
    assert await AccountService(session).delete_user(1)
    assert (await session.execute(select(User))).scalars().all() == []


def press(update_id: int, data: str) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(),
            chat_instance="chat",
            data=data,
            message=Message(message_id=10, date=NOW, chat=Chat(id=TG_ID, type="private"), text="x"),
        ),
    )


async def stored(factory: async_sessionmaker[AsyncSession]) -> User:
    async with factory() as session:
        return (await session.execute(select(User).where(User.telegram_id == TG_ID))).scalar_one()


async def test_after_joining_the_bot_asks_one_optional_question(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    await dispatcher.feed_update(bot, press(1, WaitlistCallback(action="join").pack()))

    question = recorder.sent(SendMessage)[-1]
    assert question.text == T.t("ru", "waitlist_hardest_question")
    choices = [b.callback_data for row in question.reply_markup.inline_keyboard for b in row]
    assert choices == [
        HardestCallback(choice=c).pack()
        for c in ("reading", "grammar", "writing", "listening", "speaking", "skip")
    ]

    await dispatcher.feed_update(bot, press(2, HardestCallback(choice="writing").pack()))
    assert (await stored(session_factory)).waitlist_hardest == "writing"
    assert recorder.sent(EditMessageText)[-1].text == T.t("ru", "waitlist_hardest_thanks")


async def test_skip_stores_nothing(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    await dispatcher.feed_update(bot, press(1, WaitlistCallback(action="join").pack()))
    await dispatcher.feed_update(bot, press(2, HardestCallback(choice="skip").pack()))
    assert (await stored(session_factory)).waitlist_hardest is None
    assert recorder.sent(EditMessageText)[-1].text == T.t("ru", "waitlist_hardest_skipped")


async def test_an_old_question_after_unsubscribing_stores_nothing(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, _ = await start(session_factory)
    await dispatcher.feed_update(bot, press(1, WaitlistCallback(action="join").pack()))
    await dispatcher.feed_update(bot, command(2, "/unsubscribe"))
    await dispatcher.feed_update(bot, press(3, HardestCallback(choice="grammar").pack()))
    assert (await stored(session_factory)).waitlist_hardest is None


async def test_stats_show_what_subscribers_find_hardest(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    await dispatcher.feed_update(bot, press(1, WaitlistCallback(action="join").pack()))
    await dispatcher.feed_update(bot, press(2, HardestCallback(choice="listening").pack()))

    await dispatcher.feed_update(bot, command(3, "/stats", telegram_id=ADMIN_ID))
    report = recorder.sent(SendMessage)[-1].text
    assert T.t("ru", "stats_hardest_title") in report
    assert f"{T.t('ru', 'hardest_listening')}: 1" in report
