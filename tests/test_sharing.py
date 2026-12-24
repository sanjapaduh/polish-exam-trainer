from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, QuestionStatus
from polish_exam_trainer.domain.quiz_rules import DEV_RULES
from polish_exam_trainer.services.quiz import QuizService
from polish_exam_trainer.services.sharing import SharingService
from tests.factories import FakeClock, add_full_pool, add_questions, make_settings, make_user


async def test_no_card_before_one_is_saved(session: AsyncSession) -> None:
    user = await make_user(session)

    assert await SharingService(session).latest_card(user) is None


async def test_saved_card_of_the_latest_attempt_is_returned(session: AsyncSession) -> None:
    await add_full_pool(session)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(), clock=clock)
    sharing = SharingService(session)

    first = await quiz.start_attempt(user)
    clock.advance(hours=1)
    assert await quiz.next_question(first, "ru") is None
    await sharing.save_card(first, "file-1")
    second = await quiz.start_attempt(user)
    clock.advance(hours=1)
    assert await quiz.next_question(second, "ru") is None
    await sharing.save_card(second, "file-2")

    assert await sharing.latest_card(user) == "file-2"


async def test_dev_attempt_cards_are_not_shared(session: AsyncSession) -> None:
    for rule in DEV_RULES.sections:
        await add_questions(session, rule.section, rule.questions, status=QuestionStatus.DRAFT)
    user = await make_user(session)
    clock = FakeClock()
    quiz = QuizService(session, make_settings(environment="development"), clock=clock)
    attempt = await quiz.start_attempt(user, dev=True)
    clock.advance(hours=1)
    assert await quiz.next_question(attempt, "ru") is None

    await SharingService(session).save_card(attempt, "dev-file")

    assert await SharingService(session).latest_card(user) is None


async def test_each_share_is_recorded_with_the_users_source(session: AsyncSession) -> None:
    user = await make_user(session, source="facebook_01")
    sharing = SharingService(session)

    await sharing.record_share(user)
    await sharing.record_share(user)

    events = (
        (await session.execute(select(Event).where(Event.name == "result_shared"))).scalars().all()
    )
    assert [(e.user_id, e.source) for e in events] == [(user.id, "facebook_01")] * 2
