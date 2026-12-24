"""quiz_finished means every question was answered; a time-out is quiz_expired."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, QuestionStatus
from polish_exam_trainer.domain.quiz_rules import DEV_RULES
from polish_exam_trainer.services.quiz import QuizService
from tests.factories import FakeClock, add_full_pool, add_questions, make_settings, make_user


async def events(session: AsyncSession, name: str) -> list[Event]:
    return list((await session.execute(select(Event).where(Event.name == name))).scalars())


async def test_answering_everything_records_quiz_finished(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session, source="facebook_01")
    quiz = QuizService(session, make_settings(), clock=FakeClock())
    attempt = await quiz.start_attempt(user)

    while (view := await quiz.next_question(attempt, "ru")) is not None:
        await quiz.answer(user, view.answer_id, 0)

    [finished] = await events(session, "quiz_finished")
    assert (finished.user_id, finished.source) == (user.id, "facebook_01")
    assert await events(session, "quiz_expired") == []


async def test_time_out_records_quiz_expired_not_finished(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session, source="facebook_01")
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock)
    attempt = await quiz.start_attempt(user)
    view = await quiz.next_question(attempt, "ru")
    assert view is not None
    await quiz.answer(user, view.answer_id, 0)

    clock.advance(minutes=50)
    assert await quiz.next_question(attempt, "ru") is None

    [expired] = await events(session, "quiz_expired")
    assert (expired.user_id, expired.source) == (user.id, "facebook_01")
    assert await events(session, "quiz_finished") == []


async def test_dev_quiz_records_neither(session: AsyncSession) -> None:
    for rule in DEV_RULES.sections:
        await add_questions(session, rule.section, rule.questions, status=QuestionStatus.DRAFT)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(environment="development"), clock=clock)
    attempt = await quiz.start_attempt(user, dev=True)

    clock.advance(hours=1)
    assert await quiz.next_question(attempt, "ru") is None

    assert await events(session, "quiz_expired") == []
    assert await events(session, "quiz_finished") == []
