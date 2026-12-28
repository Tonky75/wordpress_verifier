from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QPushButton, QProgressBar, QLabel,
    QTextEdit, QFileDialog, QHBoxLayout, QMessageBox, QStyle, QToolBar
)

from models.i18n import tr
from views.connection_form import ConnectionForm
from views.help_dialog import HelpDialog, help_path
from views.prompts import PromptsMixin

class MainWindow(PromptsMixin, QMainWindow):
    close_requested = Signal()

    def __init__(self):
        super().__init__()
        self._allow_close = False
        self._help_dialog = None
        self.setWindowTitle("WordPress Backup Verifier")
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app_icon.svg"
        self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(950, 720)

        self._create_actions()
        self._create_toolbar()
        self._create_menus()

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        self.connection = ConnectionForm()
        for field in ConnectionForm.FIELDS:
            setattr(self, field, getattr(self.connection, field))
        layout.addWidget(self.connection)

        self.manage_configs_button = self._action_button(
            self.manage_configs_action
        )
        layout.addWidget(self.manage_configs_button)

        buttons = QHBoxLayout()
        self.start_button = self._action_button(self.start_action)
        self.compare_button = self._action_button(self.compare_action)
        self.cancel_button = self._action_button(self.cancel_action)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.compare_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

        self.status = QLabel(tr("status.ready"))
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)

        self.summary = QLabel(tr("summary.none"))
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)

    def _create_actions(self):
        """Create the commands shared by menus, toolbar and buttons."""
        pixmap = QStyle.StandardPixmap
        self.manage_configs_action = self._action(
            tr("command.configurations"), tr("command.configurations_short"),
            tr("command.configurations_tip"), "Ctrl+G",
            "document-properties", pixmap.SP_FileDialogDetailedView,
        )
        self.start_action = self._action(
            tr("command.start"), tr("command.start_short"),
            tr("command.start_tip"), "F5",
            "media-playback-start", pixmap.SP_MediaPlay,
        )
        self.compare_action = self._action(
            tr("command.compare"), tr("command.compare_short"),
            tr("command.compare_tip"), "Ctrl+E",
            "document-save-as", pixmap.SP_DialogSaveButton,
        )
        self.cancel_action = self._action(
            tr("command.cancel"), tr("command.cancel_short"),
            tr("command.cancel_tip"), None,
            "process-stop", pixmap.SP_BrowserStop,
        )
        self.cancel_action.setEnabled(False)
        self.help_action = self._action(
            tr("command.guide"), tr("command.guide"), tr("command.guide_tip"), "F1",
            "help-contents", pixmap.SP_DialogHelpButton,
        )
        self.help_action.triggered.connect(self.show_help)
        self.about_action = QAction(tr("command.about"), self)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self.about_action.triggered.connect(self.show_about)
        self.quit_action = QAction(tr("command.quit"), self)
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.quit_action.setShortcut("Ctrl+Q")
        self.quit_action.triggered.connect(self.close)

    def _action(self, text, short_text, tip, shortcut, icon_name, fallback):
        icon = QIcon.fromTheme(icon_name, self.style().standardIcon(fallback))
        action = QAction(icon, text, self)
        action.setIconText(short_text)
        if shortcut is not None:
            sequence = QKeySequence(shortcut)
            action.setShortcut(sequence)
            native = sequence.toString(QKeySequence.SequenceFormat.NativeText)
            tip = f"{tip} ({native})"
        action.setToolTip(tip)
        return action

    @staticmethod
    def _action_button(action):
        """Return a button that runs the action and mirrors its state."""
        button = QPushButton(action.text())
        button.setToolTip(action.toolTip())
        button.setEnabled(action.isEnabled())
        button.clicked.connect(action.trigger)
        action.enabledChanged.connect(button.setEnabled)
        return button

    def _create_toolbar(self):
        self.toolbar = QToolBar(tr("command.toolbar"), self)
        self.toolbar.setObjectName("main_toolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        )
        self.toolbar.addAction(self.manage_configs_action)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.start_action)
        self.toolbar.addAction(self.compare_action)
        self.toolbar.addAction(self.cancel_action)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.help_action)
        self.addToolBar(self.toolbar)

    def _create_menus(self):
        file_menu = self.menuBar().addMenu(tr("menu.file"))
        file_menu.addAction(self.manage_configs_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)
        operations_menu = self.menuBar().addMenu(tr("menu.operations"))
        operations_menu.addAction(self.start_action)
        operations_menu.addAction(self.compare_action)
        operations_menu.addSeparator()
        operations_menu.addAction(self.cancel_action)
        view_menu = self.menuBar().addMenu(tr("menu.view"))
        view_menu.addAction(self.toolbar.toggleViewAction())
        self.language_menu = self.menuBar().addMenu(tr("menu.language"))
        help_menu = self.menuBar().addMenu(tr("menu.help"))
        help_menu.addAction(self.help_action)
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    def set_languages(self, choices, selected):
        """Fill the menu; return the action group and the file commands.

        ``choices`` holds (code, name) pairs.
        """
        self.language_menu.clear()
        group = QActionGroup(self.language_menu)
        for code, name in choices:
            action = group.addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            action.setData(code)
            action.setChecked(code == selected)
        self.language_menu.addActions(group.actions())
        self.language_menu.addSeparator()
        commands = [
            self.language_menu.addAction(tr(key))
            for key in (
                "language.load", "language.export", "language.open_folder"
            )
        ]
        return group, commands

    def choose_language_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("language.load"), "", self._language_filter()
        )
        return path

    def choose_template_path(self, default_name):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("language.export"), default_name, self._language_filter()
        )
        return path

    @staticmethod
    def _language_filter():
        return f"{tr('language.file_filter')} (*.lang)"

    def show_help(self):
        path = help_path()
        if not path.is_file():
            self.show_warning(
                tr("guide.unavailable"), tr("guide.file_missing", path=path)
            )
            return
        if self._help_dialog is None:
            self._help_dialog = HelpDialog(self)
        self._help_dialog.show()
        self._help_dialog.raise_()
        self._help_dialog.activateWindow()

    def show_about(self):
        QMessageBox.about(
            self,
            tr("command.about"),
            "<h3>WordPress Backup Verifier</h3>"
            f"<p>{escape(tr('about.description'))}</p>"
            f"<p>{escape(tr('about.license'))}</p>",
        )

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
            self, tr("window.export_report"), str(default_path), "Excel (*.xlsx)"
        )
        return path
