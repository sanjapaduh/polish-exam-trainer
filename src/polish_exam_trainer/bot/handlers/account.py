"""/delete_me: delete personal data after confirmation."""

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.helpers import pick_language
from polish_exam_trainer.bot.keyboards import DeleteMeCallback, delete_keyboard
from polish_exam_trainer.db.repositories import UserRepository
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.account import AccountService


async def handle_delete_me(message: Message, session: AsyncSession, translator: Translator) -> None:
    if message.from_user is None:
        return
    user = await UserRepository(session).get_by_telegram_id(message.from_user.id)
    language = pick_language(user, message.from_user)
    if user is None:
        await message.answer(translator.t(language, "nothing_to_delete"))
        return
    await message.answer(
        translator.t(language, "delete_confirm"), reply_markup=delete_keyboard(translator, language)
    )


async def handle_delete_confirmation(
    callback: CallbackQuery,
    callback_data: DeleteMeCallback,
    session: AsyncSession,
    state: FSMContext,
    translator: Translator,
) -> None:
    user = await UserRepository(session).get_by_telegram_id(callback.from_user.id)
    language = pick_language(user, callback.from_user)  # read before the data is gone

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
