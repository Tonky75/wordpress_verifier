from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QVBoxLayout
)

from models.config_store import MAX_PROFILE_NAME_LENGTH
from views.connection_form import ConnectionForm
from views.prompts import PromptsMixin


class ConfigManagerDialog(PromptsMixin, QDialog):
    close_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Gestione configurazioni")
        self.resize(900, 480)

        self.profiles = QListWidget()
        self.new_button = self._button("Nuova")
        self.capture_button = self._button("Dai campi attuali")
        self.capture_button.setToolTip(
            "Crea una configurazione con i valori della finestra principale"
        )
        self.duplicate_button = self._button("Duplica")
        self.delete_button = self._button("Elimina")
        list_buttons = QGridLayout()
        list_buttons.addWidget(self.new_button, 0, 0)
        list_buttons.addWidget(self.capture_button, 0, 1)
        list_buttons.addWidget(self.duplicate_button, 1, 0)
        list_buttons.addWidget(self.delete_button, 1, 1)
        left = QVBoxLayout()
        left.addWidget(QLabel("Configurazioni salvate:"))
        left.addWidget(self.profiles)
        left.addLayout(list_buttons)

        self.name = QLineEdit()
        self.name.setMaxLength(MAX_PROFILE_NAME_LENGTH)
        self.connection = ConnectionForm()
        name_row = QFormLayout()
        name_row.addRow("Nome:", self.name)
        self.status = QLabel()
        right = QVBoxLayout()
        right.addLayout(name_row)
        right.addWidget(self.connection)
        right.addWidget(self.status)
        right.addStretch()

        self.password_button = self._button("Cambia password principale…")
        self.save_button = self._button("Salva")
        self.use_button = self._button("Usa")
        self.close_button = self._button("Chiudi")
        actions = QHBoxLayout()
        actions.addWidget(self.password_button)
        actions.addStretch()
        actions.addWidget(self.save_button)
        actions.addWidget(self.use_button)
        actions.addWidget(self.close_button)

        columns = QHBoxLayout()
        columns.addLayout(left, 1)
        columns.addLayout(right, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(columns)
        layout.addLayout(actions)

    @staticmethod
    def _button(text):
        button = QPushButton(text)
        button.setAutoDefault(False)
        return button

    def set_profiles(self, names, current):
        """Refresh the list without reporting a selection change."""
        self.profiles.blockSignals(True)
        self.profiles.clear()
        self.profiles.addItems(names)
        self.profiles.setCurrentRow(names.index(current) if current else -1)
        self.profiles.blockSignals(False)

    def selected_name(self):
        item = self.profiles.currentItem()
        return item.text() if item is not None else None

    def reject(self):
        # Esc e la chiusura della finestra passano dal controllo delle
        # modifiche non salvate.
        self.close_requested.emit()

    def finish_close(self):
        super().reject()
