"""/delete_me: delete personal data after confirmation."""

import logging
from collections.abc import Callable
from datetime import datetime

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.admin_alerts import send_admin_alert
from polish_exam_trainer.bot.handlers.payments import RefundCallback, telegram_refunder
from polish_exam_trainer.bot.helpers import pick_language
from polish_exam_trainer.bot.keyboards import DeleteMeCallback, delete_keyboard
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.repositories import UserRepository
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.account import AccountService
from polish_exam_trainer.services.deletion_marks import marks_from_settings
from polish_exam_trainer.services.payments import PaymentService, RefundStatus

logger = logging.getLogger(__name__)


async def handle_delete_me(
    message: Message,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
    clock: Callable[[], datetime],
) -> None:
    if message.from_user is None:
        return
    user = await UserRepository(session).get_by_telegram_id(message.from_user.id)
    language = pick_language(user, message.from_user)
    if user is None:
        await message.answer(translator.t(language, "nothing_to_delete"))
        return

    payments = PaymentService(session, settings, clock=clock)
    if await payments.active_purchase(user) is None:
        await message.answer(
            translator.t(language, "delete_confirm"),
            reply_markup=delete_keyboard(translator, language),
        )
        return

    # Paid access would be lost: say so, and offer the refund first if it is still allowed.
    builder = InlineKeyboardBuilder()
    if await payments.refundable_purchase(user) is not None:
        builder.button(text=translator.t(language, "refund_button"), callback_data=RefundCallback())
    builder.button(
        text=translator.t(language, "delete_anyway_button"),
        callback_data=DeleteMeCallback(confirm=True),
    )
    builder.button(
        text=translator.t(language, "delete_no_button"),
        callback_data=DeleteMeCallback(confirm=False),
    )
    builder.adjust(1)
    text = (
        f"{translator.t(language, 'delete_with_purchase_warning')}\n\n"
        f"{translator.t(language, 'delete_confirm')}"
    )
    await message.answer(text, reply_markup=builder.as_markup())


async def handle_delete_confirmation(
    callback: CallbackQuery,
    callback_data: DeleteMeCallback,
    bot: Bot,
    session: AsyncSession,
    state: FSMContext,
    settings: Settings,
    translator: Translator,
    clock: Callable[[], datetime],
) -> None:
    user = await UserRepository(session).get_by_telegram_id(callback.from_user.id)
    language = pick_language(user, callback.from_user)  # read before the data is gone

    if callback_data.confirm and user is not None:
        # A still-refundable purchase is refunded first: after deletion the user could no
        # longer ask for it. If Telegram refuses, keep the profile and tell an admin.
        payments = PaymentService(session, settings, clock=clock)
        purchase = await payments.refundable_purchase(user)
        status = await payments.refund_before_deletion(user, telegram_refunder(bot))
        if status == RefundStatus.FAILED and purchase is not None:
            alert = translator.t(
                settings.default_admin_language,
                "admin_delete_refund_failed",
                charge=purchase.telegram_payment_charge_id,
            )
            await send_admin_alert(bot, settings.admin_ids, alert)
            await callback.answer()
            if isinstance(callback.message, Message):
                await callback.message.edit_text(translator.t(language, "delete_refund_failed"))
            return

    if callback_data.confirm and user is not None:
        # The mark goes first: if the deletion then fails, the next start finishes it.
        marks = marks_from_settings(settings, clock=clock)
        if marks is not None:
            try:
                marks.record(callback.from_user.id)
            except OSError:
                logger.exception("Could not write a deletion mark")
                alert = translator.t(settings.default_admin_language, "admin_deletion_mark_failed")
                await send_admin_alert(bot, settings.admin_ids, alert)

    if not callback_data.confirm:
        text = translator.t(language, "delete_cancelled")
    elif await AccountService(session).delete_user(callback.from_user.id):
        await state.clear()
        text = translator.t(language, "deleted")
    else:
        text = translator.t(language, "nothing_to_delete")

    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text)


def create_router() -> Router:
    router = Router(name="account")
    router.message.register(handle_delete_me, Command("delete_me"))
    router.callback_query.register(handle_delete_confirmation, DeleteMeCallback.filter())
    return router
