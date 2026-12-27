"""Citizenship quiz: start, answer, resume after a pause, finish on time out, result.

Timer rules: the attempt has a fixed deadline (start + time limit). A pause does not stop
it. Time is checked on every user action; once the deadline has passed, the attempt is
finished and questions without an answer count as wrong.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.base import utcnow
from polish_exam_trainer.db.models import Answer, Attempt, Question, QuestionStatus, User
from polish_exam_trainer.db.repositories import EventRepository
from polish_exam_trainer.domain.quiz_rules import QuizResult, QuizRules, score_quiz
from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE
from polish_exam_trainer.services.content import EXAM_CITIZENSHIP, OPTIONS_PER_QUESTION
from polish_exam_trainer.services.referrals import ReferralService

Clock = Callable[[], datetime]


class NotEnoughQuestionsError(Exception):
    def __init__(self, section: str, needed: int, available: int) -> None:
        super().__init__(f"{section}: need {needed} questions, have {available}")
        self.section = section


class DevQuizDisabledError(Exception):
    """The short draft quiz exists only with ENVIRONMENT=development."""


class AnswerOutcome(StrEnum):
    ACCEPTED = "accepted"
    ALREADY_ANSWERED = "already_answered"
    TIME_IS_UP = "time_is_up"
    ATTEMPT_FINISHED = "attempt_finished"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class AnswerReply:
    outcome: AnswerOutcome
    attempt: Attempt | None


@dataclass(frozen=True)
class QuestionView:
    answer_id: int
    position: int
    total: int
    section: str
    text: str
    options: tuple[str, ...]
    is_draft: bool
    remaining: timedelta


@dataclass(frozen=True)
class Mistake:
    position: int
    question_text: str
    selected_option_text: str | None  # None: no answer was given


@dataclass(frozen=True)
class AttemptResult:
    result: QuizResult
    mistakes: list[Mistake]
    timed_out: bool
    is_dev: bool


def localized(question: Question, language: str) -> dict[str, Any]:
    content: dict[str, Any] = question.content.get(language) or question.content[DEFAULT_LANGUAGE]
    return content


def shown_order(answer: Answer) -> list[int]:
    """Original option numbers in the order shown. Old rows without an order keep the original."""
    return list(answer.option_order) if answer.option_order else list(range(OPTIONS_PER_QUESTION))


class QuizService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        clock: Clock = utcnow,
        rng: random.Random | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._rng = rng or random.SystemRandom()
        self._events = EventRepository(session)
        self._referrals = ReferralService(session, settings, clock=clock)
        # Inviters credited by attempts finished through this service; the bot notifies them.
        self.credited_inviters: list[User] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    def now(self) -> datetime:
        return self._clock()

    # --- starting and resuming ---------------------------------------------------

    async def get_active_attempt(self, user: User) -> Attempt | None:
        """The unfinished attempt of the user, or None. Finishes it if time is up."""
        result = await self._session.execute(
            select(Attempt)
            .where(Attempt.user_id == user.id, Attempt.finished_at.is_(None))
            .order_by(Attempt.started_at.desc())
            .limit(1)
        )
        attempt = result.scalar_one_or_none()
        if attempt is None or await self._finish_if_expired(attempt):
            return None
        return attempt

    async def start_attempt(self, user: User, *, dev: bool = False) -> Attempt:
        """Start a new attempt, or return the unfinished one so the user can continue it."""
        if dev and self._settings.environment != "development":
            raise DevQuizDisabledError

        active = await self.get_active_attempt(user)
        if active is not None:
            if active.is_dev == dev:
                return active
            await self._finish(active)  # switching between dev and regular abandons the other

        rules = self._rules(dev)
        questions = await self._pick_questions(rules, dev=dev)

        now = self._clock()
        attempt = Attempt(
            user_id=user.id,
            exam_type=EXAM_CITIZENSHIP,
            is_dev=dev,
            started_at=now,
            deadline_at=now + rules.time_limit,
        )
        self._session.add(attempt)
        await self._session.flush()
        self._session.add_all(
            Answer(
                attempt_id=attempt.id,
                question_id=question.id,
                position=position,
                option_order=self._option_order(question),
            )
            for position, question in enumerate(questions, start=1)
        )
        if not dev:
            await self._events.add("quiz_started", user_id=user.id, source=user.source)
        await self._session.commit()
        return attempt

    async def _pick_questions(self, rules: QuizRules, *, dev: bool) -> list[Question]:
        """Random questions for every section, in section order. Raises if any section is short."""
        drafts = dev or (
            self._settings.dev_drafts_in_quiz and self._settings.environment == "development"
        )
        statuses = (
            [QuestionStatus.REVIEWED, QuestionStatus.DRAFT] if drafts else [QuestionStatus.REVIEWED]
        )
        today = self._clock().date()
        picked: list[Question] = []
        for rule in rules.sections:
            result = await self._session.execute(
                select(Question)
                .where(
                    Question.exam_type == EXAM_CITIZENSHIP,
                    Question.section == rule.section,
                    Question.status.in_(statuses),
                    or_(Question.expires_at.is_(None), Question.expires_at >= today),
                )
                .order_by(Question.id)
            )
            pool = list(result.scalars())
            if len(pool) < rule.questions:
                raise NotEnoughQuestionsError(rule.section, rule.questions, len(pool))
            picked.extend(self._rng.sample(pool, rule.questions))
        return picked

    # --- answering -----------------------------------------------------------------

    async def next_question(self, attempt: Attempt, language: str) -> QuestionView | None:
        """The first unanswered question, or None when the attempt is over."""
        if attempt.finished_at is not None or await self._finish_if_expired(attempt):
            return None

        result = await self._session.execute(
            select(Answer, Question)
            .join(Question, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id, Answer.selected_option.is_(None))
            .order_by(Answer.position)
            .limit(1)
        )
        row = result.first()
        if row is None:
            await self._finish(attempt)
            return None

        answer, question = row
        content = localized(question, language)
        return QuestionView(
            answer_id=answer.id,
            position=answer.position,
            total=await self._count_answers(attempt),
            section=question.section,
            text=content["text"],
            options=tuple(content["options"][i] for i in shown_order(answer)),
            is_draft=attempt.is_dev or question.status != QuestionStatus.REVIEWED,
            remaining=attempt.deadline_at - self._clock(),
        )

    async def answer(self, user: User, answer_id: int, option: int) -> AnswerReply:
        if not 0 <= option < OPTIONS_PER_QUESTION:
            raise ValueError(f"option must be 0..{OPTIONS_PER_QUESTION - 1}, got {option}")

        result = await self._session.execute(
            select(Answer, Attempt)
            .join(Attempt, Answer.attempt_id == Attempt.id)
            .where(Answer.id == answer_id, Attempt.user_id == user.id)
        )
        row = result.first()
        if row is None:
            return AnswerReply(AnswerOutcome.NOT_FOUND, None)
        answer, attempt = row

        if attempt.finished_at is not None:
            return AnswerReply(AnswerOutcome.ATTEMPT_FINISHED, attempt)
        if await self._finish_if_expired(attempt):
            return AnswerReply(AnswerOutcome.TIME_IS_UP, attempt)
        if answer.selected_option is not None:
            return AnswerReply(AnswerOutcome.ALREADY_ANSWERED, attempt)

        question = await self._session.get_one(Question, answer.question_id)
        original = shown_order(answer)[option]  # the button pressed -> the original option
        answer.selected_option = original
        answer.is_correct = original == question.correct_option
        answer.answered_at = self._clock()
        await self._session.flush()

        if await self._count_answers(attempt, unanswered_only=True) == 0:
            await self._finish(attempt)
        else:
            await self._session.commit()
        return AnswerReply(AnswerOutcome.ACCEPTED, attempt)

    # --- finishing and results ------------------------------------------------------

    async def get_result(self, attempt: Attempt, language: str) -> AttemptResult:
        if attempt.finished_at is None and not await self._finish_if_expired(attempt):
            raise ValueError("the attempt is not finished yet")

        result = await self._session.execute(
            select(Answer, Question)
            .join(Question, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id)
            .order_by(Answer.position)
        )
        rows = result.all()

        mistakes = []
        for answer, question in rows:
            if answer.is_correct:
                continue
            content = localized(question, language)
            selected = None
            if answer.selected_option is not None:
                selected = content["options"][answer.selected_option]
            mistakes.append(
                Mistake(
                    position=answer.position,
                    question_text=content["text"],
                    selected_option_text=selected,
                )
            )

        return AttemptResult(
            result=score_quiz(self._rules(attempt.is_dev), attempt.section_scores or {}),
            mistakes=mistakes,
            timed_out=any(answer.selected_option is None for answer, _ in rows),
            is_dev=attempt.is_dev,
        )

    async def _finish_if_expired(self, attempt: Attempt) -> bool:
        if self._clock() < attempt.deadline_at:
            return False
        await self._finish(attempt, finished_at=attempt.deadline_at)
        return True

    async def _finish(self, attempt: Attempt, *, finished_at: datetime | None = None) -> None:
        result = await self._session.execute(
            select(Question.section, func.count())
            .join(Answer, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id, Answer.is_correct.is_(True))
            .group_by(Question.section)
        )
        scores = {section: int(count) for section, count in result.all()}
        quiz_result = score_quiz(self._rules(attempt.is_dev), scores)

        attempt.section_scores = scores
        attempt.passed = quiz_result.passed
        attempt.finished_at = finished_at or self._clock()
        user = await self._session.get_one(User, attempt.user_id)
        # Every question answered: finished. Closed by the timer with gaps: expired.
        completed = await self._count_answers(attempt, unanswered_only=True) == 0
        if not attempt.is_dev:
            event = "quiz_finished" if completed else "quiz_expired"
            await self._events.add(event, user_id=user.id, source=user.source)
        inviter = await self._referrals.credit_invite(user, attempt, completed=completed)
        if inviter is not None:
            self.credited_inviters.append(inviter)
        await self._session.commit()

    async def _count_answers(self, attempt: Attempt, *, unanswered_only: bool = False) -> int:
        query = select(func.count()).where(Answer.attempt_id == attempt.id)
        if unanswered_only:
            query = query.where(Answer.selected_option.is_(None))
        return int((await self._session.execute(query)).scalar_one())

    def _option_order(self, question: Question) -> list[int]:
        order = list(range(OPTIONS_PER_QUESTION))
        if question.shuffle_options:
            self._rng.shuffle(order)
        return order

    def _rules(self, dev: bool) -> QuizRules:
        return self._settings.dev_quiz if dev else self._settings.citizenship_quiz
