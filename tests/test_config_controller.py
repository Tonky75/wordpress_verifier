import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from controllers.main_controller import MainController
from models.config_store import ConfigStore
from views.main_window import MainWindow


class ConfigControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.store = ConfigStore(Path(self.temp_dir.name) / "config.enc.json")
        self.window = MainWindow()
        self.controller = MainController(self.window, config_store=self.store)
        self.addCleanup(self._close_window)

    def _close_window(self):
        self.window.close()
        self.app.processEvents()

    def _fill_form(self):
        self.window.host.setText("sftp.example.test")
        self.window.port.setValue(2222)
        self.window.username.setText("backup-user")
        self.window.key_file.setText("/tmp/test-key")
        self.window.key_passphrase.setText("key passphrase")
        self.window.remote_root.setText("/wordpress")
        self.window.local_root.setText("/tmp/backup")
        self.window.database.setText("/tmp/backup.sqlite3")
        self.window.parallel.setValue(3)

    def test_save_and_load_configuration_through_controller(self):
        self._fill_form()
        master_password = "correct horse battery staple"
        with (
            patch.object(
                self.window,
                "prompt_password",
                side_effect=[
                    (master_password, True),
                    (master_password, True),
                ],
            ),
            patch.object(self.window, "show_information"),
        ):
            self.controller.save_configuration()

        self.assertTrue(self.store.exists())
        self.assertEqual(
            self.store.load(master_password),
            {
                "host": "sftp.example.test",
                "port": 2222,
                "username": "backup-user",
                "key_file": "/tmp/test-key",
                "key_passphrase": "key passphrase",
                "remote_root": "/wordpress",
                "local_root": "/tmp/backup",
                "database": "/tmp/backup.sqlite3",
                "parallel": 3,
            },
        )

        self.window.host.clear()
        self.window.username.clear()
        self.window.key_file.clear()
        self.window.key_passphrase.clear()
        self.window.remote_root.clear()
        self.window.local_root.clear()
        self.window.database.clear()
        with patch.object(
            self.window,
            "prompt_password",
            return_value=(master_password, True),
        ):
            self.controller.load_configuration()

        self.assertEqual(self.window.host.text(), "sftp.example.test")
        self.assertEqual(self.window.key_passphrase.text(), "key passphrase")
        self.assertEqual(self.window.port.value(), 2222)
        self.assertEqual(self.window.parallel.value(), 3)
        self.assertNotIn("key passphrase", self.window.log.toPlainText())

    def test_wrong_password_does_not_replace_saved_configuration(self):
        original = {
            "host": "original.example.test",
            "port": 22,
            "username": "original-user",
            "key_file": "/tmp/original-key",
            "remote_root": "/site",
            "local_root": "/tmp/original-backup",
            "database": "/tmp/original.sqlite3",
            "parallel": 4,
        }
        master_password = "correct horse battery staple"
        self.store.save(original, master_password)
        self._fill_form()

        with (
            patch.object(
                self.window,
                "prompt_password",
                return_value=("incorrect master password", True),
            ),
            patch.object(self.window, "show_warning") as show_warning,
        ):
            self.controller.save_configuration()

        show_warning.assert_called_once()
        self.assertEqual(self.store.load(master_password), original)

    def test_password_confirmation_mismatch_does_not_create_file(self):
        self._fill_form()
        with (
            patch.object(
                self.window,
                "prompt_password",
                side_effect=[("correct horse battery staple", True), ("different", True)],
            ),
            patch.object(self.window, "show_warning") as show_warning,
        ):
            self.controller.save_configuration()

        show_warning.assert_called_once()
        self.assertFalse(self.store.exists())

    def test_existing_configuration_is_unlocked_after_window_startup(self):
        master_password = "correct horse battery staple"
        self.store.save(
            {
                "host": "sftp.example.test",
                "port": 22,
                "username": "backup-user",
                "key_file": "/tmp/test-key",
                "remote_root": "/wordpress",
                "local_root": "/tmp/backup",
                "database": "/tmp/backup.sqlite3",
                "parallel": 4,
            },
            master_password,
        )
        startup_window = MainWindow()
        with patch.object(
            startup_window,
            "prompt_password",
            return_value=(master_password, True),
        ):
            MainController(startup_window, config_store=self.store)
            self.app.processEvents()
        try:
            self.assertEqual(startup_window.host.text(), "sftp.example.test")
            self.assertEqual(startup_window.key_file.text(), "/tmp/test-key")
        finally:
            startup_window.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
