"""shuffle_options in question files, and explanations must not name an option letter."""

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.check_questions import main as check_questions
from polish_exam_trainer.db.models import Question
from polish_exam_trainer.services.content import ContentError, load_questions, sync_questions
from tests.test_content import SAMPLES, valid_question, write_dir


def with_explanation(text: str) -> dict[str, Any]:
    return valid_question(
        ru={"text": "Вопрос?", "options": ["а", "б", "в", "г"], "explanation": text}
    )


def test_shuffle_options_defaults_to_true(tmp_path: Path) -> None:
    [question] = load_questions([write_dir(tmp_path, [valid_question()])])

    assert question.shuffle_options is True


def test_shuffle_options_can_be_switched_off(tmp_path: Path) -> None:
    [question] = load_questions([write_dir(tmp_path, [valid_question(shuffle_options=False)])])

    assert question.shuffle_options is False


async def test_shuffle_options_is_synced_to_the_database(
    session: AsyncSession, tmp_path: Path
) -> None:
    questions = load_questions([write_dir(tmp_path, [valid_question(shuffle_options=False)])])

    await sync_questions(session, questions)

    stored = (await session.execute(select(Question))).scalar_one()
    assert stored.shuffle_options is False


@pytest.mark.parametrize(
    "explanation",
    [
        "Верный ответ B.",
        "Правильный ответ — Б, потому что так написано в статье 4.",
        "Правильна відповідь: В.",
        "Это вариант Г.",
        "Answer C is right.",
        "See option A.",
    ],
)
def test_explanation_naming_an_option_letter_is_rejected(tmp_path: Path, explanation: str) -> None:
    with pytest.raises(ContentError, match="option letter"):
        load_questions([write_dir(tmp_path, [with_explanation(explanation)])])


@pytest.mark.parametrize(
    "explanation",
    [
        "В 1997 году Конституцию приняли на референдуме.",
        "Ответ — Варшава.",
        "Верный вариант: Народу (статья 4).",
    ],
)
def test_normal_explanation_is_accepted(tmp_path: Path, explanation: str) -> None:
    assert load_questions([write_dir(tmp_path, [with_explanation(explanation)])])


def test_check_questions_fails_on_a_letter_in_the_explanation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_dir(tmp_path, [with_explanation("Верный ответ B.")], name="bad.yaml")

    assert check_questions([str(tmp_path)]) == 1
    assert "option letter" in capsys.readouterr().err


def test_check_questions_passes_on_the_samples() -> None:
    assert check_questions([str(SAMPLES)]) == 0
