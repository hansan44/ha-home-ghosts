"""Every language has all texts, with the same placeholders, and every text used by the page exists."""
import json
import re
import sys
import unittest
from pathlib import Path

APP = Path(__file__).parent.parent / "home_ghosts" / "app"
sys.path.insert(0, str(APP))
from model import CHOICES, ROOM_TYPES, normalize  # noqa: E402
from texts import LANGUAGES, texts  # noqa: E402


def flat(data, prefix=""):
    for key, value in data.items():
        if isinstance(value, dict):
            yield from flat(value, f"{prefix}{key}.")
        else:
            yield prefix + key, value


def no_duplicates(pairs):
    assert len({k for k, _ in pairs}) == len(pairs), "key twice"
    return dict(pairs)


ALL = {language: dict(flat(json.loads((APP / "static" / "lang" / f"{language}.json").read_text("utf-8"), object_pairs_hook=no_duplicates))) for language in LANGUAGES}


class TextTest(unittest.TestCase):
    def test_languages_are_complete(self):
        self.assertLessEqual({"de", "en", "es", "fr", "it", "nl"}, set(LANGUAGES))
        slots = lambda text: sorted(re.findall(r"\{\w*\}", text))
        for language, own in ALL.items():
            self.assertEqual(set(own), set(ALL["en"]), language)
            for key, text in own.items():
                self.assertTrue(isinstance(text, str) and text.strip(), (language, key))
                self.assertEqual(slots(text), slots(ALL["en"][key]), (language, key))
                if language != "en" and len(text) > 40:
                    self.assertNotEqual(text, ALL["en"][key], (language, key))

    def test_page_finds_its_texts(self):
        source = "\n".join(p.read_text("utf-8") for p in (APP / "static").glob("*.js"))
        used = set(re.findall(r'\bt\("(\w[\w-]*)"\s*[,)]', source)) | set(re.findall(r'data-t="(\w+)"', (APP / "static" / "index.html").read_text("utf-8")))
        self.assertGreater(len(used), 150)
        self.assertEqual(used - set(ALL["en"]), set())
        self.assertEqual({f"types.{t}" for t in ROOM_TYPES} - set(ALL["en"]), set())

    def test_choice_and_fallback(self):
        self.assertEqual(texts("xx"), texts("en"))
        self.assertEqual(CHOICES["language"], ("auto", *LANGUAGES))
        for given, result in (("fr", "fr"), ("xx", "auto"), (["fr"], "auto"), (None, "auto")):
            self.assertEqual(normalize({"settings": {"language": given}})["settings"]["language"], result)


if __name__ == "__main__":
    unittest.main()
