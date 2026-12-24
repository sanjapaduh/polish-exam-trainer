"""While sales are closed, 'B1 trainer' offers a separate opt-in to hear about the start."""

from typing import Any

from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.keyboards import WaitlistCallback
from polish_exam_trainer.db.models import Event, User
from polish_exam_trainer.services.waitlist import WaitlistService
from tests.factories import FakeClock, make_user
from tests.test_payment_handlers import (
    NOW,
    TG_ID,
    T,
    buttons,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    user_of,
)


async def joined_events(session: AsyncSession) -> list[Event]:
    return list(
        (await session.execute(select(Event).where(Event.name == "waitlist_joined"))).scalars()
    )


async def test_join_stores_consent_and_records_the_event_once(session: AsyncSession) -> None:
    user = await make_user(session, source="facebook_01")
    waitlist = WaitlistService(session, clock=FakeClock())

    assert await waitlist.join(user) is True
    assert await waitlist.join(user) is False

    assert user.waitlist_joined_at is not None
    [event] = await joined_events(session)
    assert (event.user_id, event.source) == (user.id, "facebook_01")
    assert await waitlist.count() == 1


async def test_leave_withdraws_the_consent(session: AsyncSession) -> None:
    user = await make_user(session)
    waitlist = WaitlistService(session, clock=FakeClock())
    await waitlist.join(user)

    assert await waitlist.leave(user) is True
    assert await waitlist.leave(user) is False

    assert user.waitlist_joined_at is None
    assert await waitlist.count() == 0


def press(update_id: int, action: str) -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(),
            chat_instance="chat",
            data=WaitlistCallback(action=action).pack(),
            message=Message(
                message_id=10, date=NOW, chat=Chat(id=TG_ID, type="private"), text="offer"
            ),
        ),
    )


async def stored_user(factory: async_sessionmaker[AsyncSession]) -> Any:
    async with factory() as session:
        return (await session.execute(select(User))).scalar_one()


async def test_closed_sale_offers_to_join_and_the_user_can_leave(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/buy"))
    offer = recorder.sent(SendMessage)[-1]
    assert offer.text == T.t("ru", "sale_not_open")
    assert len(buttons(offer.reply_markup)) == 1

    await dispatcher.feed_update(bot, press(2, "ask"))  # explains, asks for a separate consent
    consent = recorder.sent(SendMessage)[-1]
    assert consent.text == T.t("ru", "waitlist_consent")
    assert (await stored_user(session_factory)).waitlist_joined_at is None

    await dispatcher.feed_update(bot, press(3, "join"))
    assert (await stored_user(session_factory)).waitlist_joined_at is not None

    await dispatcher.feed_update(bot, command(4, "/unsubscribe"))
    assert (await stored_user(session_factory)).waitlist_joined_at is None
    assert recorder.texts()[-1] == T.t("ru", "waitlist_left")
