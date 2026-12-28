import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication

from controllers.language_controller import (
    LanguageController,
    apply_startup_language,
)
from models import i18n
from models.database import Database
from models.i18n import LanguageError, tr
from models.report import generate_comparison_report, write_excel_report
from models.settings import Settings
from views.config_manager import ConfigManagerDialog
from views.help_dialog import help_path
from views.main_window import MainWindow

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_LANGUAGES = "controllers.language_controller.QLocale"


def builtin(code):
    return i18n._parse(i18n._read(i18n.LANG_DIR / f"{code}.lang"))


class LanguageTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.settings = Settings(self.root / "config")
        i18n.set_language("it")
        self.addCleanup(i18n.set_language, "it")

    def write(self, name, content, directory=None):
        directory = directory or self.root
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text(content, encoding="utf-8")
        return path


class BuiltinTextTests(unittest.TestCase):
    def test_italian_and_english_have_same_keys_and_placeholders(self):
        (italian, bad_it), (english, bad_en) = builtin("it"), builtin("en")
        self.assertEqual(bad_it + bad_en, [])
        self.assertEqual(list(italian), list(english))
        for key in english:
            self.assertEqual(
                set(i18n._PLACEHOLDER.findall(italian[key])),
                set(i18n._PLACEHOLDER.findall(english[key])),
                key,
            )

    def test_code_and_language_files_agree(self):
        english = builtin("en")[0]
        source = ""
        for folder in ("controllers", "models", "views", "workers"):
            for path in (ROOT / folder).glob("*.py"):
                text = path.read_text(encoding="utf-8")
                source += text
                for node in ast.walk(ast.parse(text)):
                    if not (
                        isinstance(node, ast.Call)
                        and getattr(node.func, "id", "") == "tr"
                        and isinstance(node.args[0], ast.Constant)
                    ):
                        continue
                    key = node.args[0].value
                    self.assertIn(key, english, path.name)
                    if key != "language.template_help":
                        self.assertEqual(
                            {keyword.arg for keyword in node.keywords},
                            set(i18n._PLACEHOLDER.findall(english[key])),
                            key,
                        )
        for key in english:
            used = f'"{key}"' in source or f"'{key}'" in source
            if not used and key.startswith("report."):
                used = f'"{key.removeprefix("report.")}"' in source
            self.assertTrue(used, f"unused: {key}")


class LanguageFileTests(LanguageTestCase):
    def test_automatic_language_is_italian_or_english(self):
        languages = i18n.available_languages()
        for system, expected in (
            (["it-IT", "en"], "it"), (["it_CH"], "it"), (["en-US", "it"], "en"),
            (["de-DE"], "en"), (["C"], "en"), ([], "en"),
        ):
            self.assertEqual(
                i18n.resolve_language("auto", system, languages), expected
            )
        self.assertEqual(i18n.resolve_language("en", ["it"], languages), "en")
        self.assertEqual(i18n.resolve_language("fr", ["it"], languages), "it")

    def test_partial_file_falls_back_and_reports_problems(self):
        self.write(
            "de.lang",
            "\ufeff# Kommentar\r\nlanguage.name = Deutsch\r\n"
            "manager.save = Speichern = gut\r\n"
            "summary.report = Bericht {pfad}\n"
            "manager.use =\nunbekannt.text = x\nohne Trennzeichen\n",
            self.settings.languages_dir,
        )
        languages = i18n.available_languages(self.settings.languages_dir)
        self.assertEqual([lang.code for lang in languages], ["it", "en", "de"])
        checked = i18n.read_language_file(languages[-1].path)
        self.assertEqual(checked.invalid_lines, [7])
        self.assertEqual(checked.unknown_keys, ["unbekannt.text"])
        self.assertEqual(checked.wrong_placeholders, ["summary.report"])
        self.assertIn("manager.use", checked.missing_keys)

        i18n.set_language("de", languages)
        self.assertEqual(tr("manager.save"), "Speichern = gut")
        self.assertEqual(tr("manager.use"), "Use")
        self.assertEqual(tr("summary.report", path="x"), "Excel report: x")
        self.assertEqual(help_path().name, "guide.html")

    def test_custom_italian_falls_back_to_italian(self):
        self.write(
            "it-custom.lang", "manager.use = Applica\n",
            self.settings.languages_dir,
        )
        languages = i18n.available_languages(self.settings.languages_dir)
        i18n.set_language("it-custom", languages)
        self.assertEqual(tr("manager.use"), "Applica")
        self.assertEqual(tr("manager.save"), "Salva")
        self.assertEqual(help_path().name, "guida.html")

    def test_texts_cannot_reach_object_attributes(self):
        path = self.write(
            "de.lang",
            "manager.save = ok\n"
            "summary.report = {path.__class__} {path}\n",
        )
        texts = i18n.read_language_file(path).texts
        i18n._texts.update(texts)
        self.assertEqual(
            tr("summary.report", path="{path}"), "{path.__class__} {path}"
        )

    def test_unusable_files_are_rejected_and_never_block_startup(self):
        folder = self.settings.languages_dir
        folder.mkdir(parents=True)
        (folder / "de.lang").write_bytes(b"manager.save = \xff\xfe")
        (folder / "fr.lang").write_text("nothing here")
        (folder / "es.lang").write_bytes(b"#" * (i18n.MAX_LANGUAGE_FILE_SIZE + 1))
        (folder / "pt.lang").mkdir()
        for name in ("de", "fr", "es", "pt"):
            with self.assertRaises(LanguageError):
                i18n.read_language_file(folder / f"{name}.lang")
        self.settings.save_language("de")
        with patch(SYSTEM_LANGUAGES) as locale:
            locale.system().uiLanguages.return_value = ["fr-FR"]
            self.assertEqual(apply_startup_language(self.app, self.settings), "en")
        self.assertEqual(tr("manager.save"), "Save")

    def test_damaged_settings_mean_automatic(self):
        self.assertEqual(self.settings.language(), "auto")
        for content in ("", "[]", "{}", '{"language": 3}', "\x00"):
            self.write("settings.json", content, self.settings.path.parent)
            self.assertEqual(self.settings.language(), "auto")
        self.settings.save_language("en")
        self.assertEqual(self.settings.language(), "en")

    def test_exported_template_round_trips(self):
        path = self.root / "it-custom.lang"
        i18n.export_template(path)
        checked = i18n.read_language_file(path)
        self.assertEqual(
            (checked.invalid_lines, checked.unknown_keys,
             checked.wrong_placeholders, checked.missing_keys),
            ([], [], [], []),
        )
        for key, value in checked.texts.items():
            self.assertEqual(value, i18n._texts[key])

    def test_reserved_and_invalid_names_are_rejected(self):
        for name in ("it.lang", "en.lang", "de.txt", "Deutsch!.lang", ".lang"):
            with self.assertRaises(LanguageError):
                i18n.import_target(self.root / name, self.settings.languages_dir)


class LanguageMenuTests(LanguageTestCase):
    def setUp(self):
        super().setUp()
        self.window = MainWindow()
        self.addCleanup(self.window.deleteLater)
        self.controller = LanguageController(self.window, self.settings)

    def choice(self, code):
        return next(
            action for action in self.window.language_menu.actions()
            if action.data() == code
        )

    def test_choice_is_saved_and_applied_only_at_next_start(self):
        self.assertTrue(self.choice("auto").isChecked())
        with patch.object(self.window, "show_information") as information:
            self.choice("en").trigger()
            self.choice("en").trigger()
        information.assert_called_once()
        self.assertEqual(self.settings.language(), "en")
        self.assertEqual(tr("manager.save"), "Salva")
        apply_startup_language(self.app, self.settings)
        self.assertEqual(tr("manager.save"), "Save")

    def test_failed_save_keeps_previous_choice(self):
        with (
            patch(
                "models.settings.write_file",
                side_effect=LanguageError("language.error_write", error="x"),
            ),
            patch.object(self.window, "show_warning") as warning,
        ):
            self.choice("en").trigger()
        warning.assert_called_once()
        self.assertTrue(self.choice("auto").isChecked())

    def test_load_file_from_menu(self):
        path = self.write(
            "de.lang", "language.name = Deutsch\nmanager.save = Speichern\n"
        )
        load = next(
            action for action in self.window.language_menu.actions()
            if action.text() == tr("language.load")
        )
        with (
            patch.object(
                self.window, "choose_language_file", return_value=str(path)
            ),
            patch.object(self.window, "confirm", return_value=True) as confirm,
        ):
            load.trigger()
            self.app.processEvents()
        confirm.assert_called_once()
        self.assertIn("2 su", confirm.call_args.args[1])
        self.assertTrue(self.choice("de").isChecked())
        self.assertEqual(self.choice("de").text(), "Deutsch (de)")
        self.assertEqual(self.settings.language(), "de")

    def test_replacing_a_language_requires_confirmation(self):
        installed = self.write(
            "de.lang", "manager.save = Alt\n", self.settings.languages_dir
        )
        path = self.write("de.lang", "manager.save = Neu\n")
        with (
            patch.object(
                self.window, "choose_language_file", return_value=str(path)
            ),
            patch.object(self.window, "confirm", return_value=False),
        ):
            self.controller.load_file()
        self.assertIn("Alt", installed.read_text())

    def test_export_from_menu(self):
        path = self.root / "de"
        with (
            patch.object(
                self.window, "choose_template_path", return_value=str(path)
            ) as choose,
            patch.object(self.window, "show_information"),
        ):
            self.controller.export_file()
        choose.assert_called_once_with("it-custom.lang")
        self.assertTrue((self.root / "de.lang").is_file())


class EnglishInterfaceTests(LanguageTestCase):
    def test_windows_and_report_contain_no_italian(self):
        italian, english = builtin("it")[0], builtin("en")[0]
        only_italian = {
            value for key, value in italian.items()
            if value != english[key] and key != "language.name"
        } - set(english.values())
        i18n.set_language("en")
        window = MainWindow()
        self.addCleanup(window.deleteLater)
        LanguageController(window, self.settings)
        dialog = ConfigManagerDialog(window)
        shown = set()
        for widget in window.findChildren(object) + dialog.findChildren(object):
            for name in ("text", "title", "toolTip", "placeholderText"):
                method = getattr(widget, name, None)
                if callable(method):
                    try:
                        shown.add(method())
                    except TypeError:
                        pass
        self.assertIn("Start scan and compare", shown)
        self.assertEqual(shown & only_italian, set())

        database = Database(self.root / "scan.sqlite3")
        database.initialize()
        database.start_scan("s", "2026-12-28T12:00:00+01:00")
        database.insert_many("remote_files", [(
            "s", "2026-12-28T12:00:00+01:00", "", "a.php", "/a.php", 1, None,
            None, "x", "y",
        )])
        database.complete_scan("s", "2026-12-28T12:00:01+01:00")
        _, path = generate_comparison_report(database, self.root / "r.xlsx")
        workbook = load_workbook(path, read_only=True)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook.sheetnames, ["Summary", "Differences"])
        cells = {
            cell for sheet in workbook
            for row in sheet.iter_rows(values_only=True) for cell in row
        }
        self.assertIn("Remote only", cells)
        self.assertEqual(cells & only_italian, set())

    def test_translated_sheet_titles_respect_excel_limits(self):
        i18n._texts["report.sheet_summary"] = "a/b:" + "x" * 40
        i18n._texts["report.sheet_differences"] = "[]"
        comparison = {
            "scan_id": "s", "remote_count": 0, "local_count": 0, "identical": 0,
            "only_remote": [], "only_local": [], "different": [],
            "differences": [],
        }
        path = write_excel_report(comparison, self.root / "r.xlsx")
        workbook = load_workbook(path)
        self.assertEqual(len(workbook.sheetnames[0]), 31)
        self.assertEqual(workbook.sheetnames[1], "differences")


if __name__ == "__main__":
    unittest.main()
