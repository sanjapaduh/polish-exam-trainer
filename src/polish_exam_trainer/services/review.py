"""Detailed review of the latest finished attempt: what was wrong and why."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import Answer, Attempt, Question, User
from polish_exam_trainer.services.quiz import localized


@dataclass(frozen=True)
class ReviewItem:
    position: int
    question_text: str
    selected_option_text: str | None  # None: no answer was given
    correct_option_text: str
    explanation: str
    source_url: str


@dataclass(frozen=True)
class DetailedReview:
    attempt_id: int
    items: list[ReviewItem]


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest_review(self, user: User, language: str) -> DetailedReview | None:
        result = await self._session.execute(
            select(Attempt)
            .where(Attempt.user_id == user.id, Attempt.finished_at.is_not(None))
            .order_by(Attempt.finished_at.desc(), Attempt.id.desc())
            .limit(1)
        )
        attempt = result.scalar_one_or_none()
        if attempt is None:
            return None

        rows = await self._session.execute(
            select(Answer, Question)
            .join(Question, Answer.question_id == Question.id)
            .where(Answer.attempt_id == attempt.id, Answer.is_correct.is_not(True))
            .order_by(Answer.position)
        )
        items = []
        for answer, question in rows.all():
            content = localized(question, language)
            options = content["options"]
            selected = (
                options[answer.selected_option] if answer.selected_option is not None else None
            )
            items.append(
                ReviewItem(
                    position=answer.position,
                    question_text=content["text"],
                    selected_option_text=selected,
                    correct_option_text=options[question.correct_option],
                    explanation=content["explanation"],
                    source_url=question.source_url,
                )
            )
        return DetailedReview(attempt_id=attempt.id, items=items)


def visible_items(
    review: DetailedReview, *, unlocked: bool, free_items: int
) -> tuple[list[ReviewItem], int]:
    """Items the user may see now, and how many stay hidden until a friend finishes the quiz."""
    if unlocked:
        return review.items, 0
    shown = review.items[:free_items]
    return shown, len(review.items) - len(shown)
