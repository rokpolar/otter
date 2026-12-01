import ast
import re
import string
import unittest
from pathlib import Path

from otter_sidecar import i18n
from otter_sidecar import protocol as p
from otter_sidecar.model import TITLES

ROOT = Path(__file__).resolve().parents[2]
SOURCES = sorted((ROOT / "sidecar_host/otter_sidecar").glob("*.py")) + sorted(
    (ROOT / "linux/otter").rglob("*.py")
)
HANGUL = re.compile("[가-힣]")


def translated_keys(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_":
            # model.TITLES values are the only keys passed indirectly; the test adds them.
            if isinstance(node.args[0], ast.Constant):
                yield node.args[0].value


def placeholders(text):
    return {name for _literal, name, _spec, _conv in string.Formatter().parse(text) if name}


class TranslationTests(unittest.TestCase):
    def test_no_korean_text_outside_the_catalog(self):
        for path in SOURCES:
            if path.name == "i18n.py":
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                self.assertIsNone(HANGUL.search(line), f"{path.name}:{number}: {line.strip()}")

    def test_every_key_is_translated_and_every_translation_is_used(self):
        used = set()
        for path in SOURCES:
            used.update(translated_keys(ast.parse(path.read_text())))
        used.update(TITLES.values())
        for language, catalog in i18n.CATALOGS.items():
            self.assertEqual(sorted(used - catalog.keys()), [], f"missing in {language}")
            self.assertEqual(sorted(catalog.keys() - used), [], f"unused in {language}")
            for key, value in catalog.items():
                self.assertEqual(placeholders(key), placeholders(value), f"{language}: {key}")

    def test_underscore_is_never_rebound_where_it_translates(self):
        for path in SOURCES:
            tree = ast.parse(path.read_text())
            if not any(True for _key in translated_keys(tree)):
                continue
            for node in ast.walk(tree):
                rebound = (
                    isinstance(node, ast.Name)
                    and node.id == "_"
                    and isinstance(node.ctx, ast.Store)
                ) or (isinstance(node, ast.arg) and node.arg == "_")
                self.assertFalse(rebound, f"{path.name}:{getattr(node, 'lineno', '?')}")

    def test_language_detection(self):
        self.assertEqual(i18n.detect_language({"OTTER_LANG": "ko", "LANG": "en_US.UTF-8"}), "ko")
        self.assertEqual(i18n.detect_language({"LANG": "ko_KR.UTF-8"}), "ko")
        self.assertEqual(
            i18n.detect_language({"LC_ALL": "en_GB.UTF-8", "LANG": "ko_KR.UTF-8"}), "en"
        )

    def test_messages_follow_the_selected_language(self):
        body = b"\x02\x00" + bytes(16)
        try:
            i18n.set_language("ko")
            with self.assertRaisesRegex(ValueError, "프로토콜 버전"):
                p.Hello.parse(body)
            i18n.set_language("en")
            with self.assertRaisesRegex(ValueError, "protocol version"):
                p.Hello.parse(body)
        finally:
            i18n.set_language(i18n.detect_language())


if __name__ == "__main__":
    unittest.main()
