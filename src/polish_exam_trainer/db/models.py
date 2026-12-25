from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, BigInteger, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from polish_exam_trainer.db.base import Base, utcnow


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    language: Mapped[str | None] = mapped_column(String(2))
    referral_code: Mapped[str] = mapped_column(String(16), unique=True)
    source: Mapped[str | None] = mapped_column(String(64))
    referred_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data_consent_at: Mapped[datetime | None]
    data_consent_declined_at: Mapped[datetime | None]
    reminders_consent_at: Mapped[datetime | None]
    exam_date: Mapped[date | None]
    # Set once, when this invited user first finishes the quiz and the inviter gets credit.
    invite_credited_at: Mapped[datetime | None]
    # Purchase terms (/terms) accepted before paying, and which version of them.
    terms_accepted_at: Mapped[datetime | None]
    terms_version: Mapped[str | None] = mapped_column(String(32))
    # Separate consent to one message when the B1 trainer goes on sale. Empty = not subscribed.
    waitlist_joined_at: Mapped[datetime | None]
    # Optional answer to "what is hardest on B1?", kept only while subscribed.
    waitlist_hardest: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Event(Base):
    """Analytics event. `user_id` is empty for events before the user's consent."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class QuestionStatus(StrEnum):
    DRAFT = "draft"  # written or generated, not checked yet
    REVIEWED = "reviewed"  # checked by a human; the only status shown to users
    ARCHIVED = "archived"  # no longer used


def _enum_values(enum: type[StrEnum]) -> list[str]:
    return [member.value for member in enum]


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    exam_type: Mapped[str] = mapped_column(String(32), index=True)
    section: Mapped[str] = mapped_column(String(64))
    status: Mapped[QuestionStatus] = mapped_column(
        Enum(QuestionStatus, native_enum=False, length=16, values_callable=_enum_values),
        default=QuestionStatus.DRAFT,
    )
    correct_option: Mapped[int]
    # Shuffle options in each attempt. Off for years and numbers that read better in order.
    shuffle_options: Mapped[bool] = mapped_column(default=True)
    # {"ru": {"text": ..., "options": [4 items], "explanation": ...}, "uk": {...}}
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    source_url: Mapped[str] = mapped_column(String(500))
    checked_at: Mapped[date | None]
    expires_at: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    exam_type: Mapped[str] = mapped_column(String(32))
    is_dev: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime]
    deadline_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    # {"history_geo_society": 21, ...}; filled when the attempt is finished
    section_scores: Mapped[dict[str, int] | None] = mapped_column(JSON)
    passed: Mapped[bool | None]
    # Telegram file_id of the result card, reused when the user shares it.
    card_file_id: Mapped[str | None] = mapped_column(String(255))


class Answer(Base):
    """One question of an attempt. Rows are created at start; the choice is filled in later."""

    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("attempt_id", "question_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("attempts.id", ondelete="CASCADE"), index=True
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    position: Mapped[int]
    # Original option numbers in the order shown, e.g. [2, 0, 3, 1]. Empty for rows made
    # before options were shuffled: those keep the original order.
    option_order: Mapped[list[int] | None] = mapped_column(JSON)
    # Always the ORIGINAL option number, so scoring and review do not depend on the shuffle.
    selected_option: Mapped[int | None]
    is_correct: Mapped[bool | None]
    answered_at: Mapped[datetime | None]


class PurchaseStatus(StrEnum):
    PAID = "paid"
    REFUNDED = "refunded"


class Purchase(Base):
    """One Telegram Stars payment for access to the B1 trainer.

    Kept after /delete_me without the link to the profile (user_id = NULL): Telegram needs
    telegram_user_id and the charge id for a refund, and accounting needs the record.
    """

    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger)
    product: Mapped[str] = mapped_column(String(32))
    amount_stars: Mapped[int]
    telegram_payment_charge_id: Mapped[str] = mapped_column(String(255), unique=True)
    invoice_payload: Mapped[str] = mapped_column(String(128))
    is_presale: Mapped[bool]
    session_code: Mapped[str] = mapped_column(String(16))
    access_until: Mapped[datetime]
    transfers_used: Mapped[int] = mapped_column(default=0)
    status: Mapped[PurchaseStatus] = mapped_column(
        Enum(PurchaseStatus, native_enum=False, length=16, values_callable=_enum_values),
        default=PurchaseStatus.PAID,
    )
    paid_at: Mapped[datetime]
    refunded_at: Mapped[datetime | None]
    # user | admin | auto_presale | over_limit | telegram
    refund_reason: Mapped[str | None] = mapped_column(String(32))


# --- B1 trainer (stage 6): reading and grammar ---------------------------------------


class B1Task(Base):
    """One B1 task from the YAML files. Same statuses as questions; users see only reviewed."""

    __tablename__ = "b1_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    section: Mapped[str] = mapped_column(String(16), index=True)  # reading | grammar
    kind: Mapped[str] = mapped_column(String(16))  # choice | gap
    topic: Mapped[str] = mapped_column(String(32))
    status: Mapped[QuestionStatus] = mapped_column(
        Enum(QuestionStatus, native_enum=False, length=16, values_callable=_enum_values),
        default=QuestionStatus.DRAFT,
    )
    # {"passage": str | None, "prompt": str, "options": [...] | None, "correct": int | None,
    #  "answers": [...] | None, "explanation": {"ru": ..., "uk": ...}}. Task text is Polish.
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class B1Training(Base):
    """A short training. Kept in the database, so it survives a restart of the bot."""

    __tablename__ = "b1_trainings"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Draft tasks included (development only).
    is_dev: Mapped[bool] = mapped_column(default=False)
    task_ids: Mapped[list[int]] = mapped_column(JSON)  # in the order shown
    position: Mapped[int] = mapped_column(default=0)  # the task waiting for an answer
    correct_count: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class B1Answer(Base):
    """Right or wrong only: a typed word is never stored."""

    __tablename__ = "b1_answers"
    __table_args__ = (UniqueConstraint("training_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    training_id: Mapped[int] = mapped_column(ForeignKey("b1_trainings.id", ondelete="CASCADE"))
    task_id: Mapped[int] = mapped_column(ForeignKey("b1_tasks.id"))
    position: Mapped[int]
    is_correct: Mapped[bool]
    answered_at: Mapped[datetime]


class B1Review(Base):
    """A task to repeat: step 0, 1, 2 come back after 1, 3, 7 days (domain/b1_rules.py)."""

    __tablename__ = "b1_reviews"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    task_id: Mapped[int] = mapped_column(ForeignKey("b1_tasks.id"), primary_key=True)
    step: Mapped[int]
    due_at: Mapped[datetime] = mapped_column(index=True)


class TrainerGrant(Base):
    """Trainer access given by an admin (/grant), e.g. for testers. Not a purchase."""

    __tablename__ = "trainer_grants"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    granted_by: Mapped[int] = mapped_column(BigInteger)  # the admin's Telegram ID
    granted_at: Mapped[datetime]
    expires_at: Mapped[datetime]
