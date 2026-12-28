import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from models import i18n
from controllers.config_manager_controller import ConfigManagerController
from controllers.main_controller import MainController
from models.config_store import ConfigStore
from views.config_manager import ConfigManagerDialog
from views.main_window import MainWindow

i18n.set_language("it")

PASSWORD = "correct horse battery staple"


def make_config(name):
    return {
        "host": f"{name}.example.test",
        "port": 2222,
        "username": "backup-user",
        "key_file": "/tmp/test-key",
        "key_passphrase": " key passphrase ",
        "remote_root": "/wordpress",
        "local_root": "/tmp/backup",
        "database": f"/tmp/{name}.sqlite3",
        "parallel": 3,
    }


class ConfigTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.store = ConfigStore(Path(temp_dir.name) / "config.enc.json")

    def save_profiles(self, *names):
        vault = self.store.create(PASSWORD)
        for name in names:
            vault.save_profile(name, make_config(name))
        return vault

    def stored(self):
        return self.store.unlock(PASSWORD).profiles


class MainWindowConfigTests(ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.window = MainWindow()
        self.controller = MainController(self.window, config_store=self.store)
        self.addCleanup(self.app.processEvents)
        self.addCleanup(self.window.close)

    def open_manager(self, passwords, actions=None):
        """Open the manager, running ``actions(dialog)`` in place of exec()."""
        opened = []

        def fake_exec(dialog):
            opened.append(dialog)
            if actions is not None:
                actions(dialog)

        with (
            patch.object(
                self.window, "prompt_password",
                side_effect=[(password, True) for password in passwords],
            ),
            patch.object(ConfigManagerDialog, "exec", fake_exec),
        ):
            self.window.manage_configs_button.click()
        return bool(opened)

    def test_password_is_not_requested_at_startup(self):
        self.save_profiles("a")
        window = MainWindow()
        with patch.object(window, "prompt_password") as prompt:
            MainController(window, config_store=self.store)
            self.app.processEvents()
        window.close()

        prompt.assert_not_called()
        self.assertEqual(window.host.text(), "")

    def test_used_configuration_fills_main_window(self):
        self.save_profiles("a", "b")

        def use_second(dialog):
            dialog.profiles.setCurrentRow(1)
            self.app.processEvents()
            dialog.use_button.click()

        self.assertTrue(self.open_manager([PASSWORD], use_second))

        self.assertEqual(
            self.window.connection.configuration(), make_config("b")
        )
        self.assertIn("«b»", self.window.status.text())
        self.assertNotIn("key passphrase", self.window.log.toPlainText())
        self.assertFalse(self.controller._scan_active)

    def test_first_use_saves_current_fields(self):
        self.window.connection.set_configuration(make_config("a"))

        def capture(dialog):
            dialog.capture_button.click()
            dialog.name.setText("a")
            dialog.save_button.click()
            dialog.close_button.click()

        self.assertTrue(self.open_manager([PASSWORD, PASSWORD], capture))

        self.assertEqual(self.stored(), {"a": make_config("a")})

    def test_password_confirmation_mismatch_does_not_open_manager(self):
        with patch.object(self.window, "show_warning") as show_warning:
            self.assertFalse(self.open_manager([PASSWORD, "different"]))

        show_warning.assert_called_once()
        self.assertFalse(self.store.exists())

    def test_wrong_password_can_be_retried(self):
        self.save_profiles("a")
        with patch.object(
            self.window, "ask_unlock_failed", return_value="retry"
        ) as failed:
            self.assertTrue(self.open_manager(["wrong password", PASSWORD]))

        failed.assert_called_once()

    def test_forgotten_password_reset_requires_confirmation(self):
        self.save_profiles("a")
        for confirmed in (False, True):
            with (
                patch.object(
                    self.window, "ask_unlock_failed", return_value="reset"
                ),
                patch.object(self.window, "confirm", return_value=confirmed),
            ):
                self.assertFalse(self.open_manager(["wrong password"]))
            self.assertEqual(self.store.exists(), not confirmed)


class ConfigManagerTests(ConfigTestCase):
    def open(self, *names):
        self.vault = self.save_profiles(*names)
        self.dialog = ConfigManagerDialog()
        self.addCleanup(self.dialog.deleteLater)
        self.manager = ConfigManagerController(
            self.dialog, self.vault, make_config("main")
        )
        self.dialog.show()

    def select(self, row):
        self.dialog.profiles.setCurrentRow(row)
        self.app.processEvents()

    def test_edit_and_rename_profile(self):
        self.open("a", "b")
        self.dialog.name.setText("z")
        self.dialog.connection.host.setText("new.example.test")
        self.dialog.save_button.click()

        self.assertEqual(set(self.stored()), {"b", "z"})
        self.assertEqual(self.stored()["z"]["host"], "new.example.test")
        self.assertEqual(self.dialog.selected_name(), "z")

    def test_unsaved_changes_when_selecting_another_profile(self):
        for answer, shown, host in (
            ("cancel", "a", "edited"),
            ("discard", "b", "b.example.test"),
            ("save", "b", "b.example.test"),
        ):
            with self.subTest(answer=answer):
                self.store.path.unlink(missing_ok=True)
                self.open("a", "b")
                self.dialog.connection.host.setText("edited")
                with patch.object(
                    self.dialog, "ask_unsaved_changes", return_value=answer
                ) as ask:
                    self.select(1)
                ask.assert_called_once()
                self.assertEqual(self.dialog.selected_name(), shown)
                self.assertEqual(self.dialog.name.text(), shown)
                self.assertEqual(self.dialog.connection.host.text(), host)
                self.assertEqual(
                    self.stored()["a"]["host"],
                    "edited" if answer == "save" else "a.example.test",
                )

    def test_closing_with_unsaved_changes_can_be_cancelled(self):
        self.open("a")
        self.dialog.connection.host.setText("edited")
        with patch.object(
            self.dialog, "ask_unsaved_changes", return_value="cancel"
        ):
            self.dialog.close()
            self.assertTrue(self.dialog.isVisible())
        with patch.object(
            self.dialog, "ask_unsaved_changes", return_value="discard"
        ):
            self.dialog.close()
        self.assertFalse(self.dialog.isVisible())
        self.assertIsNone(self.manager.selected)

    def test_duplicate_warns_about_shared_database(self):
        self.open("a")
        self.dialog.duplicate_button.click()
        with patch.object(self.dialog, "confirm", return_value=False) as confirm:
            self.dialog.save_button.click()
        confirm.assert_called_once()
        self.assertEqual(set(self.stored()), {"a"})

        self.dialog.connection.database.setText("/tmp/copy.sqlite3")
        self.dialog.save_button.click()
        self.assertEqual(set(self.stored()), {"a", "a (copia)"})

    def test_delete_requires_confirmation(self):
        self.open("a", "b")
        with patch.object(self.dialog, "confirm", return_value=False):
            self.dialog.delete_button.click()
        self.assertEqual(set(self.stored()), {"a", "b"})
        with patch.object(self.dialog, "confirm", return_value=True):
            self.dialog.delete_button.click()
        self.assertEqual(set(self.stored()), {"b"})
        self.assertEqual(self.dialog.name.text(), "b")

    def test_incomplete_profile_is_not_saved_or_used(self):
        self.open("a")
        self.dialog.new_button.click()
        self.dialog.use_button.click()
        self.assertIsNone(self.manager.selected)
        self.dialog.name.setText("incompleta")
        with patch.object(self.dialog, "show_warning") as show_warning:
            self.dialog.save_button.click()

        show_warning.assert_called_once()
        self.assertEqual(set(self.stored()), {"a"})
        self.assertEqual(self.dialog.name.text(), "incompleta")


if __name__ == "__main__":
    unittest.main()
