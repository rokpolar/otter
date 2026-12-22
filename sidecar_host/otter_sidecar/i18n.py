"""User-facing text for the Windows/Ubuntu host and the Ubuntu app.

English source text is the key. Add a language by adding it to LANGUAGE_NAMES and putting its
translations in locales/<language>.json.
"""

import json
import locale
import os
import re
from collections.abc import Mapping
from pathlib import Path

LANGUAGE_NAMES = {
    "en": "English",
    "ko": "한국어",
    "ja": "日本語",
    "zh-Hans": "简体中文",
    "zh-Hant": "繁體中文",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "pt-BR": "Português (Brasil)",
    "ru": "Русский",
}
SUPPORTED_LANGUAGES = tuple(LANGUAGE_NAMES)

LOCALES = Path(__file__).with_name("locales")
TRADITIONAL_CHINESE = {"hant", "tw", "hk", "mo", "traditional"}
# Windows reports its own locale as "Korean_Korea" or "Chinese (Traditional)_Taiwan".
WINDOWS_NAMES = {
    "english": "en",
    "korean": "ko",
    "japanese": "ja",
    "chinese": "zh",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "portuguese": "pt",
    "russian": "ru",
}


def _load_catalog(language: str) -> dict[str, str]:
    try:
        return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        # A package built without the translations still has to share the screen, in English.
        return {}


CATALOGS: dict[str, dict[str, str]] = {
    language: _load_catalog(language) for language in SUPPORTED_LANGUAGES if language != "en"
}


def normalize_language(raw: str | None) -> str | None:
    """The supported language for a locale name such as zh_TW.UTF-8, or None."""
    primary, *rest = re.split(r"[-_ ()]+", re.split("[.@]", raw or "")[0].strip().lower())
    primary = WINDOWS_NAMES.get(primary, primary)
    if primary == "zh":
        # A script says more than a region: zh-Hans-HK is Simplified.
        traditional = "hans" not in rest and TRADITIONAL_CHINESE.intersection(rest)
        return "zh-Hant" if traditional else "zh-Hans"
    if primary == "pt":
        return "pt-BR"
    return primary if primary in LANGUAGE_NAMES else None


def detect_language(env: Mapping[str, str] | None = None) -> str:
    """OTTER_LANG (set by the Windows app), then the POSIX locale variables, then the OS locale."""
    env = os.environ if env is None else env
    names = [env.get(name, "") for name in ("OTTER_LANG", "LC_ALL", "LC_MESSAGES", "LANG")]
    names += env.get("LANGUAGE", "").split(":")
    for name in names:
        if language := normalize_language(name):
            return language
    if any(name and name.split(".")[0] not in ("C", "POSIX") for name in names):
        return "en"  # The user asked for a language Otter doesn't have.
    return normalize_language(locale.getlocale()[0]) or "en"


class MessageCatalog:
    """Active translation dictionary looked up by English source strings."""

    def __init__(self, language: str):
        self.set_language(language)

    def set_language(self, language: str | None) -> None:
        self.language = normalize_language(language) or "en"
        self._entries = CATALOGS.get(self.language, {})

    def translate(self, text: str) -> str:
        return self._entries.get(text, text)


_active_catalog = MessageCatalog(detect_language())


def set_language(language: str | None) -> None:
    _active_catalog.set_language(language)


def current_language() -> str:
    return _active_catalog.language


def _(text: str) -> str:
    return _active_catalog.translate(text)
