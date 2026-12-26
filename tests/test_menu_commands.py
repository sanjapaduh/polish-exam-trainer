"""The "/" menu: one list in code, every item has a handler, admin items stay out of it."""

import logging
import re
from typing import Any

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage, SetMyCommands
from aiogram.types import BotCommandScopeAllPrivateChats, BotCommandScopeChat
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.commands import (
    ADMIN_COMMANDS,
    TRAINER_COMMANDS,
    USER_COMMANDS,
    admin_menu,
    set_menu,
    user_menu,
)
from tests.factories import make_settings
from tests.test_dev_card import commands as registered_commands
from tests.test_payment_handlers import (
    ADMIN_ID,
    T,
    buttons,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
)


def names(menu: Any) -> list[str]:
    return [item.name for item in menu]


def test_the_user_menu_is_the_agreed_list() -> None:
    # Requirement changed (owner, 2026-12-25): /review, /language, /help added; /privacy shown
    # only with PRIVACY_POLICY_URL; /buy and /transfer only with PRESALE_ENABLED.
    assert names(USER_COMMANDS) == [
        "start",
        "quiz",
        "review",
        "language",
        "waitlist",
        "unsubscribe",
        "help",
        "privacy",
        "terms",
        "buy",
        "transfer",
        "paysupport",
        "delete_me",
    ]
    assert names(user_menu(make_settings())) == [
        "start",
        "quiz",
        "review",
        "language",
        "waitlist",
        "unsubscribe",
        "help",
        "terms",
        "paysupport",
        "delete_me",
    ]


def test_admin_commands_are_not_in_the_user_menu() -> None:
    # Requirement changed (owner, 2026-12-26): /grant and /revoke in the admin menu.
    assert set(names(ADMIN_COMMANDS)) == {"stats", "purchases", "refund", "grant", "revoke"}
    assert not set(names(ADMIN_COMMANDS)) & set(names(USER_COMMANDS))


def test_every_menu_command_has_a_handler_in_production() -> None:
    handled = registered_commands("production")

    assert set(names(USER_COMMANDS)) | set(names(ADMIN_COMMANDS)) <= handled


def test_names_and_descriptions_follow_telegram_rules() -> None:
    for item in [*USER_COMMANDS, *ADMIN_COMMANDS]:
        assert re.fullmatch(r"[a-z0-9_]{1,32}", item.name), item.name
        for description in (item.ru, item.uk):
            assert 1 <= len(description) <= 256, item.name
        assert item.ru != item.uk, item.name


class MenuBot:
    def __init__(self, failing_chats: set[int] | None = None) -> None:
        self.calls: list[tuple[list[str], list[str], Any, str | None]] = []
        self.failing_chats = failing_chats or set()

    async def set_my_commands(
        self, commands: list[Any], scope: Any = None, language_code: str | None = None
    ) -> bool:
        if isinstance(scope, BotCommandScopeChat) and scope.chat_id in self.failing_chats:
            method = SetMyCommands(commands=commands, scope=scope, language_code=language_code)
            raise TelegramBadRequest(method=method, message="Bad Request: chat not found")
        self.calls.append(
            ([c.command for c in commands], [c.description for c in commands], scope, language_code)
        )
        return True


async def test_menu_for_everyone_and_for_each_admin_in_both_languages() -> None:
    bot = MenuBot()

    settings = make_settings(admin_ids=[ADMIN_ID])
    await set_menu(bot, settings)  # type: ignore[arg-type]

    # Requirement changed (owner, 2026-12-25): the menu depends on the settings.
    user_names = names(user_menu(settings))
    # Requirement changed (owner, 2026-12-26): admins always see /trainer and /progress.
    admin_names = names(admin_menu(settings))
    assert admin_names == user_names + names(TRAINER_COMMANDS) + names(ADMIN_COMMANDS)
    seen = {(type(scope).__name__, language, tuple(cmds)) for cmds, _, scope, language in bot.calls}
    assert seen == {
        ("BotCommandScopeAllPrivateChats", None, tuple(user_names)),
        ("BotCommandScopeAllPrivateChats", "uk", tuple(user_names)),
        ("BotCommandScopeChat", None, tuple(admin_names)),
        ("BotCommandScopeChat", "uk", tuple(admin_names)),
    }
    for cmds, descriptions, scope, language in bot.calls:
        if isinstance(scope, BotCommandScopeChat):
            assert scope.chat_id == ADMIN_ID
        else:
            assert isinstance(scope, BotCommandScopeAllPrivateChats)
        expected = [
            (item.uk if language == "uk" else item.ru)
            for item in [*USER_COMMANDS, *TRAINER_COMMANDS, *ADMIN_COMMANDS]
            if item.name in cmds
        ]
        assert descriptions == expected


async def test_a_telegram_error_is_logged_and_does_not_stop_the_bot(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bot = MenuBot(failing_chats={ADMIN_ID})

    with caplog.at_level(logging.WARNING):
        await set_menu(bot, make_settings(admin_ids=[ADMIN_ID]))  # type: ignore[arg-type]

    assert {language for _, _, _, language in bot.calls} == {None, "uk"}  # user menu is set
    assert "chat not found" in caplog.text


async def test_waitlist_command_does_what_the_button_does(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/waitlist"))

    reply = recorder.sent(SendMessage)[-1]
    assert reply.text == T.t("ru", "waitlist_consent")
    assert len(buttons(reply.reply_markup)) == 1


@pytest.mark.parametrize("admin_command", ["/stats", "/purchases", "/refund charge-1"])
async def test_admin_commands_check_the_id_themselves(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    admin_command: str,
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, admin_command))  # from a regular user

    assert recorder.sent(SendMessage) == []
