"""Rate limit: at most N updates per user per window; payments are never limited."""

from datetime import UTC, datetime

from aiogram.methods import AnswerPreCheckoutQuery
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from polish_exam_trainer.bot.rate_limit import MemoryCounter, RateLimiter, RedisCounter
from tests.factories import FakeClock, make_settings
from tests.test_payment_handlers import (
    T,
    command,
    pre_checkout,
    session_factory,  # noqa: F401  (pytest fixture)
    start,
)


def test_defaults() -> None:
    settings = make_settings()

    assert (settings.rate_limit_updates, settings.rate_limit_window_seconds) == (20, 10)


async def test_limit_within_a_window_then_reset() -> None:
    clock = FakeClock(datetime(2027, 1, 1, tzinfo=UTC))
    limiter = RateLimiter(MemoryCounter(clock=clock), limit=3, window_seconds=10)

    decisions = [await limiter.check(1001) for _ in range(5)]

    assert [d.allowed for d in decisions] == [True, True, True, False, False]
    assert [d.warn for d in decisions] == [False, False, False, True, False]  # warn once
    assert (await limiter.check(2002)).allowed is True  # other users are not affected

    clock.advance(seconds=10)
    assert (await limiter.check(1001)).allowed is True


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, int] = {}
        self.ttl: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttl[key] = seconds
        return True


async def test_redis_counter_sets_expiry_on_the_first_hit() -> None:
    redis = FakeRedis()
    counter = RedisCounter(redis)  # type: ignore[arg-type]

    assert await counter.hit("u:1", 10) == 1
    assert await counter.hit("u:1", 10) == 2

    [key] = redis.ttl
    assert key.endswith("u:1")
    assert redis.ttl[key] == 10


async def test_dispatcher_drops_updates_over_the_limit(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(session_factory, rate_limit_updates=3)

    for n in range(6):
        await dispatcher.feed_update(bot, command(n + 1, "/terms"))

    texts = recorder.texts()
    assert len(texts) == 4  # 3 answers + 1 warning
    assert texts[-1] == T.t("ru", "rate_limited")


async def test_payment_updates_are_never_limited(
    session_factory: async_sessionmaker[AsyncSession],  # noqa: F811
) -> None:
    dispatcher, bot, recorder = await start(
        session_factory, presale_enabled=True, rate_limit_updates=1
    )

    for n in range(3):
        await dispatcher.feed_update(bot, pre_checkout(n + 1))

    assert len(recorder.sent(AnswerPreCheckoutQuery)) == 3
