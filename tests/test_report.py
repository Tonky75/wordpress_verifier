import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication

from models import i18n
from controllers.main_controller import MainController
from models.config_store import ConfigStore
from models.database import Database
from models.report import generate_comparison_report, write_excel_report
from views.main_window import MainWindow
from workers.comparison_worker import ComparisonWorker

i18n.set_language("it")


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_report_contains_missing_files_and_all_changed_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = Database(root / "scan.sqlite3")
            database.initialize()
            scan_id = "scan-1"
            timestamp = "2026-12-21T12:00:00+01:00"

            def row(parent, name, full_path, size, created, modified, sha, crc):
                return (
                    scan_id,
                    timestamp,
                    parent,
                    name,
                    full_path,
                    size,
                    created,
                    modified,
                    sha,
                    crc,
                )

            database.insert_many(
                "remote_files",
                [
                    row(
                        "", "changed.php", "/blog/changed.php", 12,
                        "2026-12-19T12:00:00+01:00",
                        "2026-12-20T12:00:00+01:00", "remote-sha", "remote-crc",
                    ),
                    row(
                        "", "remote-only.php", "/blog/remote-only.php", 4,
                        None, "2026-12-20T12:00:00+01:00", "remote", "remote",
                    ),
                    row(
                        "", "same-content.php", "/blog/same-content.php", 7,
                        None, "2026-12-20T12:00:00+01:00",
                        "same-sha", "same-crc",
                    ),
                ],
            )
            database.insert_many(
                "local_files",
                [
                    row(
                        "", "changed.php", "/backup/changed.php", 10,
                        "2026-12-18T12:00:00+01:00",
                        "2026-12-19T12:00:00+01:00", "local-sha", "local-crc",
                    ),
                    row(
                        "", "local-only.php", "/backup/local-only.php", 5,
                        None, "2026-12-20T12:00:00+01:00", "local", "local",
                    ),
                    row(
                        "", "same-content.php", "/backup/same-content.php", 7,
                        None, "2026-12-21T12:00:00+01:00",
                        "same-sha", "same-crc",
                    ),
                ],
            )

            comparison, report_path = generate_comparison_report(
                database, root / "report.xlsx"
            )

            self.assertEqual(comparison["identical"], 1)
            self.assertEqual(comparison["different"], ["changed.php"])
            self.assertEqual(len(comparison["differences"]), 3)
            self.assertEqual(report_path, str((root / "report.xlsx").resolve()))
            workbook = load_workbook(report_path, read_only=True, data_only=True)
            self.addCleanup(workbook.close)
            summary = dict(workbook["Riepilogo"].iter_rows(
                min_row=2, values_only=True
            ))
            self.assertEqual(summary["Stato scansione"], "Sconosciuto")
            self.assertIn("versione precedente", summary["Avviso"])
            self.assertEqual(summary["Solo remoti"], 1)
            self.assertEqual(summary["Solo locali"], 1)
            self.assertEqual(
                summary["File identici (dimensione, SHA-256, CRC32)"], 1
            )
            self.assertEqual(
                summary["File differenti (dimensione, SHA-256, CRC32)"], 1
            )

            details = list(workbook["Differenze"].iter_rows(values_only=True))
            self.assertEqual(len(details), 4)
            self.assertEqual(details[0][0], "Percorso relativo")
            changed = next(row for row in details[1:] if row[0] == "changed.php")
            self.assertEqual(
                changed[2],
                "Dimensione; SHA-256; CRC32",
            )
            self.assertNotIn("same-content.php", [row[0] for row in details[1:]])
            self.assertEqual(changed[5:7], (12, 10))
            self.assertEqual(changed[7:9], (
                "2026-12-19T12:00:00+01:00",
                "2026-12-18T12:00:00+01:00",
            ))
            self.assertEqual(changed[9:11], (
                "2026-12-20T12:00:00+01:00",
                "2026-12-19T12:00:00+01:00",
            ))
            self.assertEqual(changed[11:15], (
                "remote-sha", "local-sha", "remote-crc", "local-crc"
            ))

    def test_report_escapes_formula_like_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.xlsx"
            comparison = {
                "scan_id": "scan-1",
                "remote_count": 1,
                "local_count": 0,
                "identical": 0,
                "only_remote": ["=1+1"],
                "only_local": [],
                "different": [],
                "differences": [{
                    "path": "=1+1",
                    "kind": "Solo remoto",
                    "fields": ["Assente in locale"],
                    "remote": {"full_path": "/blog/=1+1"},
                    "local": None,
                }],
            }

            write_excel_report(comparison, report_path)
            workbook = load_workbook(report_path, read_only=True, data_only=False)
            self.addCleanup(workbook.close)

            path_cell = workbook["Differenze"]["A2"]
            self.assertEqual(path_cell.value, "'=1+1")
            self.assertEqual(path_cell.data_type, "s")

    def test_cancelled_export_does_not_publish_partial_workbook(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.xlsx"
            comparison = {
                "scan_id": "scan-1",
                "remote_count": 1,
                "local_count": 0,
                "identical": 0,
                "only_remote": ["file.php"],
                "only_local": [],
                "different": [],
                "differences": [{
                    "path": "file.php",
                    "kind": "Solo remoto",
                    "fields": ["Assente in locale"],
                    "remote": {"full_path": "/blog/file.php"},
                    "local": None,
                }],
            }

            def cancel():
                raise RuntimeError("cancelled")

            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                write_excel_report(
                    comparison, report_path, check_cancelled=cancel
                )

            self.assertFalse(report_path.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_comparison_worker_does_not_create_a_missing_database(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "missing.sqlite3"
            failures = []
            worker = ComparisonWorker(database_path, Path(directory) / "report.xlsx")
            worker.failed.connect(failures.append)

            worker.run()

            self.assertFalse(database_path.exists())
            self.assertEqual(len(failures), 1)
            self.assertIn("Database non trovato", failures[0])

    def test_comparison_worker_generates_report_from_existing_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = Database(root / "scan.sqlite3")
            database.initialize()
            row = (
                "scan-1",
                "2026-12-21T12:00:00+01:00",
                "",
                "remote.php",
                "/blog/remote.php",
                4,
                None,
                "2026-12-20T12:00:00+01:00",
                "remote-sha",
                "remote-crc",
            )
            database.insert_many("remote_files", [row])
            completed = []
            worker = ComparisonWorker(
                database.filename, root / "manual-report.xlsx"
            )
            worker.completed.connect(completed.append)

            worker.run()

            self.assertEqual(len(completed), 1)
            self.assertEqual(completed[0]["scan_id"], "scan-1")
            self.assertEqual(len(completed[0]["comparison"]["only_remote"]), 1)
            self.assertTrue(Path(completed[0]["report_path"]).is_file())

    def test_controller_manual_comparison_uses_selected_database_and_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = Database(root / "scan.sqlite3")
            database.initialize()
            database.insert_many(
                "remote_files",
                [(
                    "scan-1",
                    "2026-12-21T12:00:00+01:00",
                    "",
                    "remote.php",
                    "/blog/remote.php",
                    4,
                    None,
                    "2026-12-20T12:00:00+01:00",
                    "remote-sha",
                    "remote-crc",
                )],
            )
            output_path = root / "selected-report.xlsx"
            window = MainWindow()
            window.database.setText(database.filename)
            window.choose_report_path = lambda _default: str(output_path)
            controller = MainController(
                window,
                config_store=ConfigStore(root / "test-config.enc.json"),
            )

            controller.start_comparison()
            worker = controller.comparison_worker
            self.assertTrue(worker.wait(5000))
            self.app.processEvents()

            self.assertTrue(output_path.is_file())
            self.assertIn("Rapporto Excel", window.summary.text())
            self.assertFalse(controller._comparison_active)
            window.close()
            self.app.processEvents()

    def test_controller_warns_when_database_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            window = MainWindow()
            window.database.setText(str(Path(directory) / "missing.sqlite3"))
            controller = MainController(
                window,
                config_store=ConfigStore(
                    Path(directory) / "test-config.enc.json"
                ),
            )

            with patch.object(window, "show_warning") as show_warning:
                controller.start_comparison()

            show_warning.assert_called_once()
            self.assertIsNone(controller.comparison_worker)
            self.assertIn("Database non trovato", window.status.text())
            window.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
