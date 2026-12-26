"""Tests that compare every language with English."""

from __future__ import annotations

import json
from pathlib import Path
from string import Formatter
from typing import Any

import pytest

FOLDER = Path(__file__).parent.parent.joinpath(
    "custom_components", "moving_intelligence_live", "translations"
)
LANGUAGES = sorted(path.stem for path in FOLDER.glob("*.json") if path.stem != "en")


def texts(language: str) -> dict[str, str]:
    """Return the texts of a language by their path, such as "entity.sensor"."""

    def flatten(value: Any, path: str) -> dict[str, str]:
        if not isinstance(value, dict):
            return {path: value}
        return {
            key: text
            for name, item in value.items()
            for key, text in flatten(item, f"{path}.{name}".lstrip(".")).items()
        }

    return flatten(json.loads((FOLDER / f"{language}.json").read_text("utf-8")), "")


def placeholders(text: str) -> list[str]:
    """Return the names between braces, such as "error"."""
    return sorted(name for _, name, _, _ in Formatter().parse(text) if name is not None)


def test_languages() -> None:
    """The languages of the README are there."""
    assert set(LANGUAGES) == {
        "da",
        "de",
        "es",
        "fi",
        "fr",
        "it",
        "nb",
        "nl",
        "pl",
        "pt",
        "sv",
    }


@pytest.mark.parametrize("language", LANGUAGES)
def test_same_as_english(language: str) -> None:
    """A language has the same texts and placeholders as English, and none is empty."""
    english = texts("en")
    translated = texts(language)
    assert translated.keys() == english.keys()
    assert not [key for key, text in translated.items() if not text.strip()]
    assert {key: placeholders(text) for key, text in translated.items()} == {
        key: placeholders(text) for key, text in english.items()
    }
