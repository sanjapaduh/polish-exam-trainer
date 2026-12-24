"""Dialog state lifetime in Redis and development-only commands."""

from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy.ext.asyncio import async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.storage import create_fsm_storage
from tests.factories import make_settings

DAY = 24 * 60 * 60


def test_dialog_state_lives_24_hours_by_default() -> None:
    assert make_settings().fsm_ttl_seconds == DAY


async def test_redis_storage_uses_the_configured_ttl() -> None:
    storage = create_fsm_storage(make_settings(redis_url="redis://localhost:6379/0"))
    try:
        assert storage.state_ttl == DAY
        assert storage.data_ttl == DAY
    finally:
        await storage.close()


async def test_ttl_can_be_changed() -> None:
    storage = create_fsm_storage(make_settings(fsm_ttl_seconds=3600))
    try:
        assert storage.state_ttl == 3600
        assert storage.data_ttl == 3600
    finally:
        await storage.close()


def router_names(environment: str) -> set[str]:
    settings = make_settings(environment=environment)
    dispatcher = build_dispatcher(settings, MemoryStorage(), async_sessionmaker())
    return {router.name for router in dispatcher.sub_routers}


def test_dev_commands_do_not_exist_in_production() -> None:
    names = router_names("production")

    assert "dev" not in names
    assert {"start", "quiz", "account"} <= names


def test_dev_commands_exist_in_development() -> None:
    assert "dev" in router_names("development")
