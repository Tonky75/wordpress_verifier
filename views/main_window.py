from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QPushButton, QProgressBar, QLabel,
    QTextEdit, QFileDialog, QHBoxLayout, QMessageBox, QStyle, QToolBar
)

from views.connection_form import ConnectionForm
from views.help_dialog import HELP_PATH, HelpDialog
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

    def _create_actions(self):
        """Create the commands shared by menus, toolbar and buttons."""
        pixmap = QStyle.StandardPixmap
        self.manage_configs_action = self._action(
            "Gestione configurazioni…", "Configurazioni",
            "Salva e richiama i dati di più siti", "Ctrl+G",
            "document-properties", pixmap.SP_FileDialogDetailedView,
        )
        self.start_action = self._action(
            "Avvia scansione e confronto", "Avvia scansione",
            "Confronta il backup locale con il server", "F5",
            "media-playback-start", pixmap.SP_MediaPlay,
        )
        self.compare_action = self._action(
            "Confronta database / Esporta Excel", "Esporta Excel",
            "Crea il rapporto dai risultati già salvati", "Ctrl+E",
            "document-save-as", pixmap.SP_DialogSaveButton,
        )
        self.cancel_action = self._action(
            "Annulla operazione", "Annulla",
            "Interrompe l'operazione in corso", None,
            "process-stop", pixmap.SP_BrowserStop,
        )
        self.cancel_action.setEnabled(False)
        self.help_action = self._action(
            "Guida", "Guida", "Apre la guida dell'applicazione", "F1",
            "help-contents", pixmap.SP_DialogHelpButton,
        )
        self.help_action.triggered.connect(self.show_help)
        self.about_action = QAction("Informazioni", self)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self.about_action.triggered.connect(self.show_about)
        self.quit_action = QAction("Esci", self)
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
        self.toolbar = QToolBar("Mostra toolbar", self)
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
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.manage_configs_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)
        operations_menu = self.menuBar().addMenu("&Operazioni")
        operations_menu.addAction(self.start_action)
        operations_menu.addAction(self.compare_action)
        operations_menu.addSeparator()
        operations_menu.addAction(self.cancel_action)
        view_menu = self.menuBar().addMenu("&Visualizza")
        view_menu.addAction(self.toolbar.toggleViewAction())
        help_menu = self.menuBar().addMenu("&Aiuto")
        help_menu.addAction(self.help_action)
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    def show_help(self):
        if not HELP_PATH.is_file():
            self.show_warning(
                "Guida non disponibile", f"File della guida non trovato: {HELP_PATH}"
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
            "Informazioni",
            "<h3>WordPress Backup Verifier</h3>"
            "<p>Confronta i file di un backup WordPress locale con quelli "
            "presenti sul server, senza modificarli.</p>"
            "<p>Software libero distribuito secondo la GNU General Public "
            "License, versione 3 o successiva, senza alcuna garanzia. "
            "Il testo è nel file LICENSE.</p>",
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
            self, "Esporta rapporto Excel", str(default_path), "Excel (*.xlsx)"
        )
        return path
