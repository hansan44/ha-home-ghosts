"""Texts of all languages: one file per language in static/lang. The page and the entities use the same files."""
from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path(__file__).parent / "static" / "lang"
LANGUAGES = tuple(sorted(p.stem for p in FOLDER.glob("*.json")))


def _read(language):
    return json.loads((FOLDER / f"{language}.json").read_text("utf-8"))["home_assistant"]


_ENGLISH = _read("en")
_TEXTS = {language: {**_ENGLISH, **_read(language)} for language in LANGUAGES}


def texts(language):
    """What is visible in Home Assistant itself; English if there is no translation."""
    return _TEXTS.get(language, _ENGLISH)
