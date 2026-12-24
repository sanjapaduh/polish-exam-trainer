from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from polish_exam_trainer.locales.i18n import Translator

# Language names are shown in their own language, so they are not translated.
LANGUAGE_NAMES = {"ru": "Русский", "uk": "Українська"}


class LanguageCallback(CallbackData, prefix="lang"):
    code: str


class ConsentCallback(CallbackData, prefix="consent"):
    accepted: bool


def language_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code, name in LANGUAGE_NAMES.items():
        builder.button(text=name, callback_data=LanguageCallback(code=code))
    return builder.as_markup()


def consent_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=translator.t(language, "consent_accept_button"),
        callback_data=ConsentCallback(accepted=True),
    )
    builder.button(
        text=translator.t(language, "consent_decline_button"),
        callback_data=ConsentCallback(accepted=False),
    )
    builder.adjust(1)
    return builder.as_markup()
