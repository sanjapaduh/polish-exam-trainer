"""/start: choose a language, then give or refuse consent.

Until consent, the chosen language and the link parameters live only in the dialog
state (Redis), not in the database.
"""

from aiogram import Router, html
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.helpers import accepting_new_users, pick_language
from polish_exam_trainer.bot.keyboards import (
    ConsentCallback,
    LanguageCallback,
    consent_keyboard,
    language_keyboard,
    menu_keyboard,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.repositories import UserRepository
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, Translator
from polish_exam_trainer.services.onboarding import OnboardingService


class Onboarding(StatesGroup):
    choosing_language = State()
    giving_consent = State()


async def handle_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    if message.from_user is None:
        return
    user = await UserRepository(session).get_by_telegram_id(message.from_user.id)
    is_registered = user is not None and user.data_consent_at is not None
    if not is_registered and not accepting_new_users(settings, message.from_user.id):
        # No privacy policy yet: say so and store nothing at all about this person.
        await message.answer(
            translator.t(pick_language(None, message.from_user), "bot_opening_soon")
        )
        return
    result = await OnboardingService(session).register_start(message.from_user.id, command.args)

    if result.is_registered:
        await state.clear()
        await message.answer(
            translator.t(result.language, "welcome_back"),
            reply_markup=menu_keyboard(translator, result.language),
        )
        return

    await state.set_state(Onboarding.choosing_language)
    await state.set_data(
        {"source": result.payload.source, "referral_code": result.payload.referral_code}
    )
    # The user has not chosen a language yet, so the question is asked in both.
    text = "\n".join(translator.t(language, "choose_language") for language in SUPPORTED_LANGUAGES)
    await message.answer(text, reply_markup=language_keyboard())


async def handle_language(
    callback: CallbackQuery,
    callback_data: LanguageCallback,
    state: FSMContext,
    translator: Translator,
    settings: Settings,
) -> None:
    language = callback_data.code if callback_data.code in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    await state.update_data(language=language)
    await state.set_state(Onboarding.giving_consent)

    text = translator.t(language, "consent_request")
    if settings.privacy_policy_url:
        url = html.quote(settings.privacy_policy_url)
        text += "\n\n" + translator.t(language, "privacy_policy_link", url=url)

    if isinstance(callback.message, Message):
        await callback.message.edit_text(text, reply_markup=consent_keyboard(translator, language))
    await callback.answer()


async def handle_consent(
    callback: CallbackQuery,
    callback_data: ConsentCallback,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
    translator: Translator,
) -> None:
    data = await state.get_data()
    language = data.get("language", DEFAULT_LANGUAGE)
    if not accepting_new_users(settings, callback.from_user.id):
        # A dialog started before the privacy policy became required: store nothing.
        await state.clear()
        await callback.answer(translator.t(language, "bot_opening_soon"), show_alert=True)
        return
    service = OnboardingService(session)

    if callback_data.accepted:
        payload = StartPayload(source=data.get("source"), referral_code=data.get("referral_code"))
        await service.accept_consent(callback.from_user.id, language=language, payload=payload)
        text = translator.t(language, "welcome")
        markup = menu_keyboard(translator, language)
    else:
        await service.decline_consent(callback.from_user.id)
        text = translator.t(language, "consent_declined")
        markup = None

    await state.clear()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer()


async def handle_expired_onboarding_button(
    callback: CallbackQuery, state: FSMContext, translator: Translator
) -> None:
    """A button from an old /start message was pressed after the dialog state was lost."""
    language = (await state.get_data()).get("language")
    await callback.answer(translator.t(language, "session_expired"), show_alert=True)


def create_router() -> Router:
    router = Router(name="start")
    router.message.register(handle_start, CommandStart())
    router.callback_query.register(
        handle_language, Onboarding.choosing_language, LanguageCallback.filter()
    )
    router.callback_query.register(
        handle_consent, Onboarding.giving_consent, ConsentCallback.filter()
    )
    # Old buttons pressed after the dialog state expired (registered last, so it is a fallback).
    router.callback_query.register(handle_expired_onboarding_button, LanguageCallback.filter())
    router.callback_query.register(handle_expired_onboarding_button, ConsentCallback.filter())
    return router
