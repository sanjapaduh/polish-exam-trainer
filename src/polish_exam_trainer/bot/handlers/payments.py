"""Telegram Stars in the bot: /buy, /terms, /paysupport, /transfer, invoices, refunds, admin.

Telegram rules followed here (core.telegram.org/bots/payments-stars, Bot Developer Terms):
currency XTR with an empty provider token; answer pre_checkout_query within 10 seconds;
open access only after successful_payment; keep telegram_payment_charge_id for refunds;
support /paysupport and show terms that the user accepts before paying.
"""

import logging
from collections.abc import Callable
from datetime import date, datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import HardestCallback, OfferCallback, WaitlistCallback
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.domain.payment_rules import (
    WARSAW,
    ExamSession,
    access_until,
    find_session,
)
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.payments import (
    CURRENCY,
    PaymentService,
    PreCheckoutError,
    Refunder,
    RefundFailed,
    RefundStatus,
    SaleMode,
    build_payload,
)
from polish_exam_trainer.services.waitlist import HARDEST_CHOICES, WaitlistService

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


class BuyCallback(CallbackData, prefix="buy"):
    session_code: str


class AcceptTermsCallback(CallbackData, prefix="terms"):
    session_code: str


class RefundCallback(CallbackData, prefix="refund"):
    pass


# --- formatting -------------------------------------------------------------------------


def fmt_date(day: date) -> str:
    return day.strftime("%d.%m.%Y")


def fmt_moment(moment: datetime) -> str:
    """A UTC moment shown as a Warsaw date and time."""
    return moment.astimezone(WARSAW).strftime("%d.%m.%Y %H:%M")


def session_label(session: ExamSession) -> str:
    if session.first_day.month == session.last_day.month:
        return f"{session.first_day.day}–{session.last_day.strftime('%d.%m.%Y')}"
    return f"{fmt_date(session.first_day)}–{fmt_date(session.last_day)}"


def telegram_refunder(bot: Bot) -> Refunder:
    async def refund(telegram_user_id: int, charge_id: str) -> None:
        try:
            await bot.refund_star_payment(
                user_id=telegram_user_id, telegram_payment_charge_id=charge_id
            )
        except TelegramBadRequest as error:
            if "ALREADY_REFUNDED" in str(error).upper():
                return  # refunded before (e.g. a retry after a crash): treat as done
            raise RefundFailed(str(error)) from error
        except TelegramAPIError as error:
            raise RefundFailed(str(error)) from error

    return refund


# --- offer and terms ------------------------------------------------------------------------


async def send_offer(
    message: Message,
    user: User,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    language = pick_language(user, None)
    payments = PaymentService(session, settings, clock=clock)
    if await send_existing_access(message, user, settings, translator, payments):
        return
    offer = await payments.offer(user)

    if offer.mode == SaleMode.NONE:
        # Sales are closed: offer the waiting list (a separate consent, asked on the next step).
        joined = user.waitlist_joined_at is not None
        builder = InlineKeyboardBuilder()
        builder.button(
            text=translator.t(language, "waitlist_leave_button" if joined else "waitlist_button"),
            callback_data=WaitlistCallback(action="leave" if joined else "ask"),
        )
        await message.answer(
            translator.t(language, "sale_not_open"), reply_markup=builder.as_markup()
        )
        return
    if offer.slots_left == 0:
        await message.answer(translator.t(language, "presale_full"))
        return
    if not offer.sessions:
        await message.answer(translator.t(language, "no_sessions"))
        return

    key = "presale_offer" if offer.mode == SaleMode.PRESALE else "sale_offer"
    text = translator.t(
        language,
        key,
        start=fmt_date(offer.start_date),
        price=offer.price_stars,
        slots=offer.slots_left,
        days=settings.refund_window_days,
        stars_note=translator.t(language, "stars_not_money"),
    )
    builder = InlineKeyboardBuilder()
    for exam in offer.sessions:
        builder.button(text=session_label(exam), callback_data=BuyCallback(session_code=exam.code))
    builder.adjust(1)
    await message.answer(text, reply_markup=builder.as_markup())


async def send_existing_access(
    message: Message,
    user: User,
    settings: Settings,
    translator: Translator,
    payments: PaymentService,
) -> bool:
    """One active purchase per person: show it instead of selling again. True if shown."""
    purchase = await payments.active_purchase(user)
    if purchase is None:
        return False
    key = "already_presale" if payments.presale_waits_for_start(purchase) else "already_has_access"
    await message.answer(
        translator.t(
            pick_language(user, None),
            key,
            start=fmt_date(settings.presale_start_date),
            until=fmt_moment(purchase.access_until),
        )
    )
    return True


def terms_text(translator: Translator, language: str, settings: Settings) -> str:
    return translator.t(
        language,
        "terms_text",
        price=settings.price_stars,
        start=fmt_date(settings.presale_start_date),
        days=settings.refund_window_days,
        stars_note=translator.t(language, "stars_not_money"),
    )


async def send_invoice(
    message: Message,
    user: User,
    session_code: str,
    settings: Settings,
    translator: Translator,
    payments: PaymentService,
) -> None:
    language = pick_language(user, None)
    if await send_existing_access(message, user, settings, translator, payments):
        return  # an old offer message: do not take a second payment
    exam = find_session(settings.exam_schedule, session_code)
    if exam is None or session_code not in {s.code for s in payments.sessions_on_sale()}:
        await message.answer(translator.t(language, "no_sessions"))
        return
    await message.answer_invoice(
        title=translator.t(language, "invoice_title"),
        description=translator.t(
            language,
            "invoice_description",
            until=fmt_moment(access_until(exam)),
            start=fmt_date(settings.presale_start_date),
        ),
        payload=build_payload(payments.mode(), session_code),
        currency=CURRENCY,
        prices=[
            LabeledPrice(label=translator.t(language, "invoice_title"), amount=settings.price_stars)
        ],
        provider_token="",
    )


async def handle_buy_command(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    await send_offer(message, user, session, settings, translator, clock)


async def handle_offer_button(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is not None and isinstance(callback.message, Message):
        await send_offer(callback.message, user, session, settings, translator, clock)


async def handle_session_choice(
    callback: CallbackQuery,
    callback_data: BuyCallback,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    """The buyer picked a session: ask to accept the terms first, then send the invoice."""
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is None or not isinstance(callback.message, Message):
        return
    payments = PaymentService(session, settings, clock=clock)
    language = pick_language(user, None)
    if payments.has_accepted_terms(user):
        await send_invoice(
            callback.message, user, callback_data.session_code, settings, translator, payments
        )
        return
    builder = InlineKeyboardBuilder()
    builder.button(
        text=translator.t(language, "terms_accept_button"),
        callback_data=AcceptTermsCallback(session_code=callback_data.session_code),
    )
    await callback.message.answer(
        translator.t(language, "terms_confirm"), reply_markup=builder.as_markup()
    )


async def handle_accept_terms(
    callback: CallbackQuery,
    callback_data: AcceptTermsCallback,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is None or not isinstance(callback.message, Message):
        return
    payments = PaymentService(session, settings, clock=clock)
    await payments.accept_terms(user)
    await callback.message.edit_reply_markup(reply_markup=None)
    await send_invoice(
        callback.message, user, callback_data.session_code, settings, translator, payments
    )


async def handle_terms(
    message: Message, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    await message.answer(terms_text(translator, language, settings))


# --- payment updates ---------------------------------------------------------------------


async def handle_pre_checkout(
    query: PreCheckoutQuery,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    """Telegram waits at most 10 seconds for this answer: only quick database checks here."""
    payments = PaymentService(session, settings, clock=clock)
    error = await payments.check_pre_checkout(
        query.from_user.id, query.invoice_payload, query.currency, query.total_amount
    )
    if error is None:
        await query.answer(ok=True)
        return
    user = await registered_user(session, query.from_user.id)
    language = pick_language(user, query.from_user)
    keys = {
        PreCheckoutError.PRESALE_FULL: "presale_full",
        PreCheckoutError.SALES_PAUSED: "sales_paused",
        PreCheckoutError.ALREADY_PAID: "precheckout_already_paid",
    }
    key = keys.get(error, "precheckout_failed")
    await query.answer(ok=False, error_message=translator.t(language, key))


async def handle_successful_payment(
    message: Message,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    paid = message.successful_payment
    if paid is None or message.from_user is None:
        return
    payments = PaymentService(session, settings, clock=clock)
    result = await payments.record_payment(
        message.from_user.id,
        paid.telegram_payment_charge_id,
        paid.invoice_payload,
        paid.total_amount,
    )
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    if not result.created:
        return  # the same payment again: already handled

    if result.duplicate or result.over_limit:
        reason = "duplicate" if result.duplicate else "over_limit"
        done_key = "payment_duplicate" if result.duplicate else "payment_over_limit"
        await refund_extra_payment(
            message,
            bot,
            payments,
            settings,
            translator,
            language,
            paid.telegram_payment_charge_id,
            reason,
            done_key,
        )
        return

    purchase = result.purchase
    key = "payment_done_presale" if purchase.is_presale else "payment_done"
    await message.answer(
        translator.t(
            language,
            key,
            until=fmt_moment(purchase.access_until),
            start=fmt_date(settings.presale_start_date),
        )
    )


async def refund_extra_payment(
    message: Message,
    bot: Bot,
    payments: PaymentService,
    settings: Settings,
    translator: Translator,
    language: str,
    charge_id: str,
    reason: str,
    done_key: str,
) -> None:
    """Refund a payment that should not have gone through; say so only if it really worked."""
    status = await payments.refund_by_charge_id(charge_id, telegram_refunder(bot), reason=reason)
    if status in (RefundStatus.REFUNDED, RefundStatus.ALREADY_REFUNDED):
        await message.answer(translator.t(language, done_key))
        return
    # The purchase stays `paid`: an admin refunds it with /refund <charge_id>.
    logger.warning("Refund of an extra payment failed: %s, status %s", reason, status.value)
    await message.answer(translator.t(language, "payment_extra_refund_failed"))
    from polish_exam_trainer.bot.admin_alerts import send_admin_alert

    await send_admin_alert(
        bot,
        settings.admin_ids,
        translator.t(
            settings.default_admin_language,
            "admin_extra_refund_failed",
            reason=reason,
            charge=charge_id,
        ),
    )


async def handle_refunded_payment(
    message: Message, session: AsyncSession, settings: Settings, clock: Clock
) -> None:
    """A refund made outside the bot (e.g. by Telegram): close access too."""
    refunded = message.refunded_payment
    if refunded is not None:
        await PaymentService(session, settings, clock=clock).mark_refunded(
            refunded.telegram_payment_charge_id
        )


# --- support, refunds, transfer -------------------------------------------------------------


def refund_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=translator.t(language, "refund_button"), callback_data=RefundCallback())
    return builder.as_markup()


async def handle_paysupport(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    lines = [translator.t(language, "paysupport_text")]
    if settings.support_contact:
        lines.append(translator.t(language, "paysupport_contact", contact=settings.support_contact))

    markup = None
    if user is not None:
        payments = PaymentService(session, settings, clock=clock)
        purchase = await payments.refundable_purchase(user)
        if purchase is not None:
            deadline = fmt_moment(payments.refund_deadline(purchase))
            lines.append(translator.t(language, "paysupport_refund_until", date=deadline))
            markup = refund_keyboard(translator, language)
    await message.answer("\n\n".join(lines), reply_markup=markup)


async def handle_refund_button(
    callback: CallbackQuery,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    language = pick_language(user, callback.from_user)
    if user is None:
        await callback.answer(translator.t(language, "refund_none"), show_alert=True)
        return
    status = await PaymentService(session, settings, clock=clock).request_refund(
        user, telegram_refunder(bot)
    )
    keys = {
        RefundStatus.REFUNDED: "refund_done",
        RefundStatus.NOT_ALLOWED: "refund_not_allowed",
        RefundStatus.FAILED: "refund_failed",
    }
    await callback.answer(translator.t(language, keys.get(status, "refund_none")), show_alert=True)


async def handle_transfer(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    language = pick_language(user, None)
    target = await PaymentService(session, settings, clock=clock).transfer_session(user)
    if target is None:
        await message.answer(translator.t(language, "transfer_impossible"))
        return
    await message.answer(
        translator.t(
            language,
            "transfer_done",
            session=session_label(target),
            until=fmt_moment(access_until(target)),
        )
    )


# --- waiting list ----------------------------------------------------------------------------


async def handle_waitlist_button(
    callback: CallbackQuery,
    callback_data: WaitlistCallback,
    session: AsyncSession,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is None or not isinstance(callback.message, Message):
        return
    language = pick_language(user, None)
    waitlist = WaitlistService(session, clock=clock)

    if callback_data.action == "ask":
        builder = InlineKeyboardBuilder()
        builder.button(
            text=translator.t(language, "waitlist_join_button"),
            callback_data=WaitlistCallback(action="join"),
        )
        await callback.message.answer(
            translator.t(language, "waitlist_consent"), reply_markup=builder.as_markup()
        )
    elif callback_data.action == "join":
        joined = await waitlist.join(user)
        await callback.message.edit_text(translator.t(language, "waitlist_joined"))
        if joined:
            await ask_hardest(callback.message, language, translator)
    elif callback_data.action == "leave":
        await waitlist.leave(user)
        await callback.message.edit_text(translator.t(language, "waitlist_left"))


def hardest_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for choice in (*HARDEST_CHOICES, "skip"):
        builder.button(
            text=translator.t(language, f"hardest_{choice}"),
            callback_data=HardestCallback(choice=choice),
        )
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()


async def ask_hardest(message: Message, language: str, translator: Translator) -> None:
    """One optional question right after joining; the answer stays only while subscribed."""
    await message.answer(
        translator.t(language, "waitlist_hardest_question"),
        reply_markup=hardest_keyboard(translator, language),
    )


async def handle_hardest_button(
    callback: CallbackQuery,
    callback_data: HardestCallback,
    session: AsyncSession,
    translator: Translator,
    clock: Clock,
) -> None:
    user = await registered_user(session, callback.from_user.id)
    await callback.answer()
    if user is None or not isinstance(callback.message, Message):
        return
    language = pick_language(user, None)
    if callback_data.choice == "skip":
        await callback.message.edit_text(translator.t(language, "waitlist_hardest_skipped"))
        return
    saved = await WaitlistService(session, clock=clock).save_hardest(user, callback_data.choice)
    key = "waitlist_hardest_thanks" if saved else "waitlist_not_joined"
    await callback.message.edit_text(translator.t(language, key))


async def handle_waitlist_command(
    message: Message, session: AsyncSession, translator: Translator
) -> None:
    """/waitlist does what the "Notify me about the start" button does: asks for consent."""
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    language = pick_language(user, None)
    if user.waitlist_joined_at is not None:
        await message.answer(translator.t(language, "waitlist_joined"))
        return
    builder = InlineKeyboardBuilder()
    builder.button(
        text=translator.t(language, "waitlist_join_button"),
        callback_data=WaitlistCallback(action="join"),
    )
    await message.answer(
        translator.t(language, "waitlist_consent"), reply_markup=builder.as_markup()
    )


async def handle_unsubscribe(
    message: Message, session: AsyncSession, translator: Translator, clock: Clock
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    left = user is not None and await WaitlistService(session, clock=clock).leave(user)
    await message.answer(translator.t(language, "waitlist_left" if left else "waitlist_not_joined"))


# --- admin -------------------------------------------------------------------------------------


def is_admin(message: Message, settings: Settings) -> bool:
    return message.from_user is not None and message.from_user.id in settings.admin_ids


async def handle_admin_refund(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Clock,
) -> None:
    if not is_admin(message, settings):
        return  # not an admin: behave as if the command did not exist
    language = settings.default_admin_language
    charge_id = (command.args or "").strip()
    if not charge_id:
        await message.answer(translator.t(language, "admin_refund_usage"))
        return
    status = await PaymentService(session, settings, clock=clock).refund_by_charge_id(
        charge_id, telegram_refunder(bot)
    )
    await message.answer(translator.t(language, "admin_refund_result", status=status.value))


async def handle_admin_purchases(
    message: Message, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if not is_admin(message, settings):
        return
    rows = await session.execute(
        select(Purchase.status, Purchase.is_presale, func.count()).group_by(
            Purchase.status, Purchase.is_presale
        )
    )
    paid = refunded = presale = 0
    for status, is_presale, count in rows.all():
        if status == PurchaseStatus.PAID:
            paid += count
            presale += count if is_presale else 0
        else:
            refunded += count
    await message.answer(
        translator.t(
            settings.default_admin_language,
            "admin_purchases",
            paid=paid,
            refunded=refunded,
            presale=presale,
            limit=settings.presale_limit,
        )
    )


def create_router() -> Router:
    router = Router(name="payments")
    router.message.register(handle_buy_command, Command("buy"))
    router.message.register(handle_terms, Command("terms"))
    router.message.register(handle_paysupport, Command("paysupport"))
    router.message.register(handle_transfer, Command("transfer"))
    router.message.register(handle_unsubscribe, Command("unsubscribe"))
    router.message.register(handle_waitlist_command, Command("waitlist"))
    router.message.register(handle_admin_refund, Command("refund"))
    router.message.register(handle_admin_purchases, Command("purchases"))
    router.message.register(handle_successful_payment, F.successful_payment)
    router.message.register(handle_refunded_payment, F.refunded_payment)
    router.pre_checkout_query.register(handle_pre_checkout)
    router.callback_query.register(handle_offer_button, OfferCallback.filter())
    router.callback_query.register(handle_session_choice, BuyCallback.filter())
    router.callback_query.register(handle_accept_terms, AcceptTermsCallback.filter())
    router.callback_query.register(handle_refund_button, RefundCallback.filter())
    router.callback_query.register(handle_waitlist_button, WaitlistCallback.filter())
    router.callback_query.register(handle_hardest_button, HardestCallback.filter())
    return router
