"""B1 trainer rules: sections, topics, repetition after 1, 3 and 7 days, the 50% threshold.

No database and no Telegram here, so every rule is easy to test.
"""

import re
from datetime import datetime, timedelta

READING = "reading"
GRAMMAR = "grammar"
SECTIONS = (READING, GRAMMAR)

# Topic codes a task may have. Names for users live in the locales: b1_topic_<code>.
TOPICS: dict[str, tuple[str, ...]] = {
    GRAMMAR: (
        "aspect",  # perfective and imperfective verbs
        "cases",  # noun and adjective endings
        "prepositions",
        "conjugation",  # present tense forms
        "past_tense",
        "future_tense",
        "conditional",
        "comparison",  # comparative and superlative
        "pronouns",
        "numerals",
        "conjunctions",  # bo, więc, żeby and other links between clauses
        "motion_verbs",  # iść / chodzić, jechać / jeździć
        "imperative",
        "passive",  # strona bierna: został zbudowany
        "participles",  # imiesłowy: jadąc, czytający
        "modal_verbs",  # musieć, móc, wolno, trzeba
    ),
    READING: (
        "main_idea",
        "detail",
        "vocabulary",
        "inference",  # what follows from the text
    ),
}

# A mistake comes back after 1 day; each right repetition moves it to the next interval;
# after the last one the task counts as learned. A new mistake starts again from 1 day.
REVIEW_INTERVALS = (timedelta(days=1), timedelta(days=3), timedelta(days=7))

# A typed word may differ from the right one only in case, spaces and punctuation around it.
_PUNCTUATION = " \t\n.,!?;:\"'«»„”“()…-–—"


def next_review(step: int | None, *, correct: bool, now: datetime) -> tuple[int, datetime] | None:
    """The next repetition (step, when) after an answer, or None if none is needed.

    `step` is the current repetition step, or None if the task is not being repeated.
    """
    if not correct:
        return 0, now + REVIEW_INTERVALS[0]
    if step is None:
        return None  # answered right the first time: nothing to repeat
    following = step + 1
    if following >= len(REVIEW_INTERVALS):
        return None  # learned
    return following, now + REVIEW_INTERVALS[following]


def part_passed(correct: int, total: int) -> bool:
    """The exam rule: at least 50% of a part, and exactly 50% passes."""
    return total > 0 and correct * 2 >= total


def normalize_word(text: str) -> str:
    """Case, spaces (also non-breaking) and punctuation around the word never matter."""
    return re.sub(r"\s+", " ", text.strip().strip(_PUNCTUATION).strip()).lower()


# Polish letters and the plain letters people type instead (ł does not decompose in Unicode).
_PLAIN_LETTERS = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")


def missing_polish_letters(typed: str, accepted: list[str]) -> bool:
    """True if the typed word is an accepted word without its Polish letters (czapke: czapkę).

    Such an answer is still wrong; the bot only explains why.
    """
    word = normalize_word(typed)
    if not word:
        return False
    for right in accepted:
        expected = normalize_word(right)
        if word != expected and word == expected.translate(_PLAIN_LETTERS):
            return True
    return False


def weak_topics(
    stats: dict[str, tuple[int, int]],
    *,
    min_answers: int = 3,
    below: float = 0.7,
    limit: int = 3,
) -> list[str]:
    """Topics with enough answers and less than 70% right, the weakest first.

    `stats` maps a topic to (right answers, all answers).
    """
    weak = [
        (correct / total, topic)
        for topic, (correct, total) in stats.items()
        if total >= min_answers and correct / total < below
    ]
    return [topic for _, topic in sorted(weak)[:limit]]
