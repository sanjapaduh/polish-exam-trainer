"""B1 trainer rules: repetition after 1, 3 and 7 days, the 50% part threshold, typed answers."""

from datetime import UTC, datetime, timedelta

import pytest

from polish_exam_trainer.domain.b1_rules import (
    next_review,
    normalize_word,
    part_passed,
    weak_topics,
)

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


def test_a_mistake_comes_back_after_one_day() -> None:
    assert next_review(None, correct=False, now=NOW) == (0, NOW + timedelta(days=1))


def test_correct_repetitions_come_back_after_three_then_seven_days_then_stop() -> None:
    assert next_review(0, correct=True, now=NOW) == (1, NOW + timedelta(days=3))
    assert next_review(1, correct=True, now=NOW) == (2, NOW + timedelta(days=7))
    assert next_review(2, correct=True, now=NOW) is None  # learned


def test_a_mistake_during_repetition_starts_again_from_one_day() -> None:
    assert next_review(2, correct=False, now=NOW) == (0, NOW + timedelta(days=1))


def test_a_new_task_answered_correctly_needs_no_repetition() -> None:
    assert next_review(None, correct=True, now=NOW) is None


@pytest.mark.parametrize(
    ("correct", "total", "passed"),
    [(5, 10, True), (4, 10, False), (15, 30, True), (14, 30, False), (0, 0, False)],
)
def test_a_part_passes_from_exactly_fifty_percent(correct: int, total: int, passed: bool) -> None:
    assert part_passed(correct, total) is passed


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("  Czasu ", "czasu"),
        ("czasu.", "czasu"),
        ("«mieszka»", "mieszka"),
        ("nie   mam", "nie mam"),
        ("Łódź!", "łódź"),
    ],
)
def test_typed_words_ignore_case_spaces_and_punctuation(typed: str, expected: str) -> None:
    assert normalize_word(typed) == expected


def test_diacritics_still_matter() -> None:
    assert normalize_word("lodz") != normalize_word("łódź")


def test_weak_topics_need_three_answers_and_are_below_seventy_percent() -> None:
    stats = {
        "aspect": (1, 4),  # 25%
        "cases": (2, 3),  # 67%
        "prepositions": (0, 2),  # too few answers to judge
        "comparison": (7, 10),  # exactly 70%: not weak
        "conjugation": (1, 3),  # 33%
    }
    assert weak_topics(stats) == ["aspect", "conjugation", "cases"]


def test_at_most_three_weak_topics() -> None:
    stats = {f"t{n}": (0, 5) for n in range(5)}
    assert len(weak_topics(stats)) == 3
