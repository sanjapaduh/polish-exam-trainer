"""Refund errors: 'already refunded' is success; failures are retried and reported."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import RefundStarPayment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.admin_alerts import run_daily_payment_tasks
from polish_exam_trainer.bot.handlers.payments import telegram_refunder
from polish_exam_trainer.db.models import Purchase, PurchaseStatus
from polish_exam_trainer.domain.payment_rules import B1_SESSIONS_2027
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.payments import (
    PaymentService,
    RefundFailed,
    SaleMode,
    build_payload,
)
from tests.factories import FakeClock, make_settings, make_user
from tests.test_payment_tasks import session_factory  # noqa: F401  (pytest fixture)

BEFORE_START = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
AT_START = datetime(2027, 2, 1, 8, 0, tzinfo=UTC)
ADMIN = 9999


def bad_request(message: str) -> TelegramBadRequest:
    method = RefundStarPayment(user_id=1, telegram_payment_charge_id="x")
    return TelegramBadRequest(method=method, message=message)


class RefundBot:
    """Fails refunds for the given charge ids; records everything else."""

    def __init__(self, failing: set[str] | None = None, error: Exception | None = None) -> None:
        self.failing = failing or set()
        self.error = error or bad_request("Bad Request: PAYMENT_REFUND_FAILED")
        self.refunds: list[tuple[int, str]] = []
        self.messages: list[tuple[int, str]] = []

    async def refund_star_payment(self, user_id: int, telegram_payment_charge_id: str) -> bool:
        if telegram_payment_charge_id in self.failing:
            raise self.error
        self.refunds.append((user_id, telegram_payment_charge_id))
        return True

    async def send_message(self, chat_id: int, text: str, **_: Any) -> None:
        self.messages.append((chat_id, text))


async def test_already_refunded_is_success() -> None:
    bot = RefundBot({"c"}, bad_request("Bad Request: CHARGE_ALREADY_REFUNDED"))

    await telegram_refunder(bot)(1, "c")  # type: ignore[arg-type]  # does not raise


@pytest.mark.parametrize(
    "error",
    [
        bad_request("Bad Request: PAYMENT_REFUND_FAILED"),
        TelegramNetworkError(
            method=RefundStarPayment(user_id=1, telegram_payment_charge_id="c"), message="timeout"
        ),
    ],
)
async def test_other_errors_are_refund_failures(error: Exception) -> None:
    with pytest.raises(RefundFailed):
        await telegram_refunder(RefundBot({"c"}, error))(1, "c")  # type: ignore[arg-type]


async def two_presale_purchases(session: AsyncSession) -> PaymentService:
    clock = FakeClock(BEFORE_START)
    payments = PaymentService(session, make_settings(presale_enabled=True), clock=clock)
    for telegram_id, charge in ((1001, "a"), (1002, "b")):
        user = await make_user(session, telegram_id)
        await payments.record_payment(
            user.telegram_id, charge, build_payload(SaleMode.PRESALE, "2027-03"), 500
        )
    clock.now = AT_START
    return payments


async def test_one_failure_does_not_stop_the_other_refunds(session: AsyncSession) -> None:
    payments = await two_presale_purchases(session)
    bot = RefundBot({"a"})

    refunded = await payments.auto_refund_presale(telegram_refunder(bot))  # type: ignore[arg-type]

    assert refunded == 1
    assert bot.refunds == [(1002, "b")]
    assert [p.telegram_payment_charge_id for p in payments.failed_refunds] == ["a"]
    statuses = dict(
        (await session.execute(select(Purchase.telegram_payment_charge_id, Purchase.status))).all()
    )
    assert statuses == {"a": PurchaseStatus.PAID, "b": PurchaseStatus.REFUNDED}


async def test_daily_task_reports_failures_and_retries_next_time(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    async with session_factory() as session:
        await two_presale_purchases(session)
    fresh = B1_SESSIONS_2027.model_copy(update={"verified_at": date(2027, 1, 25)})
    settings = make_settings(admin_ids=[ADMIN], presale_enabled=True, exam_schedule=fresh)
    first_day = RefundBot({"a"})

    await run_daily_payment_tasks(
        first_day,  # type: ignore[arg-type]
        session_factory,
        settings,
        Translator(),
        clock=lambda: AT_START,
    )

    assert first_day.refunds == [(1002, "b")]
    failure_alerts = [text for _, text in first_day.messages if "a" in text.split()]
    assert failure_alerts, first_day.messages

    next_day = RefundBot()
    await run_daily_payment_tasks(
        next_day,  # type: ignore[arg-type]
        session_factory,
        settings,
        Translator(),
        clock=lambda: AT_START,
    )

    assert next_day.refunds == [(1001, "a")]
