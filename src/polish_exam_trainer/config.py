"""Application settings, read from environment variables (and `.env` locally)."""

from pathlib import Path
from typing import Literal

from pydantic import NonNegativeInt, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from polish_exam_trainer.domain.quiz_rules import CITIZENSHIP_RULES, DEV_RULES, QuizRules

# Sample questions shipped with the repository (always drafts).
SAMPLE_CONTENT_DIR = Path(__file__).resolve().parents[2] / "content"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    # "development" enables /dev_quiz with draft questions. Never use it in production.
    environment: Literal["development", "production"] = "production"
    database_url: str = "postgresql+asyncpg://bot:bot@localhost:5432/bot"
    redis_url: str = "redis://localhost:6379/0"
    # How long the dialog state (language, link parameters before consent) lives in Redis.
    fsm_ttl_seconds: PositiveInt = 24 * 60 * 60
    # JSON list in the environment, e.g. ADMIN_IDS=[123456789]
    admin_ids: list[int] = []
    privacy_policy_url: str | None = None
    log_level: str = "INFO"

    # Folder with the full question base. It is kept outside git.
    questions_dir: Path | None = None
    # JSON in the environment, e.g. CITIZENSHIP_QUIZ={"time_limit_minutes": 50, "sections": [...]}
    citizenship_quiz: QuizRules = CITIZENSHIP_RULES
    dev_quiz: QuizRules = DEV_RULES

    # Mistakes reviewed in full for everyone; the rest open after an invited friend finishes.
    free_review_items: NonNegativeInt = 3
    # Admin warnings: questions expiring within N days, sections with fewer spare questions.
    question_expiry_notice_days: NonNegativeInt = 14
    min_spare_questions: NonNegativeInt = 2
    # Language of these warnings (admins may not be bot users).
    default_admin_language: Literal["ru", "uk"] = "ru"

    # Stage 4: selling access before stages 6-7 are ready. Off until the owner switches it on.
    presale_enabled: bool = False
