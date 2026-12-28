from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QPushButton, QProgressBar, QLabel,
    QTextEdit, QFileDialog, QHBoxLayout
)

from views.connection_form import ConnectionForm
from views.prompts import PromptsMixin

class MainWindow(PromptsMixin, QMainWindow):
    close_requested = Signal()

    def __init__(self):
        super().__init__()
        self._allow_close = False
        self.setWindowTitle("WordPress Backup Verifier")
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.svg"
        self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(950, 720)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.connection = ConnectionForm()
        for field in ConnectionForm.FIELDS:
            setattr(self, field, getattr(self.connection, field))
        layout.addWidget(self.connection)

        self.manage_configs_button = QPushButton("Gestione configurazioni…")
        layout.addWidget(self.manage_configs_button)

        buttons = QHBoxLayout()
        self.start_button = QPushButton("Avvia scansione e confronto")
        self.compare_button = QPushButton("Confronta database / Esporta Excel")
        self.cancel_button = QPushButton("Annulla")
        self.cancel_button.setEnabled(False)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.compare_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

        self.status = QLabel("Pronto.")
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)

        self.summary = QLabel("Nessuna scansione eseguita.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

    def allow_close(self):
        self._allow_close = True

    def closeEvent(self, event):
        if self._allow_close:
            event.accept()
            return

        self.close_requested.emit()
        if self._allow_close:
            event.accept()
        else:
            event.ignore()

    def choose_report_path(self, default_path):
        path, _ = QFileDialog.getSaveFileName(
            self, "Esporta rapporto Excel", str(default_path), "Excel (*.xlsx)"
        )
        return path
