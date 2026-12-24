"""Options are shuffled per attempt: the order lives in the attempt, the DB keeps originals."""

import random

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Answer, Question
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, HISTORY, VALUES
from polish_exam_trainer.services.quiz import AnswerOutcome, QuizService
from tests.factories import FakeClock, add_full_pool, make_settings, make_user

IDENTITY = [0, 1, 2, 3]


def quiz(session: AsyncSession) -> QuizService:
    return QuizService(session, make_settings(), clock=FakeClock(), rng=random.Random(42))


async def answers_of(session: AsyncSession, attempt_id: int) -> list[Answer]:
    result = await session.execute(
        select(Answer).where(Answer.attempt_id == attempt_id).order_by(Answer.position)
    )
    return list(result.scalars())


async def test_option_order_is_stored_for_every_question(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)

    attempt = await quiz(session).start_attempt(user)

    orders = [answer.option_order for answer in await answers_of(session, attempt.id)]
    assert all(order is not None and sorted(order) == IDENTITY for order in orders)
    assert any(order != IDENTITY for order in orders)


async def test_shown_options_follow_the_stored_order(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = quiz(session)
    attempt = await service.start_attempt(user)

    view = await service.next_question(attempt, "ru")

    assert view is not None
    answer = await session.get_one(Answer, view.answer_id)
    question = await session.get_one(Question, answer.question_id)
    original = question.content["ru"]["options"]
    assert answer.option_order is not None
    assert view.options == tuple(original[i] for i in answer.option_order)


async def test_answer_is_stored_as_the_original_option(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = quiz(session)
    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")
    assert view is not None
    answer = await session.get_one(Answer, view.answer_id)
    assert answer.option_order is not None
    shown_button = 2

    reply = await service.answer(user, view.answer_id, shown_button)

    assert reply.outcome == AnswerOutcome.ACCEPTED
    question = await session.get_one(Question, answer.question_id)
    assert answer.selected_option == answer.option_order[shown_button]
    assert answer.is_correct is (answer.option_order[shown_button] == question.correct_option)


async def test_shuffle_can_be_switched_off_per_question(session: AsyncSession) -> None:
    await add_full_pool(session)
    await session.execute(update(Question).values(shuffle_options=False))
    await session.commit()
    user = await make_user(session)
    service = quiz(session)

    attempt = await service.start_attempt(user)
    view = await service.next_question(attempt, "ru")

    assert all(a.option_order == IDENTITY for a in await answers_of(session, attempt.id))
    assert view is not None
    answer = await session.get_one(Answer, view.answer_id)
    question = await session.get_one(Question, answer.question_id)
    assert view.options == tuple(question.content["ru"]["options"])


async def test_attempt_started_before_the_migration_keeps_the_original_order(
    session: AsyncSession,
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    service = quiz(session)
    attempt = await service.start_attempt(user)
    # Rows created before migration 0004 have no stored order.
    await session.execute(
        update(Answer).where(Answer.attempt_id == attempt.id).values(option_order=None)
    )
    await session.commit()
    for answer in await answers_of(session, attempt.id):
        await session.refresh(answer)

    view = await service.next_question(attempt, "ru")
    assert view is not None
    answer = await session.get_one(Answer, view.answer_id)
    question = await session.get_one(Question, answer.question_id)
    assert view.options == tuple(question.content["ru"]["options"])

    await service.answer(user, view.answer_id, 2)

    assert answer.selected_option == 2
    assert answer.is_correct is (question.correct_option == 2)


async def test_questions_are_shuffled_only_within_sections(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)

    attempt = await quiz(session).start_attempt(user)

    rows = (
        await session.execute(
            select(Question.id, Question.section)
            .join(Answer, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id)
            .order_by(Answer.position)
        )
    ).all()
    assert [row.section for row in rows] == [HISTORY] * 25 + [CURRENT_EVENTS] * 5 + [VALUES] * 5
    history_ids = [row.id for row in rows[:25]]
    assert history_ids != sorted(history_ids)
