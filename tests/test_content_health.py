"""Warnings for admins: questions about to expire and sections running out of spares."""

from datetime import date, timedelta
from typing import Any

from aiogram.exceptions import TelegramAPIError
from aiogram.methods import SendMessage
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.bot.admin_alerts import send_admin_alert
from polish_exam_trainer.db.models import QuestionStatus
from polish_exam_trainer.domain.content_health import QuestionInfo, content_warnings
from polish_exam_trainer.domain.quiz_rules import (
    CITIZENSHIP_RULES,
    CURRENT_EVENTS,
    HISTORY,
    VALUES,
)
from polish_exam_trainer.services.content_health import ContentHealthService
from tests.factories import START, add_questions, make_settings

TODAY = date(2026, 12, 24)


def pool(history: int = 27, current: int = 7, values: int = 7) -> list[QuestionInfo]:
    questions = []
    for section, count in ((HISTORY, history), (CURRENT_EVENTS, current), (VALUES, values)):
        questions += [QuestionInfo(f"{section}-{n}", section, None) for n in range(count)]
    return questions


def warn(questions: list[QuestionInfo]) -> list[Any]:
    return content_warnings(questions, CITIZENSHIP_RULES, TODAY, notice_days=14, min_spare=2)


def test_settings_defaults() -> None:
    settings = make_settings()

    assert settings.question_expiry_notice_days == 14
    assert settings.min_spare_questions == 2


def test_healthy_pool_has_no_warnings() -> None:
    assert warn(pool()) == []


def test_question_expiring_within_14_days_is_reported() -> None:
    questions = [*pool(), QuestionInfo("curr-x", CURRENT_EVENTS, TODAY + timedelta(days=14))]

    [warning] = warn(questions)

    assert warning.kind == "expiring"
    assert warning.code == "curr-x"
    assert warning.expires_at == TODAY + timedelta(days=14)


def test_question_expiring_today_is_reported() -> None:
    [warning] = warn([*pool(), QuestionInfo("curr-x", CURRENT_EVENTS, TODAY)])

    assert warning.kind == "expiring"


def test_question_expiring_in_15_days_is_not_reported_yet() -> None:
    assert warn([*pool(), QuestionInfo("curr-x", CURRENT_EVENTS, TODAY + timedelta(days=15))]) == []


def test_two_spares_are_enough() -> None:
    assert warn(pool(history=27)) == []


def test_fewer_than_two_spares_are_reported() -> None:
    [warning] = warn(pool(history=26))

    assert warning.kind == "low_spare"
    assert warning.section == HISTORY
    assert (warning.available, warning.needed) == (26, 25)


def test_empty_section_is_reported() -> None:
    [warning] = warn(pool(values=0))

    assert (warning.kind, warning.section, warning.available) == ("low_spare", VALUES, 0)


def test_expired_questions_do_not_count_as_spares() -> None:
    expired = QuestionInfo("old", CURRENT_EVENTS, TODAY - timedelta(days=1))
    questions = [*pool(current=6), expired]

    [warning] = warn(questions)

    assert (warning.kind, warning.section, warning.available) == ("low_spare", CURRENT_EVENTS, 6)


async def test_service_uses_only_reviewed_questions(session: AsyncSession) -> None:
    await add_questions(session, HISTORY, 27)
    await add_questions(session, CURRENT_EVENTS, 7)
    await add_questions(session, VALUES, 6)
    await add_questions(session, VALUES, 5, status=QuestionStatus.DRAFT)
    await add_questions(session, VALUES, 5, status=QuestionStatus.ARCHIVED)

    warnings = await ContentHealthService(session, make_settings()).warnings(START.date())

    assert [(w.kind, w.section, w.available) for w in warnings] == [("low_spare", VALUES, 6)]


class FakeBot:
    def __init__(self, failing: set[int] | None = None) -> None:
        self.sent: list[tuple[int, str]] = []
        self.failing = failing or set()

    async def send_message(self, chat_id: int, text: str) -> None:
        if chat_id in self.failing:
            raise TelegramAPIError(
                method=SendMessage(chat_id=chat_id, text=text), message="blocked"
            )
        self.sent.append((chat_id, text))


async def test_alert_goes_to_every_admin() -> None:
    bot = FakeBot()

    sent = await send_admin_alert(bot, [111, 222], "check questions")  # type: ignore[arg-type]

    assert sent == 2
    assert bot.sent == [(111, "check questions"), (222, "check questions")]


async def test_no_admins_no_messages() -> None:
    bot = FakeBot()

    assert await send_admin_alert(bot, [], "check questions") == 0  # type: ignore[arg-type]
    assert bot.sent == []


async def test_one_unreachable_admin_does_not_stop_the_others() -> None:
    bot = FakeBot(failing={111})

    sent = await send_admin_alert(bot, [111, 222], "check questions")  # type: ignore[arg-type]

    assert sent == 1
    assert bot.sent == [(222, "check questions")]
