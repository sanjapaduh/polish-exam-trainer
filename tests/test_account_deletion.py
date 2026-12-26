import random

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Answer, Attempt, Event, Question, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.account import AccountService
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.quiz import QuizService
from tests.factories import FakeClock, add_full_pool, make_settings

TG_ALICE = 1001
TG_BOB = 1002


async def count(session: AsyncSession, model: type[object]) -> int:
    return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


async def alice_with_attempt(session: AsyncSession) -> User:
    await add_full_pool(session)
    alice = await OnboardingService(session).accept_consent(
        TG_ALICE, language="ru", payload=StartPayload(source="facebook_01")
    )
    quiz = QuizService(session, make_settings(), clock=FakeClock(), rng=random.Random(1))
    attempt = await quiz.start_attempt(alice)
    view = await quiz.next_question(attempt, "ru")
    assert view is not None
    await quiz.answer(alice, view.answer_id, 0)
    return alice


async def test_delete_removes_user_attempts_and_answers(session: AsyncSession) -> None:
    await alice_with_attempt(session)

    deleted = await AccountService(session).delete_user(TG_ALICE)

    assert deleted is True
    assert await count(session, User) == 0
    assert await count(session, Attempt) == 0
    assert await count(session, Answer) == 0


async def test_events_stay_but_are_anonymized(session: AsyncSession) -> None:
    await alice_with_attempt(session)
    events_before = await count(session, Event)

    await AccountService(session).delete_user(TG_ALICE)

    user_ids = (await session.execute(select(Event.user_id))).scalars().all()
    assert len(user_ids) == events_before
    assert set(user_ids) == {None}


async def test_invited_users_keep_their_accounts(session: AsyncSession) -> None:
    onboarding = OnboardingService(session)
    alice = await onboarding.accept_consent(TG_ALICE, language="ru", payload=StartPayload())
    await onboarding.accept_consent(
        TG_BOB, language="ru", payload=StartPayload(referral_code=alice.referral_code)
    )

    await AccountService(session).delete_user(TG_ALICE)

    bob = (await session.execute(select(User).where(User.telegram_id == TG_BOB))).scalar_one()
    assert bob.referred_by_id is None


async def test_questions_are_not_deleted(session: AsyncSession) -> None:
    await alice_with_attempt(session)
    questions_before = await count(session, Question)

    await AccountService(session).delete_user(TG_ALICE)

    assert await count(session, Question) == questions_before


async def test_user_who_declined_consent_has_nothing_to_delete(session: AsyncSession) -> None:
    # Requirement changed (owner, 2026-12-26): a refusal stores nothing.
    await OnboardingService(session).decline_consent(TG_ALICE)

    assert await AccountService(session).delete_user(TG_ALICE) is False
    assert await count(session, User) == 0


async def test_unknown_user_returns_false(session: AsyncSession) -> None:
    assert await AccountService(session).delete_user(TG_ALICE) is False
