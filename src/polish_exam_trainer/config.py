"""Application settings, read from environment variables (and `.env` locally)."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import (
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from polish_exam_trainer.domain.payment_rules import B1_SESSIONS_2027, ExamSchedule
from polish_exam_trainer.domain.quiz_rules import CITIZENSHIP_RULES, DEV_RULES, QuizRules

# Sample questions shipped with the repository (always drafts).
SAMPLE_CONTENT_DIR = Path(__file__).resolve().parents[2] / "content"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    # "development" enables /dev_quiz with draft questions. Never use it in production.
    environment: Literal["development", "production"] = "production"
    # Telegram's separate test environment (test accounts, test Stars). Development only.
    telegram_test_environment: bool = False
    # Development only: the full quiz (/quiz, the menu button) also takes draft questions,
    # marked as drafts, so every feature can be tried before questions are reviewed.
    dev_drafts_in_quiz: bool = False
    database_url: str = "postgresql+asyncpg://bot:bot@localhost:5432/bot"
    redis_url: str = "redis://localhost:6379/0"
    # How long the dialog state (language, link parameters before consent) lives in Redis.
    fsm_ttl_seconds: PositiveInt = 24 * 60 * 60
    # JSON list in the environment, e.g. ADMIN_IDS=[123456789]
    admin_ids: list[int] = []
    privacy_policy_url: str | None = None
    log_level: str = "INFO"

    # Backup folder (mounted read-only into the bot in production): the bot reads the mark
    # left by the offsite copy job. Not set locally.
    backup_dir: Path | None = None
    # rclone destination for encrypted copies, e.g. ovh:polish-exam-backups (empty: not set up).
    backup_rclone_remote: str | None = None

    # Folder with the full question base. It is kept outside git.
    questions_dir: Path | None = None
    # JSON in the environment, e.g. CITIZENSHIP_QUIZ={"time_limit_minutes": 50, "sections": [...]}
    citizenship_quiz: QuizRules = CITIZENSHIP_RULES
    dev_quiz: QuizRules = DEV_RULES

    # Mistakes reviewed in full for everyone; the rest open after an invited friend finishes.
    free_review_items: NonNegativeInt = 3
    # B1 trainer: free tasks for users without access, tasks per training, /grant default days.
    trainer_free_tasks: NonNegativeInt = 5
    trainer_training_size: PositiveInt = 10
    trainer_grant_days: PositiveInt = 30
    # Result cards drawn at the same time; the rest wait in a queue (memory on small servers).
    card_render_limit: PositiveInt = 1
    # Admins are told when 95% of button presses in the window take longer than the limit;
    # not below the minimum number of presses, at most once per the alert interval.
    slow_button_p95_seconds: PositiveFloat = 2.0
    slow_button_window_minutes: PositiveInt = 10
    slow_button_min_presses: PositiveInt = 30
    slow_button_alert_every_minutes: PositiveInt = 60
    # Admin warnings: questions expiring within N days, sections with fewer spare questions.
    question_expiry_notice_days: NonNegativeInt = 14
    min_spare_questions: NonNegativeInt = 2
    # Language of these warnings (admins may not be bot users).
    default_admin_language: Literal["ru", "uk"] = "ru"

    # --- Paid access (Telegram Stars). Every switch is off until the owner turns it on. ---
    # Presale: selling before the trainer (stages 6-7) is ready, with a start date and refunds.
    presale_enabled: bool = False
    # Regular sale: only once the trainer works.
    sales_enabled: bool = False
    trainer_enabled: bool = False
    price_stars: PositiveInt = 500
    presale_start_date: date = date(2027, 2, 1)
    presale_limit: PositiveInt = 20
    # Refunds on request until max(payment, presale start) + this many days.
    refund_window_days: NonNegativeInt = 14
    # Sessions closer than this are not offered.
    min_days_before_session: NonNegativeInt = 14
    # JSON in the environment; dates come with their source and the day they were checked.
    exam_schedule: ExamSchedule = B1_SESSIONS_2027
    # Remind admins to re-check the dates when they are older than this.
    schedule_max_age_days: PositiveInt = 30
    # Where buyers get help, shown in /paysupport, e.g. @your_support_account.
    support_contact: str | None = None
    # Rate limit: at most this many updates per user per window (payments are never limited).
    rate_limit_updates: PositiveInt = 20
    rate_limit_window_seconds: PositiveInt = 10

    # --- Retention (days). The terms are written down here and in the privacy policy;
    # automatic deletion is not built yet and must stay off (RETENTION_AUTODELETE_ENABLED).
    retention_autodelete_enabled: bool = False
    # Profile, attempts and trainer data of a user who has not used the bot for this long.
    retention_inactive_user_days: PositiveInt = 730
    # Analytics events (without user_id after /delete_me).
    retention_events_days: PositiveInt = 730
    # Purchase records (accounting, refunds): 5 years.
    retention_purchases_days: PositiveInt = 1825
    # Written works checked by AI (stage 7).
    retention_writing_days: PositiveInt = 90
    # Database copies: on the server, on the owner's computer and in external storage alike.
    # The backup service reads BACKUP_KEEP_DAYS from .env; the owner's computer has its own
    # setting with the same default (pull-backups.ps1 -KeepDays 14): change both together.
    backup_keep_days: PositiveInt = 14

    # Deletion marks (services/deletion_marks.py): after a restore from a copy, people who
    # used /delete_me are deleted again. The key is separate from everything else; keep it
    # with the second copy of the age key. Without it production alerts the admins.
    deletion_hmac_key: SecretStr | None = None
    deletion_marks_file: Path | None = None
    deletion_marks_keep_days: PositiveInt = 30

    # Bump when /terms changes; acceptance is stored with this version.
    terms_version: str = "2026-12-25"

    @model_validator(mode="after")
    def test_environment_only_in_development(self) -> "Settings":
        if self.telegram_test_environment and self.environment != "development":
            raise ValueError("TELEGRAM_TEST_ENVIRONMENT needs ENVIRONMENT=development")
        return self

    @model_validator(mode="after")
    def drafts_in_quiz_only_in_development(self) -> "Settings":
        if self.dev_drafts_in_quiz and self.environment != "development":
            raise ValueError("DEV_DRAFTS_IN_QUIZ is allowed only with ENVIRONMENT=development")
        return self

    @model_validator(mode="after")
    def deletion_key_is_long(self) -> "Settings":
        key = self.deletion_hmac_key
        if key is not None and len(key.get_secret_value()) < 32:
            raise ValueError("DELETION_HMAC_KEY must have at least 32 characters")
        return self

    @field_validator("deletion_hmac_key", "deletion_marks_file", mode="before")
    @classmethod
    def empty_means_unset(cls, value: object) -> object:
        # "DELETION_HMAC_KEY=" in .env.server.example: the bot starts and alerts the admins.
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def no_automatic_deletion_yet(self) -> "Settings":
        if self.retention_autodelete_enabled:
            raise ValueError(
                "RETENTION_AUTODELETE_ENABLED: automatic deletion is not built yet, keep it false"
            )
        return self

    @model_validator(mode="after")
    def sale_needs_trainer(self) -> "Settings":
        if self.sales_enabled and not self.trainer_enabled:
            raise ValueError("SALES_ENABLED needs TRAINER_ENABLED: use PRESALE_ENABLED before that")
        return self


DEFAULT_DATABASE_PASSWORDS = {"bot", "postgres", "password", ""}


# Marks in the backup folder, each with one UTC time (2026-12-24T03:15:00Z):
# OFFSITE_PULLED_AT  - newest copy downloaded by the owner's Windows computer;
# EXTERNAL_COPIED_AT - newest copy uploaded to external storage (written by backup.sh).
OFFSITE_MARKER = "OFFSITE_PULLED_AT"
EXTERNAL_MARKER = "EXTERNAL_COPIED_AT"
OFFSITE_MAX_AGE = timedelta(days=3)


def _read_mark(backup_dir: Path, name: str) -> datetime | None:
    try:
        text = (backup_dir / name).read_text(encoding="utf-8").strip()
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (OSError, ValueError):
        return None


def offsite_pulled_at(backup_dir: Path) -> datetime | None:
    """When a backup was last copied to the owner's computer, or None if unknown."""
    return _read_mark(backup_dir, OFFSITE_MARKER)


def external_copied_at(backup_dir: Path) -> datetime | None:
    """When a backup was last uploaded to external storage, or None if unknown."""
    return _read_mark(backup_dir, EXTERNAL_MARKER)


def backups_fresh_for_sales(settings: "Settings", now: datetime) -> bool:
    """New sales need a copy from the last 3 days on the owner's computer AND in external storage.

    Only checked where backups exist (BACKUP_DIR is set, i.e. production); local runs pass.
    """
    if settings.backup_dir is None:
        return True
    marks = (offsite_pulled_at(settings.backup_dir), external_copied_at(settings.backup_dir))
    return all(mark is not None and now - mark <= OFFSITE_MAX_AGE for mark in marks)


def production_problems(settings: Settings, *, now: datetime | None = None) -> list[str]:
    """Reasons the production bot must not start. Empty list: safe to start.

    Development settings (ENVIRONMENT=development) are not checked here. Missing backup copies
    never stop the bot: they only close new sales (see backups_fresh_for_sales).
    """
    if settings.environment != "production":
        return []
    problems = []
    if not settings.admin_ids:
        problems.append("ADMIN_IDS is empty: nobody would receive error and backup alerts")
    password = make_url(settings.database_url).password or ""
    if password in DEFAULT_DATABASE_PASSWORDS:
        problems.append("DATABASE_URL uses a default password: set POSTGRES_PASSWORD")
    return problems
