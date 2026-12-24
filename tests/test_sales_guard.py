"""Without fresh backup copies (owner's computer AND external storage) only new sales close."""

from datetime import timedelta
from pathlib import Path
from typing import Any

from aiogram.methods import AnswerPreCheckoutQuery, SendMessage
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.admin_alerts import check_external_backup, check_sales_paused
from polish_exam_trainer.config import (
    EXTERNAL_MARKER,
    OFFSITE_MARKER,
    backups_fresh_for_sales,
    production_problems,
)
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.payments import (
    PaymentService,
    PreCheckoutError,
    RefundStatus,
    SaleMode,
    build_payload,
)
from tests.factories import FakeClock, make_settings, make_user
from tests.test_payment_handlers import (
    NOW,
    T,
    command,
    pre_checkout,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
)

SAFE: dict[str, Any] = {
    "admin_ids": [111],
    "database_url": "postgresql+asyncpg://bot:Strong-Pass-123@postgres:5432/bot",
}


def mark(backup_dir: Path, *, offsite_days: float | None, external_days: float | None) -> None:
    for name, days in ((OFFSITE_MARKER, offsite_days), (EXTERNAL_MARKER, external_days)):
        path = backup_dir / name
        if days is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text((NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ\n"))


# --- the rule ------------------------------------------------------------------------


def test_local_runs_without_a_backup_folder_are_not_limited() -> None:
    assert backups_fresh_for_sales(make_settings(), NOW) is True


def test_both_fresh_copies_open_sales(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=1, external_days=1)

    assert backups_fresh_for_sales(make_settings(backup_dir=tmp_path), NOW) is True


def test_a_copy_on_the_owners_computer_alone_is_not_enough(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=1, external_days=None)

    assert backups_fresh_for_sales(make_settings(backup_dir=tmp_path), NOW) is False


def test_an_external_copy_alone_is_not_enough(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=None, external_days=1)

    assert backups_fresh_for_sales(make_settings(backup_dir=tmp_path), NOW) is False


def test_copies_older_than_3_days_close_sales(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=1, external_days=3.01)

    assert backups_fresh_for_sales(make_settings(backup_dir=tmp_path), NOW) is False


# --- the payment service -------------------------------------------------------------------


async def test_stale_copies_close_new_sales_and_fresh_ones_reopen_them(
    session: AsyncSession, tmp_path: Path
) -> None:
    user = await make_user(session)
    settings = make_settings(presale_enabled=True, backup_dir=tmp_path)
    payments = PaymentService(session, settings, clock=FakeClock(NOW))
    await payments.accept_terms(user)
    payload = build_payload(SaleMode.PRESALE, "2027-03")

    mark(tmp_path, offsite_days=1, external_days=None)
    assert (await payments.offer(user)).mode == SaleMode.NONE
    assert await payments.check_pre_checkout(user.telegram_id, payload, "XTR", 500) == (
        PreCheckoutError.SALES_PAUSED
    )

    mark(tmp_path, offsite_days=1, external_days=1)  # the next backup arrived
    assert (await payments.offer(user)).mode == SaleMode.PRESALE
    assert await payments.check_pre_checkout(user.telegram_id, payload, "XTR", 500) is None


async def test_existing_buyers_keep_access_and_refunds_while_sales_are_closed(
    session: AsyncSession, tmp_path: Path
) -> None:
    user = await make_user(session)
    settings = make_settings(presale_enabled=True, backup_dir=tmp_path)
    payments = PaymentService(session, settings, clock=FakeClock(NOW))
    mark(tmp_path, offsite_days=None, external_days=None)

    # A payment that already passed pre-checkout is still recorded.
    result = await payments.record_payment(
        user.telegram_id, "charge-1", build_payload(SaleMode.PRESALE, "2027-03"), 500
    )
    assert result.created is True
    assert await payments.active_purchase(user) is not None

    async def refunder(_: int, __: str) -> None:
        return None

    assert await payments.request_refund(user, refunder) == RefundStatus.REFUNDED


# --- restart without fresh copies ------------------------------------------------------------


def test_the_bot_starts_without_fresh_copies(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=None, external_days=None)
    settings = make_settings(**SAFE, presale_enabled=True, backup_dir=tmp_path)

    assert production_problems(settings, now=NOW) == []


async def test_after_a_restart_without_copies_only_sales_are_closed(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    tmp_path: Path,
) -> None:
    mark(tmp_path, offsite_days=10, external_days=None)
    dispatcher, bot, recorder = await start(
        session_factory, presale_enabled=True, backup_dir=tmp_path
    )

    await dispatcher.feed_update(bot, command(1, "/buy"))
    assert recorder.sent(SendMessage)[-1].text == T.t("ru", "sale_not_open")

    await dispatcher.feed_update(bot, pre_checkout(2))
    [answer] = recorder.sent(AnswerPreCheckoutQuery)
    assert answer.ok is False
    assert answer.error_message == T.t("ru", "sales_paused")

    for n, text in enumerate(["/terms", "/paysupport", "/quiz"], start=3):
        await dispatcher.feed_update(bot, command(n, text))
    assert len(recorder.sent(SendMessage)) == 4  # every command still answers

    await dispatcher.feed_update(bot, command(10, "/delete_me"))
    assert recorder.sent(SendMessage)[-1].text == T.t("ru", "delete_confirm")

    async with session_factory() as session:
        assert int((await session.execute(select(func.count()).select_from(User))).scalar_one())
        assert not (
            await session.execute(select(Purchase).where(Purchase.status == PurchaseStatus.PAID))
        ).first()


# --- admin messages -------------------------------------------------------------------------


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> None:
        self.messages.append((chat_id, text))


async def test_admin_hears_that_sales_are_closed(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=1, external_days=None)
    bot = FakeBot()
    settings = make_settings(admin_ids=[111], presale_enabled=True, backup_dir=tmp_path)

    await check_sales_paused(bot, settings, Translator(), clock=lambda: NOW)  # type: ignore[arg-type]

    [(chat_id, text)] = bot.messages
    assert chat_id == 111
    assert text.startswith(T.t("ru", "admin_sales_paused", offsite="", external="")[:20])


async def test_no_sales_message_when_nothing_is_sold_or_copies_are_fresh(tmp_path: Path) -> None:
    bot = FakeBot()
    mark(tmp_path, offsite_days=None, external_days=None)
    await check_sales_paused(
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[111], backup_dir=tmp_path),  # presale off
        Translator(),
        clock=lambda: NOW,
    )
    mark(tmp_path, offsite_days=1, external_days=1)
    await check_sales_paused(
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[111], presale_enabled=True, backup_dir=tmp_path),
        Translator(),
        clock=lambda: NOW,
    )

    assert bot.messages == []


async def test_external_storage_warning_only_when_it_is_configured(tmp_path: Path) -> None:
    mark(tmp_path, offsite_days=1, external_days=5)
    bot = FakeBot()

    await check_external_backup(
        bot,  # type: ignore[arg-type]
        make_settings(admin_ids=[111], backup_dir=tmp_path),
        Translator(),
        clock=lambda: NOW,
    )
    assert bot.messages == []

    await check_external_backup(
        bot,  # type: ignore[arg-type]
        make_settings(
            admin_ids=[111], backup_dir=tmp_path, backup_rclone_remote="storage:polish-exam"
        ),
        Translator(),
        clock=lambda: NOW,
    )
    [(_, text)] = bot.messages
    assert "05.01.2027" in text
