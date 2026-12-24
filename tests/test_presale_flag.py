"""Presale is off unless explicitly switched on (the payment flow itself comes in stage 4)."""

import pytest

from polish_exam_trainer.config import Settings
from tests.factories import make_settings


def test_presale_is_off_by_default() -> None:
    assert make_settings().presale_enabled is False


def test_presale_can_be_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv("PRESALE_ENABLED", "true")

    assert Settings(_env_file=None).presale_enabled is True
