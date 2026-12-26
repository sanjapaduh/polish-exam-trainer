"""The "/" command menu: the only list of commands shown in Telegram.

Hiding a command from the menu is not protection: every admin handler checks the user ID
itself (see is_admin / settings.admin_ids in the handlers).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from polish_exam_trainer.config import Settings

logger = logging.getLogger(__name__)


def _always(settings: Settings) -> bool:
    return True


def _with_presale(settings: Settings) -> bool:
    # Only the PRESALE_ENABLED switch: a temporary pause (stale backups) does not change the menu.
    return settings.presale_enabled


def _with_privacy_policy(settings: Settings) -> bool:
    return bool(settings.privacy_policy_url)


@dataclass(frozen=True)
class MenuCommand:
    name: str
    ru: str  # default description
    uk: str  # description for Ukrainian Telegram apps (language_code="uk")
    shown: Callable[[Settings], bool] = _always  # whether it appears in the menu


# Every user command, in menu order. Handlers exist for all of them whatever the settings.
USER_COMMANDS = (
    MenuCommand("start", "Начать", "Почати"),
    MenuCommand("quiz", "Тест: экзамен на гражданство", "Тест: іспит на громадянство"),
    MenuCommand("review", "Разбор ошибок", "Розбір помилок"),
    MenuCommand("language", "Язык: русский или украинский", "Мова: російська або українська"),
    MenuCommand("waitlist", "Сообщить о старте тренажёра B1", "Повідомити про старт тренажера B1"),
    MenuCommand("unsubscribe", "Не сообщать о старте", "Не повідомляти про старт"),
    MenuCommand("help", "Что умеет бот", "Що вміє бот"),
    MenuCommand(
        "privacy", "Политика конфиденциальности", "Політика конфіденційності", _with_privacy_policy
    ),
    MenuCommand("terms", "Условия покупки", "Умови покупки"),
    MenuCommand("buy", "Тренажёр B1", "Тренажер B1", _with_presale),
    MenuCommand(
        "transfer", "Перенести на следующую сессию", "Перенести на наступну сесію", _with_presale
    ),
    MenuCommand("paysupport", "Помощь с оплатой и возвратом", "Допомога з оплатою та поверненням"),
    MenuCommand("delete_me", "Удалить мои данные", "Видалити мої дані"),
)

ADMIN_COMMANDS = (
    MenuCommand("stats", "Воронка по источникам", "Воронка за джерелами"),
    MenuCommand("purchases", "Покупки и возвраты", "Покупки та повернення"),
    MenuCommand("refund", "Вернуть платёж: /refund <id>", "Повернути платіж: /refund <id>"),
    MenuCommand(
        "grant", "Дать доступ к B1: /grant <id> [дни]", "Дати доступ до B1: /grant <id> [дні]"
    ),
    MenuCommand(
        "revoke", "Забрать доступ к B1: /revoke <id>", "Забрати доступ до B1: /revoke <id>"
    ),
)

# B1 trainer: in the user menu only with TRAINER_ENABLED=true, in the admin menu always.
TRAINER_COMMANDS = (
    MenuCommand("trainer", "Тренажёр B1: тренировка", "Тренажер B1: тренування"),
    MenuCommand("progress", "Прогресс в тренажёре B1", "Прогрес у тренажері B1"),
)


def user_menu(settings: Settings) -> tuple[MenuCommand, ...]:
    """The user commands shown in the menu with these settings (trainer ones after /quiz)."""
    menu: list[MenuCommand] = []
    for item in USER_COMMANDS:
        if item.shown(settings):
            menu.append(item)
        if item.name == "quiz" and settings.trainer_enabled:
            menu.extend(TRAINER_COMMANDS)
    return tuple(menu)


def admin_menu(settings: Settings) -> tuple[MenuCommand, ...]:
    """The admin menu: the user menu, the trainer commands (always) and the admin commands."""
    users = user_menu(settings)
    trainer = tuple(item for item in TRAINER_COMMANDS if item not in users)
    return users + trainer + ADMIN_COMMANDS


def _bot_commands(menu: tuple[MenuCommand, ...], language: str | None) -> list[BotCommand]:
    return [
        BotCommand(command=item.name, description=item.uk if language == "uk" else item.ru)
        for item in menu
    ]


async def set_menu(bot: Bot, settings: Settings) -> None:
    """Set the menu for all private chats and a longer one for each admin.

    A Telegram error (e.g. an admin who never pressed /start) is logged, never raised:
    the bot must start anyway.
    """
    targets: list[
        tuple[BotCommandScopeAllPrivateChats | BotCommandScopeChat, tuple[MenuCommand, ...]]
    ]
    users = user_menu(settings)
    targets = [(BotCommandScopeAllPrivateChats(), users)]
    targets += [
        (BotCommandScopeChat(chat_id=admin_id), admin_menu(settings))
        for admin_id in settings.admin_ids
    ]
    for scope, menu in targets:
        for language in (None, "uk"):  # None: the default (Russian) descriptions
            try:
                await bot.set_my_commands(
                    _bot_commands(menu, language), scope=scope, language_code=language
                )
            except TelegramAPIError as error:
                logger.warning(
                    "Could not set the command menu (%s, %s): %s",
                    scope.type,
                    language or "default",
                    error,
                )
