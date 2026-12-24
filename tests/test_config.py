import pytest
from pydantic import ValidationError

from polish_exam_trainer.config import Settings


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("BOT_TOKEN", "123:secret-token")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/app")
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/1")
    monkeypatch.setenv("ADMIN_IDS", "[111, 222]")
    return monkeypatch


def test_settings_are_read_from_environment(env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.bot_token.get_secret_value() == "123:secret-token"
    assert settings.database_url == "postgresql+asyncpg://u:p@db:5432/app"
    assert settings.redis_url == "redis://cache:6379/1"
    assert settings.admin_ids == [111, 222]


def test_bot_token_is_hidden_in_repr(env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert "secret-token" not in repr(settings)
    assert "secret-token" not in str(settings)


def test_bot_token_is_required(env: pytest.MonkeyPatch) -> None:
    env.delenv("BOT_TOKEN")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_admin_ids_default_to_empty(env: pytest.MonkeyPatch) -> None:
    env.delenv("ADMIN_IDS")

    assert Settings(_env_file=None).admin_ids == []
