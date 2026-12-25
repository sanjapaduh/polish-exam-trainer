"""Button response time: admins hear about a slow bot at most once an hour, not on a few presses."""

from datetime import UTC, datetime, timedelta
from typing import Any

from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Chat, Message, User

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.bot.latency import ButtonLatencyMiddleware, LatencyMonitor
from polish_exam_trainer.locales.i18n import Translator
from tests.factories import make_settings
from tests.test_delete_me_handler import RecordingSession

START = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
ADMIN = 777


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


def monitor(clock: Clock, **overrides: Any) -> LatencyMonitor:
    values: dict[str, Any] = {
        "limit_seconds": 2.0,
        "window": timedelta(minutes=10),
        "min_presses": 30,
        "repeat_after": timedelta(hours=1),
    }
    values.update(overrides)
    return LatencyMonitor(clock=clock, **values)


def press_many(m: LatencyMonitor, clock: Clock, count: int, seconds: float) -> list[float]:
    """Record `count` presses one second apart; return the p95 of every alert raised."""
    alerts = []
    for _ in range(count):
        clock.now += timedelta(seconds=1)
        p95 = m.record(seconds)
        if p95 is not None:
            alerts.append(p95)
    return alerts


def test_defaults_are_settings() -> None:
    settings = make_settings()
    assert settings.slow_button_p95_seconds == 2.0
    assert settings.slow_button_window_minutes == 10
    assert settings.slow_button_min_presses == 30
    assert settings.slow_button_alert_every_minutes == 60


def test_a_few_slow_presses_are_not_reported() -> None:
    clock = Clock()
    assert press_many(monitor(clock), clock, 29, seconds=5.0) == []


def test_slow_presses_are_reported_once_with_their_p95() -> None:
    clock = Clock()
    alerts = press_many(monitor(clock), clock, 100, seconds=3.0)
    assert alerts == [3.0]  # one alert, not one per press


def test_fast_presses_are_not_reported() -> None:
    clock = Clock()
    m = monitor(clock)
    # 95 fast and 5 slow (5%): the 95th percentile is still fast.
    assert press_many(m, clock, 95, seconds=0.3) == []
    assert press_many(m, clock, 5, seconds=9.0) == []


def test_at_most_once_an_hour() -> None:
    clock = Clock()
    m = monitor(clock)
    assert len(press_many(m, clock, 40, seconds=3.0)) == 1
    clock.now += timedelta(minutes=50)
    assert press_many(m, clock, 40, seconds=3.0) == []  # 50 min + 40 s since the alert
    clock.now += timedelta(minutes=10)
    assert len(press_many(m, clock, 40, seconds=3.0)) == 1


def test_only_the_last_ten_minutes_count() -> None:
    clock = Clock()
    m = monitor(clock)
    press_many(m, clock, 25, seconds=3.0)
    clock.now += timedelta(minutes=11)  # those 25 fall out of the window
    assert press_many(m, clock, 25, seconds=3.0) == []


class Recorder(RecordingSession):
    def sent(self) -> list[SendMessage]:
        return [m for m in self.requests if isinstance(m, SendMessage)]


def callback(n: int) -> CallbackQuery:
    return CallbackQuery(
        id=str(n),
        from_user=User(id=123456789, is_bot=False, first_name="Alice"),
        chat_instance="chat",
        data="ans:1:0",
        message=Message(message_id=1, date=START, chat=Chat(id=123456789, type="private")),
    )


async def test_the_middleware_times_buttons_and_tells_admins_without_user_data() -> None:
    clock = Clock()
    ticks = iter(range(0, 3000, 3))  # read at the start and the end: every press takes 3 s

    def timer() -> float:
        return float(next(ticks))

    recorder = Recorder()
    bot = Bot("123456:TEST", session=recorder)
    settings = make_settings(admin_ids=[ADMIN])
    middleware = ButtonLatencyMiddleware(monitor(clock), settings, Translator(), timer=timer)

    async def handler(event: Any, data: dict[str, Any]) -> str:
        return "handled"

    for n in range(40):
        clock.now += timedelta(seconds=1)
        assert await middleware(handler, callback(n), {"bot": bot}) == "handled"

    alerts = recorder.sent()
    assert [m.chat_id for m in alerts] == [ADMIN]
    text = alerts[0].text
    assert "3.0" in text
    assert "123456789" not in text and "Alice" not in text and "ans:" not in text


def test_the_dispatcher_times_buttons() -> None:
    dispatcher = build_dispatcher(make_settings(), None, None)  # type: ignore[arg-type]
    middlewares = dispatcher.callback_query.outer_middleware
    assert any(isinstance(m, ButtonLatencyMiddleware) for m in middlewares)
