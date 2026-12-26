"""Gap answers: case and spaces never matter; no Polish letters is wrong, with a hint."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from polish_exam_trainer.db.models import B1Task, QuestionStatus
from polish_exam_trainer.domain.b1_rules import missing_polish_letters, normalize_word
from polish_exam_trainer.domain.start_payload import StartPayload
from polish_exam_trainer.locales.i18n import SUPPORTED_LANGUAGES, Translator
from polish_exam_trainer.services.onboarding import OnboardingService
from polish_exam_trainer.services.trainer import TrainerService
from tests.factories import make_settings

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("typed", ["Czapkę", "  czapkę  ", "CZAPKĘ", " czapkę ", "czapkę."])
def test_case_and_spaces_are_not_mistakes(typed: str) -> None:
    assert normalize_word(typed) == normalize_word("czapkę")


@pytest.mark.parametrize(
    ("typed", "right"),
    [
        ("czapke", "czapkę"),
        ("historia", "historią"),
        ("jablek", "jabłek"),
        ("Lodz", "łódź"),
        ("zolw", "żółw"),
        ("zrodlo", "źródło"),
        ("sciana", "ściana"),
        ("kon", "koń"),
        ("cma", "ćma"),
    ],
)
def test_a_word_without_polish_letters_is_detected(typed: str, right: str) -> None:
    assert normalize_word(typed) != normalize_word(right)
    assert missing_polish_letters(typed, [right])


@pytest.mark.parametrize(
    ("typed", "right"),
    [("czapkę", "czapkę"), ("czapka", "czapkę"), ("kot", "kotem"), ("", "czapkę")],
)
def test_other_answers_get_no_polish_letters_hint(typed: str, right: str) -> None:
    assert not missing_polish_letters(typed, [right])


def test_hint_text_exists_in_both_languages() -> None:
    translator = Translator()
    for language in SUPPORTED_LANGUAGES:
        text = translator.t(language, "b1_wrong_polish_letters")
        assert text and text != "b1_wrong_polish_letters"


async def _training_with_gap(session: AsyncSession) -> tuple[TrainerService, object, int]:
    user = await OnboardingService(session).accept_consent(
        7001, language="ru", payload=StartPayload()
    )
    session.add(
        B1Task(
            code="gap-pl-letters",
            section="grammar",
            kind="gap",
            topic="cases",
            status=QuestionStatus.REVIEWED,
            content={
                "passage": None,
                "prompt": "Muszę założyć ___ (czapka).",
                "options": None,
                "correct": None,
                "answers": ["czapkę"],
                "explanation": {"ru": "Biernik.", "uk": "Biernik."},
            },
        )
    )
    await session.commit()
    trainer = TrainerService(session, make_settings(trainer_enabled=True), clock=lambda: NOW)
    training = await trainer.start(user)
    return trainer, user, training.id


async def test_missing_polish_letters_is_wrong_and_explained(session: AsyncSession) -> None:
    trainer, user, training_id = await _training_with_gap(session)

    feedback = await trainer.answer(user, training_id, 0, text="Czapke", language="ru")  # type: ignore[arg-type]

    assert feedback.correct is False
    assert feedback.missing_polish_letters is True
    assert feedback.right_answer == "czapkę"


async def test_case_and_spaces_count_as_right(session: AsyncSession) -> None:
    trainer, user, training_id = await _training_with_gap(session)

    feedback = await trainer.answer(user, training_id, 0, text="  CZAPKĘ ", language="ru")  # type: ignore[arg-type]

    assert feedback.correct is True
    assert feedback.missing_polish_letters is False
