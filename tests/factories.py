"""Helpers shared by stage 2 tests: a controllable clock, settings and database rows."""

import itertools
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Answer, Question, QuestionStatus, User
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS, HISTORY, VALUES

START = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)

_codes = itertools.count(1)


class FakeClock:
    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"bot_token": "1:test"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def localized(code: str, language: str) -> dict[str, Any]:
    return {
        "text": f"[{language}] Question {code}?",
        "options": [f"[{language}] {code} option {letter}" for letter in "ABCD"],
        "explanation": f"[{language}] Because of {code}.",
    }


async def add_questions(
    session: AsyncSession,
    section: str,
    count: int,
    *,
    status: QuestionStatus = QuestionStatus.REVIEWED,
    expires_at: date | None = None,
    correct_option: int = 0,
) -> list[Question]:
    questions = []
    for _ in range(count):
        code = f"{section}-{status.value}-{next(_codes)}"
        questions.append(
            Question(
                code=code,
                exam_type="citizenship",
                section=section,
                status=status,
                correct_option=correct_option,
                content={"ru": localized(code, "ru"), "uk": localized(code, "uk")},
                source_url="https://example.org/source",
                checked_at=None,
                expires_at=expires_at,
            )
        )
    session.add_all(questions)
    await session.commit()
    return questions


async def option_order(session: AsyncSession, answer_id: int) -> list[int]:
    """Original option numbers in the order shown to the user (identity if not stored)."""
    answer = await session.get_one(Answer, answer_id)
    return list(answer.option_order) if answer.option_order else [0, 1, 2, 3]


async def displayed_correct_option(session: AsyncSession, answer_id: int) -> int:
    """The button (0-3 as shown) that holds the right answer, after options were shuffled."""
    answer = await session.get_one(Answer, answer_id)
    question = await session.get_one(Question, answer.question_id)
    return (await option_order(session, answer_id)).index(question.correct_option)


async def original_option(session: AsyncSession, answer_id: int, displayed: int) -> int:
    """The original option number behind a shown button."""
    return (await option_order(session, answer_id))[displayed]


async def add_full_pool(session: AsyncSession) -> None:
    """Exactly enough reviewed questions for the 25/5/5 quiz."""
    await add_questions(session, HISTORY, 25)
    await add_questions(session, CURRENT_EVENTS, 5)
    await add_questions(session, VALUES, 5)


async def make_user(
    session: AsyncSession,
    telegram_id: int = 1001,
    *,
    source: str | None = "facebook_01",
    language: str = "ru",
) -> User:
    user = User(
        telegram_id=telegram_id,
        language=language,
        referral_code=f"code{telegram_id}",
        source=source,
        data_consent_at=START,
    )
    session.add(user)
    await session.commit()
    return user
