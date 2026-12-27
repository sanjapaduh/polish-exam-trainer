"""B1 trainer: short trainings, 5 free tasks, access, repetition of mistakes, progress.

A training holds up to 10 tasks: first the repetitions that are due, then tasks the user has
not seen, then others. Everything is in the database, so a restart loses nothing.
Who may train:
- TRAINER_ENABLED=false: only admins and users with access (a purchase or an admin /grant);
- TRAINER_ENABLED=true: everyone; without access only TRAINER_FREE_TASKS answers in total.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import and_, case, delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import (
    B1Answer,
    B1Review,
    B1Task,
    B1Training,
    Purchase,
    PurchaseStatus,
    QuestionStatus,
    TrainerGrant,
    User,
)
from polish_exam_trainer.db.repositories import UserRepository
from polish_exam_trainer.domain.b1_rules import (
    SECTIONS,
    missing_polish_letters,
    next_review,
    normalize_word,
    part_passed,
    weak_topics,
)
from polish_exam_trainer.domain.payment_rules import warsaw_start_of
from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE

Clock = Callable[[], datetime]


class TrainerClosedError(Exception):
    """TRAINER_ENABLED is off and the user has no access."""


class FreeLimitError(Exception):
    """The free tasks are used up and the user has no access."""


class NoTasksError(Exception):
    """No task the user may see (e.g. none reviewed yet)."""


class AnswerOutcome(StrEnum):
    ACCEPTED = "accepted"
    NOT_CURRENT = "not_current"  # answered already, finished, or the wrong kind of answer
    NOT_FOUND = "not_found"  # no such training for this user


@dataclass(frozen=True)
class TaskView:
    training_id: int
    position: int
    total: int
    section: str
    kind: str
    passage: str | None
    prompt: str
    options: list[str] | None
    is_draft: bool


@dataclass(frozen=True)
class Feedback:
    outcome: AnswerOutcome
    correct: bool = False
    right_answer: str = ""
    explanation: str = ""
    # A gap answer that is right except for the Polish letters (still wrong, but explained).
    missing_polish_letters: bool = False
    finished: bool = False
    training: B1Training | None = None


@dataclass(frozen=True)
class Progress:
    # section -> (right answers, all answers)
    sections: dict[str, tuple[int, int]] = field(default_factory=dict)
    weak_topics: list[str] = field(default_factory=list)
    due_reviews: int = 0

    def passed(self, section: str) -> bool:
        return part_passed(*self.sections.get(section, (0, 0)))

    @property
    def answered(self) -> int:
        return sum(total for _, total in self.sections.values())


class TrainerService:
    def __init__(self, session: AsyncSession, settings: Settings, *, clock: Clock = utcnow) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock

    @property
    def _dev(self) -> bool:
        return self._settings.environment == "development"

    # --- access -------------------------------------------------------------------------

    async def has_access(self, user: User) -> bool:
        if user.telegram_id in self._settings.admin_ids:
            return True
        now = self._clock()
        granted = exists().where(TrainerGrant.user_id == user.id, TrainerGrant.expires_at > now)
        conditions = [
            Purchase.user_id == user.id,
            Purchase.status == PurchaseStatus.PAID,
            Purchase.access_until >= now,
        ]
        presale_open = self._settings.trainer_enabled or now >= warsaw_start_of(
            self._settings.presale_start_date
        )
        if not presale_open:
            # A presale buys the trainer from PRESALE_START_DATE, not from the payment.
            conditions.append(Purchase.is_presale.is_(False))
        paid = exists().where(*conditions)
        return bool((await self._session.execute(select(granted | paid))).scalar())

    async def can_open(self, user: User) -> bool:
        return self._settings.trainer_enabled or await self.has_access(user)

    async def free_left(self, user: User) -> int | None:
        """Free answers left, or None if the user has access (no limit)."""
        if await self.has_access(user):
            return None
        answered = await self._count(select(func.count()).where(B1Answer.user_id == user.id))
        return max(0, self._settings.trainer_free_tasks - answered)

    async def grant(self, telegram_id: int, *, days: int, granted_by: int) -> datetime | None:
        """Give access for `days`; None if there is no such user."""
        user = await UserRepository(self._session).get_by_telegram_id(telegram_id)
        if user is None:
            return None
        now = self._clock()
        grant = await self._session.get(TrainerGrant, user.id)
        if grant is None:
            grant = TrainerGrant(user_id=user.id, granted_by=granted_by, granted_at=now)
            self._session.add(grant)
        grant.granted_by, grant.granted_at = granted_by, now
        grant.expires_at = now + timedelta(days=days)
        await self._session.commit()
        return grant.expires_at

    async def revoke(self, telegram_id: int) -> bool:
        user = await UserRepository(self._session).get_by_telegram_id(telegram_id)
        if user is None:
            return False
        result = await self._session.execute(
            delete(TrainerGrant).where(TrainerGrant.user_id == user.id)
        )
        await self._session.commit()
        return bool(getattr(result, "rowcount", 0))

    # --- trainings ----------------------------------------------------------------------

    async def active_training(self, user: User) -> B1Training | None:
        result = await self._session.execute(
            select(B1Training)
            .where(B1Training.user_id == user.id, B1Training.finished_at.is_(None))
            .order_by(B1Training.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def start(self, user: User, section: str | None = None) -> B1Training:
        if not await self.can_open(user):
            raise TrainerClosedError
        left = await self.free_left(user)
        if left == 0:
            raise FreeLimitError
        size = self._settings.trainer_training_size
        if left is not None:
            size = min(size, left)

        task_ids = await self._pick(user, section, size)
        if not task_ids:
            raise NoTasksError
        now = self._clock()
        old = await self.active_training(user)
        if old is not None:
            old.finished_at = now  # one training at a time
        training = B1Training(user_id=user.id, is_dev=self._dev, task_ids=task_ids, started_at=now)
        self._session.add(training)
        await self._session.commit()
        return training

    async def _pick(self, user: User, section: str | None, size: int) -> list[int]:
        statuses = [QuestionStatus.REVIEWED] + ([QuestionStatus.DRAFT] if self._dev else [])
        visible: list[ColumnElement[bool]] = [B1Task.status.in_(statuses)]
        if section is not None:
            visible.append(B1Task.section == section)

        due = await self._session.execute(
            select(B1Review.task_id)
            .join(B1Task, B1Task.id == B1Review.task_id)
            .where(B1Review.user_id == user.id, B1Review.due_at <= self._clock(), *visible)
            .order_by(B1Review.due_at)
            .limit(size)
        )
        picked = list(due.scalars())

        seen = select(B1Answer.task_id).where(B1Answer.user_id == user.id)
        unseen = await self._ids(and_(*visible, B1Task.id.not_in(seen)), exclude=picked)
        picked += random.sample(unseen, min(len(unseen), size - len(picked)))
        if len(picked) < size:
            others = await self._ids(and_(*visible), exclude=picked)
            picked += random.sample(others, min(len(others), size - len(picked)))
        return picked

    async def _ids(self, condition: Any, *, exclude: list[int]) -> list[int]:
        result = await self._session.execute(select(B1Task.id).where(condition))
        return [task_id for task_id in result.scalars() if task_id not in exclude]

    async def current_task(self, training: B1Training, language: str) -> TaskView | None:
        """The task waiting for an answer, or None if the training is over."""
        if training.finished_at is not None or training.position >= len(training.task_ids):
            return None
        task = await self._session.get(B1Task, training.task_ids[training.position])
        if task is None:  # cannot happen: tasks are never deleted
            return None
        return TaskView(
            training_id=training.id,
            position=training.position,
            total=len(training.task_ids),
            section=task.section,
            kind=task.kind,
            passage=task.content.get("passage"),
            prompt=task.content["prompt"],
            options=task.content.get("options"),
            is_draft=task.status != QuestionStatus.REVIEWED,
        )

    async def answer(
        self,
        user: User,
        training_id: int,
        position: int,
        *,
        option: int | None = None,
        text: str | None = None,
        language: str,
    ) -> Feedback:
        """Check one answer: a button (`option`) for choice tasks, a word (`text`) for gaps.

        The typed word is compared and forgotten: only right or wrong is stored.
        """
        training = await self._session.get(B1Training, training_id)
        if training is None or training.user_id != user.id:
            return Feedback(AnswerOutcome.NOT_FOUND)
        if training.finished_at is not None or position != training.position:
            return Feedback(AnswerOutcome.NOT_CURRENT, training=training)
        task = await self._session.get(B1Task, training.task_ids[position])
        if task is None:
            return Feedback(AnswerOutcome.NOT_FOUND)
        content = task.content

        no_polish_letters = False
        if task.kind == "choice":
            if option is None or not 0 <= option < len(content["options"]):
                return Feedback(AnswerOutcome.NOT_CURRENT, training=training)
            correct = option == content["correct"]
            right_answer = content["options"][content["correct"]]
        else:
            if text is None:
                return Feedback(AnswerOutcome.NOT_CURRENT, training=training)
            accepted = {normalize_word(word) for word in content["answers"]}
            correct = normalize_word(text) in accepted
            no_polish_letters = not correct and missing_polish_letters(text, content["answers"])
            right_answer = content["answers"][0]

        now = self._clock()
        self._session.add(
            B1Answer(
                user_id=user.id,
                training_id=training.id,
                task_id=task.id,
                position=position,
                is_correct=correct,
                answered_at=now,
            )
        )
        await self._update_review(user, task, correct=correct, now=now)
        training.position += 1
        training.correct_count += int(correct)
        finished = training.position >= len(training.task_ids)
        if finished:
            training.finished_at = now
        await self._session.commit()

        explanations = content["explanation"]
        return Feedback(
            AnswerOutcome.ACCEPTED,
            correct=correct,
            right_answer=right_answer,
            explanation=explanations.get(language) or explanations[DEFAULT_LANGUAGE],
            missing_polish_letters=no_polish_letters,
            finished=finished,
            training=training,
        )

    async def _update_review(
        self, user: User, task: B1Task, *, correct: bool, now: datetime
    ) -> None:
        review = await self._session.get(B1Review, (user.id, task.id))
        if review is not None and correct and review.due_at > now:
            return  # right, but this repetition is not due yet: keep the plan
        following = next_review(review.step if review else None, correct=correct, now=now)
        if following is None:
            if review is not None:
                await self._session.delete(review)  # learned
            return
        step, due_at = following
        if review is None:
            self._session.add(B1Review(user_id=user.id, task_id=task.id, step=step, due_at=due_at))
        else:
            review.step, review.due_at = step, due_at

    # --- progress -----------------------------------------------------------------------

    async def progress(self, user: User) -> Progress:
        right = func.sum(case((B1Answer.is_correct, 1), else_=0))
        answered = (
            select(B1Task.section, B1Task.topic, right, func.count())
            .join(B1Task, B1Task.id == B1Answer.task_id)
            .where(B1Answer.user_id == user.id)
            .group_by(B1Task.section, B1Task.topic)
        )
        sections = {section: (0, 0) for section in SECTIONS}
        topics: dict[str, tuple[int, int]] = {}
        for section, topic, correct, total in await self._session.execute(answered):
            done, all_ = sections.get(section, (0, 0))
            sections[section] = (done + int(correct or 0), all_ + int(total))
            topics[topic] = (int(correct or 0), int(total))
        due = await self._count(
            select(func.count()).where(
                B1Review.user_id == user.id, B1Review.due_at <= self._clock()
            )
        )
        return Progress(sections=sections, weak_topics=weak_topics(topics), due_reviews=due)

    async def _count(self, query: Any) -> int:
        return int((await self._session.execute(query)).scalar_one())
