from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QVBoxLayout
)

from models.config_store import MAX_PROFILE_NAME_LENGTH
from models.i18n import tr
from views.connection_form import ConnectionForm
from views.prompts import PromptsMixin


class ConfigManagerDialog(PromptsMixin, QDialog):
    close_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("manager.title"))
        self.resize(900, 480)

        self.profiles = QListWidget()
        self.new_button = self._button(tr("manager.new"))
        self.capture_button = self._button(tr("manager.capture"))
        self.capture_button.setToolTip(tr("manager.capture_tip"))
        self.duplicate_button = self._button(tr("manager.duplicate"))
        self.delete_button = self._button(tr("manager.delete"))
        list_buttons = QGridLayout()
        list_buttons.addWidget(self.new_button, 0, 0)
        list_buttons.addWidget(self.capture_button, 0, 1)
        list_buttons.addWidget(self.duplicate_button, 1, 0)
        list_buttons.addWidget(self.delete_button, 1, 1)
        left = QVBoxLayout()
        left.addWidget(QLabel(tr("manager.list")))
        left.addWidget(self.profiles)
        left.addLayout(list_buttons)

        self.name = QLineEdit()
        self.name.setMaxLength(MAX_PROFILE_NAME_LENGTH)
        self.connection = ConnectionForm()
        name_row = QFormLayout()
        name_row.addRow(tr("manager.name"), self.name)
        self.status = QLabel()
        right = QVBoxLayout()
        right.addLayout(name_row)
        right.addWidget(self.connection)
        right.addWidget(self.status)
        right.addStretch()

        self.password_button = self._button(tr("manager.change_password"))
        self.save_button = self._button(tr("manager.save"))
        self.use_button = self._button(tr("manager.use"))
        self.close_button = self._button(tr("manager.close"))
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
