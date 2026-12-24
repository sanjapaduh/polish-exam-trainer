"""Pure rules for paid access: exam sessions, access end, refund window, stale dates."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from polish_exam_trainer.config import Settings
from polish_exam_trainer.domain.payment_rules import (
    B1_SESSIONS_2027,
    access_until,
    find_session,
    next_session,
    refund_deadline,
    schedule_is_stale,
    sessions_on_sale,
    warsaw_today,
)
from tests.factories import make_settings


def test_2027_sessions_with_source() -> None:
    sessions = [(s.code, s.first_day, s.last_day) for s in B1_SESSIONS_2027.sessions]

    assert sessions == [
        ("2027-03", date(2027, 3, 6), date(2027, 3, 7)),
        ("2027-04", date(2027, 4, 24), date(2027, 4, 25)),
        ("2027-06", date(2027, 6, 12), date(2027, 6, 13)),
        ("2027-10", date(2027, 10, 2), date(2027, 10, 3)),
        ("2027-11", date(2027, 11, 27), date(2027, 11, 28)),
    ]
    assert B1_SESSIONS_2027.source_url == (
        "https://certyfikatpolski.pl/terminy-sesji-egzaminacyjnych-w-2027-roku/"
    )
    assert B1_SESSIONS_2027.verified_at == date(2026, 12, 24)


def test_access_ends_at_23_59_warsaw_time_in_winter() -> None:
    march = find_session(B1_SESSIONS_2027, "2027-03")
    assert march is not None

    assert access_until(march) == datetime(2027, 3, 7, 22, 59, 59, tzinfo=UTC)  # CET, UTC+1


def test_access_ends_at_23_59_warsaw_time_in_summer() -> None:
    june = find_session(B1_SESSIONS_2027, "2027-06")
    assert june is not None

    assert access_until(june) == datetime(2027, 6, 13, 21, 59, 59, tzinfo=UTC)  # CEST, UTC+2


def test_warsaw_date_differs_from_utc_late_in_the_evening() -> None:
    assert warsaw_today(datetime(2027, 2, 19, 23, 30, tzinfo=UTC)) == date(2027, 2, 20)


@pytest.mark.parametrize(
    ("today", "first_offered"),
    [
        (date(2027, 2, 20), "2027-03"),  # 14 days before 6 March: still offered
        (date(2027, 2, 21), "2027-04"),  # 13 days: offer the next one
        (date(2027, 11, 13), "2027-11"),  # exactly 14 days before 27 November
    ],
)
def test_sessions_closer_than_14_days_are_not_offered(today: date, first_offered: str) -> None:
    offered = sessions_on_sale(B1_SESSIONS_2027, today, min_days=14)

    assert offered[0].code == first_offered


def test_no_sessions_left_at_the_end_of_the_year() -> None:
    assert sessions_on_sale(B1_SESSIONS_2027, date(2027, 11, 20), min_days=14) == []


def test_next_session() -> None:
    nxt = next_session(B1_SESSIONS_2027, "2027-03")
    assert nxt is not None
    assert nxt.code == "2027-04"
    assert next_session(B1_SESSIONS_2027, "2027-11") is None
    assert find_session(B1_SESSIONS_2027, "2030-01") is None


def test_presale_refund_window_runs_14_days_after_the_start() -> None:
    paid = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)

    deadline = refund_deadline(paid, start_date=date(2027, 2, 1), window_days=14)

    # Start: 1 February 00:00 in Warsaw = 31 January 23:00 UTC.
    assert deadline == datetime(2027, 1, 31, 23, 0, tzinfo=UTC) + timedelta(days=14)


def test_refund_window_after_the_start_counts_from_payment() -> None:
    paid = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)

    assert refund_deadline(paid, start_date=date(2027, 2, 1), window_days=14) == paid + timedelta(
        days=14
    )


def test_schedule_older_than_30_days_is_stale() -> None:
    verified = B1_SESSIONS_2027.verified_at

    assert schedule_is_stale(B1_SESSIONS_2027, verified + timedelta(days=30), 30) is False
    assert schedule_is_stale(B1_SESSIONS_2027, verified + timedelta(days=31), 30) is True


def test_payment_settings_defaults() -> None:
    settings = make_settings()

    assert settings.price_stars == 500
    assert settings.presale_enabled is False
    assert settings.sales_enabled is False
    assert settings.trainer_enabled is False
    assert settings.presale_start_date == date(2027, 2, 1)
    assert settings.presale_limit == 20
    assert settings.refund_window_days == 14
    assert settings.min_days_before_session == 14
    assert settings.schedule_max_age_days == 30
    assert settings.exam_schedule == B1_SESSIONS_2027
    assert settings.terms_version


def test_sales_cannot_be_enabled_before_the_trainer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv("SALES_ENABLED", "true")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)

    monkeypatch.setenv("TRAINER_ENABLED", "true")
    assert Settings(_env_file=None).sales_enabled is True
