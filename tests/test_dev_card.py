"""/dev_card: a result card with sample scores, only in development."""

import pytest
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy.ext.asyncio import async_sessionmaker

from polish_exam_trainer.bot.app import build_dispatcher
from polish_exam_trainer.domain.quiz_rules import (
    CITIZENSHIP_RULES,
    CURRENT_EVENTS,
    HISTORY,
    VALUES,
    sample_scores,
    score_quiz,
)
from polish_exam_trainer.locales.i18n import Translator
from polish_exam_trainer.services.result_card import card_texts
from tests.factories import make_settings


def commands(environment: str) -> set[str]:
    dispatcher = build_dispatcher(
        make_settings(environment=environment), MemoryStorage(), async_sessionmaker()
    )
    found: set[str] = set()
    for router in dispatcher.sub_routers:
        for handler in router.message.handlers:
            for handler_filter in handler.filters or []:
                if isinstance(handler_filter.callback, Command):
                    found |= {str(command) for command in handler_filter.callback.commands}
    return found


def test_dev_card_does_not_exist_in_production() -> None:
    found = commands("production")

    assert "dev_card" not in found
    assert "dev_quiz" not in found
    assert {"quiz", "review", "delete_me"} <= found


def test_dev_card_exists_in_development() -> None:
    assert {"dev_card", "dev_quiz"} <= commands("development")


@pytest.mark.parametrize(
    ("total", "expected"),
    [
        (0, (0, 0, 0)),
        (12, (8, 2, 2)),
        (24, (17, 4, 3)),
        (35, (25, 5, 5)),
    ],
)
def test_sample_scores_split_proportionally(total: int, expected: tuple[int, int, int]) -> None:
    scores = sample_scores(CITIZENSHIP_RULES, total)

    assert (scores[HISTORY], scores[CURRENT_EVENTS], scores[VALUES]) == expected
    assert sum(scores.values()) == total


@pytest.mark.parametrize("total", [-1, 36])
def test_sample_scores_out_of_range(total: int) -> None:
    with pytest.raises(ValueError):
        sample_scores(CITIZENSHIP_RULES, total)


@pytest.mark.parametrize(
    ("language", "title"),
    [
        ("ru", "Сдашь экзамен на гражданство Польши?"),
        ("uk", "Складеш іспит на громадянство Польщі?"),
    ],
)
def test_card_title(language: str, title: str) -> None:
    result = score_quiz(CITIZENSHIP_RULES, sample_scores(CITIZENSHIP_RULES, 24))

    texts = card_texts(Translator(), language, result, "polish_exam_bot")

    assert texts.title == title
    assert texts.disclaimer == Translator().t(language, "card_disclaimer")
