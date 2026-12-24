from aiogram.fsm.storage.redis import RedisStorage

from polish_exam_trainer.config import Settings


def create_fsm_storage(settings: Settings) -> RedisStorage:
    """Dialog state in Redis. Keys expire, so data from unfinished dialogs is not kept forever."""
    return RedisStorage.from_url(
        settings.redis_url,
        state_ttl=settings.fsm_ttl_seconds,
        data_ttl=settings.fsm_ttl_seconds,
    )
