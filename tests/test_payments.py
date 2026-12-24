"""PaymentService: offer, pre-checkout, idempotent payments, refunds, auto refund, transfer."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, Purchase, PurchaseStatus, User
from polish_exam_trainer.domain.payment_rules import B1_SESSIONS_2027, access_until, find_session
from polish_exam_trainer.services.access import AccessService
from polish_exam_trainer.services.account import AccountService
from polish_exam_trainer.services.payments import (
    PaymentService,
    PreCheckoutError,
    RefundFailed,
    RefundStatus,
    SaleMode,
    build_payload,
)
from tests.factories import FakeClock, make_settings, make_user

BEFORE_START = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
START = datetime(2027, 1, 31, 23, 0, tzinfo=UTC)  # 1 February 00:00 in Warsaw
PRESALE: dict[str, Any] = {"presale_enabled": True}


class FakeRefunder:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[int, str]] = []
        self.fail = fail

    async def __call__(self, telegram_user_id: int, charge_id: str) -> None:
        if self.fail:
            raise RefundFailed("telegram error")
        self.calls.append((telegram_user_id, charge_id))


def service(session: AsyncSession, clock: FakeClock, **settings: Any) -> PaymentService:
    return PaymentService(session, make_settings(**settings), clock=clock)


async def buyer(session: AsyncSession, telegram_id: int = 1001, *, terms: bool = True) -> User:
    user = await make_user(session, telegram_id)
    if terms:
        await PaymentService(session, make_settings(), clock=FakeClock()).accept_terms(user)
    return user


async def pay(
    payments: PaymentService,
    user: User,
    charge_id: str = "charge-1",
    session_code: str = "2027-03",
    mode: SaleMode = SaleMode.PRESALE,
) -> Purchase:
    result = await payments.record_payment(
        user.telegram_id, charge_id, build_payload(mode, session_code), 500
    )
    return result.purchase


async def count(session: AsyncSession, model: type[Any]) -> int:
    return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def events(session: AsyncSession, name: str) -> list[Event]:
    return list((await session.execute(select(Event).where(Event.name == name))).scalars())


# --- offer ------------------------------------------------------------------------


async def test_nothing_is_sold_with_all_flags_off(session: AsyncSession) -> None:
    user = await buyer(session)

    offer = await service(session, FakeClock(BEFORE_START)).offer(user)

    assert offer.mode == SaleMode.NONE
    assert len(await events(session, "paywall_viewed")) == 1


async def test_presale_offer(session: AsyncSession) -> None:
    user = await buyer(session)

    offer = await service(session, FakeClock(BEFORE_START), **PRESALE).offer(user)

    assert offer.mode == SaleMode.PRESALE
    assert offer.price_stars == 500
    assert offer.start_date.isoformat() == "2027-02-01"
    assert offer.slots_left == 20
    assert [s.code for s in offer.sessions] == [s.code for s in B1_SESSIONS_2027.sessions]


async def test_regular_sale_needs_the_trainer(session: AsyncSession) -> None:
    user = await buyer(session)

    offer = await service(
        session, FakeClock(BEFORE_START), sales_enabled=True, trainer_enabled=True
    ).offer(user)

    assert offer.mode == SaleMode.SALE
    assert offer.slots_left is None


async def test_terms_acceptance_is_stored_with_version(session: AsyncSession) -> None:
    user = await buyer(session, terms=False)

    await service(session, FakeClock()).accept_terms(user)

    assert user.terms_accepted_at is not None
    assert user.terms_version == make_settings().terms_version


# --- pre-checkout -----------------------------------------------------------------------


async def test_pre_checkout_accepts_a_valid_presale_payment(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)

    error = await payments.check_pre_checkout(
        user.telegram_id, build_payload(SaleMode.PRESALE, "2027-03"), "XTR", 500
    )

    assert error is None


@pytest.mark.parametrize(
    ("settings", "payload", "currency", "amount", "expected"),
    [
        ({}, "presale:2027-03", "XTR", 500, PreCheckoutError.NOT_ON_SALE),
        (PRESALE, "presale:2027-03", "XTR", 499, PreCheckoutError.WRONG_PRICE),
        (PRESALE, "presale:2027-03", "EUR", 500, PreCheckoutError.WRONG_PRICE),
        (PRESALE, "presale:2030-01", "XTR", 500, PreCheckoutError.SESSION_UNAVAILABLE),
        (PRESALE, "garbage", "XTR", 500, PreCheckoutError.BAD_PAYLOAD),
        (PRESALE, "sale:2027-03", "XTR", 500, PreCheckoutError.NOT_ON_SALE),
    ],
)
async def test_pre_checkout_rejects(
    session: AsyncSession,
    settings: dict[str, Any],
    payload: str,
    currency: str,
    amount: int,
    expected: PreCheckoutError,
) -> None:
    user = await buyer(session)

    error = await service(session, FakeClock(BEFORE_START), **settings).check_pre_checkout(
        user.telegram_id, payload, currency, amount
    )

    assert error == expected


async def test_pre_checkout_needs_accepted_terms(session: AsyncSession) -> None:
    user = await buyer(session, terms=False)

    error = await service(session, FakeClock(BEFORE_START), **PRESALE).check_pre_checkout(
        user.telegram_id, build_payload(SaleMode.PRESALE, "2027-03"), "XTR", 500
    )

    assert error == PreCheckoutError.TERMS_NOT_ACCEPTED


async def test_pre_checkout_rejects_an_unknown_user(session: AsyncSession) -> None:
    error = await service(session, FakeClock(BEFORE_START), **PRESALE).check_pre_checkout(
        999, build_payload(SaleMode.PRESALE, "2027-03"), "XTR", 500
    )

    assert error == PreCheckoutError.UNKNOWN_USER


async def test_pre_checkout_rejects_a_session_closer_than_14_days(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(datetime(2027, 2, 25, 12, 0, tzinfo=UTC))

    error = await service(session, clock, **PRESALE).check_pre_checkout(
        user.telegram_id, build_payload(SaleMode.PRESALE, "2027-03"), "XTR", 500
    )

    assert error == PreCheckoutError.SESSION_UNAVAILABLE


async def test_presale_stops_after_20_purchases(session: AsyncSession) -> None:
    payments = service(session, FakeClock(BEFORE_START), presale_enabled=True, presale_limit=2)
    for n in range(2):
        await pay(payments, await buyer(session, 2000 + n), charge_id=f"c{n}")
    late = await buyer(session, 3000)

    error = await payments.check_pre_checkout(
        late.telegram_id, build_payload(SaleMode.PRESALE, "2027-03"), "XTR", 500
    )

    assert error == PreCheckoutError.PRESALE_FULL
    assert (await payments.offer(late)).slots_left == 0


async def test_refunded_purchases_free_a_presale_slot(session: AsyncSession) -> None:
    payments = service(session, FakeClock(BEFORE_START), presale_enabled=True, presale_limit=1)
    first = await buyer(session, 2000)
    await pay(payments, first, charge_id="c0")
    await payments.request_refund(first, FakeRefunder())

    assert (await payments.offer(first)).slots_left == 1


# --- successful payment -----------------------------------------------------------------


async def test_successful_payment_creates_a_purchase(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)

    result = await payments.record_payment(
        user.telegram_id, "charge-1", build_payload(SaleMode.PRESALE, "2027-03"), 500
    )

    purchase = result.purchase
    assert result.created is True
    assert result.over_limit is False
    assert purchase.telegram_payment_charge_id == "charge-1"
    assert purchase.telegram_user_id == user.telegram_id
    assert purchase.user_id == user.id
    assert purchase.amount_stars == 500
    assert purchase.is_presale is True
    assert purchase.status == PurchaseStatus.PAID
    march = find_session(B1_SESSIONS_2027, "2027-03")
    assert march is not None
    assert purchase.session_code == "2027-03"
    assert purchase.access_until == access_until(march)
    [event] = await events(session, "purchase_completed")
    assert (event.user_id, event.source) == (user.id, "facebook_01")


async def test_repeated_successful_payment_is_ignored(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    payload = build_payload(SaleMode.PRESALE, "2027-03")

    first = await payments.record_payment(user.telegram_id, "charge-1", payload, 500)
    second = await payments.record_payment(user.telegram_id, "charge-1", payload, 500)

    assert second.created is False
    assert second.purchase.id == first.purchase.id
    assert await count(session, Purchase) == 1
    assert len(await events(session, "purchase_completed")) == 1


async def test_payment_beyond_the_presale_limit_is_flagged(session: AsyncSession) -> None:
    payments = service(session, FakeClock(BEFORE_START), presale_enabled=True, presale_limit=1)
    await pay(payments, await buyer(session, 2000), charge_id="c0")

    result = await payments.record_payment(
        (await buyer(session, 2001)).telegram_id,
        "c1",
        build_payload(SaleMode.PRESALE, "2027-03"),
        500,
    )

    assert result.over_limit is True


async def test_active_purchase_opens_the_detailed_review(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    access = AccessService(session, make_settings(), clock=FakeClock(BEFORE_START))
    assert await access.has_detailed_review(user) is False

    await pay(payments, user)

    assert await access.has_detailed_review(user) is True


async def test_access_ends_after_the_session(session: AsyncSession) -> None:
    user = await buyer(session)
    await pay(service(session, FakeClock(BEFORE_START), **PRESALE), user)
    after = FakeClock(datetime(2027, 3, 7, 23, 0, tzinfo=UTC))  # 8 March 00:00 in Warsaw

    assert await service(session, after).active_purchase(user) is None


# --- refunds ------------------------------------------------------------------------------


async def test_refund_on_request_before_the_start(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    purchase = await pay(payments, user)
    refunder = FakeRefunder()

    status = await payments.request_refund(user, refunder)

    assert status == RefundStatus.REFUNDED
    assert refunder.calls == [(user.telegram_id, "charge-1")]
    assert purchase.status == PurchaseStatus.REFUNDED
    assert purchase.refunded_at is not None
    assert purchase.refund_reason == "user"
    access = AccessService(session, make_settings(), clock=FakeClock(BEFORE_START))
    assert await access.has_detailed_review(user) is False


async def test_refund_on_request_within_14_days_after_the_start(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    await pay(payments, user)

    clock.now = START + timedelta(days=13, hours=23)

    assert await payments.request_refund(user, FakeRefunder()) == RefundStatus.REFUNDED


async def test_no_refund_on_request_after_the_window(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    purchase = await pay(payments, user)
    refunder = FakeRefunder()

    clock.now = START + timedelta(days=14, seconds=1)

    assert await payments.request_refund(user, refunder) == RefundStatus.NOT_ALLOWED
    assert refunder.calls == []
    assert purchase.status == PurchaseStatus.PAID


async def test_refund_twice_calls_telegram_once(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    await pay(payments, user)
    refunder = FakeRefunder()

    await payments.request_refund(user, refunder)
    second = await payments.request_refund(user, refunder)

    assert second == RefundStatus.NOT_FOUND
    assert len(refunder.calls) == 1


async def test_failed_refund_keeps_the_purchase_paid(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    purchase = await pay(payments, user)

    assert await payments.request_refund(user, FakeRefunder(fail=True)) == RefundStatus.FAILED
    assert purchase.status == PurchaseStatus.PAID


async def test_admin_refund_by_charge_id_ignores_the_window(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    purchase = await pay(payments, user)
    clock.now = START + timedelta(days=60)
    refunder = FakeRefunder()

    assert await payments.refund_by_charge_id("charge-1", refunder) == RefundStatus.REFUNDED
    assert purchase.refund_reason == "admin"
    assert await payments.refund_by_charge_id("charge-1", refunder) == (
        RefundStatus.ALREADY_REFUNDED
    )
    assert await payments.refund_by_charge_id("nope", refunder) == RefundStatus.NOT_FOUND
    assert len(refunder.calls) == 1


async def test_refund_made_outside_the_bot_is_recorded(session: AsyncSession) -> None:
    user = await buyer(session)
    payments = service(session, FakeClock(BEFORE_START), **PRESALE)
    purchase = await pay(payments, user)

    assert await payments.mark_refunded("charge-1") is True
    assert await payments.mark_refunded("charge-1") is False

    assert purchase.status == PurchaseStatus.REFUNDED
    assert purchase.refund_reason == "telegram"


# --- automatic presale refund ----------------------------------------------------------------


async def test_no_auto_refund_before_the_start(session: AsyncSession) -> None:
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    await pay(payments, await buyer(session))
    refunder = FakeRefunder()

    assert await payments.auto_refund_presale(refunder) == 0
    assert refunder.calls == []


async def test_auto_refund_everyone_if_the_trainer_is_not_on_at_the_start(
    session: AsyncSession,
) -> None:
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    alice = await buyer(session, 1001)
    bob = await buyer(session, 1002)
    first = await pay(payments, alice, charge_id="a")
    second = await pay(payments, bob, charge_id="b")
    refunder = FakeRefunder()

    clock.now = START
    refunded = await payments.auto_refund_presale(refunder)
    again = await payments.auto_refund_presale(refunder)

    assert (refunded, again) == (2, 0)
    assert sorted(refunder.calls) == [(1001, "a"), (1002, "b")]
    assert {first.refund_reason, second.refund_reason} == {"auto_presale"}


async def test_failed_auto_refund_is_retried_next_time(session: AsyncSession) -> None:
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    await pay(payments, await buyer(session))
    clock.now = START

    assert await payments.auto_refund_presale(FakeRefunder(fail=True)) == 0
    assert await payments.auto_refund_presale(FakeRefunder()) == 1


async def test_no_auto_refund_when_the_trainer_is_on(session: AsyncSession) -> None:
    clock = FakeClock(BEFORE_START)
    await pay(service(session, clock, **PRESALE), await buyer(session))
    clock.now = START
    refunder = FakeRefunder()

    payments = service(session, clock, trainer_enabled=True)

    assert await payments.auto_refund_presale(refunder) == 0
    assert refunder.calls == []


# --- free transfer ----------------------------------------------------------------------------


async def test_one_free_transfer_to_the_next_session(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    purchase = await pay(payments, user, session_code="2027-03")
    clock.now = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)  # missed the March session

    moved = await payments.transfer_session(user)

    april = find_session(B1_SESSIONS_2027, "2027-04")
    assert april is not None
    assert moved == april
    assert purchase.session_code == "2027-04"
    assert purchase.access_until == access_until(april)
    assert await payments.transfer_session(user) is None  # only once


async def test_transfer_is_impossible_after_the_next_session_started(
    session: AsyncSession,
) -> None:
    user = await buyer(session)
    clock = FakeClock(BEFORE_START)
    payments = service(session, clock, **PRESALE)
    await pay(payments, user, session_code="2027-03")
    clock.now = datetime(2027, 4, 24, 12, 0, tzinfo=UTC)

    assert await payments.transfer_session(user) is None


async def test_no_transfer_from_the_last_session(session: AsyncSession) -> None:
    user = await buyer(session)
    clock = FakeClock(datetime(2027, 10, 1, 12, 0, tzinfo=UTC))
    payments = service(session, clock, sales_enabled=True, trainer_enabled=True)
    await pay(payments, user, session_code="2027-11", mode=SaleMode.SALE)

    assert await payments.transfer_session(user) is None


# --- /delete_me with a purchase ----------------------------------------------------------------


async def test_deleting_the_user_keeps_an_unlinked_purchase(session: AsyncSession) -> None:
    user = await buyer(session)
    await pay(service(session, FakeClock(BEFORE_START), **PRESALE), user)

    await AccountService(session).delete_user(user.telegram_id)

    purchase = (await session.execute(select(Purchase))).scalar_one()
    assert purchase.user_id is None
    assert purchase.telegram_user_id == 1001
    assert purchase.telegram_payment_charge_id == "charge-1"
    assert await count(session, User) == 0
