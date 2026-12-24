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

from polish_exam_trainer.bot.keyboards import (
    ConsentCallback,
    LanguageCallback,
    consent_keyboard,
    language_keyboard,
)
from polish_exam_trainer.config import Settings
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, Translator
from polish_exam_trainer.services.onboarding import OnboardingService

router = Router(name="start")


class Onboarding(StatesGroup):
    choosing_language = State()
    giving_consent = State()


@router.message(CommandStart())
async def handle_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session: AsyncSession,
    translator: Translator,
) -> None:
    if message.from_user is None:
        return
    result = await OnboardingService(session).register_start(message.from_user.id, command.args)

    if result.is_registered:
        await state.clear()
        await message.answer(translator.t(result.language, "welcome_back"))
        return

    await state.set_state(Onboarding.choosing_language)
    await state.set_data(
        {"source": result.payload.source, "referral_code": result.payload.referral_code}
    )
    # The user has not chosen a language yet, so the question is asked in both.
    text = "\n".join(translator.t(language, "choose_language") for language in SUPPORTED_LANGUAGES)
    await message.answer(text, reply_markup=language_keyboard())


@router.callback_query(Onboarding.choosing_language, LanguageCallback.filter())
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


@router.callback_query(Onboarding.giving_consent, ConsentCallback.filter())
async def handle_consent(
    callback: CallbackQuery,
    callback_data: ConsentCallback,
    state: FSMContext,
    session: AsyncSession,
    translator: Translator,
) -> None:
    data = await state.get_data()
    language = data.get("language", DEFAULT_LANGUAGE)
    service = OnboardingService(session)

    if callback_data.accepted:
        payload = StartPayload(source=data.get("source"), referral_code=data.get("referral_code"))
        await service.accept_consent(callback.from_user.id, language=language, payload=payload)
        text = translator.t(language, "welcome")
    else:
        await service.decline_consent(callback.from_user.id)
        text = translator.t(language, "consent_declined")

    await state.clear()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text)
    await callback.answer()


@router.callback_query(LanguageCallback.filter())
@router.callback_query(ConsentCallback.filter())
async def handle_expired_onboarding_button(
    callback: CallbackQuery, state: FSMContext, translator: Translator
) -> None:
    """A button from an old /start message was pressed after the dialog state was lost."""
    language = (await state.get_data()).get("language")
    await callback.answer(translator.t(language, "session_expired"), show_alert=True)
