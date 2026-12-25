"""B1 task files (YAML) -> validated data -> rows in the `b1_tasks` table.

Files live in a `b1` folder: `content/b1/` (10 draft samples in git) and `<QUESTIONS_DIR>/b1/`
(the full base, outside git). The citizenship quiz skips `b1` folders. Format:

    tasks:
      - code: gram-0001
        section: grammar                 # grammar | reading
        kind: choice                     # choice (buttons) | gap (the user types one word)
        topic: aspect                    # a code from domain/b1_rules.py TOPICS
        status: draft                    # draft | reviewed | archived; default draft
        passage: |                       # optional: a text to read (reading tasks)
          ...
        prompt: "Wczoraj ___ list."      # Polish; a gap task has exactly one ___
        options: [napisałem, pisałem]    # choice: 2-4 different options
        correct: 0                       # choice: index of the right option
        answers: [czasu]                 # gap: accepted words (case and punctuation ignored)
        explanation:                     # shown after every answer
          ru: ...
          uk: ...

Only a person sets `status: reviewed`, after a Polish teacher has checked the task.
Tasks are our own: never copied from official exams, textbooks or websites.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import B1Task, QuestionStatus
from polish_exam_trainer.domain.b1_rules import TOPICS, normalize_word

B1_FOLDER = "b1"
GAP = "___"

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TaskError(Exception):
    """A task file is missing, broken or inconsistent."""


class Explanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ru: NonEmptyText
    uk: NonEmptyText


class TaskData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")]
    section: Literal["reading", "grammar"]
    kind: Literal["choice", "gap"]
    topic: str
    status: Literal["draft", "reviewed", "archived"] = "draft"
    passage: NonEmptyText | None = None
    prompt: NonEmptyText
    options: list[NonEmptyText] | None = None
    correct: int | None = None
    answers: list[NonEmptyText] | None = None
    explanation: Explanation

    @model_validator(mode="after")
    def consistent(self) -> "TaskData":
        if self.topic not in TOPICS[self.section]:
            other = [s for s, topics in TOPICS.items() if self.topic in topics]
            if other:
                raise ValueError(f"topic {self.topic} is not a {self.section} topic")
            raise ValueError(f"unknown topic {self.topic}; see TOPICS in domain/b1_rules.py")
        if self.kind == "choice":
            self._check_choice()
        else:
            self._check_gap()
        return self

    def _check_choice(self) -> None:
        if self.options is None or not 2 <= len(self.options) <= 4:
            raise ValueError("choice tasks need 2-4 options")
        if self.correct is None or not 0 <= self.correct < len(self.options):
            raise ValueError("correct must be the index of one of the options")
        if len({normalize_word(o) for o in self.options}) != len(self.options):
            raise ValueError("the same option twice: there must be exactly one right answer")
        if self.answers is not None:
            raise ValueError("choice tasks have no answers; use options and correct")

    def _check_gap(self) -> None:
        if self.options is not None or self.correct is not None:
            raise ValueError("gap tasks have no options and no correct; use answers")
        if not self.answers:
            raise ValueError("gap tasks need answers (accepted words)")
        if self.prompt.count(GAP) != 1:
            raise ValueError(f"a gap prompt needs exactly one {GAP}")

    def content(self) -> dict[str, Any]:
        return {
            "passage": self.passage,
            "prompt": self.prompt,
            "options": self.options,
            "correct": self.correct,
            "answers": self.answers,
            "explanation": self.explanation.model_dump(),
        }

    def fingerprint(self) -> str:
        """Same text and question = the same task, whatever the code."""
        return f"{normalize_word(self.passage or '')}|{normalize_word(self.prompt)}"


class TaskFile(BaseModel):
    tasks: list[TaskData]


def b1_folders(*roots: Path | None) -> list[Path]:
    """The `b1` folders of the given roots that exist."""
    return [root / B1_FOLDER for root in roots if root is not None and (root / B1_FOLDER).is_dir()]


def load_tasks(directories: Iterable[Path]) -> list[TaskData]:
    """Read and validate every task file; refuse repeated codes and repeated tasks."""
    tasks: list[TaskData] = []
    codes: dict[str, Path] = {}
    fingerprints: dict[str, str] = {}
    for directory in directories:
        if not directory.is_dir():
            raise TaskError(f"task folder not found: {directory}")
        for path in sorted(directory.rglob("*.yaml")):
            for task in _read_file(path):
                if task.code in codes:
                    raise TaskError(
                        f"duplicate task code {task.code}: {codes[task.code]} and {path}"
                    )
                same = fingerprints.get(task.fingerprint())
                if same is not None:
                    raise TaskError(f"{path}: {task.code} is the same task as {same}")
                codes[task.code] = path
                fingerprints[task.fingerprint()] = task.code
                tasks.append(task)
    return tasks


def _read_file(path: Path) -> list[TaskData]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return TaskFile.model_validate(raw).tasks
    except (yaml.YAMLError, ValidationError) as error:
        raise TaskError(f"{path}: {error}") from error


@dataclass(frozen=True)
class SyncReport:
    created: int
    updated: int


async def sync_tasks(session: AsyncSession, tasks: list[TaskData]) -> SyncReport:
    """Insert new tasks and update changed ones by code. Removed tasks stay (answers refer)."""
    codes = [t.code for t in tasks]
    result = await session.execute(select(B1Task).where(B1Task.code.in_(codes)))
    existing = {task.code: task for task in result.scalars()}

    created = updated = 0
    for data in tasks:
        values = {
            "section": data.section,
            "kind": data.kind,
            "topic": data.topic,
            "status": QuestionStatus(data.status),
            "content": data.content(),
        }
        task = existing.get(data.code)
        if task is None:
            session.add(B1Task(code=data.code, **values))
            created += 1
        elif any(getattr(task, field) != value for field, value in values.items()):
            for field, value in values.items():
                setattr(task, field, value)
            updated += 1
    await session.commit()
    return SyncReport(created=created, updated=updated)
