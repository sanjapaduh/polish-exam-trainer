"""Rules for paid access: exam sessions, when access ends, the refund window, stale dates.

All calendar rules use Polish time (Europe/Warsaw); stored datetimes are UTC.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, model_validator

WARSAW = ZoneInfo("Europe/Warsaw")


class ExamSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str  # e.g. "2027-03"
    first_day: date
    last_day: date

    @model_validator(mode="after")
    def days_in_order(self) -> "ExamSession":
        if self.last_day < self.first_day:
            raise ValueError("last_day is before first_day")
        return self


class ExamSchedule(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_url: str
    verified_at: date  # when a person last compared the dates with the source
    sessions: tuple[ExamSession, ...]


B1_SESSIONS_2027 = ExamSchedule(
    source_url="https://certyfikatpolski.pl/terminy-sesji-egzaminacyjnych-w-2027-roku/",
    verified_at=date(2026, 12, 24),
    sessions=(
        ExamSession(code="2027-03", first_day=date(2027, 3, 6), last_day=date(2027, 3, 7)),
        ExamSession(code="2027-04", first_day=date(2027, 4, 24), last_day=date(2027, 4, 25)),
        ExamSession(code="2027-06", first_day=date(2027, 6, 12), last_day=date(2027, 6, 13)),
        ExamSession(code="2027-10", first_day=date(2027, 10, 2), last_day=date(2027, 10, 3)),
        ExamSession(code="2027-11", first_day=date(2027, 11, 27), last_day=date(2027, 11, 28)),
    ),
)


def warsaw_start_of(day: date) -> datetime:
    """00:00 of `day` in Warsaw, as UTC."""
    return datetime.combine(day, time.min, tzinfo=WARSAW).astimezone(UTC)


def warsaw_today(now: datetime) -> date:
    return now.astimezone(WARSAW).date()


def access_until(session: ExamSession) -> datetime:
    """Access lasts until 23:59:59 of the last exam day in Warsaw."""
    end = datetime.combine(session.last_day, time(23, 59, 59), tzinfo=WARSAW)
    return end.astimezone(UTC)


def sessions_on_sale(schedule: ExamSchedule, today: date, *, min_days: int) -> list[ExamSession]:
    """Sessions that start at least `min_days` from today; closer ones are too late to prepare."""
    return [s for s in schedule.sessions if (s.first_day - today).days >= min_days]


def find_session(schedule: ExamSchedule, code: str) -> ExamSession | None:
    return next((s for s in schedule.sessions if s.code == code), None)


def next_session(schedule: ExamSchedule, code: str) -> ExamSession | None:
    current = find_session(schedule, code)
    if current is None:
        return None
    later = [s for s in schedule.sessions if s.first_day > current.last_day]
    return min(later, key=lambda s: s.first_day, default=None)


def refund_deadline(paid_at: datetime, *, start_date: date, window_days: int) -> datetime:
    """Refunds on request until max(payment, trainer start) + window.

    A presale buyer can get a full refund before the start and for `window_days` after it;
    a buyer after the start has `window_days` from the payment.
    """
    return max(paid_at, warsaw_start_of(start_date)) + timedelta(days=window_days)


def schedule_is_stale(schedule: ExamSchedule, today: date, max_age_days: int) -> bool:
    return (today - schedule.verified_at).days > max_age_days
