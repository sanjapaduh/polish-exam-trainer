import random

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Answer, Question
from polish_exam_trainer.services.quiz import QuizService
from polish_exam_trainer.services.review import ReviewService
from tests.factories import FakeClock, add_full_pool, make_settings, make_user


async def correct_option(session: AsyncSession, answer_id: int) -> int:
    result = await session.execute(
        select(Question.correct_option)
        .join(Answer, Answer.question_id == Question.id)
        .where(Answer.id == answer_id)
    )
    return int(result.scalar_one())


async def test_no_review_without_a_finished_attempt(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    await QuizService(session, make_settings(), clock=FakeClock()).start_attempt(user)

    assert await ReviewService(session).latest_review(user, "ru") is None


async def test_review_lists_mistakes_with_correct_answer_and_source(
    session: AsyncSession,
) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock, rng=random.Random(5))
    attempt = await quiz.start_attempt(user)
    first = await quiz.next_question(attempt, "ru")
    assert first is not None
    right = await correct_option(session, first.answer_id)
    wrong = (right + 1) % 4
    await quiz.answer(user, first.answer_id, wrong)
    second = await quiz.next_question(attempt, "ru")
    assert second is not None
    await quiz.answer(user, second.answer_id, await correct_option(session, second.answer_id))
    clock.advance(hours=1)
    assert await quiz.next_question(attempt, "ru") is None

    review = await ReviewService(session).latest_review(user, "ru")

    assert review is not None
    assert review.attempt_id == attempt.id
    assert len(review.items) == 34  # 1 wrong + 33 without an answer
    item = review.items[0]
    assert item.position == 1
    assert item.question_text == first.text
    assert item.selected_option_text == first.options[wrong]
    assert item.correct_option_text == first.options[right]
    assert item.explanation.startswith("[ru] Because of")
    assert item.source_url == "https://example.org/source"
    assert all(i.selected_option_text is None for i in review.items[1:])


async def test_review_uses_the_requested_language(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session, language="uk")
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock)
    attempt = await quiz.start_attempt(user)
    clock.advance(hours=1)
    assert await quiz.next_question(attempt, "uk") is None

    review = await ReviewService(session).latest_review(user, "uk")

    assert review is not None
    assert all(i.question_text.startswith("[uk]") for i in review.items)
    assert all(i.explanation.startswith("[uk]") for i in review.items)


async def test_review_shows_the_latest_finished_attempt(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock)
    old = await quiz.start_attempt(user)
    clock.advance(hours=1)
    assert await quiz.next_question(old, "ru") is None  # finished with no answers

    new = await quiz.start_attempt(user)
    while (view := await quiz.next_question(new, "ru")) is not None:
        await quiz.answer(user, view.answer_id, 0)  # factory questions: option 0 is right

    review = await ReviewService(session).latest_review(user, "ru")

    assert review is not None
    assert review.attempt_id == new.id
    assert review.items == []


async def test_unfinished_attempt_is_not_reviewed(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock)
    finished = await quiz.start_attempt(user)
    clock.advance(hours=1)
    assert await quiz.next_question(finished, "ru") is None
    await quiz.start_attempt(user)  # a new one, still running

    review = await ReviewService(session).latest_review(user, "ru")

    assert review is not None
    assert review.attempt_id == finished.id
