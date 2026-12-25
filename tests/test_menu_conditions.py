"""Menu items that depend on settings; /help and /privacy."""

from datetime import timedelta
from pathlib import Path

from aiogram.methods import SendMessage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.commands import user_menu
from polish_exam_trainer.config import EXTERNAL_MARKER, OFFSITE_MARKER
from tests.factories import make_settings
from tests.test_payment_handlers import (
    NOW,
    T,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
)


def names(settings_menu: object) -> list[str]:
    return [item.name for item in settings_menu]  # type: ignore[attr-defined]


def test_buy_and_transfer_only_with_presale() -> None:
    assert not {"buy", "transfer"} & set(names(user_menu(make_settings())))
    assert {"buy", "transfer"} <= set(names(user_menu(make_settings(presale_enabled=True))))


def test_a_temporary_sales_pause_does_not_change_the_menu(tmp_path: Path) -> None:
    old = (NOW - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / OFFSITE_MARKER).write_text(old)
    (tmp_path / EXTERNAL_MARKER).write_text(old)
    settings = make_settings(presale_enabled=True, backup_dir=tmp_path)

    assert {"buy", "transfer"} <= set(names(user_menu(settings)))


def test_privacy_only_with_a_policy_link() -> None:
    assert "privacy" not in names(user_menu(make_settings()))
    assert "privacy" in names(
        user_menu(make_settings(privacy_policy_url="https://example.org/privacy"))
    )


def test_paysupport_and_review_are_always_in_the_menu() -> None:
    for settings in (make_settings(), make_settings(presale_enabled=True)):
        assert {"paysupport", "review"} <= set(names(user_menu(settings)))


async def test_help_lists_the_menu_and_the_contact(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory, support_contact="@pet_support")

    await dispatcher.feed_update(bot, command(1, "/help"))

    text = recorder.sent(SendMessage)[-1].text
    for item in user_menu(make_settings()):
        assert f"/{item.name}" in text
        assert item.ru in text
    assert "/buy" not in text  # presale is off
    assert "@pet_support" in text
    assert T.t("ru", "help_disclaimer") in text


async def test_help_without_a_contact_has_no_contact_line(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)

    await dispatcher.feed_update(bot, command(1, "/help"))

    text = recorder.sent(SendMessage)[-1].text
    assert T.t("ru", "paysupport_contact", contact="").strip() not in text


async def test_privacy_shows_the_link_only_when_it_is_set(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(
        session_factory, privacy_policy_url="https://example.org/privacy"
    )
    await dispatcher.feed_update(bot, command(1, "/privacy"))
    assert "https://example.org/privacy" in recorder.sent(SendMessage)[-1].text


async def test_privacy_without_a_link_says_it_is_not_published(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)
    await dispatcher.feed_update(bot, command(1, "/privacy"))
    assert recorder.sent(SendMessage)[-1].text == T.t("ru", "privacy_unavailable")
