"""Question files (YAML) -> validated data -> rows in the `questions` table.

File format (any *.yaml file, subfolders included, except `b1` folders with B1 tasks):

    questions:
      - code: hist-0001
        section: history_geo_society      # or current_events, values
        status: draft                     # draft | reviewed | archived; default draft
        source_url: https://...
        checked_at: 2026-12-24            # required for current_events
        expires_at: 2027-06-30            # required for current_events
        correct: 1                        # index of the right option, 0-3
        shuffle_options: true             # default true; false for years and numbers
        ru: {text: ..., options: [4 items], explanation: ...}
        uk: {text: ..., options: [4 items], explanation: ...}

Only a human sets `status: reviewed`, by editing the file after checking the question.
Options are shuffled in each attempt, so an explanation must never name a letter ("answer B").
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Question, QuestionStatus
from polish_exam_trainer.domain.quiz_rules import CURRENT_EVENTS

EXAM_CITIZENSHIP = "citizenship"
OPTIONS_PER_QUESTION = 4

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

# "ответ B", "вариант Г", "відповідь: В", "answer C": a letter means nothing once options are
# shuffled. Latin A-D and Cyrillic А-Г, as a separate word after one of these words.
OPTION_LETTER_REFERENCE = re.compile(
    # The word in any case, the letter only in capitals ("ответ в статье" is fine).
    r"\b(?i:ответ|вариант|відповідь|варіант|answer|option)\w*\s*[:\-–—]?\s*[«\"']?[A-DА-Г]\b"
)


class ContentError(Exception):
    """A question file is missing, broken or inconsistent."""


class LocalizedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: NonEmptyText
    options: list[NonEmptyText] = Field(
        min_length=OPTIONS_PER_QUESTION, max_length=OPTIONS_PER_QUESTION
    )
    explanation: NonEmptyText

    @model_validator(mode="after")
    def explanation_names_no_letter(self) -> "LocalizedQuestion":
        match = OPTION_LETTER_REFERENCE.search(self.explanation)
        if match:
            raise ValueError(
                f"explanation refers to an option letter ({match.group(0)!r}); options are "
                "shuffled, so name the answer itself"
            )
        return self


class QuestionData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")]
    exam: Literal["citizenship"] = "citizenship"
    section: Literal["history_geo_society", "current_events", "values"]
    status: Literal["draft", "reviewed", "archived"] = "draft"
    source_url: Annotated[str, StringConstraints(pattern=r"^https?://\S+$")]
    checked_at: date | None = None
    expires_at: date | None = None
    correct: int = Field(ge=0, le=OPTIONS_PER_QUESTION - 1)
    shuffle_options: bool = True
    ru: LocalizedQuestion
    uk: LocalizedQuestion

    @model_validator(mode="after")
    def current_events_have_dates(self) -> "QuestionData":
        if self.section == CURRENT_EVENTS and (self.checked_at is None or self.expires_at is None):
            raise ValueError("current_events questions need checked_at and expires_at")
        return self

    def localized_content(self) -> dict[str, Any]:
        return {"ru": self.ru.model_dump(), "uk": self.uk.model_dump()}


class QuestionFile(BaseModel):
    questions: list[QuestionData]


def load_questions(directories: Iterable[Path]) -> list[QuestionData]:
    """Read and validate every question file in the given folders."""
    questions: list[QuestionData] = []
    seen: dict[str, Path] = {}
    for directory in directories:
        if not directory.is_dir():
            raise ContentError(f"question folder not found: {directory}")
        for path in sorted(directory.rglob("*.yaml")):
            if "b1" in path.relative_to(directory).parts[:-1]:
                continue  # B1 trainer tasks: services/b1_content.py
            for question in _read_file(path):
                if question.code in seen:
                    raise ContentError(
                        f"duplicate question code {question.code}: {seen[question.code]} and {path}"
                    )
                seen[question.code] = path
                questions.append(question)
    return questions


def _read_file(path: Path) -> list[QuestionData]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return QuestionFile.model_validate(raw).questions
    except (yaml.YAMLError, ValidationError) as error:
        raise ContentError(f"{path}: {error}") from error


@dataclass(frozen=True)
class SyncReport:
    created: int
    updated: int


async def sync_questions(session: AsyncSession, questions: list[QuestionData]) -> SyncReport:
    """Insert new questions and update changed ones, matching by code.

    Questions that disappeared from the files are left as they are: past answers refer to them.
    """
    codes = [q.code for q in questions]
    result = await session.execute(select(Question).where(Question.code.in_(codes)))
    existing = {question.code: question for question in result.scalars()}

    created = updated = 0
    for data in questions:
        values = {
            "exam_type": data.exam,
            "section": data.section,
            "status": QuestionStatus(data.status),
            "correct_option": data.correct,
            "shuffle_options": data.shuffle_options,
            "content": data.localized_content(),
            "source_url": data.source_url,
            "checked_at": data.checked_at,
            "expires_at": data.expires_at,
        }
        question = existing.get(data.code)
        if question is None:
            session.add(Question(code=data.code, **values))
            created += 1
        elif any(getattr(question, field) != value for field, value in values.items()):
            for field, value in values.items():
                setattr(question, field, value)
            updated += 1

    await session.commit()
    return SyncReport(created=created, updated=updated)
