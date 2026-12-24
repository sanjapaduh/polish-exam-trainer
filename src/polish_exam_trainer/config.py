"""Application settings, read from environment variables (and `.env` locally)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    database_url: str = "postgresql+asyncpg://bot:bot@localhost:5432/bot"
    redis_url: str = "redis://localhost:6379/0"
    # JSON list in the environment, e.g. ADMIN_IDS=[123456789]
    admin_ids: list[int] = []
    privacy_policy_url: str | None = None
    log_level: str = "INFO"
