from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QFormLayout, QLineEdit,
    QSpinBox, QPushButton, QProgressBar, QLabel, QTextEdit, QFileDialog,
    QHBoxLayout
)
from PySide6.QtGui import QIcon

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WordPress Backup Verifier")
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.svg"
        self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(850, 650)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        form = QFormLayout()

        self.host = QLineEdit()
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(22)
        self.username = QLineEdit()
        self.key_file = QLineEdit()
        self.remote_root = QLineEdit()
        self.local_root = QLineEdit()
        self.database = QLineEdit()
        self.parallel = QSpinBox()
        self.parallel.setRange(1, 16)
        self.parallel.setValue(4)

        form.addRow("Server:", self.host)
        form.addRow("Porta SSH:", self.port)
        form.addRow("Utente:", self.username)
        form.addRow("Chiave privata:", self._browse_row(self.key_file, "key"))
        form.addRow("Cartella remota:", self.remote_root)
        form.addRow("Cartella locale:", self._browse_row(self.local_root, "dir"))
        form.addRow("Database SQLite:", self._browse_row(self.database, "save"))
        form.addRow("Operazioni parallele:", self.parallel)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        self.start_button = QPushButton("Avvia scansione e confronto")
        self.cancel_button = QPushButton("Annulla")
        self.cancel_button.setEnabled(False)
        buttons.addWidget(self.start_button)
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

    def _browse_row(self, line_edit, kind):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(line_edit)
        button = QPushButton("Sfoglia…")
        h.addWidget(button)
        if kind == "key":
            button.clicked.connect(lambda: self._choose_file(line_edit))
        elif kind == "dir":
            button.clicked.connect(lambda: self._choose_dir(line_edit))
        else:
            button.clicked.connect(lambda: self._choose_save(line_edit))
        return row

    def _choose_file(self, target):
        path, _ = QFileDialog.getOpenFileName(self, "Seleziona chiave privata")
        if path:
            target.setText(path)

    def _choose_dir(self, target):
        path = QFileDialog.getExistingDirectory(self, "Seleziona cartella")
        if path:
            target.setText(path)

    def _choose_save(self, target):
        path, _ = QFileDialog.getSaveFileName(
            self, "Database SQLite", target.text(), "SQLite (*.sqlite3 *.db)"
        )
        if path:
            target.setText(path)
