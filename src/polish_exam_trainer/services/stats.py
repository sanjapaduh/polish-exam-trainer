"""Funnel by traffic source for /stats.

Unique users per step. Events of deleted users have no user_id: each such event counts as one.
`start` is recorded before consent without a user, so it is shown for reference only.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Event

DIRECT = "direct"

# Funnel step -> event name
STEPS = {
    "starts": "start",
    "consent": "consent_given",
    "started": "quiz_started",
    "finished": "quiz_finished",
    "shared": "result_shared",
    "referred": "referral_joined",  # recorded for the inviter
    "waitlist": "waitlist_joined",
}


@dataclass(frozen=True)
class FunnelRow:
    source: str
    starts: int = 0
    consent: int = 0
    started: int = 0
    finished: int = 0
    shared: int = 0
    referred: int = 0
    waitlist: int = 0


class StatsService:
    def __init__(self, session: AsyncSession, *, clock: Callable[[], datetime] = utcnow) -> None:
        self._session = session
        self._clock = clock

    async def funnel(self, days: int | None = None) -> list[FunnelRow]:
        users = func.count(distinct(Event.user_id)) + func.sum(
            case((Event.user_id.is_(None), 1), else_=0)
        )
        query = (
            select(Event.source, Event.name, users)
            .where(Event.name.in_(STEPS.values()))
            .group_by(Event.source, Event.name)
        )
        if days is not None:
            query = query.where(Event.created_at >= self._clock() - timedelta(days=days))

        by_source: dict[str, dict[str, int]] = {}
        step_of = {event: step for step, event in STEPS.items()}
        for source, name, count in (await self._session.execute(query)).all():
            by_source.setdefault(source or DIRECT, {})[step_of[name]] = int(count)

        rows = [FunnelRow(source=source, **steps) for source, steps in by_source.items()]
        return sorted(rows, key=lambda row: (-row.consent, row.source))


def total(rows: list[FunnelRow]) -> FunnelRow:
    return FunnelRow(
        source="total",
        **{step: sum(getattr(row, step) for row in rows) for step in STEPS},
    )
