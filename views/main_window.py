from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QFormLayout, QLineEdit,
    QSpinBox, QPushButton, QProgressBar, QLabel, QTextEdit, QFileDialog,
    QHBoxLayout, QMessageBox, QInputDialog
)

class MainWindow(QMainWindow):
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
        form = QFormLayout()

        self.host = QLineEdit()
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(22)
        self.username = QLineEdit()
        self.key_file = QLineEdit()
        self.key_passphrase = QLineEdit()
        self.key_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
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
        form.addRow("Passphrase chiave (opzionale):", self.key_passphrase)
        form.addRow("Cartella remota:", self.remote_root)
        form.addRow("Cartella locale:", self._browse_row(self.local_root, "dir"))
        form.addRow("Database SQLite:", self._browse_row(self.database, "save"))
        form.addRow("Operazioni parallele:", self.parallel)
        layout.addLayout(form)

        config_buttons = QHBoxLayout()
        self.load_config_button = QPushButton("Carica configurazione cifrata")
        self.save_config_button = QPushButton("Salva configurazione cifrata")
        self.delete_config_button = QPushButton("Elimina configurazione salvata")
        config_buttons.addWidget(self.load_config_button)
        config_buttons.addWidget(self.save_config_button)
        config_buttons.addWidget(self.delete_config_button)
        layout.addLayout(config_buttons)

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

    def choose_report_path(self, default_path):
        path, _ = QFileDialog.getSaveFileName(
            self, "Esporta rapporto Excel", str(default_path), "Excel (*.xlsx)"
        )
        return path

    def show_warning(self, title, message):
        QMessageBox.warning(self, title, message)

    def show_information(self, title, message):
        QMessageBox.information(self, title, message)

    def confirm_delete_config(self):
        answer = QMessageBox.question(
            self,
            "Elimina configurazione",
            "Eliminare il file della configurazione cifrata?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def prompt_password(self, title, message):
        return QInputDialog.getText(
            self,
            title,
            message,
            QLineEdit.EchoMode.Password,
        )
