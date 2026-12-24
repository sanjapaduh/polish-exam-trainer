from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Event
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.services.onboarding import OnboardingService

TG_ALICE = 1001


async def consent_events(session: AsyncSession) -> list[Event]:
    result = await session.execute(select(Event).where(Event.name == "consent_given"))
    return list(result.scalars().all())


async def test_first_consent_records_event_with_source(session: AsyncSession) -> None:
    user = await OnboardingService(session).accept_consent(
        TG_ALICE, language="ru", payload=StartPayload(source="facebook_01")
    )

    [event] = await consent_events(session)
    assert (event.user_id, event.source) == (user.id, "facebook_01")


async def test_repeated_consent_is_counted_once(session: AsyncSession) -> None:
    service = OnboardingService(session)
    await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload(source="a"))
    await service.register_start(TG_ALICE, "src_b")
    await service.accept_consent(TG_ALICE, language="uk", payload=StartPayload(source="b"))

    assert len(await consent_events(session)) == 1


async def test_decline_records_no_consent_event(session: AsyncSession) -> None:
    await OnboardingService(session).decline_consent(TG_ALICE)

    assert await consent_events(session) == []


async def test_consent_after_decline_is_counted(session: AsyncSession) -> None:
    service = OnboardingService(session)
    await service.decline_consent(TG_ALICE)

    await service.accept_consent(TG_ALICE, language="ru", payload=StartPayload())

    assert len(await consent_events(session)) == 1
