from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser,
    QVBoxLayout
)

from models.i18n import base_language, current_language, tr

HELP_DIR = Path(__file__).resolve().parent.parent / "help"


def help_path():
    """Return the Italian guide for Italian texts, or else the English one."""
    italian = base_language(current_language()) == "it"
    return HELP_DIR / ("guida.html" if italian else "guide.html")


class HelpDialog(QDialog):
    """Offline guide with index and text search; it does not block the app."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("guide.title"))
        self.resize(780, 640)

        self.browser = QTextBrowser()
        self.browser.setSource(QUrl.fromLocalFile(str(help_path())))

        self.index_button = QPushButton(tr("guide.index"))
        self.back_button = QPushButton(tr("guide.back"))
        self.back_button.setEnabled(False)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("guide.search"))
        self.search.setClearButtonEnabled(True)
        self.find_button = QPushButton(tr("guide.find_next"))
        self.result = QLabel()
        for button in (self.index_button, self.back_button, self.find_button):
            button.setAutoDefault(False)

        bar = QHBoxLayout()
        bar.addWidget(self.index_button)
        bar.addWidget(self.back_button)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.find_button)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.browser)
        layout.addWidget(self.result)

        self.index_button.clicked.connect(self.show_index)
        self.back_button.clicked.connect(self.browser.backward)
        self.browser.backwardAvailable.connect(self.back_button.setEnabled)
        self.search.returnPressed.connect(self.find_next)
        self.search.textChanged.connect(lambda: self.result.clear())
        self.find_button.clicked.connect(self.find_next)
        shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        shortcut.activated.connect(self.focus_search)

    def show_index(self):
        self.browser.setSource(QUrl("#indice"))

    def focus_search(self):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def find_next(self):
        text = self.search.text().strip()
        if not text:
            return
        found = self.browser.find(text)
        if not found:
            # Riparte dall'inizio, senza perdere la posizione se non c'è nulla.
            previous = self.browser.textCursor()
            self.browser.moveCursor(QTextCursor.MoveOperation.Start)
            found = self.browser.find(text)
            if not found:
                self.browser.setTextCursor(previous)
        self.result.setText("" if found else tr("guide.not_found", text=text))
