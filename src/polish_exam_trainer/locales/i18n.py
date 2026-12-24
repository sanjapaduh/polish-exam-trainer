"""Bot texts in Russian and Ukrainian, stored as flat YAML files: key -> text."""

from pathlib import Path
from typing import Any

import yaml

SUPPORTED_LANGUAGES = ("ru", "uk")
DEFAULT_LANGUAGE = "ru"
LOCALES_DIR = Path(__file__).parent


class Translator:
    def __init__(self, locales_dir: Path = LOCALES_DIR) -> None:
        self._texts: dict[str, dict[str, str]] = {}
        for language in SUPPORTED_LANGUAGES:
            path = locales_dir / f"{language}.yaml"
            self._texts[language] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def t(self, language: str | None, key: str, **kwargs: Any) -> str:
        """Return the text for `key`; unknown languages fall back to the default one."""
        if language not in self._texts:
            language = DEFAULT_LANGUAGE
        text = self._texts[language][key]  # KeyError on a missing key is intended
        return text.format(**kwargs) if kwargs else text
