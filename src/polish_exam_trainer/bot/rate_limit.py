"""Per-user rate limit: a fixed window counter in Redis (in memory for tests and local runs)."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User
from redis.asyncio import Redis

from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.locales.i18n import Translator

KEY_PREFIX = "rate:"


class Counter(Protocol):
    async def hit(self, key: str, window_seconds: int) -> int:
        """Count one hit and return the number of hits in the current window."""
        ...


class RedisCounter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(self, key: str, window_seconds: int) -> int:
        full_key = KEY_PREFIX + key
        count = int(await self._redis.incr(full_key))
        if count == 1:  # the first hit opens the window
            await self._redis.expire(full_key, window_seconds)
        return count


class MemoryCounter:
    def __init__(self, *, clock: Callable[[], datetime] = utcnow) -> None:
        self._clock = clock
        self._windows: dict[str, tuple[datetime, int]] = {}

    async def hit(self, key: str, window_seconds: int) -> int:
        now = self._clock()
        started, count = self._windows.get(key, (now, 0))
        if (now - started).total_seconds() >= window_seconds:
            started, count = now, 0
        self._windows[key] = (started, count + 1)
        return count + 1


@dataclass(frozen=True)
class Decision:
    allowed: bool
    warn: bool  # True only for the first refused update in a window


class RateLimiter:
    def __init__(self, counter: Counter, *, limit: int, window_seconds: int) -> None:
        self._counter = counter
        self._limit = limit
        self._window = window_seconds

    async def check(self, user_id: int) -> Decision:
        count = await self._counter.hit(f"user:{user_id}", self._window)
        return Decision(allowed=count <= self._limit, warn=count == self._limit + 1)


class RateLimitMiddleware(BaseMiddleware):
    """Drops updates of a user who sends too many; tells them once per window.

    Registered for messages, button presses and inline queries only, so payment updates
    (pre_checkout_query, successful_payment) are never dropped. A successful_payment arrives
    as a message, so it is let through explicitly.
    """

    def __init__(self, limiter: RateLimiter, translator: Translator) -> None:
        self._limiter = limiter
        self._translator = translator

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        if user is None or getattr(event, "successful_payment", None) is not None:
            return await handler(event, data)

        decision = await self._limiter.check(user.id)
        if decision.allowed:
            return await handler(event, data)
        if decision.warn:
            language = user.language_code if user.language_code in ("ru", "uk") else None
            bot = data["bot"]
            await bot.send_message(user.id, self._translator.t(language, "rate_limited"))
        return None
