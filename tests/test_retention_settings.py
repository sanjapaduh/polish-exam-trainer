"""Retention terms live in the settings; automatic deletion stays off for now."""

import pytest
from pydantic import ValidationError

from tests.factories import make_settings


def test_retention_terms_have_defaults() -> None:
    settings = make_settings()
    assert settings.retention_autodelete_enabled is False
    assert settings.backup_keep_days == 14
    assert settings.retention_writing_days == 90
    assert settings.retention_inactive_user_days > 0
    assert settings.retention_events_days > 0
    assert settings.retention_purchases_days > 0


def test_terms_can_be_changed_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETENTION_INACTIVE_USER_DAYS", "365")
    assert make_settings().retention_inactive_user_days == 365


def test_automatic_deletion_cannot_be_switched_on_yet() -> None:
    with pytest.raises(ValidationError, match="RETENTION_AUTODELETE_ENABLED"):
        make_settings(retention_autodelete_enabled=True)
