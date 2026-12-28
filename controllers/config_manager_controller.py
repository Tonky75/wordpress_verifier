import os

from PySide6.QtCore import QObject, Qt, Slot

from models.config_store import MIN_MASTER_PASSWORD_LENGTH, ConfigStoreError
from models.i18n import tr
from views.connection_form import DEFAULT_CONFIGURATION


def prompt_new_password(view):
    """Ask twice for a new master password; return None if not confirmed."""
    password, accepted = view.prompt_password(
        tr("password.create_title"),
        tr("password.create_text", minimum=MIN_MASTER_PASSWORD_LENGTH),
    )
    if not accepted:
        return None
    if len(password) < MIN_MASTER_PASSWORD_LENGTH:
        view.show_warning(
            tr("password.too_short_title"),
            tr("password.too_short", minimum=MIN_MASTER_PASSWORD_LENGTH),
        )
        return None
    confirmation, confirmed = view.prompt_password(
        tr("password.confirm_title"),
        tr("password.confirm_text"),
    )
    if not confirmed:
        return None
    if password != confirmation:
        view.show_warning(
            tr("password.mismatch_title"),
            tr("password.mismatch"),
        )
        return None
    return password


def _database_key(path):
    return os.path.abspath(os.path.expanduser(path))


class ConfigManagerController(QObject):
    """Drive the configuration manager.

    ``selected`` holds the (name, configuration) pair chosen with "Usa".
    """

    def __init__(self, view, vault, main_configuration):
        super().__init__(view)
        self.view = view
        self.vault = vault
        self.main_configuration = main_configuration
        self.selected = None
        self._current = None
        self._saved_state = None
        view.new_button.clicked.connect(self.new_profile)
        view.capture_button.clicked.connect(self.capture_profile)
        view.duplicate_button.clicked.connect(self.duplicate_profile)
        view.delete_button.clicked.connect(self.delete_profile)
        view.password_button.clicked.connect(self.change_password)
        view.save_button.clicked.connect(self.save_profile)
        view.use_button.clicked.connect(self.use_profile)
        view.close_button.clicked.connect(self.close)
        view.close_requested.connect(self.close)
        view.profiles.itemDoubleClicked.connect(self.use_profile)
        # In coda, perché la domanda sulle modifiche non salvate non può
        # aprirsi mentre la lista sta ancora gestendo il clic.
        view.profiles.currentRowChanged.connect(
            self.on_selection_changed, Qt.ConnectionType.QueuedConnection
        )
        names = self._names()
        self._show(names[0] if names else None)

    def _names(self):
        return sorted(self.vault.profiles, key=str.casefold)

    def _form_state(self):
        return self.view.name.text().strip(), self.view.connection.configuration()

    def _show(self, name):
        """Show a saved profile, or an empty form when ``name`` is None."""
        config = DEFAULT_CONFIGURATION if name is None else self.vault.profiles[name]
        self._current = name
        self.view.name.setText(name or "")
        self.view.connection.set_configuration(config)
        self._saved_state = self._form_state()
        self.view.set_profiles(self._names(), name)
        self.view.status.setText("" if name else tr("profiles.new"))
        self.view.duplicate_button.setEnabled(name is not None)
        self.view.delete_button.setEnabled(name is not None)

    def _show_draft(self, name, config):
        self._show(None)
        self.view.name.setText(name)
        self.view.connection.set_configuration(config)
        self.view.status.setText(tr("profiles.new_unsaved"))
        self.view.name.setFocus()

    def _resolve_unsaved_changes(self):
        """Return True when the form can be replaced."""
        if self._form_state() == self._saved_state:
            return True
        answer = self.view.ask_unsaved_changes()
        if answer == "save":
            return self.save_profile()
        if answer == "discard":
            self._show(self._current)
            return True
        return False

    @Slot()
    def on_selection_changed(self):
        name = self.view.selected_name()
        if name is None or name == self._current:
            return
        if self._resolve_unsaved_changes():
            self._show(name)
        else:
            self.view.set_profiles(self._names(), self._current)

    @Slot()
    def new_profile(self):
        if self._resolve_unsaved_changes():
            self._show(None)
            self.view.name.setFocus()

    @Slot()
    def capture_profile(self):
        if self._resolve_unsaved_changes():
            self._show_draft("", self.main_configuration)

    @Slot()
    def duplicate_profile(self):
        if self._current is None or not self._resolve_unsaved_changes():
            return
        config = self.vault.profiles[self._current]
        self._show_draft(tr("profiles.copy_name", name=self._current), config)

    @Slot()
    def delete_profile(self):
        name = self._current
        if name is None or not self.view.confirm(
            tr("profiles.delete_title"), tr("profiles.delete_question", name=name)
        ):
            return
        try:
            self.vault.delete_profile(name)
        except ConfigStoreError as exc:
            self.view.show_warning(tr("common.delete_failed"), str(exc))
            return
        names = self._names()
        self._show(names[0] if names else None)
        self.view.status.setText(tr("profiles.deleted", name=name))

    @Slot()
    def save_profile(self):
        """Save the form; return whether it was stored."""
        name, config = self._form_state()
        sharing = [
            other for other, other_config in self.vault.profiles.items()
            if other != self._current
            and config["database"]
            and _database_key(other_config["database"])
            == _database_key(config["database"])
        ]
        if sharing and not self.view.confirm(
            tr("profiles.shared_database_title"),
            tr("profiles.shared_database", name=sharing[0]),
        ):
            return False
        try:
            self.vault.save_profile(name, config, previous_name=self._current)
        except ConfigStoreError as exc:
            self.view.show_warning(tr("profiles.save_failed"), str(exc))
            return False
        self._show(name)
        self.view.status.setText(tr("profiles.saved", name=name))
        return True

    @Slot()
    def use_profile(self):
        if not self._resolve_unsaved_changes():
            return
        if self._current is None:
            self.view.status.setText(tr("profiles.select_or_save"))
            return
        self.selected = (self._current, self.vault.profiles[self._current])
        self.view.accept()

    @Slot()
    def change_password(self):
        current, accepted = self.view.prompt_password(
            tr("password.change_title"), tr("password.current")
        )
        if not accepted:
            return
        password = prompt_new_password(self.view)
        if password is None:
            return
        try:
            self.vault.change_password(current, password)
        except ConfigStoreError as exc:
            self.view.show_warning(tr("password.change_failed_title"), str(exc))
            return
        self.view.show_information(
            tr("password.changed_title"),
            tr("password.changed"),
        )

    @Slot()
    def close(self):
        if self._resolve_unsaved_changes():
            self.view.finish_close()
