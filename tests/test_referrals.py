import random
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, QuestionStatus, User
from polish_exam_trainer.domain.quiz_rules import DEV_RULES
from polish_exam_trainer.domain.referrals import referral_link
from polish_exam_trainer.domain.start_payload import parse_start_payload
from polish_exam_trainer.services.access import AccessService
from polish_exam_trainer.services.quiz import QuizService
from tests.factories import FakeClock, add_full_pool, add_questions, make_settings, make_user


def quiz(session: AsyncSession, clock: FakeClock, **settings: Any) -> QuizService:
    return QuizService(session, make_settings(**settings), clock=clock, rng=random.Random(3))


async def invited_by(session: AsyncSession, inviter: User, telegram_id: int) -> User:
    invitee = await make_user(session, telegram_id, source=None)
    invitee.referred_by_id = inviter.id
    await session.commit()
    return invitee


async def finish_by_timeout(service: QuizService, user: User, clock: FakeClock, **kw: Any) -> None:
    attempt = await service.start_attempt(user, **kw)
    clock.advance(hours=2)
    assert await service.next_question(attempt, "ru") is None


async def finish_by_answering(service: QuizService, user: User) -> None:
    attempt = await service.start_attempt(user)
    while (view := await service.next_question(attempt, "ru")) is not None:
        await service.answer(user, view.answer_id, 0)


async def referral_events(session: AsyncSession) -> list[Event]:
    result = await session.execute(select(Event).where(Event.name == "referral_joined"))
    return list(result.scalars().all())


def has_review(session: AsyncSession, **settings: Any) -> AccessService:
    return AccessService(session, make_settings(**settings))


def test_referral_link_round_trip() -> None:
    link = referral_link("polish_exam_bot", "AbC123xy")

    assert link == "https://t.me/polish_exam_bot?start=ref_AbC123xy"
    payload = link.split("start=", 1)[1]
    assert parse_start_payload(payload).referral_code == "AbC123xy"


async def test_review_is_locked_until_the_invitee_finishes(session: AsyncSession) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    bob = await invited_by(session, alice, 1002)
    await quiz(session, clock).start_attempt(bob)

    assert await has_review(session).has_detailed_review(alice) is False


async def test_invitee_finishing_the_quiz_opens_the_review(session: AsyncSession) -> None:
    await add_full_pool(session)
    alice = await make_user(session, 1001)
    bob = await invited_by(session, alice, 1002)

    await finish_by_answering(quiz(session, FakeClock()), bob)

    assert await has_review(session).has_detailed_review(alice) is True
    assert bob.invite_credited_at is not None


async def test_time_out_does_not_count_as_a_referral(session: AsyncSession) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    bob = await invited_by(session, alice, 1002)

    await finish_by_timeout(quiz(session, clock), bob, clock)

    assert await has_review(session).has_detailed_review(alice) is False
    assert bob.invite_credited_at is None
    assert await referral_events(session) == []


async def test_referral_joined_is_recorded_once_with_inviter_source(
    session: AsyncSession,
) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001, source="facebook_01")
    bob = await invited_by(session, alice, 1002)
    service = quiz(session, clock)

    await finish_by_answering(service, bob)
    await finish_by_answering(service, bob)

    [event] = await referral_events(session)
    assert (event.user_id, event.source) == (alice.id, "facebook_01")


async def test_service_reports_the_newly_credited_inviter_once(session: AsyncSession) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    bob = await invited_by(session, alice, 1002)

    first = quiz(session, clock)
    await finish_by_answering(first, bob)
    second = quiz(session, clock)
    await finish_by_answering(second, bob)

    assert [user.id for user in first.credited_inviters] == [alice.id]
    assert second.credited_inviters == []


async def test_user_without_inviter_credits_nobody(session: AsyncSession) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    service = quiz(session, clock)

    await finish_by_timeout(service, alice, clock)

    assert service.credited_inviters == []
    assert await referral_events(session) == []
    assert await has_review(session).has_detailed_review(alice) is False


async def test_only_own_invitees_open_the_review(session: AsyncSession) -> None:
    await add_full_pool(session)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    dave = await make_user(session, 1004)
    carol = await invited_by(session, dave, 1003)

    await finish_by_answering(quiz(session, clock), carol)

    assert await has_review(session).has_detailed_review(alice) is False
    assert await has_review(session).has_detailed_review(dave) is True


async def test_dev_quiz_credits_invite_in_development_without_event(
    session: AsyncSession,
) -> None:
    for rule in DEV_RULES.sections:
        await add_questions(session, rule.section, rule.questions, status=QuestionStatus.DRAFT)
    clock = FakeClock()
    alice = await make_user(session, 1001)
    bob = await invited_by(session, alice, 1002)
    service = quiz(session, clock, environment="development")

    attempt = await service.start_attempt(bob, dev=True)
    while (view := await service.next_question(attempt, "ru")) is not None:
        await service.answer(bob, view.answer_id, 0)

    access = has_review(session, environment="development")
    assert await access.has_detailed_review(alice) is True
    assert await referral_events(session) == []
