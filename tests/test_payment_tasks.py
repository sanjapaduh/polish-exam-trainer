"""Daily payment tasks: automatic presale refund and the reminder to re-check exam dates."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from polish_exam_trainer.bot.admin_alerts import run_daily_payment_tasks
from polish_exam_trainer.db import models  # noqa: F401  (registers tables)
from polish_exam_trainer.db.base import Base
from polish_exam_trainer.db.models import Purchase, PurchaseStatus
from polish_exam_trainer.domain.payment_rules import B1_SESSIONS_2027
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.payments import PaymentService, SaleMode, build_payload
from tests.factories import make_settings, make_user

ADMIN = 9999
BEFORE_START = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
AT_START = datetime(2027, 2, 1, 8, 0, tzinfo=UTC)


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []
        self.refunds: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> None:
        self.messages.append((chat_id, text))

    async def refund_star_payment(self, user_id: int, telegram_payment_charge_id: str) -> bool:
        self.refunds.append((user_id, telegram_payment_charge_id))
        return True


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def presale_purchase(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        user = await make_user(session)
        await PaymentService(
            session, make_settings(presale_enabled=True), clock=lambda: BEFORE_START
        ).record_payment(
            user.telegram_id, "charge-1", build_payload(SaleMode.PRESALE, "2027-03"), 500
        )


async def test_nothing_to_report_on_a_normal_day(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await presale_purchase(session_factory)
    bot = FakeBot()
    fresh = B1_SESSIONS_2027.model_copy(update={"verified_at": date(2027, 1, 5)})
    settings = make_settings(admin_ids=[ADMIN], presale_enabled=True, exam_schedule=fresh)

    await run_daily_payment_tasks(
        bot,  # type: ignore[arg-type]
        session_factory,
        settings,
        Translator(),
        clock=lambda: BEFORE_START,
    )

    assert bot.messages == []
    assert bot.refunds == []


async def test_admins_are_reminded_about_stale_exam_dates(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    bot = FakeBot()
    settings = make_settings(admin_ids=[ADMIN])  # dates verified 2026-12-24

    await run_daily_payment_tasks(
        bot,  # type: ignore[arg-type]
        session_factory,
        settings,
        Translator(),
        clock=lambda: datetime(2027, 1, 25, 9, 0, tzinfo=UTC),  # 32 days later
    )

    [(chat_id, text)] = bot.messages
    assert chat_id == ADMIN
    assert B1_SESSIONS_2027.source_url in text


async def test_presale_is_refunded_automatically_at_the_start(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await presale_purchase(session_factory)
    bot = FakeBot()
    fresh = B1_SESSIONS_2027.model_copy(update={"verified_at": date(2027, 1, 20)})
    settings = make_settings(admin_ids=[ADMIN], presale_enabled=True, exam_schedule=fresh)

    for _ in range(2):  # running twice must not refund twice
        await run_daily_payment_tasks(
            bot,  # type: ignore[arg-type]
            session_factory,
            settings,
            Translator(),
            clock=lambda: AT_START,
        )

    assert bot.refunds == [(1001, "charge-1")]
    async with session_factory() as session:
        purchase = (await session.execute(select(Purchase))).scalar_one()
    assert purchase.status == PurchaseStatus.REFUNDED
    assert len(bot.messages) == 1  # one admin summary, only when something was refunded
