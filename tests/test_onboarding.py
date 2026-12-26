from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event, User
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService

TG_ALICE = 1001
TG_BOB = 1002


async def get_user(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def count_events(session: AsyncSession, name: str) -> int:
    result = await session.execute(select(func.count()).where(Event.name == name))
    return int(result.scalar_one())


# --- /start ---------------------------------------------------------------


async def test_start_of_new_user_records_anonymous_event_with_source(
    session: AsyncSession,
) -> None:
    service = OnboardingService(session)

    result = await service.register_start(TG_ALICE, "src_facebook_01")

    assert result.is_registered is False
    assert result.payload == StartPayload(source="facebook_01")
    events = (await session.execute(select(Event))).scalars().all()
    assert [(e.name, e.source, e.user_id) for e in events] == [("start", "facebook_01", None)]


async def test_start_does_not_store_user_before_consent(session: AsyncSession) -> None:
    await OnboardingService(session).register_start(TG_ALICE, "src_facebook_01")

    assert await get_user(session, TG_ALICE) is None


async def test_start_without_payload_records_event_without_source(session: AsyncSession) -> None:
    await OnboardingService(session).register_start(TG_ALICE, None)

    event = (await session.execute(select(Event))).scalar_one()
    assert event.source is None


async def test_start_of_registered_user_returns_language_and_records_no_event(
    session: AsyncSession,
) -> None:
    service = OnboardingService(session)
    await service.accept_consent(TG_ALICE, language="uk", payload=StartPayload())

    result = await service.register_start(TG_ALICE, "src_instagram")

    assert result.is_registered is True
    assert result.language == "uk"
    assert await count_events(session, "start") == 0


# --- consent --------------------------------------------------------------


async def test_accept_consent_creates_user(session: AsyncSession) -> None:
    service = OnboardingService(session)

    user = await service.accept_consent(
        TG_ALICE, language="uk", payload=StartPayload(source="facebook_01")
    )

    stored = await get_user(session, TG_ALICE)
    assert stored is not None
    assert stored.id == user.id
    assert stored.language == "uk"
    assert stored.source == "facebook_01"
    assert stored.data_consent_at is not None
    assert stored.referral_code


async def test_referral_codes_are_unique(session: AsyncSession) -> None:
    service = OnboardingService(session)

    alice = await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())
    bob = await service.accept_consent(TG_BOB, language="ru", payload=StartPayload())

    assert alice.referral_code != bob.referral_code


async def test_referral_code_links_inviter(session: AsyncSession) -> None:
    service = OnboardingService(session)
    alice = await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())

    bob = await service.accept_consent(
        TG_BOB, language="ru", payload=StartPayload(referral_code=alice.referral_code)
    )

    assert bob.referred_by_id == alice.id


async def test_unknown_referral_code_is_ignored(session: AsyncSession) -> None:
    service = OnboardingService(session)

    bob = await service.accept_consent(
        TG_BOB, language="ru", payload=StartPayload(referral_code="NOPE0000")
    )

    assert bob.referred_by_id is None


async def test_self_referral_is_ignored(session: AsyncSession) -> None:
    service = OnboardingService(session)
    alice = await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())

    alice = await service.accept_consent(
        TG_ALICE, language="ru", payload=StartPayload(referral_code=alice.referral_code)
    )

    assert alice.referred_by_id is None


async def test_first_source_and_inviter_are_kept(session: AsyncSession) -> None:
    service = OnboardingService(session)
    alice = await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())
    bob = await service.accept_consent(TG_BOB, language="ru", payload=StartPayload())
    carol_tg = 1003
    await service.accept_consent(
        carol_tg,
        language="ru",
        payload=StartPayload(source="facebook_01", referral_code=alice.referral_code),
    )

    carol = await service.accept_consent(
        carol_tg,
        language="ru",
        payload=StartPayload(source="instagram", referral_code=bob.referral_code),
    )

    assert carol.source == "facebook_01"
    assert carol.referred_by_id == alice.id


async def test_decline_consent_stores_nothing(session: AsyncSession) -> None:
    # Requirement changed (owner, 2026-12-26): a refusal stores neither the ID nor the date.
    service = OnboardingService(session)

    await service.decline_consent(TG_ALICE)

    assert await get_user(session, TG_ALICE) is None
    assert await session.scalar(select(func.count()).select_from(User)) == 0


async def test_declined_user_is_not_registered(session: AsyncSession) -> None:
    # Requirement changed (owner, 2026-12-26): nothing remembers the refusal, so a repeated
    # /start may count `start` again (the funnel counts from consent_given).
    service = OnboardingService(session)
    await service.register_start(TG_ALICE, None)
    await service.decline_consent(TG_ALICE)

    result = await service.register_start(TG_ALICE, None)

    assert result.is_registered is False
    assert await get_user(session, TG_ALICE) is None


async def test_old_refusal_is_removed_on_decline(session: AsyncSession) -> None:
    # A row left by the old rule (no consent) is deleted when the person declines again.
    session.add(User(telegram_id=TG_ALICE, referral_code="oldrefus"))
    await session.commit()

    await OnboardingService(session).decline_consent(TG_ALICE)

    assert await get_user(session, TG_ALICE) is None


async def test_accept_after_decline_registers(session: AsyncSession) -> None:
    service = OnboardingService(session)
    await service.decline_consent(TG_ALICE)

    user = await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())

    assert user.data_consent_at is not None
