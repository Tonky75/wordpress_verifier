import sys
from PySide6.QtWidgets import QApplication
from controllers.language_controller import (
    LanguageController,
    apply_startup_language,
)
from controllers.main_controller import MainController
from models.settings import Settings
from views.main_window import MainWindow

def main():
    app = QApplication(sys.argv)
    settings = Settings()
    apply_startup_language(app, settings)
    window = MainWindow()
    controller = MainController(window)
    LanguageController(window, settings)
    app.aboutToQuit.connect(controller.shutdown)
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
