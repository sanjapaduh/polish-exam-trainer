from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.config import Settings
from polish_exam_trainer.db.models import Question, QuestionStatus
from polish_exam_trainer.domain.content_health import ContentWarning, QuestionInfo, content_warnings
from polish_exam_trainer.services.content import EXAM_CITIZENSHIP


class ContentHealthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def warnings(self, today: date) -> list[ContentWarning]:
        """Check only reviewed questions: drafts and archived ones never reach users."""
        result = await self._session.execute(
            select(Question.code, Question.section, Question.expires_at).where(
                Question.exam_type == EXAM_CITIZENSHIP,
                Question.status == QuestionStatus.REVIEWED,
            )
        )
        questions = [
            QuestionInfo(code, section, expires) for code, section, expires in result.all()
        ]
        return content_warnings(
            questions,
            self._settings.citizenship_quiz,
            today,
            notice_days=self._settings.question_expiry_notice_days,
            min_spare=self._settings.min_spare_questions,
        )
