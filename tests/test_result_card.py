from io import BytesIO

import pytest
from PIL import Image

from polish_exam_trainer.domain.quiz_rules import (
    CITIZENSHIP_RULES,
    CURRENT_EVENTS,
    HISTORY,
    VALUES,
    score_quiz,
)
from polish_exam_trainer.locales.i18n import SUPPORTED_LANGUAGES, Translator
from polish_exam_trainer.services.result_card import (
    CARD_SIZE,
    FONT_PATH,
    card_texts,
    render_result_card,
)

PASSED = score_quiz(CITIZENSHIP_RULES, {HISTORY: 22, CURRENT_EVENTS: 4, VALUES: 5})
FAILED = score_quiz(CITIZENSHIP_RULES, {HISTORY: 19, CURRENT_EVENTS: 2, VALUES: 4})


def test_card_size_is_1080_by_1350() -> None:
    assert CARD_SIZE == (1080, 1350)


def test_font_with_cyrillic_is_bundled() -> None:
    assert FONT_PATH.is_file()


@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_card_is_a_png_of_the_right_size(language: str) -> None:
    texts = card_texts(Translator(), language, PASSED, bot_username="polish_exam_bot")

    png = render_result_card(PASSED, texts)

    image = Image.open(BytesIO(png))
    assert image.format == "PNG"
    assert image.size == CARD_SIZE


def test_passed_and_failed_cards_differ() -> None:
    translator = Translator()
    passed = render_result_card(PASSED, card_texts(translator, "ru", PASSED, "polish_exam_bot"))
    failed = render_result_card(FAILED, card_texts(translator, "ru", FAILED, "polish_exam_bot"))

    assert passed != failed


def test_card_texts_have_verdict_disclaimer_and_bot_link() -> None:
    translator = Translator()

    passed = card_texts(translator, "ru", PASSED, "polish_exam_bot")
    failed = card_texts(translator, "ru", FAILED, "polish_exam_bot")

    assert passed.verdict != failed.verdict
    assert passed.disclaimer == translator.t("ru", "card_disclaimer")
    assert "@polish_exam_bot" in passed.call_to_action
    assert len(passed.section_titles) == len(CITIZENSHIP_RULES.sections)
