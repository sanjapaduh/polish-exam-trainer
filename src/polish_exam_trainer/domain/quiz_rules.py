"""Rules of the citizenship quiz: sections, question counts, pass thresholds, time limit.

The values come from a draft law and may change, so they live in configuration
(see `Settings.citizenship_quiz`). The code only knows how to apply them.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta

from pydantic import BaseModel, ConfigDict, PositiveInt, model_validator

HISTORY = "history_geo_society"
CURRENT_EVENTS = "current_events"
VALUES = "values"
SECTIONS = (HISTORY, CURRENT_EVENTS, VALUES)


class SectionRule(BaseModel):
    model_config = ConfigDict(frozen=True)

    section: str
    questions: PositiveInt
    pass_threshold: PositiveInt

    @model_validator(mode="after")
    def threshold_fits(self) -> "SectionRule":
        if self.pass_threshold > self.questions:
            raise ValueError("pass_threshold cannot be greater than the number of questions")
        return self


class QuizRules(BaseModel):
    model_config = ConfigDict(frozen=True)

    time_limit_minutes: PositiveInt
    sections: tuple[SectionRule, ...]

    @property
    def time_limit(self) -> timedelta:
        return timedelta(minutes=self.time_limit_minutes)

    @property
    def total_questions(self) -> int:
        return sum(rule.questions for rule in self.sections)


CITIZENSHIP_RULES = QuizRules(
    time_limit_minutes=50,
    sections=(
        SectionRule(section=HISTORY, questions=25, pass_threshold=20),
        SectionRule(section=CURRENT_EVENTS, questions=5, pass_threshold=4),
        SectionRule(section=VALUES, questions=5, pass_threshold=4),
    ),
)

# A short quiz for development, built from draft questions.
DEV_RULES = QuizRules(
    time_limit_minutes=10,
    sections=(
        SectionRule(section=HISTORY, questions=4, pass_threshold=3),
        SectionRule(section=CURRENT_EVENTS, questions=1, pass_threshold=1),
        SectionRule(section=VALUES, questions=1, pass_threshold=1),
    ),
)


@dataclass(frozen=True)
class SectionResult:
    section: str
    correct: int
    total: int
    pass_threshold: int

    @property
    def passed(self) -> bool:
        return self.correct >= self.pass_threshold


@dataclass(frozen=True)
class QuizResult:
    sections: tuple[SectionResult, ...]

    @property
    def passed(self) -> bool:
        """The quiz is passed only if every section is passed on its own."""
        return all(section.passed for section in self.sections)


def score_quiz(rules: QuizRules, correct_by_section: Mapping[str, int]) -> QuizResult:
    results = []
    for rule in rules.sections:
        correct = correct_by_section.get(rule.section, 0)
        if not 0 <= correct <= rule.questions:
            raise ValueError(f"{rule.section}: {correct} correct out of {rule.questions}")
        results.append(
            SectionResult(
                section=rule.section,
                correct=correct,
                total=rule.questions,
                pass_threshold=rule.pass_threshold,
            )
        )
    return QuizResult(sections=tuple(results))


def sample_scores(rules: QuizRules, total: int) -> dict[str, int]:
    """Split a total score across sections in proportion to their size (largest remainder).

    Used for sample result cards in development, e.g. 24 of 35 -> 17/4/3.
    """
    if not 0 <= total <= rules.total_questions:
        raise ValueError(f"total must be 0..{rules.total_questions}, got {total}")
    exact = [total * rule.questions / rules.total_questions for rule in rules.sections]
    scores = [int(share) for share in exact]
    by_remainder = sorted(range(len(exact)), key=lambda i: exact[i] - scores[i], reverse=True)
    for i in by_remainder[: total - sum(scores)]:
        scores[i] += 1
    return {rule.section: score for rule, score in zip(rules.sections, scores, strict=True)}
