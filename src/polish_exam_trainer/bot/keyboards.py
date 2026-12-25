from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, SwitchInlineQueryChosenChat
from aiogram.utils.keyboard import InlineKeyboardBuilder

from polish_exam_trainer.locales.i18n import Translator

# Language names are shown in their own language, so they are not translated.
LANGUAGE_NAMES = {"ru": "Русский", "uk": "Українська"}
OPTION_LETTERS = ("A", "B", "C", "D")


class LanguageCallback(CallbackData, prefix="lang"):
    code: str


class LanguageChangeCallback(CallbackData, prefix="setlang"):
    """/language for a registered user (not the onboarding choice)."""

    code: str


class ConsentCallback(CallbackData, prefix="consent"):
    accepted: bool


class QuizCallback(CallbackData, prefix="quiz"):
    action: str  # "intro" rules, "start" start or continue, "review" detailed review


class OfferCallback(CallbackData, prefix="offer"):
    """Open the B1 trainer offer (paywall)."""


class WaitlistCallback(CallbackData, prefix="wait"):
    action: str  # "ask" explains and asks for consent, "join", "leave"


class HardestCallback(CallbackData, prefix="hard"):
    """The optional question after joining the waiting list."""

    choice: str  # one of HARDEST_CHOICES or "skip"


class AnswerCallback(CallbackData, prefix="ans"):
    answer_id: int
    option: int


class DeleteMeCallback(CallbackData, prefix="delete_me"):
    confirm: bool


class TrainerCallback(CallbackData, prefix="b1"):
    action: str  # "start" a training, "progress"
    section: str = "all"  # "all", "grammar" or "reading"


class TrainerAnswerCallback(CallbackData, prefix="b1a"):
    training_id: int
    position: int
    option: int


def language_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code, name in LANGUAGE_NAMES.items():
        builder.button(text=name, callback_data=LanguageCallback(code=code))
    return builder.as_markup()


def language_change_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code, name in LANGUAGE_NAMES.items():
        builder.button(text=name, callback_data=LanguageChangeCallback(code=code))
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


def menu_keyboard(translator: Translator, language: str | None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=translator.t(language, "menu_quiz_button"), callback_data=QuizCallback(action="intro")
    )
    builder.button(text=translator.t(language, "menu_buy_button"), callback_data=OfferCallback())
    builder.adjust(1)
    return builder.as_markup()


def single_button(text: str, action: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=text, callback_data=QuizCallback(action=action))
    return builder.as_markup()


def answer_keyboard(answer_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for option, letter in enumerate(OPTION_LETTERS):
        builder.button(
            text=letter, callback_data=AnswerCallback(answer_id=answer_id, option=option)
        )
    builder.adjust(4)
    return builder.as_markup()


def delete_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=translator.t(language, "delete_yes_button"),
        callback_data=DeleteMeCallback(confirm=True),
    )
    builder.button(
        text=translator.t(language, "delete_no_button"),
        callback_data=DeleteMeCallback(confirm=False),
    )
    builder.adjust(2)
    return builder.as_markup()


def _share_button(translator: Translator, language: str) -> InlineKeyboardButton:
    """Opens the chat picker; the chosen chat gets the user's card via inline mode."""
    return InlineKeyboardButton(
        text=translator.t(language, "share_button"),
        switch_inline_query_chosen_chat=SwitchInlineQueryChosenChat(
            query="", allow_user_chats=True, allow_group_chats=True
        ),
    )


def share_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_share_button(translator, language)]])


def result_keyboard(translator: Translator, language: str) -> InlineKeyboardMarkup:
    review = InlineKeyboardButton(
        text=translator.t(language, "review_button"),
        callback_data=QuizCallback(action="review").pack(),
    )
    return InlineKeyboardMarkup(inline_keyboard=[[_share_button(translator, language)], [review]])
