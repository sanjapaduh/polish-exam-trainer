"""Telegram's test environment (free test Stars) is allowed only in development."""

import pytest
from pydantic import ValidationError

from polish_exam_trainer.bot.factory import create_bot
from polish_exam_trainer.config import Settings
from tests.factories import make_settings


def test_off_by_default() -> None:
    assert make_settings().telegram_test_environment is False


def test_impossible_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv("TELEGRAM_TEST_ENVIRONMENT", "true")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # ENVIRONMENT defaults to production

    monkeypatch.setenv("ENVIRONMENT", "development")
    assert Settings(_env_file=None).telegram_test_environment is True


async def test_bot_talks_to_the_test_api() -> None:
    bot = create_bot(make_settings(environment="development", telegram_test_environment=True))
    try:
        assert "/test/" in bot.session.api.base
    finally:
        await bot.session.close()


async def test_production_bot_talks_to_the_main_api() -> None:
    bot = create_bot(make_settings())
    try:
        assert bot.session.api.base == "https://api.telegram.org/bot{token}/{method}"
    finally:
        await bot.session.close()
