from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QSpinBox,
    QWidget
)

DEFAULT_CONFIGURATION = {
    "host": "",
    "port": 22,
    "username": "",
    "key_file": "",
    "key_passphrase": "",
    "remote_root": "",
    "local_root": "",
    "database": "",
    "parallel": 4,
}


class ConnectionForm(QWidget):
    """Connection and path fields, used by the main window and the manager."""

    FIELDS = tuple(DEFAULT_CONFIGURATION)

    def __init__(self, parent=None):
        super().__init__(parent)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)

        self.host = QLineEdit()
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.username = QLineEdit()
        self.key_file = QLineEdit()
        self.key_passphrase = QLineEdit()
        self.key_passphrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.remote_root = QLineEdit()
        self.local_root = QLineEdit()
        self.database = QLineEdit()
        self.parallel = QSpinBox()
        self.parallel.setRange(1, 16)

        form.addRow("Server:", self.host)
        form.addRow("Porta SSH:", self.port)
        form.addRow("Utente:", self.username)
        form.addRow(
            "Chiave privata:", self._browse_row(self.key_file, self._choose_file)
        )
        form.addRow("Passphrase chiave (opzionale):", self.key_passphrase)
        form.addRow("Cartella remota:", self.remote_root)
        form.addRow(
            "Cartella locale:", self._browse_row(self.local_root, self._choose_dir)
        )
        form.addRow(
            "Database SQLite:", self._browse_row(self.database, self._choose_save)
        )
        form.addRow("Operazioni parallele:", self.parallel)
        self.set_configuration(DEFAULT_CONFIGURATION)

    def configuration(self):
        result = {}
        for field in self.FIELDS:
            widget = getattr(self, field)
            if isinstance(widget, QSpinBox):
                result[field] = widget.value()
            elif field == "key_passphrase":
                result[field] = widget.text()
            else:
                result[field] = widget.text().strip()
        return result

    def set_configuration(self, config):
        for field in self.FIELDS:
            widget = getattr(self, field)
            value = config.get(field, DEFAULT_CONFIGURATION[field])
            if isinstance(widget, QSpinBox):
                widget.setValue(value)
            else:
                widget.setText(value)

    def _browse_row(self, line_edit, choose):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(line_edit)
        button = QPushButton("Sfoglia…")
        # In una finestra di dialogo Invio attiverebbe questo pulsante.
        button.setAutoDefault(False)
        button.clicked.connect(lambda: choose(line_edit))
        layout.addWidget(button)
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
