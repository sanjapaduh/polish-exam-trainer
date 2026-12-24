"""Presale needs an offsite copy of the backups; admins hear when copies stop arriving."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from polish_exam_trainer.bot.admin_alerts import check_offsite_backup
from polish_exam_trainer.config import OFFSITE_MARKER, offsite_pulled_at, production_problems
from polish_exam_trainer.locales.i18n import Translator
from tests.factories import make_settings

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
SAFE: dict[str, Any] = {
    "admin_ids": [111],
    "database_url": "postgresql+asyncpg://bot:Strong-Pass-123@postgres:5432/bot",
}


def mark(backup_dir: Path, when: datetime) -> None:
    (backup_dir / OFFSITE_MARKER).write_text(when.strftime("%Y-%m-%dT%H:%M:%SZ\n"))


def test_marker_is_read(tmp_path: Path) -> None:
    mark(tmp_path, NOW)

    assert offsite_pulled_at(tmp_path) == NOW
    assert offsite_pulled_at(tmp_path / "missing") is None


def test_broken_marker_counts_as_missing(tmp_path: Path) -> None:
    (tmp_path / OFFSITE_MARKER).write_text("yesterday")

    assert offsite_pulled_at(tmp_path) is None


def test_bot_starts_with_presale_even_without_an_offsite_copy(tmp_path: Path) -> None:
    # Requirement changed (owner, 2026-12-25): the bot always starts; only sales close.
    settings = make_settings(**SAFE, presale_enabled=True, backup_dir=tmp_path)

    assert production_problems(settings, now=NOW) == []


def test_bot_starts_with_presale_when_the_offsite_copy_is_older_than_3_days(
    tmp_path: Path,
) -> None:
    # Requirement changed (owner, 2026-12-25): the bot always starts; only sales close.
    mark(tmp_path, NOW - timedelta(days=3, minutes=1))
    settings = make_settings(**SAFE, presale_enabled=True, backup_dir=tmp_path)

    assert production_problems(settings, now=NOW) == []


def test_presale_is_allowed_with_a_fresh_offsite_copy(tmp_path: Path) -> None:
    mark(tmp_path, NOW - timedelta(days=1))
    settings = make_settings(**SAFE, presale_enabled=True, backup_dir=tmp_path)

    assert production_problems(settings, now=NOW) == []


def test_without_presale_no_offsite_copy_is_needed() -> None:
    assert production_problems(make_settings(**SAFE), now=NOW) == []


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> None:
        self.messages.append((chat_id, text))


async def test_admin_is_warned_when_offsite_copies_stop(tmp_path: Path) -> None:
    mark(tmp_path, NOW - timedelta(days=4))
    bot = FakeBot()
    settings = make_settings(admin_ids=[111], backup_dir=tmp_path)

    await check_offsite_backup(bot, settings, Translator(), clock=lambda: NOW)  # type: ignore[arg-type]

    [(chat_id, text)] = bot.messages
    assert chat_id == 111
    assert "10.01.2027" not in text  # the date of the last copy is shown, not today's
    assert "06.01.2027" in text


async def test_no_warning_with_a_fresh_copy_or_without_a_backup_folder(tmp_path: Path) -> None:
    mark(tmp_path, NOW - timedelta(hours=20))
    bot = FakeBot()

    await check_offsite_backup(
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[111], backup_dir=tmp_path),
        Translator(),
        clock=lambda: NOW,
    )
    await check_offsite_backup(
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[111]),
        Translator(),
        clock=lambda: NOW,
    )

    assert bot.messages == []
