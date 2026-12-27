"""Paid access with Telegram Stars: offer, pre-checkout, payment, refunds, session transfer.

Telegram flow: sendInvoice (XTR) -> pre_checkout_query (answer within 10 s) ->
successful_payment (only now access opens). Refunds go through refundStarPayment, which needs
the buyer's Telegram ID and telegram_payment_charge_id; the bot passes a `Refunder` for that,
so this module never talks to Telegram and is easy to test.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings, backups_fresh_for_sales
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.db.repositories import EventRepository, UserRepository
from polish_exam_trainer.domain.payment_rules import (
    ExamSession,
    access_until,
    find_session,
    next_session,
    refund_deadline,
    sessions_on_sale,
    warsaw_start_of,
    warsaw_today,
)

PRODUCT = "b1_access"
CURRENCY = "XTR"

Clock = Callable[[], datetime]


class RefundFailed(Exception):
    """Telegram did not confirm the refund; the purchase stays paid and can be retried."""


# Called with (telegram_user_id, telegram_payment_charge_id); raises RefundFailed.
Refunder = Callable[[int, str], Awaitable[None]]


class SaleMode(StrEnum):
    NONE = "none"
    PRESALE = "presale"
    SALE = "sale"


class PreCheckoutError(StrEnum):
    NOT_ON_SALE = "not_on_sale"
    SALES_PAUSED = "sales_paused"  # no fresh backup copies: new sales wait
    WRONG_PRICE = "wrong_price"
    TERMS_NOT_ACCEPTED = "terms_not_accepted"
    SESSION_UNAVAILABLE = "session_unavailable"
    PRESALE_FULL = "presale_full"
    UNKNOWN_USER = "unknown_user"
    BAD_PAYLOAD = "bad_payload"
    ALREADY_PAID = "already_paid"  # the person already has active access


class RefundStatus(StrEnum):
    REFUNDED = "refunded"
    NOT_ALLOWED = "not_allowed"  # the refund window is over
    ALREADY_REFUNDED = "already_refunded"
    NOT_FOUND = "not_found"
    FAILED = "failed"


@dataclass(frozen=True)
class Offer:
    mode: SaleMode
    price_stars: int
    sessions: list[ExamSession]
    start_date: date
    slots_left: int | None  # only for presale


@dataclass(frozen=True)
class PaymentResult:
    purchase: Purchase
    created: bool  # False: the same payment arrived again
    over_limit: bool  # a presale payment beyond the limit (two people paid at once)
    # The person already had active access (two invoices paid at once): refund this one.
    duplicate: bool = False


def build_payload(mode: SaleMode, session_code: str) -> str:
    return f"{mode.value}:{session_code}"


def parse_payload(payload: str) -> tuple[SaleMode, str] | None:
    mode, _, code = payload.partition(":")
    if mode not in (SaleMode.PRESALE, SaleMode.SALE) or not code:
        return None
    return SaleMode(mode), code


class PaymentService:
    def __init__(self, session: AsyncSession, settings: Settings, *, clock: Clock = utcnow) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._users = UserRepository(session)
        self._events = EventRepository(session)
        # Purchases the last auto_refund_presale() could not refund; the caller alerts admins.
        self.failed_refunds: list[Purchase] = []

    # --- what is on sale ------------------------------------------------------------

    def mode(self) -> SaleMode:
        """What is on sale right now. Without fresh backup copies nothing is."""
        configured = self._configured_mode()
        if configured != SaleMode.NONE and self.sales_paused():
            return SaleMode.NONE
        return configured

    def sales_paused(self) -> bool:
        """New sales wait until fresh copies exist on the owner's computer and externally."""
        return not backups_fresh_for_sales(self._settings, self._clock())

    def _configured_mode(self) -> SaleMode:
        settings = self._settings
        if settings.sales_enabled and settings.trainer_enabled:
            return SaleMode.SALE
        if settings.presale_enabled and not settings.trainer_enabled:
            return SaleMode.PRESALE
        return SaleMode.NONE

    def sessions_on_sale(self) -> list[ExamSession]:
        today = warsaw_today(self._clock())
        return sessions_on_sale(
            self._settings.exam_schedule, today, min_days=self._settings.min_days_before_session
        )

    async def offer(self, user: User) -> Offer:
        """What the paywall shows. Records `paywall_viewed`."""
        await self._events.add("paywall_viewed", user_id=user.id, source=user.source)
        await self._session.commit()
        mode = self.mode()
        slots = None
        if mode == SaleMode.PRESALE:
            slots = max(0, self._settings.presale_limit - await self._active_presale_count())
        return Offer(
            mode=mode,
            price_stars=self._settings.price_stars,
            sessions=self.sessions_on_sale() if mode != SaleMode.NONE else [],
            start_date=self._settings.presale_start_date,
            slots_left=slots,
        )

    async def accept_terms(self, user: User) -> None:
        user.terms_accepted_at = self._clock()
        user.terms_version = self._settings.terms_version
        await self._session.commit()

    def has_accepted_terms(self, user: User) -> bool:
        return (
            user.terms_accepted_at is not None
            and user.terms_version == self._settings.terms_version
        )

    # --- payment ----------------------------------------------------------------------

    async def check_pre_checkout(
        self, telegram_user_id: int, payload: str, currency: str, total_amount: int
    ) -> PreCheckoutError | None:
        """None if the payment may go ahead. Must be fast: Telegram waits only 10 seconds."""
        parsed = parse_payload(payload)
        if parsed is None:
            return PreCheckoutError.BAD_PAYLOAD
        mode, session_code = parsed
        if mode == self._configured_mode() and self.sales_paused():
            return PreCheckoutError.SALES_PAUSED
        if mode != self.mode():
            return PreCheckoutError.NOT_ON_SALE
        if currency != CURRENCY or total_amount != self._settings.price_stars:
            return PreCheckoutError.WRONG_PRICE
        user = await self._users.get_by_telegram_id(telegram_user_id)
        if user is None or user.data_consent_at is None:
            return PreCheckoutError.UNKNOWN_USER
        if not self.has_accepted_terms(user):
            return PreCheckoutError.TERMS_NOT_ACCEPTED
        if await self.active_purchase(user) is not None:
            return PreCheckoutError.ALREADY_PAID
        if session_code not in {s.code for s in self.sessions_on_sale()}:
            return PreCheckoutError.SESSION_UNAVAILABLE
        presale_full = await self._active_presale_count() >= self._settings.presale_limit
        if mode == SaleMode.PRESALE and presale_full:
            return PreCheckoutError.PRESALE_FULL
        return None

    async def record_payment(
        self, telegram_user_id: int, charge_id: str, payload: str, total_amount: int
    ) -> PaymentResult:
        """Handle successful_payment. The same charge id twice creates only one purchase."""
        existing = await self._purchase_by_charge(charge_id)
        if existing is not None:
            return PaymentResult(existing, created=False, over_limit=False)

        parsed = parse_payload(payload)
        mode, session_code = parsed if parsed else (SaleMode.SALE, "")
        exam = find_session(self._settings.exam_schedule, session_code)
        user = await self._users.get_by_telegram_id(telegram_user_id)
        now = self._clock()
        purchase = Purchase(
            user_id=user.id if user else None,
            telegram_user_id=telegram_user_id,
            product=PRODUCT,
            amount_stars=total_amount,
            telegram_payment_charge_id=charge_id,
            invoice_payload=payload,
            is_presale=mode == SaleMode.PRESALE,
            session_code=session_code,
            # Telegram took the money, so access always opens; an unknown session (should not
            # happen after pre-checkout) gets access until now and is refunded by an admin.
            access_until=access_until(exam) if exam else now,
            status=PurchaseStatus.PAID,
            paid_at=now,
        )
        self._session.add(purchase)
        try:
            await self._session.flush()
        except IntegrityError:  # the same payment arrived twice at the same moment
            await self._session.rollback()
            same = await self._purchase_by_charge(charge_id)
            if same is None:
                raise
            return PaymentResult(same, created=False, over_limit=False)

        await self._events.add(
            "purchase_completed",
            user_id=user.id if user else None,
            source=user.source if user else None,
        )
        await self._session.commit()

        if user is not None and await self._other_active_purchase(user, purchase):
            return PaymentResult(purchase, created=True, over_limit=False, duplicate=True)
        over_limit = (
            purchase.is_presale
            and await self._active_presale_count() > self._settings.presale_limit
        )
        return PaymentResult(purchase, created=True, over_limit=over_limit)

    # --- access ---------------------------------------------------------------------

    async def _other_active_purchase(self, user: User, purchase: Purchase) -> bool:
        result = await self._session.execute(
            select(Purchase.id)
            .where(
                Purchase.user_id == user.id,
                # Only an EARLIER purchase makes this one extra: if two payments are saved at
                # the same moment, exactly one of them (the later) is refunded, never both.
                Purchase.id < purchase.id,
                Purchase.status == PurchaseStatus.PAID,
                Purchase.access_until >= self._clock(),
            )
            .limit(1)
        )
        return result.first() is not None

    def presale_waits_for_start(self, purchase: Purchase) -> bool:
        """A presale purchase before the start date while the trainer is still off."""
        return (
            purchase.is_presale
            and not self._settings.trainer_enabled
            and self._clock() < warsaw_start_of(self._settings.presale_start_date)
        )

    async def active_purchase(self, user: User) -> Purchase | None:
        result = await self._session.execute(
            select(Purchase)
            .where(
                Purchase.user_id == user.id,
                Purchase.status == PurchaseStatus.PAID,
                Purchase.access_until >= self._clock(),
            )
            .order_by(Purchase.paid_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    def refund_deadline(self, purchase: Purchase) -> datetime:
        return refund_deadline(
            purchase.paid_at,
            start_date=self._settings.presale_start_date,
            window_days=self._settings.refund_window_days,
        )

    async def refundable_purchase(self, user: User) -> Purchase | None:
        purchase = await self._latest_paid(user)
        if purchase is None or self._clock() > self.refund_deadline(purchase):
            return None
        return purchase

    # --- refunds --------------------------------------------------------------------

    async def request_refund(self, user: User, refunder: Refunder) -> RefundStatus:
        """Refund on the user's request, if the refund window is still open."""
        purchase = await self._latest_paid(user)
        if purchase is None:
            return RefundStatus.NOT_FOUND
        if self._clock() > self.refund_deadline(purchase):
            return RefundStatus.NOT_ALLOWED
        return await self._refund(purchase, refunder, reason="user")

    async def refund_by_charge_id(
        self, charge_id: str, refunder: Refunder, *, reason: str = "admin"
    ) -> RefundStatus:
        """Admin or system refund: no time window."""
        purchase = await self._purchase_by_charge(charge_id)
        if purchase is None:
            return RefundStatus.NOT_FOUND
        if purchase.status == PurchaseStatus.REFUNDED:
            return RefundStatus.ALREADY_REFUNDED
        return await self._refund(purchase, refunder, reason=reason)

    async def refund_before_deletion(self, user: User, refunder: Refunder) -> RefundStatus | None:
        """/delete_me: refund a still-refundable purchase first. None: nothing to refund."""
        purchase = await self.refundable_purchase(user)
        if purchase is None:
            return None
        return await self._refund(purchase, refunder, reason="delete_me")

    async def mark_refunded(self, charge_id: str) -> bool:
        """Telegram reported a refund (refunded_payment). True if this changed anything."""
        purchase = await self._purchase_by_charge(charge_id)
        if purchase is None or purchase.status == PurchaseStatus.REFUNDED:
            return False
        self._set_refunded(purchase, reason="telegram")
        await self._session.commit()
        return True

    async def auto_refund_presale(self, refunder: Refunder) -> int:
        """At the start date, refund every presale buyer if the trainer is still not on.

        Safe to run again: only purchases still in status `paid` are touched.
        """
        if self._settings.trainer_enabled:
            return 0
        if self._clock() < warsaw_start_of(self._settings.presale_start_date):
            return 0
        result = await self._session.execute(
            select(Purchase).where(
                Purchase.is_presale.is_(True), Purchase.status == PurchaseStatus.PAID
            )
        )
        refunded = 0
        self.failed_refunds = []
        # One failure must not stop the others; failed ones stay `paid` and are retried next run.
        for purchase in result.scalars().all():
            status = await self._refund(purchase, refunder, reason="auto_presale")
            if status == RefundStatus.REFUNDED:
                refunded += 1
            else:
                self.failed_refunds.append(purchase)
        return refunded

    async def _refund(self, purchase: Purchase, refunder: Refunder, *, reason: str) -> RefundStatus:
        try:
            await refunder(purchase.telegram_user_id, purchase.telegram_payment_charge_id)
        except RefundFailed:
            return RefundStatus.FAILED
        self._set_refunded(purchase, reason=reason)
        await self._session.commit()
        return RefundStatus.REFUNDED

    def _set_refunded(self, purchase: Purchase, *, reason: str) -> None:
        purchase.status = PurchaseStatus.REFUNDED
        purchase.refunded_at = self._clock()
        purchase.refund_reason = reason

    # --- free transfer to the next session -------------------------------------------

    async def transfer_session(self, user: User) -> ExamSession | None:
        """Move access to the next session once, until that session starts."""
        purchase = await self._latest_paid(user)
        if purchase is None or purchase.transfers_used >= 1:
            return None
        target = next_session(self._settings.exam_schedule, purchase.session_code)
        if target is None or self._clock() >= warsaw_start_of(target.first_day):
            return None
        purchase.session_code = target.code
        purchase.access_until = access_until(target)
        purchase.transfers_used += 1
        await self._session.commit()
        return target

    # --- helpers ----------------------------------------------------------------------

    async def _latest_paid(self, user: User) -> Purchase | None:
        result = await self._session.execute(
            select(Purchase)
            .where(Purchase.user_id == user.id, Purchase.status == PurchaseStatus.PAID)
            .order_by(Purchase.paid_at.desc(), Purchase.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _purchase_by_charge(self, charge_id: str) -> Purchase | None:
        result = await self._session.execute(
            select(Purchase).where(Purchase.telegram_payment_charge_id == charge_id)
        )
        return result.scalar_one_or_none()

    async def _active_presale_count(self) -> int:
        result = await self._session.execute(
            select(func.count()).where(
                Purchase.is_presale.is_(True), Purchase.status == PurchaseStatus.PAID
            )
        )
        return int(result.scalar_one())
