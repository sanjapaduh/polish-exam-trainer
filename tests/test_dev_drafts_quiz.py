"""DEV_DRAFTS_IN_QUIZ: the full quiz from draft questions on a development bot."""

import random

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import QuestionStatus
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, HISTORY, VALUES
from polish_exam_trainer.services.quiz import NotEnoughQuestionsError, QuizService
from tests.factories import FakeClock, add_questions, make_settings, make_user


def service(session: AsyncSession, **settings: object) -> QuizService:
    return QuizService(session, make_settings(**settings), clock=FakeClock(), rng=random.Random(1))


async def add_draft_pool(session: AsyncSession) -> None:
    await add_questions(session, HISTORY, 25, status=QuestionStatus.DRAFT)
    await add_questions(session, CURRENT_EVENTS, 5, status=QuestionStatus.DRAFT)
    await add_questions(session, VALUES, 5, status=QuestionStatus.DRAFT)


def test_setting_is_off_by_default() -> None:
    assert make_settings(environment="development").dev_drafts_in_quiz is False


def test_setting_is_refused_in_production() -> None:
    with pytest.raises(ValidationError, match="DEV_DRAFTS_IN_QUIZ"):
        make_settings(environment="production", dev_drafts_in_quiz=True)


async def test_full_quiz_uses_drafts_when_enabled(session: AsyncSession) -> None:
    await add_draft_pool(session)
    user = await make_user(session)
    quiz = service(session, environment="development", dev_drafts_in_quiz=True)

    attempt = await quiz.start_attempt(user)

    assert attempt.is_dev is False  # the regular quiz: 35 questions, result, card, referral
    view = await quiz.next_question(attempt, "ru")
    assert view is not None
    assert view.total == 35
    assert view.is_draft is True  # every draft question is marked as such


async def test_without_the_setting_drafts_are_still_not_used(session: AsyncSession) -> None:
    await add_draft_pool(session)
    user = await make_user(session)

    with pytest.raises(NotEnoughQuestionsError):
        await service(session, environment="development").start_attempt(user)


async def test_reviewed_questions_are_not_marked_as_draft(session: AsyncSession) -> None:
    await add_questions(session, HISTORY, 25, status=QuestionStatus.REVIEWED)
    await add_questions(session, CURRENT_EVENTS, 5, status=QuestionStatus.REVIEWED)
    await add_questions(session, VALUES, 5, status=QuestionStatus.REVIEWED)
    user = await make_user(session)
    quiz = service(session, environment="development", dev_drafts_in_quiz=True)

    attempt = await quiz.start_attempt(user)
    view = await quiz.next_question(attempt, "ru")

    assert view is not None
    assert view.is_draft is False
