"""Owner's decision 2026-12-26: /trainer and /progress for everyone with TRAINER_ENABLED=true,
always for admins; /grant and /revoke only for admins."""

import re

from polish_exam_trainer.bot.commands import (
    ADMIN_COMMANDS,
    TRAINER_COMMANDS,
    USER_COMMANDS,
    admin_menu,
    user_menu,
)
from tests.factories import make_settings
from tests.test_dev_card import commands as registered_commands


def names(menu: object) -> list[str]:
    return [item.name for item in menu]  # type: ignore[attr-defined]


def test_trainer_commands_only_with_the_trainer_enabled() -> None:
    assert names(TRAINER_COMMANDS) == ["trainer", "progress"]
    assert not {"trainer", "progress"} & set(names(user_menu(make_settings())))

    enabled = names(user_menu(make_settings(trainer_enabled=True)))
    assert {"trainer", "progress"} <= set(enabled)
    assert enabled.index("trainer") == enabled.index("quiz") + 1


def test_admins_always_have_the_trainer_and_grant_commands() -> None:
    for settings in (make_settings(), make_settings(trainer_enabled=True)):
        menu = names(admin_menu(settings))
        assert {"trainer", "progress", "grant", "revoke"} <= set(menu)
        assert len(menu) == len(set(menu))


def test_grant_and_revoke_never_in_the_user_menu() -> None:
    for settings in (make_settings(), make_settings(trainer_enabled=True, presale_enabled=True)):
        assert not {"grant", "revoke"} & set(names(user_menu(settings)))
    assert {"grant", "revoke"} <= set(names(ADMIN_COMMANDS))


def test_trainer_commands_have_handlers_and_valid_descriptions() -> None:
    assert set(names(TRAINER_COMMANDS)) <= registered_commands("production")
    for item in TRAINER_COMMANDS:
        assert re.fullmatch(r"[a-z0-9_]{1,32}", item.name)
        assert 1 <= len(item.ru) <= 256 and 1 <= len(item.uk) <= 256
        assert item.ru != item.uk
    assert not set(names(TRAINER_COMMANDS)) & set(names(USER_COMMANDS))
