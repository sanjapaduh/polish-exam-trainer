"""Deletion marks: people who used /delete_me do not come back after a restore from a copy.

A backup copy taken before a deletion still holds the person's profile. So /delete_me writes
a mark to a file OUTSIDE the database (DELETION_MARKS_FILE, its own folder on the server):
an HMAC-SHA256 of the Telegram ID with a separate key (DELETION_HMAC_KEY) and the time.
The ID itself is never written. At every start the bot deletes again each profile that has
a mark and was created BEFORE it; a person who registered again later keeps the new profile.
Running it again changes nothing. Marks older than DELETION_MARKS_KEEP_DAYS (30) are dropped:
copies live 14 days, so an older mark has nothing left to match.

The daily backup encrypts the file next to the database copy, so the owner's computer has it
too. Deletions after the last downloaded copy can be lost if the whole server is lost (about
one day); the owner accepted this risk.
"""

import hashlib
import hmac
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.services.account import AccountService

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class ApplyReport:
    deleted: int
    # Paid purchases of re-deleted profiles: the copy may predate their refund. Admins check
    # them in /purchases; nothing is refunded here.
    paid_purchases: int


class DeletionMarks:
    def __init__(self, path: Path, *, key: str, keep_days: int, clock: Clock = utcnow) -> None:
        self._path = path
        self._key = key.encode("utf-8")
        self._keep = timedelta(days=keep_days)
        self._clock = clock

    def fingerprint(self, telegram_id: int) -> str:
        return hmac.new(self._key, str(telegram_id).encode("ascii"), hashlib.sha256).hexdigest()

    def load(self) -> dict[str, datetime]:
        """Fresh marks: fingerprint -> the latest deletion time. A broken line is skipped."""
        if not self._path.exists():
            return {}
        try:
            text = self._path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            logger.exception("Could not read the deletion marks file")
            return {}
        oldest = self._clock() - self._keep
        marks: dict[str, datetime] = {}
        for line in text.splitlines():
            try:
                item = json.loads(line)
                fingerprint, at = str(item["h"]), datetime.fromisoformat(item["at"])
            except (ValueError, KeyError, TypeError):
                logger.warning("Skipping a broken line in the deletion marks file")
                continue
            if at >= oldest and (fingerprint not in marks or at > marks[fingerprint]):
                marks[fingerprint] = at
        return marks

    def record(self, telegram_id: int) -> None:
        """Add a mark for now and drop old ones. Written atomically (temporary file, rename)."""
        marks = self.load()
        marks[self.fingerprint(telegram_id)] = self._clock()
        self.save(marks)

    def save(self, marks: dict[str, datetime]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        part = self._path.with_name(self._path.name + ".part")
        lines = [json.dumps({"h": h, "at": at.isoformat()}) for h, at in sorted(marks.items())]
        part.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        os.replace(part, self._path)


def marks_from_settings(settings: Settings, *, clock: Clock = utcnow) -> DeletionMarks | None:
    """None if the key or the file is not set (production then alerts the admins)."""
    if settings.deletion_hmac_key is None or settings.deletion_marks_file is None:
        return None
    return DeletionMarks(
        settings.deletion_marks_file,
        key=settings.deletion_hmac_key.get_secret_value(),
        keep_days=settings.deletion_marks_keep_days,
        clock=clock,
    )


async def apply_deletion_marks(session: AsyncSession, marks: DeletionMarks) -> ApplyReport:
    """Delete again every profile created before its deletion mark. Safe to run any time."""
    fresh = marks.load()
    if not fresh:
        return ApplyReport(deleted=0, paid_purchases=0)
    rows = await session.execute(select(User.id, User.telegram_id, User.created_at))
    targets = []
    for user_id, telegram_id, created_at in rows.all():
        deleted_at = fresh.get(marks.fingerprint(telegram_id))
        if deleted_at is not None and created_at < deleted_at:
            targets.append((user_id, telegram_id))

    paid = 0
    accounts = AccountService(session)
    for user_id, telegram_id in targets:
        paid += int(
            (
                await session.execute(
                    select(func.count()).where(
                        Purchase.user_id == user_id, Purchase.status == PurchaseStatus.PAID
                    )
                )
            ).scalar_one()
        )
        await accounts.delete_user(telegram_id)
    # Rewrite the file without marks older than the keep period.
    marks.save(fresh)
    return ApplyReport(deleted=len(targets), paid_purchases=paid)
