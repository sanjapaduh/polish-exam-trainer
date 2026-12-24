import random
from collections import Counter
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Answer, Attempt, Event, Question, QuestionStatus, User
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, DEV_RULES, HISTORY, VALUES
from polish_exam_trainer.services.quiz import (
    AnswerOutcome,
    DevQuizDisabledError,
    NotEnoughQuestionsError,
    QuizService,
)
from tests.factories import (
    START,
    FakeClock,
    add_full_pool,
    add_questions,
    displayed_correct_option,
    make_settings,
    make_user,
    original_option,
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_service(session: AsyncSession, clock: FakeClock, **settings: Any) -> QuizService:
    return QuizService(session, make_settings(**settings), clock=clock, rng=random.Random(42))


async def correct_option(session: AsyncSession, answer_id: int) -> int:
    """The shown button with the right answer (options are shuffled per attempt)."""
    return await displayed_correct_option(session, answer_id)


async def answer_next(
    service: QuizService, session: AsyncSession, user: User, attempt: Attempt, *, correctly: bool
) -> AnswerOutcome:
    view = await service.next_question(attempt, "ru")
    assert view is not None
    right = await correct_option(session, view.answer_id)
    option = right if correctly else (right + 1) % 4
    return (await service.answer(user, view.answer_id, option)).outcome


async def count_events(session: AsyncSession, name: str) -> int:
    result = await session.execute(select(func.count()).where(Event.name == name))
    return int(result.scalar_one())


async def count_rows(session: AsyncSession, model: type[Any]) -> int:
    return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


# --- question pool -------------------------------------------------------------


async def test_quiz_does_not_start_without_enough_reviewed_questions(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_questions(session, HISTORY, 24)
    await add_questions(session, HISTORY, 10, status=QuestionStatus.DRAFT)
    await add_questions(session, CURRENT_EVENTS, 5)
    await add_questions(session, VALUES, 5)
    user = await make_user(session)

    with pytest.raises(NotEnoughQuestionsError):
        await make_service(session, clock).start_attempt(user)

    assert await count_rows(session, Attempt) == 0


async def test_archived_and_expired_questions_are_not_used(
    session: AsyncSession, clock: FakeClock
) -> None:
    today = START.date()
    await add_questions(session, HISTORY, 25)
    await add_questions(session, VALUES, 5)
    await add_questions(session, CURRENT_EVENTS, 4)
    await add_questions(session, CURRENT_EVENTS, 1, expires_at=today - timedelta(days=1))
    await add_questions(session, CURRENT_EVENTS, 2, status=QuestionStatus.ARCHIVED)
    user = await make_user(session)
    service = make_service(session, clock)

    with pytest.raises(NotEnoughQuestionsError):
        await service.start_attempt(user)

    await add_questions(session, CURRENT_EVENTS, 1, expires_at=today)  # still valid today
    attempt = await service.start_attempt(user)
    assert attempt.id is not None


async def test_attempt_gets_25_5_5_distinct_reviewed_questions(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    await add_questions(session, HISTORY, 10)  # more than needed: a random subset is used
    await add_questions(session, VALUES, 3, status=QuestionStatus.DRAFT)
    user = await make_user(session)

    attempt = await make_service(session, clock).start_attempt(user)

    rows = (
        await session.execute(
            select(Question.id, Question.section, Question.status)
            .join(Answer, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id)
        )
    ).all()
    assert len(rows) == 35
    assert len({row.id for row in rows}) == 35
    assert Counter(row.section for row in rows) == {HISTORY: 25, CURRENT_EVENTS: 5, VALUES: 5}
    assert {row.status for row in rows} == {QuestionStatus.REVIEWED}


async def test_deadline_is_50_minutes_after_start(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)

    attempt = await make_service(session, clock).start_attempt(user)

    assert attempt.started_at == START
    assert attempt.deadline_at == START + timedelta(minutes=50)
    assert attempt.finished_at is None
    assert attempt.is_dev is False


async def test_start_records_quiz_started_with_source(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session, source="facebook_01")

    await make_service(session, clock).start_attempt(user)

    event = (await session.execute(select(Event).where(Event.name == "quiz_started"))).scalar_one()
    assert (event.user_id, event.source) == (user.id, "facebook_01")


# --- pause and resume ----------------------------------------------------------


async def test_starting_again_resumes_the_unfinished_attempt(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    first = await service.start_attempt(user)
    await answer_next(service, session, user, first, correctly=True)
    clock.advance(minutes=10)

    second = await service.start_attempt(user)

    assert second.id == first.id
    assert await count_rows(session, Attempt) == 1
    assert await count_events(session, "quiz_started") == 1


async def test_progress_is_kept_after_a_pause(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    for _ in range(3):
        await answer_next(service, session, user, attempt, correctly=True)
    clock.advance(minutes=30)

    resumed_service = make_service(session, clock)
    resumed = await resumed_service.get_active_attempt(user)
    assert resumed is not None
    view = await resumed_service.next_question(resumed, "ru")

    assert view is not None
    assert (view.position, view.total) == (4, 35)
    assert view.remaining == timedelta(minutes=20)


async def test_timer_keeps_running_during_a_pause(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    clock.advance(minutes=49)
    assert await service.get_active_attempt(user) is not None

    clock.advance(minutes=1)
    assert await service.get_active_attempt(user) is None
    assert attempt.finished_at is not None


# --- time limit ----------------------------------------------------------------


async def test_time_out_finishes_attempt_and_unanswered_are_wrong(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    for _ in range(2):
        await answer_next(service, session, user, attempt, correctly=True)

    clock.advance(minutes=50)

    assert await service.next_question(attempt, "ru") is None
    result = await service.get_result(attempt, "ru")
    assert result.timed_out is True
    assert [s.correct for s in result.result.sections] == [2, 0, 0]
    assert result.result.passed is False
    assert len(result.mistakes) == 33
    assert all(m.selected_option_text is None for m in result.mistakes)


async def test_answer_one_second_before_deadline_is_accepted(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    clock.advance(minutes=49, seconds=59)

    assert await answer_next(service, session, user, attempt, correctly=True) == (
        AnswerOutcome.ACCEPTED
    )


async def test_answer_at_deadline_is_rejected(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None

    clock.advance(minutes=50)
    reply = await service.answer(user, view.answer_id, 0)

    assert reply.outcome == AnswerOutcome.TIME_IS_UP
    stored = await session.get(Answer, view.answer_id)
    assert stored is not None
    assert stored.selected_option is None
    assert attempt.finished_at is not None


async def test_answer_to_finished_attempt_is_rejected(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None
    clock.advance(minutes=51)
    assert await service.next_question(attempt, "ru") is None

    reply = await service.answer(user, view.answer_id, 0)

    assert reply.outcome == AnswerOutcome.ATTEMPT_FINISHED


async def test_new_attempt_can_start_after_time_out(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    first = await service.start_attempt(user)
    clock.advance(minutes=60)

    second = await service.start_attempt(user)

    assert second.id != first.id
    assert first.finished_at is not None


# --- answers and scoring ---------------------------------------------------------


async def test_all_correct_passes_and_quiz_finished_is_recorded_once(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    for _ in range(35):
        assert await answer_next(service, session, user, attempt, correctly=True) == (
            AnswerOutcome.ACCEPTED
        )

    assert await service.next_question(attempt, "ru") is None
    assert attempt.finished_at is not None
    assert attempt.passed is True
    result = await service.get_result(attempt, "ru")
    await service.get_result(attempt, "ru")
    assert result.result.passed is True
    assert result.timed_out is False
    assert result.mistakes == []
    assert await count_events(session, "quiz_finished") == 1


@pytest.mark.parametrize(("history_correct", "passed"), [(19, False), (20, True)])
async def test_history_boundary_end_to_end(
    session: AsyncSession, clock: FakeClock, history_correct: int, passed: bool
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    for position in range(35):
        await answer_next(
            service, session, user, attempt, correctly=position >= 25 or position < history_correct
        )

    result = await service.get_result(attempt, "ru")
    assert result.result.sections[0].correct == history_correct
    assert result.result.passed is passed
    assert attempt.passed is passed


async def test_questions_go_section_by_section(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    sections = []
    for _ in range(35):
        view = await service.next_question(attempt, "ru")
        assert view is not None
        sections.append(view.section)
        await service.answer(user, view.answer_id, 0)

    assert sections == [HISTORY] * 25 + [CURRENT_EVENTS] * 5 + [VALUES] * 5


async def test_mistake_shows_question_and_selected_option(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None
    wrong = (await correct_option(session, view.answer_id) + 1) % 4
    await service.answer(user, view.answer_id, wrong)
    for _ in range(34):
        await answer_next(service, session, user, attempt, correctly=True)

    result = await service.get_result(attempt, "ru")

    [mistake] = result.mistakes
    assert mistake.position == 1
    assert mistake.question_text == view.text
    assert mistake.selected_option_text == view.options[wrong]


async def test_second_answer_to_the_same_question_is_ignored(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None
    right = await correct_option(session, view.answer_id)

    first = await service.answer(user, view.answer_id, (right + 1) % 4)
    second = await service.answer(user, view.answer_id, right)

    assert first.outcome == AnswerOutcome.ACCEPTED
    assert second.outcome == AnswerOutcome.ALREADY_ANSWERED
    stored = await session.get(Answer, view.answer_id)
    assert stored is not None
    # The database keeps the original option number of the first (wrong) button.
    assert stored.selected_option == await original_option(session, view.answer_id, (right + 1) % 4)
    assert stored.is_correct is False


async def test_user_cannot_answer_in_someone_elses_attempt(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    alice = await make_user(session, 1001)
    bob = await make_user(session, 1002)
    service = make_service(session, clock)
    attempt = await service.start_attempt(alice)
    view = await service.next_question(attempt, "ru")
    assert view is not None

    reply = await service.answer(bob, view.answer_id, 0)

    assert reply.outcome == AnswerOutcome.NOT_FOUND


async def test_option_outside_0_to_3_is_rejected(session: AsyncSession, clock: FakeClock) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None

    with pytest.raises(ValueError):
        await service.answer(user, view.answer_id, 4)


async def test_question_is_shown_in_the_users_language(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_full_pool(session)
    user = await make_user(session, language="uk")
    service = make_service(session, clock)
    attempt = await service.start_attempt(user)

    view = await service.next_question(attempt, "uk")

    assert view is not None
    assert view.text.startswith("[uk]")
    assert all(option.startswith("[uk]") for option in view.options)
    assert view.is_draft is False


# --- development mode ------------------------------------------------------------


async def add_dev_drafts(session: AsyncSession) -> None:
    for rule in DEV_RULES.sections:
        await add_questions(session, rule.section, rule.questions, status=QuestionStatus.DRAFT)


def test_production_is_the_default_environment() -> None:
    assert make_settings().environment == "production"


async def test_dev_quiz_is_impossible_in_production(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_dev_drafts(session)
    await add_full_pool(session)
    user = await make_user(session)

    with pytest.raises(DevQuizDisabledError):
        await make_service(session, clock, environment="production").start_attempt(user, dev=True)

    assert await count_rows(session, Attempt) == 0


async def test_dev_quiz_uses_drafts_and_is_marked(session: AsyncSession, clock: FakeClock) -> None:
    await add_dev_drafts(session)
    user = await make_user(session)
    service = make_service(session, clock, environment="development")

    attempt = await service.start_attempt(user, dev=True)
    view = await service.next_question(attempt, "ru")

    assert attempt.is_dev is True
    assert attempt.deadline_at == START + DEV_RULES.time_limit
    assert view is not None
    assert view.total == DEV_RULES.total_questions
    assert view.is_draft is True


async def test_dev_quiz_is_not_counted_in_analytics(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_dev_drafts(session)
    user = await make_user(session)
    service = make_service(session, clock, environment="development")
    attempt = await service.start_attempt(user, dev=True)

    clock.advance(minutes=DEV_RULES.time_limit_minutes)
    assert await service.next_question(attempt, "ru") is None
    result = await service.get_result(attempt, "ru")

    assert result.is_dev is True
    assert await count_events(session, "quiz_started") == 0
    assert await count_events(session, "quiz_finished") == 0


async def test_regular_quiz_still_needs_reviewed_questions_in_development(
    session: AsyncSession, clock: FakeClock
) -> None:
    await add_questions(session, HISTORY, 25, status=QuestionStatus.DRAFT)
    await add_questions(session, CURRENT_EVENTS, 5, status=QuestionStatus.DRAFT)
    await add_questions(session, VALUES, 5, status=QuestionStatus.DRAFT)
    user = await make_user(session)

    with pytest.raises(NotEnoughQuestionsError):
        await make_service(session, clock, environment="development").start_attempt(user)
