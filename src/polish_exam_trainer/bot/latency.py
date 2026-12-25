"""Button response time: warn admins when the bot gets slow (for example, a weak server).

Only durations and times are kept in memory: no user ID, no button data, no text.
"""

import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.types import TelegramObject

from polish_exam_trainer.bot.admin_alerts import send_admin_alert
from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.locales.i18n import Translator

logger = logging.getLogger(__name__)


def p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile: 95% of the values are at or below it."""
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * 0.95) - 1]


class LatencyMonitor:
    """Keeps press durations of the last `window`; says when their p95 is too high.

    No alert while there are fewer than `min_presses` in the window (a few slow presses
    say nothing), and at most one alert per `repeat_after`.
    """

    def __init__(
        self,
        *,
        limit_seconds: float,
        window: timedelta,
        min_presses: int,
        repeat_after: timedelta,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.limit_seconds = limit_seconds
        self.window = window
        self.min_presses = min_presses
        self.repeat_after = repeat_after
        self._clock = clock
        self._presses: deque[tuple[datetime, float]] = deque()
        self._last_alert: datetime | None = None

    def record(self, seconds: float) -> float | None:
        """Remember one press; return the p95 if admins should be told now, else None."""
        now = self._clock()
        self._presses.append((now, seconds))
        while self._presses and now - self._presses[0][0] > self.window:
            self._presses.popleft()

        if len(self._presses) < self.min_presses:
            return None
        if self._last_alert is not None and now - self._last_alert < self.repeat_after:
            return None
        value = p95([duration for _, duration in self._presses])
        if value <= self.limit_seconds:
            return None
        self._last_alert = now
        return value

    @property
    def presses(self) -> int:
        return len(self._presses)


class ButtonLatencyMiddleware(BaseMiddleware):
    """Times every button press from arrival to the end of its handler."""

    def __init__(
        self,
        monitor: LatencyMonitor,
        settings: Settings,
        translator: Translator,
        *,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._monitor = monitor
        self._settings = settings
        self._translator = translator
        self._timer = timer

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        started = self._timer()
        try:
            return await handler(event, data)
        finally:
            slow_p95 = self._monitor.record(self._timer() - started)
            if slow_p95 is not None:
                await self._alert(data["bot"], slow_p95)

    async def _alert(self, bot: Bot, value: float) -> None:
        monitor = self._monitor
        logger.warning("Slow buttons: p95 %.1f s over %d presses", value, monitor.presses)
        text = self._translator.t(
            self._settings.default_admin_language,
            "admin_slow_buttons",
            p95=f"{value:.1f}",
            limit=f"{monitor.limit_seconds:.1f}",
            minutes=int(monitor.window.total_seconds() // 60),
            presses=monitor.presses,
        )
        await send_admin_alert(bot, self._settings.admin_ids, text)


def button_latency_middleware(
    settings: Settings, translator: Translator, *, clock: Callable[[], datetime] = utcnow
) -> ButtonLatencyMiddleware:
    monitor = LatencyMonitor(
        limit_seconds=settings.slow_button_p95_seconds,
        window=timedelta(minutes=settings.slow_button_window_minutes),
        min_presses=settings.slow_button_min_presses,
        repeat_after=timedelta(minutes=settings.slow_button_alert_every_minutes),
        clock=clock,
    )
    return ButtonLatencyMiddleware(monitor, settings, translator)
