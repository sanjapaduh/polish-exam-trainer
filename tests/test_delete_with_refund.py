"""/delete_me with a refundable purchase: refund first, delete only after the refund worked."""

from datetime import timedelta
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import RefundStarPayment, SendMessage, TelegramMethod
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.payments import PaymentService, SaleMode, build_payload
from tests.factories import make_settings
from tests.test_delete_me_handler import button
from tests.test_payment_handlers import (
    ADMIN_ID,
    NOW,
    TG_ID,
    PaymentRecorder,
    T,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
    successful_payment,
)


class FailingRefunds(PaymentRecorder):
    def __init__(self, message: str = "Bad Request: PAYMENT_REFUND_FAILED") -> None:
        super().__init__()
        self.message = message

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109  (signature required by aiogram)
    ) -> Any:
        if isinstance(method, RefundStarPayment):
            self.requests.append(method)
            raise TelegramBadRequest(method=method, message=self.message)
        return await super().make_request(bot, method, timeout)


async def counts(factory: async_sessionmaker[AsyncSession]) -> tuple[int, Purchase]:
    async with factory() as session:
        users = int((await session.execute(select(func.count()).select_from(User))).scalar_one())
        purchase = (await session.execute(select(Purchase))).scalar_one()
    return users, purchase


async def test_delete_anyway_refunds_first_then_deletes(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory, presale_enabled=True)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/delete_me"))
    await dispatcher.feed_update(bot, button(3, confirm=True))

    [refund] = recorder.sent(RefundStarPayment)
    assert (refund.user_id, refund.telegram_payment_charge_id) == (TG_ID, "charge-1")
    users, purchase = await counts(session_factory)
    assert users == 0
    assert purchase.status == PurchaseStatus.REFUNDED
    assert purchase.refund_reason == "delete_me"
    assert purchase.user_id is None


async def test_failed_refund_keeps_the_profile_and_alerts_the_admin(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, _, _ = await start(session_factory, presale_enabled=True)
    failing = FailingRefunds()
    bot = Bot("123456:TEST", session=failing)
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/delete_me"))
    await dispatcher.feed_update(bot, button(3, confirm=True))

    users, purchase = await counts(session_factory)
    assert users == 1
    assert purchase.status == PurchaseStatus.PAID
    to_admin = [m for m in failing.sent(SendMessage) if m.chat_id == ADMIN_ID]
    assert len(to_admin) == 1
    assert "charge-1" in to_admin[0].text
    assert failing.texts()[-1] == T.t("ru", "delete_refund_failed")


async def test_already_refunded_answer_counts_as_success(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, _, _ = await start(session_factory, presale_enabled=True)
    bot = Bot("123456:TEST", session=FailingRefunds("Bad Request: CHARGE_ALREADY_REFUNDED"))
    await dispatcher.feed_update(bot, successful_payment(1))

    await dispatcher.feed_update(bot, command(2, "/delete_me"))
    await dispatcher.feed_update(bot, button(3, confirm=True))

    users, purchase = await counts(session_factory)
    assert users == 0
    assert purchase.status == PurchaseStatus.REFUNDED


async def test_no_refund_after_the_window_profile_is_deleted(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    async with session_factory() as session:
        user = await OnboardingService(session).accept_consent(
            TG_ID, language="ru", payload=StartPayload()
        )
        await PaymentService(
            session, make_settings(sales_enabled=True, trainer_enabled=True), clock=lambda: NOW
        ).record_payment(TG_ID, "charge-1", build_payload(SaleMode.SALE, "2027-11"), 500)
        assert user.id is not None
    later = NOW + timedelta(days=60)  # refund window over, access still active until November
    recorder = PaymentRecorder()
    bot = Bot("123456:TEST", session=recorder)
    dispatcher = build_dispatcher(
        make_settings(admin_ids=[ADMIN_ID]), MemoryStorage(), session_factory, clock=lambda: later
    )

    await dispatcher.feed_update(bot, command(1, "/delete_me"))
    await dispatcher.feed_update(bot, button(2, confirm=True))

    assert recorder.sent(RefundStarPayment) == []
    users, purchase = await counts(session_factory)
    assert users == 0
    assert purchase.status == PurchaseStatus.PAID
