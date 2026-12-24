"""Find problems in the reviewed question pool before users hit them."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from polish_exam_trainer.domain.quiz_rules import QuizRules


@dataclass(frozen=True)
class QuestionInfo:
    code: str
    section: str
    expires_at: date | None


@dataclass(frozen=True)
class ContentWarning:
    kind: Literal["expiring", "low_spare"]
    section: str
    code: str | None = None
    expires_at: date | None = None
    available: int | None = None
    needed: int | None = None


def content_warnings(
    questions: list[QuestionInfo],
    rules: QuizRules,
    today: date,
    *,
    notice_days: int,
    min_spare: int,
) -> list[ContentWarning]:
    """Warnings for reviewed questions.

    - "expiring": still valid today, but expires within `notice_days` days.
    - "low_spare": usable questions minus the number one attempt needs is below `min_spare`.
      Expired questions are not usable, so they do not count.
    """
    usable = [q for q in questions if q.expires_at is None or q.expires_at >= today]
    warnings = [
        ContentWarning("expiring", q.section, code=q.code, expires_at=q.expires_at)
        for q in sorted(usable, key=lambda q: (q.expires_at or date.max, q.code))
        if q.expires_at is not None and q.expires_at <= today + timedelta(days=notice_days)
    ]

    available = Counter(q.section for q in usable)
    for rule in rules.sections:
        if available[rule.section] - rule.questions < min_spare:
            warnings.append(
                ContentWarning(
                    "low_spare",
                    rule.section,
                    available=available[rule.section],
                    needed=rule.questions,
                )
            )
    return warnings
