import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from models.database import Database
from models.report import generate_comparison_report


class ComparisonCancelled(Exception):
    pass


class ComparisonWorker(QThread):
    progress = Signal(int, str)
    completed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, database_path, output_path):
        super().__init__()
        self.database_path = str(database_path)
        self.output_path = str(output_path)
        self._cancel_event = threading.Event()
        self._phase = "Avvio confronto"

    def cancel(self):
        self._cancel_event.set()

    def check_cancelled(self):
        if self._cancel_event.is_set():
            raise ComparisonCancelled("Confronto annullato dall'utente.")

    def report_progress(self, phase, done, total):
        if phase == "comparison":
            value = 5 + int(55 * done / max(total, 1))
            label = "Confronto database"
        else:
            value = 60 + int(35 * done / max(total, 1))
            label = "Esportazione Excel"
        self._phase = f"{label}: {done}/{total}"
        self.progress.emit(value, self._phase)

    def run(self):
        try:
            database_path = Path(self.database_path).expanduser()
            if not database_path.is_file():
                raise FileNotFoundError(
                    f"Database non trovato: {database_path}"
                )
            self.check_cancelled()
            self._phase = "Lettura database"
            self.progress.emit(0, "Lettura dei risultati dal database...")
            database = Database(database_path)
            comparison, report_path = generate_comparison_report(
                database,
                self.output_path,
                check_cancelled=self.check_cancelled,
                progress_callback=self.report_progress,
            )
            self.progress.emit(100, "Confronto e rapporto Excel completati.")
            self.completed.emit({
                "scan_id": comparison["scan_id"],
                "comparison": comparison,
                "report_path": report_path,
            })
        except ComparisonCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(
                f"Fase: {self._phase}\n"
                f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}"
            )
