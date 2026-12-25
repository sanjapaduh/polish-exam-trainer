"""B1 trainer: trainings of 10, 5 free tasks, access, repetition, progress, resume, deletion."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import (
    B1Answer,
    B1Review,
    B1Task,
    B1Training,
    Purchase,
    QuestionStatus,
    TrainerGrant,
    User,
)
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.account import AccountService
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.trainer import (
    AnswerOutcome,
    FreeLimitError,
    NoTasksError,
    TrainerClosedError,
    TrainerService,
)
from tests.b1_helpers import add_tasks
from tests.factories import make_settings

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
TG_ID = 5001
ADMIN = 9001


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


async def new_user(session: AsyncSession, telegram_id: int = TG_ID) -> User:
    return await OnboardingService(session).accept_consent(
        telegram_id, language="ru", payload=StartPayload(source="test")
    )


def service(session: AsyncSession, clock: Clock, **settings: Any) -> TrainerService:
    values: dict[str, Any] = {"trainer_enabled": True, "admin_ids": [ADMIN]}
    values.update(settings)
    return TrainerService(session, make_settings(**values), clock=clock)


async def answer_all(
    trainer: TrainerService, user: User, training: B1Training, *, right: bool
) -> None:
    while (view := await trainer.current_task(training, "ru")) is not None:
        await trainer.answer(
            user, training.id, view.position, option=0 if right else 1, language="ru"
        )


async def count(session: AsyncSession, model: type[Any]) -> int:
    return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


# --- a training ----------------------------------------------------------------------


async def test_a_training_has_ten_reviewed_tasks(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 8)
    await add_tasks(session, "reading", 8)
    await add_tasks(session, "grammar", 5, status=QuestionStatus.DRAFT)

    trainer = service(session, clock)
    training = await trainer.start(user)
    assert len(training.task_ids) == 10
    drafts = select(B1Task.id).where(B1Task.status == QuestionStatus.DRAFT)
    draft_ids = set((await session.execute(drafts)).scalars())
    assert not draft_ids & set(training.task_ids)  # production shows only reviewed tasks


async def test_development_also_shows_drafts(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 3, status=QuestionStatus.DRAFT)
    training = await service(session, clock, environment="development").start(user)
    assert len(training.task_ids) == 3
    view = await service(session, clock, environment="development").current_task(training, "ru")
    assert view is not None and view.is_draft


async def test_a_section_can_be_chosen(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    grammar = await add_tasks(session, "grammar", 4)
    await add_tasks(session, "reading", 10)
    training = await service(session, clock).start(user, section="grammar")
    assert set(training.task_ids) == {t.id for t in grammar}


async def test_no_tasks_is_a_clear_error(session: AsyncSession) -> None:
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 3, status=QuestionStatus.DRAFT)
    with pytest.raises(NoTasksError):
        await service(session, Clock()).start(user)


async def test_the_answer_comes_with_the_right_answer_and_explanation(
    session: AsyncSession,
) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    [task] = await add_tasks(session, "grammar", 1)
    trainer = service(session, clock)
    training = await trainer.start(user)

    view = await trainer.current_task(training, "uk")
    assert view is not None
    assert (view.position, view.total, view.prompt) == (0, 1, task.content["prompt"])
    feedback = await trainer.answer(user, training.id, 0, option=1, language="uk")
    assert feedback.outcome == AnswerOutcome.ACCEPTED
    assert feedback.correct is False
    assert feedback.right_answer == task.content["options"][0]
    assert feedback.explanation == task.content["explanation"]["uk"]
    assert feedback.finished is True
    assert (training.correct_count, training.finished_at) == (0, NOW)


async def test_a_typed_word_is_checked_without_case_and_punctuation(
    session: AsyncSession,
) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 2, kind="gap")
    trainer = service(session, clock)
    training = await trainer.start(user)
    first = await trainer.answer(user, training.id, 0, text="  Dobrze. ", language="ru")
    second = await trainer.answer(user, training.id, 1, text="źle", language="ru")
    assert (first.correct, second.correct) == (True, False)
    assert second.right_answer == "dobrze"


async def test_the_same_task_cannot_be_answered_twice(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 3)
    trainer = service(session, clock)
    training = await trainer.start(user)
    await trainer.answer(user, training.id, 0, option=0, language="ru")
    again = await trainer.answer(user, training.id, 0, option=1, language="ru")
    assert again.outcome == AnswerOutcome.NOT_CURRENT
    assert await count(session, B1Answer) == 1


async def test_another_users_training_is_not_found(session: AsyncSession) -> None:
    clock = Clock()
    owner = await new_user(session, ADMIN)
    stranger = await new_user(session, TG_ID)
    await add_tasks(session, "grammar", 3)
    training = await service(session, clock).start(owner)
    reply = await service(session, clock).answer(stranger, training.id, 0, option=0, language="ru")
    assert reply.outcome == AnswerOutcome.NOT_FOUND


async def test_a_started_training_survives_a_restart(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 5)
    training = await service(session, clock).start(user)
    for position in range(2):
        await service(session, clock).answer(user, training.id, position, option=0, language="ru")

    # A new service, as after a restart: everything comes from the database.
    after = service(session, clock)
    active = await after.active_training(user)
    assert active is not None and active.id == training.id
    view = await after.current_task(active, "ru")
    assert view is not None and view.position == 2


# --- free tasks and access --------------------------------------------------------------


async def test_everyone_gets_five_free_tasks_then_the_paywall(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session)
    await add_tasks(session, "grammar", 20)
    trainer = service(session, clock)
    assert await trainer.free_left(user) == 5

    training = await trainer.start(user)
    assert len(training.task_ids) == 5  # not 10: only 5 are free
    await answer_all(trainer, user, training, right=True)
    assert await trainer.free_left(user) == 0
    with pytest.raises(FreeLimitError):
        await trainer.start(user)


async def test_access_lifts_the_free_limit(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session)
    await add_tasks(session, "grammar", 20)
    trainer = service(session, clock)
    assert await trainer.grant(TG_ID, days=30, granted_by=ADMIN) == NOW + timedelta(days=30)
    assert await trainer.free_left(user) is None
    assert len((await trainer.start(user)).task_ids) == 10

    clock.now += timedelta(days=31)  # the grant has expired
    assert await trainer.free_left(user) == 5


async def test_a_paid_purchase_and_admins_have_access(session: AsyncSession) -> None:
    clock = Clock()
    buyer = await new_user(session)
    admin = await new_user(session, ADMIN)
    session.add(
        Purchase(
            user_id=buyer.id,
            telegram_user_id=TG_ID,
            product="b1_trainer",
            amount_stars=500,
            telegram_payment_charge_id="charge-1",
            invoice_payload="p",
            is_presale=False,
            session_code="2027-03",
            access_until=NOW + timedelta(days=10),
            paid_at=NOW,
        )
    )
    await session.commit()
    trainer = service(session, clock)
    assert await trainer.has_access(buyer)
    assert await trainer.has_access(admin)


async def test_a_closed_trainer_opens_only_for_access(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session)
    await add_tasks(session, "grammar", 5)
    trainer = service(session, clock, trainer_enabled=False)
    with pytest.raises(TrainerClosedError):
        await trainer.start(user)
    await trainer.grant(TG_ID, days=7, granted_by=ADMIN)
    assert len((await trainer.start(user)).task_ids) == 5


async def test_grant_and_revoke(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session)
    trainer = service(session, clock)
    assert await trainer.grant(1234, days=7, granted_by=ADMIN) is None  # unknown user
    await trainer.grant(TG_ID, days=7, granted_by=ADMIN)
    assert await trainer.has_access(user)
    assert await trainer.revoke(TG_ID) is True
    assert not await trainer.has_access(user)
    assert await trainer.revoke(TG_ID) is False


# --- repetition and progress ---------------------------------------------------------------


async def test_mistakes_come_back_first_after_one_three_and_seven_days(
    session: AsyncSession,
) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    tasks = await add_tasks(session, "grammar", 30)
    trainer = service(session, clock)

    training = await trainer.start(user)
    missed = training.task_ids[0]
    await trainer.answer(user, training.id, 0, option=1, language="ru")  # wrong
    for position in range(1, 10):
        await trainer.answer(user, training.id, position, option=0, language="ru")

    review = await session.get(B1Review, (user.id, missed))
    assert review is not None and (review.step, review.due_at) == (0, NOW + timedelta(days=1))

    # Not due yet: a new training does not start with it.
    clock.now += timedelta(hours=12)
    early = await trainer.start(user)
    assert early.task_ids[0] != missed
    await answer_all(trainer, user, early, right=True)

    for days, step in ((1, 1), (3, 2), (7, None)):
        clock.now = (review.due_at if review else clock.now) + timedelta(minutes=1)
        training = await trainer.start(user)
        assert training.task_ids[0] == missed, days  # due repetitions come first
        await answer_all(trainer, user, training, right=True)
        review = await session.get(B1Review, (user.id, missed))
        if step is None:
            assert review is None  # learned after the 7-day repetition
        else:
            assert review is not None and review.step == step
    assert len(tasks) == 30


async def test_progress_by_section_and_weak_topics(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session, ADMIN)
    await add_tasks(session, "grammar", 4, topic="aspect", prefix="asp")
    await add_tasks(session, "grammar", 4, topic="cases", prefix="cas")
    await add_tasks(session, "reading", 2, topic="detail", prefix="det")
    trainer = service(session, clock)
    training = await trainer.start(user)

    by_id = {t.id: t for t in (await session.execute(select(B1Task))).scalars()}
    while (view := await trainer.current_task(training, "ru")) is not None:
        task = by_id[training.task_ids[view.position]]
        right = task.topic != "aspect"  # every "aspect" task answered wrong
        await trainer.answer(
            user, training.id, view.position, option=0 if right else 1, language="ru"
        )

    progress = await trainer.progress(user)
    assert progress.sections["grammar"] == (4, 8)
    assert progress.sections["reading"] == (2, 2)
    assert progress.passed("grammar") is True  # exactly 50%
    assert progress.weak_topics == ["aspect"]
    assert progress.due_reviews == 0  # due tomorrow
    clock.now += timedelta(days=1, minutes=1)
    assert (await trainer.progress(user)).due_reviews == 4


# --- /delete_me ------------------------------------------------------------------------


async def test_delete_me_removes_trainer_data_but_not_tasks(session: AsyncSession) -> None:
    clock = Clock()
    user = await new_user(session)
    await add_tasks(session, "grammar", 10)
    trainer = service(session, clock)
    await trainer.grant(TG_ID, days=7, granted_by=ADMIN)
    training = await trainer.start(user)
    await trainer.answer(user, training.id, 0, option=1, language="ru")

    assert await AccountService(session).delete_user(TG_ID)
    for model in (B1Training, B1Answer, B1Review, TrainerGrant):
        assert await count(session, model) == 0, model.__name__
    assert await count(session, B1Task) == 10
