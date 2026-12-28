import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from models import i18n
from controllers.main_controller import MainController
from models.config_store import ConfigStore
from views.help_dialog import HELP_DIR, HelpDialog
from views.main_window import MainWindow

i18n.set_language("it")


class MainWindowCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.window = MainWindow()
        self.controller = MainController(
            self.window,
            config_store=ConfigStore(Path(directory.name) / "config.enc.json"),
        )
        self.addCleanup(self.app.processEvents)
        self.addCleanup(self.window.close)

    def test_menus_and_toolbar_share_the_same_commands(self):
        menus = {
            action.text().replace("&", ""): action.menu().actions()
            for action in self.window.menuBar().actions()
        }
        self.assertEqual(
            list(menus), ["File", "Operazioni", "Visualizza", "Lingua", "Aiuto"]
        )
        in_menus = [action for actions in menus.values() for action in actions]
        for action in self.window.toolbar.actions():
            if not action.isSeparator():
                self.assertIn(action, in_menus)
                self.assertFalse(action.icon().isNull())

    def test_shortcuts_are_unique(self):
        shortcuts = [
            action.shortcut().toString()
            for menu in self.window.menuBar().actions()
            for action in menu.menu().actions()
            if not action.shortcut().isEmpty()
        ]
        self.assertEqual(len(shortcuts), 5)
        self.assertEqual(len(set(shortcuts)), 5)

    def test_buttons_follow_action_state(self):
        window = self.window
        self.assertFalse(window.cancel_button.isEnabled())
        window.start_action.setEnabled(False)
        window.cancel_action.setEnabled(True)
        self.assertFalse(window.start_button.isEnabled())
        self.assertTrue(window.cancel_button.isEnabled())

    def test_button_and_action_run_the_command_once(self):
        for trigger in (
            self.window.start_button.click, self.window.start_action.trigger
        ):
            self.window.status.setText("")
            trigger()
            self.assertEqual(self.window.status.text(), "Compila tutti i campi.")
        with patch.object(self.window, "show_warning") as show_warning:
            self.window.compare_button.click()
        show_warning.assert_called_once()

    def test_quit_action_closes_window(self):
        self.window.show()
        self.window.quit_action.trigger()
        self.assertFalse(self.window.isVisible())

    def test_toolbar_can_be_hidden_from_menu(self):
        self.window.show()
        self.window.toolbar.toggleViewAction().trigger()
        self.assertFalse(self.window.toolbar.isVisible())

    def test_help_opens_once_without_blocking(self):
        self.window.help_action.trigger()
        dialog = self.window._help_dialog
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.isModal())
        dialog.close()
        self.window.help_action.trigger()
        self.assertIs(self.window._help_dialog, dialog)

    def test_missing_help_file_is_reported(self):
        with (
            patch(
                "views.main_window.help_path",
                return_value=Path("/missing/guida.html"),
            ),
            patch.object(self.window, "show_warning") as show_warning,
        ):
            self.window.help_action.trigger()
        show_warning.assert_called_once()

    def test_help_links_and_documented_shortcuts_are_valid(self):
        anchor_lists = []
        for name in ("guida.html", "guide.html"):
            html = (HELP_DIR / name).read_text(encoding="utf-8")
            anchors = re.findall(r'<a name="([^"]+)"', html)
            anchor_lists.append(anchors)
            links = re.findall(r'href="([^"]+)"', html)
            self.assertTrue(links)
            for link in links:
                self.assertIn(link.removeprefix("#"), anchors)
            for menu in self.window.menuBar().actions():
                for action in menu.menu().actions():
                    if not action.shortcut().isEmpty():
                        self.assertIn(
                            f"<td>{action.shortcut().toString()}</td>", html
                        )
        self.assertEqual(*anchor_lists)

    def test_help_navigation_and_search(self):
        dialog = HelpDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        self.app.processEvents()
        self.assertIn("Avvio rapido", dialog.browser.toPlainText())
        scroll = dialog.browser.verticalScrollBar()

        dialog.browser.setSource(QUrl("#problemi"))
        self.app.processEvents()
        self.assertGreater(scroll.value(), 0)
        self.assertTrue(dialog.back_button.isEnabled())
        dialog.index_button.click()
        self.app.processEvents()
        self.assertLess(scroll.value(), 50)

        dialog.search.setText("known_hosts")
        dialog.find_button.click()
        first = dialog.browser.textCursor().position()
        dialog.find_button.click()
        self.assertGreater(dialog.browser.textCursor().position(), first)
        dialog.search.setText("testo inesistente")
        dialog.find_button.click()
        self.assertIn("Nessun risultato", dialog.result.text())


if __name__ == "__main__":
    unittest.main()
