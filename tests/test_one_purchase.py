"""One active purchase per person, presale access only from the start, the invoice itself."""

from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import AnswerPreCheckoutQuery, RefundStarPayment, SendInvoice, SendMessage
from aiogram.types import CallbackQuery, Chat, Message, Update
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.handlers.payments import BuyCallback
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.payments import PaymentService, PreCheckoutError
from polish_exam_trainer.services.trainer import TrainerService
from tests.factories import make_settings
from tests.test_payment_handlers import (
    NOW,
    PAYLOAD,
    TG_ID,
    PaymentRecorder,
    T,
    buttons,
    command,
    pre_checkout,
    start,
    successful_payment,
    user_of,
)
from tests.test_payment_handlers import session_factory as payment_session_factory

PRESALE = {"presale_enabled": True}
AFTER_START = datetime(2027, 2, 2, 12, 0, tzinfo=UTC)  # PRESALE_START_DATE is 2027-02-01
# The same in-memory database fixture as the other payment handler tests.
session_factory = payment_session_factory


def buy_button(update_id: int, session_code: str = "2027-03") -> Update:
    return Update(
        update_id=update_id,
        callback_query=CallbackQuery(
            id=str(update_id),
            from_user=user_of(),
            chat_instance="chat",
            data=BuyCallback(session_code=session_code).pack(),
            message=Message(
                message_id=5,
                date=datetime.now(UTC),
                chat=Chat(id=TG_ID, type="private"),
                text="offer",
            ),
        ),
    )


async def all_purchases(session_factory: async_sessionmaker[AsyncSession]) -> list[Purchase]:
    async with session_factory() as session:
        return list((await session.execute(select(Purchase).order_by(Purchase.id))).scalars())


# --- the invoice ---------------------------------------------------------------------------


async def test_invoice_is_in_stars_with_one_price_and_no_provider_token(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True, price_stars=1)

    await dispatcher.feed_update(bot, buy_button(1))

    [invoice] = recorder.sent(SendInvoice)
    assert invoice.currency == "XTR"
    assert invoice.provider_token == ""
    assert len(invoice.prices) == 1
    assert invoice.prices[0].amount == 1  # whole Stars, not multiplied by 100
    assert invoice.payload == PAYLOAD


# --- no second purchase while access is active --------------------------------------------


async def test_buy_with_active_access_shows_it_instead_of_the_offer(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/buy"))

    reply = recorder.sent(SendMessage)[-1]
    assert "01.02.2027" in reply.text
    assert "/transfer" in reply.text
    assert "/paysupport" in reply.text
    assert reply.reply_markup is None  # no session buttons, nothing to pay


async def test_old_offer_button_does_not_send_a_second_invoice(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, buy_button(2))

    assert recorder.sent(SendInvoice) == []
    assert "/paysupport" in recorder.sent(SendMessage)[-1].text


async def test_pre_checkout_is_refused_with_active_access(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, pre_checkout(2))

    [answer] = recorder.sent(AnswerPreCheckoutQuery)
    assert answer.ok is False
    assert answer.error_message == T.t("ru", "precheckout_already_paid")


async def test_service_names_the_reason(session: AsyncSession) -> None:
    user = await OnboardingService(session).accept_consent(
        TG_ID, language="ru", payload=StartPayload(source="test")
    )
    payments = PaymentService(session, make_settings(**PRESALE), clock=lambda: NOW)
    await payments.accept_terms(user)
    await payments.record_payment(TG_ID, "charge-1", PAYLOAD, 500)

    error = await payments.check_pre_checkout(TG_ID, PAYLOAD, "XTR", 500)

    assert error == PreCheckoutError.ALREADY_PAID


async def test_second_payment_that_got_through_is_refunded_at_once(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1, charge_id="charge-1"))

    # Two invoices paid almost at once: the second passed pre-checkout before the first was saved.
    await dispatcher.feed_update(bot, successful_payment(2, charge_id="charge-2"))

    [refund] = recorder.sent(RefundStarPayment)
    assert (refund.user_id, refund.telegram_payment_charge_id) == (TG_ID, "charge-2")
    first, second = await all_purchases(session_factory)
    assert first.status == PurchaseStatus.PAID
    assert (second.status, second.refund_reason) == (PurchaseStatus.REFUNDED, "duplicate")
    assert recorder.sent(SendMessage)[-1].text == T.t("ru", "payment_duplicate")


async def test_after_a_refund_one_can_buy_again(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1))
    await dispatcher.feed_update(bot, command(2, "/refund charge-1", telegram_id=9999))

    await dispatcher.feed_update(bot, command(3, "/buy"))

    offer = recorder.sent(SendMessage)[-1]
    assert len(buttons(offer.reply_markup)) >= 1  # the sessions are offered again


# --- presale access to the trainer ---------------------------------------------------------


async def presale_buyer(session: AsyncSession, **settings: Any) -> tuple[User, Any]:
    user = await OnboardingService(session).accept_consent(
        TG_ID, language="ru", payload=StartPayload(source="test")
    )
    values: dict[str, Any] = {**PRESALE, **settings}
    payments = PaymentService(session, make_settings(**values), clock=lambda: NOW)
    await payments.accept_terms(user)
    await payments.record_payment(TG_ID, "charge-1", PAYLOAD, 500)
    return user, values


async def test_presale_does_not_open_the_trainer_before_the_start(session: AsyncSession) -> None:
    user, values = await presale_buyer(session)

    trainer = TrainerService(session, make_settings(**values), clock=lambda: NOW)

    assert not await trainer.has_access(user)
    assert not await trainer.can_open(user)


async def test_presale_opens_the_trainer_from_the_start(session: AsyncSession) -> None:
    user, values = await presale_buyer(session)

    trainer = TrainerService(session, make_settings(**values), clock=lambda: AFTER_START)

    assert await trainer.has_access(user)


async def test_presale_opens_the_trainer_once_it_is_turned_on(session: AsyncSession) -> None:
    user, values = await presale_buyer(session, trainer_enabled=True)

    trainer = TrainerService(session, make_settings(**values), clock=lambda: NOW)

    assert await trainer.has_access(user)  # full access, not only the free tasks


async def test_trainer_command_tells_a_presale_buyer_the_start_date(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, bot, recorder = await start(session_factory, **PRESALE)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/trainer"))

    reply = recorder.sent(SendMessage)[-1]
    assert "01.02.2027" in reply.text
    assert reply.reply_markup is None  # not the offer with session buttons again
    assert recorder.sent(SendInvoice) == []


async def test_regular_sale_opens_the_trainer_at_once(session: AsyncSession) -> None:
    user = await OnboardingService(session).accept_consent(
        TG_ID, language="ru", payload=StartPayload(source="test")
    )
    session.add(
        Purchase(
            user_id=user.id,
            telegram_user_id=TG_ID,
            product="b1_access",
            amount_stars=500,
            telegram_payment_charge_id="charge-9",
            invoice_payload="sale:2027-03",
            is_presale=False,
            session_code="2027-03",
            access_until=NOW + timedelta(days=30),
            paid_at=NOW,
        )
    )
    await session.commit()

    trainer = TrainerService(session, make_settings(), clock=lambda: NOW)

    assert await trainer.has_access(user)


# --- an extra payment whose refund fails, and two payments saved at once ------------------


class FailingRefunds(PaymentRecorder):
    async def make_request(self, bot: Bot, method: Any, timeout: int | None = None) -> Any:  # noqa: ASYNC109
        if isinstance(method, RefundStarPayment):
            self.requests.append(method)
            raise TelegramBadRequest(method=method, message="Bad Request: try later")
        return await super().make_request(bot, method, timeout)


async def test_failed_refund_of_an_extra_payment_is_not_reported_as_done(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    dispatcher, _, _ = await start(session_factory, **PRESALE)
    recorder = FailingRefunds()
    bot = Bot("123456:TEST", session=recorder)
    await dispatcher.feed_update(bot, successful_payment(1, charge_id="charge-1"))

    await dispatcher.feed_update(bot, successful_payment(2, charge_id="charge-2"))

    texts = [m.text for m in recorder.sent(SendMessage)]
    assert T.t("ru", "payment_duplicate") not in texts
    assert T.t("ru", "payment_extra_refund_failed") in texts
    assert any("/refund charge-2" in text for text in texts)  # the admin is told what to do
    second = (await all_purchases(session_factory))[1]
    assert second.status == PurchaseStatus.PAID  # kept, so the admin can refund it


async def test_of_two_payments_saved_at_once_only_the_later_is_extra(session: AsyncSession) -> None:
    user = await OnboardingService(session).accept_consent(
        TG_ID, language="ru", payload=StartPayload(source="test")
    )
    payments = PaymentService(session, make_settings(**PRESALE), clock=lambda: NOW)
    await payments.accept_terms(user)
    first = (await payments.record_payment(TG_ID, "charge-1", PAYLOAD, 500)).purchase
    # The second one is saved before the first checked for others (two workers at once).
    second = (await payments.record_payment(TG_ID, "charge-2", PAYLOAD, 500)).purchase

    assert not await payments._other_active_purchase(user, first)
    assert await payments._other_active_purchase(user, second)
