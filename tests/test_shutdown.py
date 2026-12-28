import os
import threading
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from models import i18n
from controllers.main_controller import MainController
from models.config_store import ConfigStore
from views.main_window import MainWindow

i18n.set_language("it")


class CancellableWorker(QThread):
    def __init__(self):
        super().__init__()
        self.started_event = threading.Event()
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        self.started_event.set()
        self.cancel_event.wait()


class ShutdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def create_controller(self, window):
        config_dir = tempfile.TemporaryDirectory()
        self.addCleanup(config_dir.cleanup)
        store = ConfigStore(Path(config_dir.name) / "test-config.enc.json")
        return MainController(window, config_store=store)

    def test_closing_window_cancels_and_waits_for_worker(self):
        window = MainWindow()
        controller = self.create_controller(window)
        worker = CancellableWorker()
        controller.worker = worker
        controller._scan_active = True
        worker.finished.connect(controller.on_worker_finished)
        window.show()
        worker.start()

        try:
            self.assertTrue(worker.started_event.wait(2))
            window.close()
            self.assertTrue(worker.cancel_event.wait(1))

            deadline = time.monotonic() + 3
            while window.isVisible() and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)

            self.assertFalse(worker.isRunning())
            self.assertFalse(window.isVisible())
            self.assertFalse(controller._scan_active)
        finally:
            if worker.isRunning():
                worker.cancel()
                worker.wait()
            window.allow_close()
            window.close()
            self.app.processEvents()

    def test_closing_idle_window_is_immediate(self):
        window = MainWindow()
        controller = self.create_controller(window)
        window.show()

        window.close()
        self.app.processEvents()

        self.assertFalse(window.isVisible())

    def test_connection_and_local_paths_are_not_prepopulated(self):
        window = MainWindow()

        for field in (
            window.host,
            window.username,
            window.key_file,
            window.key_passphrase,
            window.remote_root,
            window.local_root,
            window.database,
        ):
            self.assertEqual(field.text(), "")

    def test_completed_summary_contains_real_newlines(self):
        window = MainWindow()
        controller = self.create_controller(window)
        controller.on_completed({
            "scan_id": "scan-1",
            "local_ok": 1,
            "remote_ok": 1,
            "local_errors": [],
            "remote_errors": [],
            "comparison": {
                "identical": 1,
                "only_remote": [],
                "only_local": [],
                "different": [],
                "unverified": [],
            },
            "report_path": "/tmp/report.xlsx",
        })

        summary = window.summary.text()
        self.assertIn("\n", summary)
        self.assertNotIn("\\n", summary)

    def test_application_shutdown_waits_for_worker(self):
        window = MainWindow()
        controller = self.create_controller(window)
        worker = CancellableWorker()
        controller.worker = worker
        controller._scan_active = True
        worker.start()

        try:
            self.assertTrue(worker.started_event.wait(2))
            controller.shutdown()

            self.assertFalse(worker.isRunning())
            self.assertFalse(controller._scan_active)
        finally:
            if worker.isRunning():
                worker.cancel()
                worker.wait()


if __name__ == "__main__":
    unittest.main()
