"""/language, /help and /privacy."""

from aiogram import Router, html
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.commands import user_menu
from polish_exam_trainer.bot.helpers import pick_language, registered_user
from polish_exam_trainer.bot.keyboards import (
    LanguageChangeCallback,
    language_change_keyboard,
    menu_keyboard,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.locales.i18n import SUPPORTED_LANGUAGES, Translator
from polish_exam_trainer.services.onboarding import OnboardingService


async def handle_language_command(
    message: Message, session: AsyncSession, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    if user is None:
        await message.answer(translator.t(pick_language(None, message.from_user), "need_start"))
        return
    # Asked in both languages: the user may not read the current one well.
    text = "\n".join(translator.t(language, "choose_language") for language in SUPPORTED_LANGUAGES)
    await message.answer(text, reply_markup=language_change_keyboard())


async def handle_language_choice(
    callback: CallbackQuery,
    callback_data: LanguageChangeCallback,
    session: AsyncSession,
    translator: Translator,
) -> None:
    await callback.answer()
    if callback_data.code not in SUPPORTED_LANGUAGES:
        return
    user = await OnboardingService(session).change_language(
        callback.from_user.id, callback_data.code
    )
    if user is None or not isinstance(callback.message, Message):
        return
    await callback.message.edit_text(
        translator.t(callback_data.code, "language_changed"),
        reply_markup=menu_keyboard(translator, callback_data.code),
    )


async def handle_help(
    message: Message, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    commands = "\n".join(
        f"/{item.name} — {html.quote(item.uk if language == 'uk' else item.ru)}"
        for item in user_menu(settings)  # the same single list as the "/" menu
    )
    parts = [translator.t(language, "help_intro"), commands]
    if settings.support_contact:
        parts.append(
            translator.t(
                language, "paysupport_contact", contact=html.quote(settings.support_contact)
            )
        )
    parts.append(translator.t(language, "help_disclaimer"))
    await message.answer("\n\n".join(parts))


async def handle_privacy(
    message: Message, session: AsyncSession, settings: Settings, translator: Translator
) -> None:
    if message.from_user is None:
        return
    user = await registered_user(session, message.from_user.id)
    language = pick_language(user, message.from_user)
    if not settings.privacy_policy_url:
        await message.answer(translator.t(language, "privacy_unavailable"))
        return
    url = html.quote(settings.privacy_policy_url)
    await message.answer(translator.t(language, "privacy_policy_link", url=url) + f"\n{url}")


def create_router() -> Router:
    router = Router(name="profile")
    router.message.register(handle_language_command, Command("language"))
    router.message.register(handle_help, Command("help"))
    router.message.register(handle_privacy, Command("privacy"))
    router.callback_query.register(handle_language_choice, LanguageChangeCallback.filter())
    return router
