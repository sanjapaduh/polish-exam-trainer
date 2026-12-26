"""Deleted people do not come back after a restore from a backup copy.

/delete_me leaves a mark (an HMAC of the Telegram ID, never the ID itself) in a file outside
the database. When the bot starts, a profile with a mark is deleted again, but only if it was
created before the mark: a person who deleted and then registered again keeps the new profile.
Marks are kept 30 days.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.admin_alerts import check_deletion_key, reapply_deletions
from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.db.models import Purchase, PurchaseStatus, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.deletion_marks import (
    DeletionMarks,
    apply_deletion_marks,
    marks_from_settings,
)
from polish_exam_trainer.services.onboarding import OnboardingService
from tests.factories import make_settings
from tests.test_delete_me_handler import (
    TG_ID,
    RecordingSession,
    button,
    command,
    session_factory,  # noqa: F401  (pytest fixture)
)

KEY = "k" * 32
DELETED_AT = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)
T = Translator()


class Clock:
    def __init__(self, now: datetime = DELETED_AT) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def marks(tmp_path: Path, clock: Clock) -> DeletionMarks:
    return DeletionMarks(tmp_path / "marks.jsonl", key=KEY, keep_days=30, clock=clock)


async def add_user(session: AsyncSession, telegram_id: int, created_at: datetime) -> User:
    user = User(
        telegram_id=telegram_id,
        language="ru",
        referral_code=f"c{telegram_id}",
        data_consent_at=created_at,
        created_at=created_at,
    )
    session.add(user)
    await session.commit()
    return user


async def user_count(session: AsyncSession, telegram_id: int) -> int:
    query = select(func.count()).select_from(User).where(User.telegram_id == telegram_id)
    return int((await session.execute(query)).scalar_one())


def test_the_mark_holds_no_telegram_id(tmp_path: Path) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)

    text = (tmp_path / "marks.jsonl").read_text(encoding="utf-8")
    assert str(TG_ID) not in text
    assert marks(tmp_path, clock).load()


async def test_restoring_an_old_copy_deletes_the_person_again(
    session: AsyncSession, tmp_path: Path
) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    # The restored copy was made two days before the deletion: the profile is back.
    await add_user(session, TG_ID, DELETED_AT - timedelta(days=30))
    await add_user(session, 2002, DELETED_AT - timedelta(days=30))  # someone else

    report = await apply_deletion_marks(session, marks(tmp_path, clock))

    assert report.deleted == 1
    assert await user_count(session, TG_ID) == 0
    assert await user_count(session, 2002) == 1


async def test_a_new_profile_after_the_deletion_stays(
    session: AsyncSession, tmp_path: Path
) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    await add_user(session, TG_ID, DELETED_AT + timedelta(days=1))  # registered again

    report = await apply_deletion_marks(session, marks(tmp_path, clock))

    assert report.deleted == 0
    assert await user_count(session, TG_ID) == 1


async def test_running_twice_changes_nothing_the_second_time(
    session: AsyncSession, tmp_path: Path
) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    await add_user(session, TG_ID, DELETED_AT - timedelta(days=5))

    first = await apply_deletion_marks(session, marks(tmp_path, clock))
    second = await apply_deletion_marks(session, marks(tmp_path, clock))

    assert (first.deleted, second.deleted) == (1, 0)
    assert await user_count(session, TG_ID) == 0


async def test_a_purchase_with_an_open_refund_is_kept_unlinked_and_reported(
    session: AsyncSession, tmp_path: Path
) -> None:
    # In the old copy the purchase is still paid (the refund was made after the copy).
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    user = await add_user(session, TG_ID, DELETED_AT - timedelta(days=5))
    session.add(
        Purchase(
            user_id=user.id,
            telegram_user_id=TG_ID,
            product="b1_trainer",
            amount_stars=500,
            telegram_payment_charge_id="charge-1",
            invoice_payload="p",
            is_presale=False,
            session_code="2027-04",
            access_until=DELETED_AT + timedelta(days=60),
            status=PurchaseStatus.PAID,
            paid_at=DELETED_AT - timedelta(days=2),
        )
    )
    await session.commit()

    report = await apply_deletion_marks(session, marks(tmp_path, clock))

    assert report.deleted == 1
    assert report.paid_purchases == 1  # admins check them in /purchases; no refund is made here
    purchase = (await session.execute(select(Purchase))).scalar_one()
    assert purchase.user_id is None
    assert purchase.status == PurchaseStatus.PAID


def test_marks_older_than_30_days_are_removed(tmp_path: Path) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    clock.now = DELETED_AT + timedelta(days=31)
    marks(tmp_path, clock).record(2002)

    loaded = marks(tmp_path, clock).load()
    assert len(loaded) == 1
    assert str(TG_ID) not in (tmp_path / "marks.jsonl").read_text(encoding="utf-8")


def test_another_key_does_not_match(tmp_path: Path) -> None:
    clock = Clock()
    marks(tmp_path, clock).record(TG_ID)
    other = DeletionMarks(tmp_path / "marks.jsonl", key="x" * 32, keep_days=30, clock=clock)

    assert other.fingerprint(TG_ID) not in marks(tmp_path, clock).load()


def test_marks_need_both_the_key_and_the_file(tmp_path: Path) -> None:
    assert marks_from_settings(make_settings()) is None
    assert marks_from_settings(make_settings(deletion_hmac_key=KEY)) is None
    settings = make_settings(deletion_hmac_key=KEY, deletion_marks_file=tmp_path / "m.jsonl")
    assert marks_from_settings(settings) is not None


def test_the_key_must_be_long() -> None:
    with pytest.raises(ValueError, match="DELETION_HMAC_KEY"):
        make_settings(deletion_hmac_key="short")


async def test_production_without_the_key_tells_the_admins() -> None:
    recorder = RecordingSession()
    bot = Bot("123456:TEST", session=recorder)

    await check_deletion_key(bot, make_settings(admin_ids=[9001]), T)
    assert recorder.texts() == [T.t("ru", "admin_deletion_key_missing")]

    recorder.requests.clear()
    await check_deletion_key(bot, make_settings(admin_ids=[9001], environment="development"), T)
    await check_deletion_key(
        bot,
        make_settings(admin_ids=[9001], deletion_hmac_key=KEY, deletion_marks_file=Path("m")),
        T,
    )
    assert recorder.texts() == []


async def test_delete_me_leaves_a_mark(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    tmp_path: Path,
) -> None:
    async with session_factory() as session:
        await OnboardingService(session).accept_consent(
            TG_ID, language="ru", payload=StartPayload()
        )
    settings = make_settings(deletion_hmac_key=KEY, deletion_marks_file=tmp_path / "marks.jsonl")
    dispatcher = build_dispatcher(settings, MemoryStorage(), session_factory)
    bot = Bot("123456:TEST", session=RecordingSession())

    await dispatcher.feed_update(bot, command(1, "/delete_me"))
    await dispatcher.feed_update(bot, button(2, confirm=True))

    saved = DeletionMarks(tmp_path / "marks.jsonl", key=KEY, keep_days=30).load()
    assert DeletionMarks(tmp_path / "x", key=KEY, keep_days=30).fingerprint(TG_ID) in saved
    async with session_factory() as session:
        assert await user_count(session, TG_ID) == 0


async def test_the_bot_start_deletes_again_and_tells_the_admins(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
    tmp_path: Path,
) -> None:
    settings = make_settings(
        admin_ids=[9001], deletion_hmac_key=KEY, deletion_marks_file=tmp_path / "marks.jsonl"
    )
    DeletionMarks(tmp_path / "marks.jsonl", key=KEY, keep_days=30).record(TG_ID)
    async with session_factory() as session:
        await add_user(session, TG_ID, datetime.now(UTC) - timedelta(days=3))
    recorder = RecordingSession()

    report = await reapply_deletions(
        Bot("123456:TEST", session=recorder), session_factory, settings, T
    )

    assert report is not None and report.deleted == 1
    assert recorder.texts() == [T.t("ru", "admin_deletions_reapplied", deleted=1, paid=0)]


async def test_a_folder_the_bot_cannot_write_to_tells_the_admins(tmp_path: Path) -> None:
    recorder = RecordingSession()
    settings = make_settings(
        admin_ids=[9001], deletion_hmac_key=KEY, deletion_marks_file=tmp_path / "no" / "m.jsonl"
    )

    await check_deletion_key(Bot("123456:TEST", session=recorder), settings, T)

    assert recorder.texts() == [T.t("ru", "admin_deletion_dir_not_writable")]


async def test_a_broken_marks_file_does_not_stop_the_start(
    session: AsyncSession, tmp_path: Path
) -> None:
    (tmp_path / "marks.jsonl").write_bytes(b"\xff\xfe garbage\n{not json}\n")
    await add_user(session, TG_ID, DELETED_AT - timedelta(days=5))

    report = await apply_deletion_marks(session, marks(tmp_path, Clock()))

    assert report.deleted == 0
    assert await user_count(session, TG_ID) == 1
