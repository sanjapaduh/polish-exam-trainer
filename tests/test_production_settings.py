"""The production bot refuses to start with unsafe or development settings."""

from polish_exam_trainer.config import production_problems
from tests.factories import make_settings

SAFE: dict[str, object] = {
    "admin_ids": [111],
    "database_url": "postgresql+asyncpg://bot:Strong-Pass-123@postgres:5432/bot",
}


def test_a_safe_production_config_has_no_problems() -> None:
    assert production_problems(make_settings(**SAFE)) == []


def test_admins_are_required_to_receive_alerts() -> None:
    problems = production_problems(make_settings(**{**SAFE, "admin_ids": []}))

    assert any("ADMIN_IDS" in p for p in problems)


def test_the_default_database_password_is_refused() -> None:
    url = "postgresql+asyncpg://bot:bot@postgres:5432/bot"

    problems = production_problems(make_settings(**{**SAFE, "database_url": url}))

    assert any("DATABASE_URL" in p for p in problems)


def test_development_settings_are_not_checked() -> None:
    assert production_problems(make_settings(environment="development")) == []
