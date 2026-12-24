from datetime import timedelta

import pytest
from pydantic import ValidationError

from polish_exam_trainer.config import Settings
from polish_exam_trainer.domain.quiz_rules import (
    CITIZENSHIP_RULES,
    CURRENT_EVENTS,
    DEV_RULES,
    HISTORY,
    VALUES,
    SectionRule,
    score_quiz,
)
from tests.factories import make_settings

ALL_CORRECT = {HISTORY: 25, CURRENT_EVENTS: 5, VALUES: 5}


def test_default_citizenship_rules() -> None:
    assert CITIZENSHIP_RULES.time_limit == timedelta(minutes=50)
    assert [(s.section, s.questions, s.pass_threshold) for s in CITIZENSHIP_RULES.sections] == [
        (HISTORY, 25, 20),
        (CURRENT_EVENTS, 5, 4),
        (VALUES, 5, 4),
    ]
    assert CITIZENSHIP_RULES.total_questions == 35


def test_settings_use_citizenship_rules_by_default() -> None:
    assert make_settings().citizenship_quiz == CITIZENSHIP_RULES


def test_rules_can_be_changed_in_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv(
        "CITIZENSHIP_QUIZ",
        '{"time_limit_minutes": 60, "sections": '
        '[{"section": "history_geo_society", "questions": 30, "pass_threshold": 24}]}',
    )

    rules = Settings(_env_file=None).citizenship_quiz

    assert rules.time_limit == timedelta(minutes=60)
    assert rules.total_questions == 30


@pytest.mark.parametrize(("correct", "passed"), [(0, False), (19, False), (20, True), (25, True)])
def test_history_section_needs_20_of_25(correct: int, passed: bool) -> None:
    result = score_quiz(CITIZENSHIP_RULES, {**ALL_CORRECT, HISTORY: correct})

    history = result.sections[0]
    assert (history.section, history.correct, history.total) == (HISTORY, correct, 25)
    assert history.passed is passed
    assert result.passed is passed


@pytest.mark.parametrize("section", [CURRENT_EVENTS, VALUES])
@pytest.mark.parametrize(("correct", "passed"), [(3, False), (4, True), (5, True)])
def test_small_sections_need_4_of_5(section: str, correct: int, passed: bool) -> None:
    result = score_quiz(CITIZENSHIP_RULES, {**ALL_CORRECT, section: correct})

    section_result = next(s for s in result.sections if s.section == section)
    assert section_result.passed is passed
    assert result.passed is passed


def test_every_section_must_be_passed_separately() -> None:
    result = score_quiz(CITIZENSHIP_RULES, {HISTORY: 25, CURRENT_EVENTS: 5, VALUES: 3})

    assert [s.passed for s in result.sections] == [True, True, False]
    assert result.passed is False


def test_missing_section_counts_as_zero() -> None:
    result = score_quiz(CITIZENSHIP_RULES, {})

    assert [s.correct for s in result.sections] == [0, 0, 0]
    assert result.passed is False


def test_correct_count_cannot_exceed_section_size() -> None:
    with pytest.raises(ValueError):
        score_quiz(CITIZENSHIP_RULES, {**ALL_CORRECT, HISTORY: 26})


def test_threshold_cannot_exceed_question_count() -> None:
    with pytest.raises(ValidationError):
        SectionRule(section=VALUES, questions=5, pass_threshold=6)


def test_dev_rules_are_shorter() -> None:
    assert DEV_RULES.total_questions < CITIZENSHIP_RULES.total_questions
    assert make_settings().dev_quiz == DEV_RULES
