from pathlib import Path

import pytest

from polish_exam_trainer.locales.i18n import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES, Translator


@pytest.fixture
def translator(tmp_path: Path) -> Translator:
    (tmp_path / "ru.yaml").write_text("hello: 'Привет, {name}!'\n", encoding="utf-8")
    (tmp_path / "uk.yaml").write_text("hello: 'Привіт, {name}!'\n", encoding="utf-8")
    return Translator(tmp_path)


def test_supported_languages() -> None:
    assert SUPPORTED_LANGUAGES == ("ru", "uk")
    assert DEFAULT_LANGUAGE == "ru"


def test_text_is_translated_and_formatted(translator: Translator) -> None:
    assert translator.t("ru", "hello", name="Ola") == "Привет, Ola!"
    assert translator.t("uk", "hello", name="Ola") == "Привіт, Ola!"


def test_unknown_language_falls_back_to_default(translator: Translator) -> None:
    assert translator.t("en", "hello", name="Ola") == "Привет, Ola!"
    assert translator.t(None, "hello", name="Ola") == "Привет, Ola!"


def test_missing_key_raises(translator: Translator) -> None:
    with pytest.raises(KeyError):
        translator.t("ru", "no_such_key")


def test_default_translator_loads_project_locales() -> None:
    translator = Translator()

    assert translator.t("ru", "welcome")
    assert translator.t("uk", "welcome")
