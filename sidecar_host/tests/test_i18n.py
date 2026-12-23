import ast
import os
import re
import string
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "linux"))

# otter.session needs these; loaded here so that AppLanguageTests doesn't load them twice.
import otter.camera
import otter.status  # noqa: F401
import otter_sidecar.application.controller  # noqa: F401
from otter_sidecar import i18n
from otter_sidecar import protocol as p
from otter_sidecar.domain.model import TITLES

SOURCES = sorted((ROOT / "sidecar_host/otter_sidecar").rglob("*.py")) + sorted(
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
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(HANGUL.search(line), f"{path.name}:{number}: {line.strip()}")

    def test_every_key_is_translated_and_every_translation_is_used(self):
        used = set()
        for path in SOURCES:
            used.update(translated_keys(ast.parse(path.read_text(encoding="utf-8"))))
        used.update(TITLES.values())
        self.assertEqual(len(i18n.CATALOGS), 9)
        for language, catalog in i18n.CATALOGS.items():
            self.assertEqual(sorted(used - catalog.keys()), [], f"missing in {language}")
            self.assertEqual(sorted(catalog.keys() - used), [], f"unused in {language}")
            for key, value in catalog.items():
                self.assertEqual(placeholders(key), placeholders(value), f"{language}: {key}")

    def test_underscore_is_never_rebound_where_it_translates(self):
        for path in SOURCES:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if not any(True for _key in translated_keys(tree)):
                continue
            for node in ast.walk(tree):
                rebound = (
                    isinstance(node, ast.Name)
                    and node.id == "_"
                    and isinstance(node.ctx, ast.Store)
                ) or (isinstance(node, ast.arg) and node.arg == "_")
                self.assertFalse(rebound, f"{path.name}:{getattr(node, 'lineno', '?')}")

    def test_every_language_has_a_name_and_a_catalog_file(self):
        self.assertEqual(tuple(i18n.LANGUAGE_NAMES), i18n.SUPPORTED_LANGUAGES)
        self.assertEqual(len(i18n.SUPPORTED_LANGUAGES), 10)
        self.assertEqual({"en", *i18n.CATALOGS}, set(i18n.SUPPORTED_LANGUAGES))
        files = {path.stem for path in i18n.LOCALES.glob("*.json")}
        self.assertEqual(files, set(i18n.CATALOGS))

    def test_a_package_without_translations_falls_back_to_english(self):
        with patch.object(i18n, "LOCALES", ROOT / "missing"):
            self.assertEqual(i18n._load_catalog("ko"), {})

    def test_locale_names_are_normalized(self):
        for language, names in {
            "zh-Hans": "zh zh_CN zh-CN zh_CN.UTF-8 zh_SG zh-Hans zh-Hans-HK Chinese_China",
            "zh-Hant": "zh_TW zh-TW zh_TW.Big5 zh_HK zh_MO zh-Hant zh-Hant-TW ZH-HANT",
            "pt-BR": "pt pt_BR pt-BR pt_PT pt_BR.UTF-8 Portuguese_Brazil",
            "ja": "ja ja_JP ja_JP.UTF-8",
            "es": "es es_MX es-419",
            "fr": "fr fr_CA",
            "de": "de de_DE de_DE.UTF-8@euro de_DE@euro",
            "ru": "ru ru_RU",
            "ko": "ko ko_KR ko-KR Korean_Korea",
            "en": "en en_GB en_US.UTF-8",
        }.items():
            for name in names.split():
                self.assertEqual(i18n.normalize_language(name), language, name)
        self.assertEqual(i18n.normalize_language("Chinese (Traditional)_Taiwan"), "zh-Hant")
        for language in i18n.SUPPORTED_LANGUAGES:
            self.assertEqual(i18n.normalize_language(language), language)
        # kok is Konkani, not Korean.
        for name in (None, "", "C", "C.UTF-8", "POSIX", "it_IT", "kok_IN", "-"):
            self.assertIsNone(i18n.normalize_language(name), name)

    def test_language_detection_order(self):
        for expected, env in (
            ("ja", {"OTTER_LANG": "ja", "LC_ALL": "de_DE.UTF-8", "LANG": "ko_KR.UTF-8"}),
            ("zh-Hant", {"OTTER_LANG": "zh-Hant"}),
            ("de", {"LC_ALL": "de_DE.UTF-8", "LC_MESSAGES": "fr_CA.UTF-8", "LANG": "ru_RU"}),
            ("fr", {"LC_MESSAGES": "fr_CA.UTF-8", "LANG": "ru_RU.UTF-8"}),
            ("zh-Hans", {"LANG": "zh_CN.UTF-8"}),
            ("pt-BR", {"LANG": "pt_PT.UTF-8"}),
            ("ko", {"LC_ALL": "C", "LANG": "ko_KR.UTF-8"}),
            ("en", {"LANG": "en_US.UTF-8", "LANGUAGE": "ko:ja"}),
            ("es", {"LANG": "it_IT.UTF-8", "LANGUAGE": "it:es_MX:en"}),
            ("en", {"LANG": "it_IT.UTF-8"}),
        ):
            # The OS locale must not matter once a variable names a language.
            with patch.object(i18n.locale, "getlocale", return_value=("ru_RU", "UTF-8")):
                self.assertEqual(i18n.detect_language(env), expected, env)

    def test_no_language_in_the_environment_uses_the_os_locale(self):
        for env in ({}, {"LANG": "C"}, {"LANG": "C.UTF-8"}, {"LC_ALL": "POSIX"}):
            for system, expected in (("Korean_Korea", "ko"), (None, "en"), ("it_IT", "en")):
                with patch.object(i18n.locale, "getlocale", return_value=(system, None)):
                    self.assertEqual(i18n.detect_language(env), expected, (env, system))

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

    def test_set_language_switches_every_catalog(self):
        self.addCleanup(i18n.set_language, i18n.detect_language())
        for language, text in {
            "ko": "언어",
            "ja": "言語",
            "zh-Hans": "语言",
            "zh-Hant": "語言",
            "es": "Idioma",
            "fr": "Langue",
            "de": "Sprache",
            "pt-BR": "Idioma",
            "ru": "Язык",
            "en": "Language",
        }.items():
            i18n.set_language(language)
            self.assertEqual(i18n.current_language(), language)
            self.assertEqual(i18n._("Language"), text)
        for name, language in (("zh_CN", "zh-Hans"), ("zh_TW", "zh-Hant"), ("it", "en")):
            i18n.set_language(name)
            self.assertEqual(i18n.current_language(), language)


class AppLanguageTests(unittest.TestCase):
    """The language picked in the Ubuntu app. GLib is replaced, so it runs anywhere."""

    def setUp(self):
        self.addCleanup(i18n.set_language, i18n.detect_language())
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "sidecar.json"
        gi = MagicMock()
        gi.repository.GLib.get_user_config_dir.return_value = scratch.name
        for patcher in (
            patch.dict(sys.modules, {"gi": gi, "gi.repository": gi.repository}),
            patch.dict(os.environ, {"OTTER_CONFIG_DIR": scratch.name, "LC_ALL": "en_US.UTF-8"}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("OTTER_LANG", None)
        i18n.set_language("en")
        from otter import session

        patcher = patch.object(session, "HostController")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.start = session.HostSession

    def test_the_choice_is_saved_and_applied_at_the_next_start(self):
        app = self.start()
        self.assertEqual((app.language, app.restart_for_language), ("", False))
        app.set_language("zh-Hant")
        self.assertTrue(app.restart_for_language)
        app.controller.start.assert_not_called()  # The connection has nothing to do with it.
        i18n.set_language("en")
        app = self.start()
        self.assertEqual((app.language, i18n.current_language()), ("zh-Hant", "zh-Hant"))
        self.assertFalse(app.restart_for_language)
        app.set_language("")
        self.assertEqual(i18n.current_language(), "en")
        self.assertEqual(self.start().language, "")

    def test_other_settings_keep_the_language(self):
        app = self.start()
        app.set_language("ja")
        app.active = False
        app.update(fps=30)
        app = self.start()
        self.assertEqual((app.language, app.options.fps), ("ja", 30))

    def test_otter_lang_wins_over_the_choice(self):
        self.start().set_language("ja")
        i18n.set_language("fr")
        with patch.dict(os.environ, {"OTTER_LANG": "fr"}):
            app = self.start()
            self.assertEqual(i18n.current_language(), "fr")
            app.set_language("ko")
            self.assertEqual(i18n.current_language(), "fr")
            self.assertFalse(app.restart_for_language)
        self.assertEqual(self.start().language, "ko")

    def test_older_or_damaged_settings_follow_the_system(self):
        for text in ('{"fps": 30}', '{"language": 7}', '{"language": "xx"}', "[]", "{"):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(self.start().language, "", text)


class WindowsStringsTests(unittest.TestCase):
    """The WPF app keeps its text in windows/Otter.Sidecar/Strings/Strings.<lang>.xaml."""

    WINDOWS = ROOT / "windows"
    STRINGS = WINDOWS / "Otter.Sidecar/Strings"

    def catalog(self, language):
        text = (self.STRINGS / f"Strings.{language}.xaml").read_text(encoding="utf-8-sig")
        key = "{http://schemas.microsoft.com/winfx/2006/xaml}Key"
        return {node.get(key): node.text for node in ElementTree.fromstring(text)}

    def test_every_language_defines_the_same_keys(self):
        english = self.catalog("en")
        files = {path.stem.split(".")[1] for path in self.STRINGS.glob("Strings.*.xaml")}
        self.assertEqual(files, set(i18n.SUPPORTED_LANGUAGES))
        for language in i18n.SUPPORTED_LANGUAGES:
            other = self.catalog(language)
            self.assertEqual(sorted(other), sorted(english), language)
            for key in english:
                self.assertEqual(placeholders(english[key]), placeholders(other[key]), key)

    def test_code_uses_only_defined_keys_and_no_inline_korean(self):
        english = self.catalog("en")
        sources = [
            path
            for path in self.WINDOWS.rglob("*")
            if path.suffix in (".xaml", ".cs")
            and path.parent.name != "Strings"
            # Test fixtures may contain localized text and paths.
            and path.relative_to(self.WINDOWS).parts[0] != "tests"
            and not {"bin", "obj"} & set(path.parts)
        ]
        used = set()
        for path in sources:
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(HANGUL.search(text), path.relative_to(ROOT))
            used.update(re.findall(r"DynamicResource (Str\.\w+)", text))
            # Strings.Get("Str.X") and conditional keys such as _active ? "Str.Pause" : "Str.Resume"
            used.update(re.findall(r'"(Str\.\w+)"', text))
        self.assertEqual(sorted(used - english.keys()), [])
        self.assertEqual(sorted(english.keys() - used), [], "unused Windows strings")


if __name__ == "__main__":
    unittest.main()
