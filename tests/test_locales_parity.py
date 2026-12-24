"""Every bot text must exist in both languages with the same placeholders."""

from string import Formatter

import yaml

from polish_exam_trainer.locales.i18n import LOCALES_DIR, SUPPORTED_LANGUAGES

REQUIRED_KEYS = {
    "choose_language",
    "consent_request",
    "consent_accept_button",
    "consent_decline_button",
    "consent_declined",
    "welcome",
    "welcome_back",
}


def load(language: str) -> dict[str, str]:
    data = yaml.safe_load((LOCALES_DIR / f"{language}.yaml").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def placeholders(text: str) -> set[str]:
    return {field for _, field, _, _ in Formatter().parse(text) if field}


def test_all_languages_have_the_same_keys() -> None:
    keys = [set(load(language)) for language in SUPPORTED_LANGUAGES]

    assert all(k == keys[0] for k in keys)


def test_required_keys_exist() -> None:
    for language in SUPPORTED_LANGUAGES:
        assert REQUIRED_KEYS <= set(load(language)), language


def test_values_are_non_empty_strings() -> None:
    for language in SUPPORTED_LANGUAGES:
        for key, value in load(language).items():
            assert isinstance(value, str), (language, key)
            assert value.strip(), (language, key)


def test_placeholders_match_between_languages() -> None:
    base = load(SUPPORTED_LANGUAGES[0])
    for language in SUPPORTED_LANGUAGES[1:]:
        other = load(language)
        for key, text in base.items():
            assert placeholders(text) == placeholders(other[key]), (language, key)
