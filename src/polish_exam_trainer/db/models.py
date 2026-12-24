from datetime import date, datetime

from sqlalchemy import BigInteger, ForeignKey, String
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
