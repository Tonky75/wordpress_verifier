from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QSpinBox,
    QWidget
)

from models.i18n import tr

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

        form.addRow(tr("form.host"), self.host)
        form.addRow(tr("form.port"), self.port)
        form.addRow(tr("form.username"), self.username)
        form.addRow(
            tr("form.key_file"), self._browse_row(self.key_file, self._choose_file)
        )
        form.addRow(tr("form.key_passphrase"), self.key_passphrase)
        form.addRow(tr("form.remote_root"), self.remote_root)
        form.addRow(
            tr("form.local_root"), self._browse_row(self.local_root, self._choose_dir)
        )
        form.addRow(
            tr("form.database"), self._browse_row(self.database, self._choose_save)
        )
        form.addRow(tr("form.parallel"), self.parallel)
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
        button = QPushButton(tr("form.browse"))
        # In una finestra di dialogo Invio attiverebbe questo pulsante.
        button.setAutoDefault(False)
        button.clicked.connect(lambda: choose(line_edit))
        layout.addWidget(button)
        return row

    def _choose_file(self, target):
        path, _ = QFileDialog.getOpenFileName(self, tr("form.choose_key"))
        if path:
            target.setText(path)

    def _choose_dir(self, target):
        path = QFileDialog.getExistingDirectory(self, tr("form.choose_folder"))
        if path:
            target.setText(path)

    def _choose_save(self, target):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("form.choose_database"), target.text(), "SQLite (*.sqlite3 *.db)"
        )
        if path:
            target.setText(path)
