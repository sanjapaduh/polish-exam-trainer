"""/stats: the funnel by traffic source, unique users, conversion from consent."""

from datetime import UTC, datetime, timedelta

from aiogram.methods import SendMessage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.db.models import Event
from polish_exam_trainer.services.stats import StatsService
from tests.factories import FakeClock, make_user
from tests.test_payment_handlers import (
    ADMIN_ID,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
)

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


async def add(
    session: AsyncSession,
    name: str,
    user_id: int | None,
    source: str | None,
    when: datetime = NOW,
) -> None:
    session.add(Event(name=name, user_id=user_id, source=source, created_at=when))
    await session.commit()


async def test_funnel_counts_unique_users_by_source(session: AsyncSession) -> None:
    alice = await make_user(session, 1001, source="facebook_01")
    bob = await make_user(session, 1002, source="facebook_01")
    carol = await make_user(session, 1003, source=None)
    for user in (alice, bob):
        await add(session, "consent_given", user.id, "facebook_01")
    await add(session, "consent_given", carol.id, None)
    await add(session, "quiz_started", alice.id, "facebook_01")
    await add(session, "quiz_started", alice.id, "facebook_01")  # second attempt: same user
    await add(session, "quiz_started", bob.id, "facebook_01")
    await add(session, "quiz_finished", alice.id, "facebook_01")
    await add(session, "result_shared", alice.id, "facebook_01")
    await add(session, "result_shared", alice.id, "facebook_01")
    await add(session, "referral_joined", alice.id, "facebook_01")  # alice brought a friend
    await add(session, "waitlist_joined", bob.id, "facebook_01")
    await add(session, "start", None, "facebook_01")
    await add(session, "start", None, "facebook_01")

    rows = {row.source: row for row in await StatsService(session, clock=FakeClock(NOW)).funnel()}

    fb = rows["facebook_01"]
    assert (fb.starts, fb.consent, fb.started, fb.finished) == (2, 2, 2, 1)
    assert (fb.shared, fb.referred, fb.waitlist) == (1, 1, 1)
    assert rows["direct"].consent == 1


async def test_deleted_users_events_still_count(session: AsyncSession) -> None:
    await add(session, "consent_given", None, "instagram")
    await add(session, "consent_given", None, "instagram")

    [row] = await StatsService(session, clock=FakeClock(NOW)).funnel()

    assert (row.source, row.consent) == ("instagram", 2)


async def test_period_in_days(session: AsyncSession) -> None:
    user = await make_user(session)
    await add(session, "consent_given", user.id, "old", NOW - timedelta(days=8))
    await add(session, "consent_given", user.id, "new", NOW - timedelta(days=1))

    rows = await StatsService(session, clock=FakeClock(NOW)).funnel(days=7)

    assert [row.source for row in rows] == ["new"]


async def test_stats_command_is_admin_only(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory)  # consent from facebook_01

    await dispatcher.feed_update(bot, command(1, "/stats"))
    assert recorder.sent(SendMessage) == []

    await dispatcher.feed_update(bot, command(2, "/stats", telegram_id=ADMIN_ID))
    [report] = recorder.sent(SendMessage)
    assert report.chat_id == ADMIN_ID
    assert "facebook_01" in report.text
