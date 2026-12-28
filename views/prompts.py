from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from models.i18n import tr


class PromptsMixin:
    """Modal messages and questions shared by the application windows."""

    def show_warning(self, title, message):
        QMessageBox.warning(self, title, message)

    def show_information(self, title, message):
        QMessageBox.information(self, title, message)

    def confirm(self, title, message):
        answer = QMessageBox.question(
            self,
            title,
            message,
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

    def ask_unlock_failed(self, message):
        """Return "retry", "reset" or "cancel"."""
        return self._ask(
            tr("unlock.failed_title"),
            message,
            (
                ("retry", tr("unlock.retry"), QMessageBox.ButtonRole.AcceptRole),
                (
                    "reset", tr("unlock.reset"),
                    QMessageBox.ButtonRole.DestructiveRole,
                ),
                ("cancel", tr("common.cancel"), QMessageBox.ButtonRole.RejectRole),
            ),
        )

    def ask_unsaved_changes(self):
        """Return "save", "discard" or "cancel"."""
        return self._ask(
            tr("unsaved.title"),
            tr("unsaved.text"),
            (
                ("save", tr("common.save"), QMessageBox.ButtonRole.AcceptRole),
                (
                    "discard", tr("unsaved.discard"),
                    QMessageBox.ButtonRole.DestructiveRole,
                ),
                ("cancel", tr("common.cancel"), QMessageBox.ButtonRole.RejectRole),
            ),
        )

    def _ask(self, title, message, choices):
        """Show the choices; the first is the default, the last the escape."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(message)
        buttons = [
            (box.addButton(text, role), result) for result, text, role in choices
        ]
        box.setDefaultButton(buttons[0][0])
        box.setEscapeButton(buttons[-1][0])
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        return next(
            (result for button, result in buttons if button is clicked),
            choices[-1][0],
        )
