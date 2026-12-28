from PySide6.QtCore import (
    QLibraryInfo, QLocale, QObject, Qt, QTranslator, QUrl, Slot
)
from PySide6.QtGui import QDesktopServices

from models import i18n
from models.i18n import AUTOMATIC, LanguageError, tr

MAX_LISTED_PROBLEMS = 10


def apply_startup_language(app, settings):
    """Activate the language for this run; call it before creating windows."""
    languages = i18n.available_languages(settings.languages_dir)
    code = i18n.resolve_language(
        settings.language(), QLocale.system().uiLanguages(), languages
    )
    i18n.set_language(code, languages)
    # Pulsanti e finestre standard di Qt, ad esempio "Sì" e "Apri".
    translator = QTranslator(app)
    directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{i18n.base_language(code)}", directory):
        app.installTranslator(translator)
    return code


class LanguageController(QObject):
    """Drive the language menu. Choices take effect at the next start."""

    def __init__(self, view, settings):
        super().__init__(view)
        self.view = view
        self.settings = settings
        self._refresh()

    def _refresh(self):
        languages = i18n.available_languages(self.settings.languages_dir)
        choices = [(AUTOMATIC, tr("language.automatic"))]
        for language in languages:
            name = language.name
            if not language.builtin:
                name = f"{name} ({language.code})"
            choices.append((language.code, name))
        selected = self.settings.language()
        if selected not in {code for code, _name in choices}:
            selected = AUTOMATIC
        self._group, commands = self.view.set_languages(choices, selected)
        self._group.triggered.connect(self.choose_language)
        # In coda: aggiornare il menù elimina la voce che ha dato il comando.
        for action, slot in zip(
            commands, (self.load_file, self.export_file, self.open_folder)
        ):
            action.triggered.connect(slot, Qt.ConnectionType.QueuedConnection)

    def _save(self, code):
        try:
            self.settings.save_language(code)
        except LanguageError as exc:
            self.view.show_warning(tr("language.failed_title"), str(exc))
            return False
        return True

    def choose_language(self, action):
        code = action.data()
        previous = self.settings.language()
        if code == previous:
            return
        if self._save(code):
            self.view.show_information(
                tr("language.restart_title"), tr("language.restart")
            )
            return
        for other in self._group.actions():
            other.setChecked(other.data() == previous)

    @Slot()
    def load_file(self):
        source = self.view.choose_language_file()
        if not source:
            return
        try:
            target = i18n.import_target(source, self.settings.languages_dir)
            i18n.read_language_file(source)
            code = target.name.removesuffix(i18n.LANG_SUFFIX)
            if target.exists() and not self.view.confirm(
                tr("language.load"), tr("language.replace", code=code)
            ):
                return
            checked = i18n.import_language(source, self.settings.languages_dir)
        except LanguageError as exc:
            self.view.show_warning(tr("language.failed_title"), str(exc))
            return
        message = f"{self._describe(checked)}\n\n{tr('language.use_question')}"
        if self.view.confirm(tr("language.loaded_title"), message):
            self._save(code)
        self._refresh()

    @staticmethod
    def _describe(checked):
        valid = len(checked.texts)
        total = valid + len(checked.missing_keys) + len(checked.wrong_placeholders)
        if valid == total:
            lines = [tr("language.loaded_complete", total=total)]
        else:
            lines = [tr("language.loaded", valid=valid, total=total)]
        for key, items in (
            ("language.invalid_lines", checked.invalid_lines),
            ("language.unknown_keys", checked.unknown_keys),
            ("language.wrong_placeholders", checked.wrong_placeholders),
        ):
            if items:
                shown = ", ".join(map(str, items[:MAX_LISTED_PROBLEMS]))
                if len(items) > MAX_LISTED_PROBLEMS:
                    shown += ", …"
                lines.append(tr(key, items=shown))
        return "\n".join(lines)

    @Slot()
    def export_file(self):
        code = i18n.current_language()
        if code in i18n.BUILTIN_LANGUAGES:
            code = f"{code}-custom"
        path = self.view.choose_template_path(f"{code}{i18n.LANG_SUFFIX}")
        if not path:
            return
        if not path.endswith(i18n.LANG_SUFFIX):
            path += i18n.LANG_SUFFIX
        try:
            i18n.export_template(path)
        except LanguageError as exc:
            self.view.show_warning(tr("language.export"), str(exc))
            return
        self.view.show_information(
            tr("language.exported_title"), tr("language.exported", path=path)
        )

    @Slot()
    def open_folder(self):
        directory = self.settings.languages_dir
        try:
            directory.mkdir(parents=True, exist_ok=True)
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))
        except OSError:
            opened = False
        if not opened:
            self.view.show_warning(
                tr("menu.language").replace("&", ""),
                tr("language.folder_failed", path=directory),
            )
