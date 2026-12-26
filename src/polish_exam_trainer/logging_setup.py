"""Logging without personal data: Telegram IDs are masked in messages and tracebacks.

SQL parameters never reach the log at all (create_engine uses hide_parameters=True). This
formatter is the second line: any long number (a Telegram ID, also inside a database error
such as "Key (telegram_id)=(123456789)") is replaced before the line is written.
"""

import logging
import re

# Telegram IDs have 6 or more digits; durations, counts and years are shorter.
_LONG_NUMBER = re.compile(r"(?<!\d)\d{6,}(?!\d)")
MASK = "<id>"

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def redact(text: str) -> str:
    return _LONG_NUMBER.sub(MASK, text)


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def configure_logging(level: str) -> None:
    """Root logging for the bot: one stream handler with the redacting formatter."""
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter(LOG_FORMAT))
    logging.basicConfig(level=level, handlers=[handler], force=True)
