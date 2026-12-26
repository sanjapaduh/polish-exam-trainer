"""Logs hold no Telegram IDs and no SQL parameters."""

import logging

import pytest

from polish_exam_trainer.db.session import create_engine
from polish_exam_trainer.logging_setup import RedactingFormatter

TELEGRAM_ID = 987654321


def _record(message: str, *args: object, exc: BaseException | None = None) -> logging.LogRecord:
    exc_info = (type(exc), exc, exc.__traceback__) if exc is not None else None
    return logging.LogRecord("test", logging.ERROR, __file__, 1, message, args, exc_info)


def test_sql_parameters_are_hidden() -> None:
    engine = create_engine("postgresql+asyncpg://bot:secret@localhost:5432/bot")
    assert engine.sync_engine.hide_parameters is True


def test_telegram_ids_are_removed_from_messages() -> None:
    text = RedactingFormatter("%(message)s").format(_record("user %s failed", TELEGRAM_ID))
    assert str(TELEGRAM_ID) not in text


def test_telegram_ids_are_removed_from_tracebacks() -> None:
    try:
        raise ValueError(f"Key (telegram_id)=({TELEGRAM_ID}) already exists")
    except ValueError as error:
        record = _record("database error", exc=error)
    text = RedactingFormatter("%(message)s").format(record)
    assert "database error" in text and "ValueError" in text
    assert str(TELEGRAM_ID) not in text


@pytest.mark.parametrize(
    "message", ["failed for user 987654321.", "user_987654321 failed", "id987654321", "(987654321)"]
)
def test_ids_next_to_punctuation_or_letters_are_removed(message: str) -> None:
    text = RedactingFormatter("%(message)s").format(_record(message))
    assert str(TELEGRAM_ID) not in text


def test_short_numbers_stay() -> None:
    text = RedactingFormatter("%(message)s").format(_record("%d tasks, %d ms", 50, 1234))
    assert text == "50 tasks, 1234 ms"
