from pathlib import Path

from PySide6.QtCore import QObject, Slot

from controllers.config_manager_controller import (
    ConfigManagerController,
    prompt_new_password,
)
from models.config_store import ConfigStore, ConfigStoreError
from models.report import default_report_path
from views.config_manager import ConfigManagerDialog
from workers.comparison_worker import ComparisonWorker
from workers.scan_worker import ScanWorker

class MainController(QObject):
    def __init__(self, view, config_store=None):
        super().__init__(view)
        self.view = view
        self.config_store = config_store or ConfigStore()
        self.worker = None
        self.comparison_worker = None
        self._scan_active = False
        self._comparison_active = False
        self._closing = False
        self._last_phase_message = None
        self.view.start_action.triggered.connect(self.start_scan)
        self.view.compare_action.triggered.connect(self.start_comparison)
        self.view.manage_configs_action.triggered.connect(
            self.open_config_manager
        )
        self.view.cancel_action.triggered.connect(self.cancel_scan)
        self.view.close_requested.connect(self.request_close)

    def _unlock_configurations(self):
        """Ask for the master password; return None if the user gives up."""
        if not self.config_store.exists():
            password = prompt_new_password(self.view)
            return None if password is None else self.config_store.create(password)
        while True:
            password, accepted = self.view.prompt_password(
                "Sblocca configurazioni",
                "Inserisci la password principale. "
                "La password non viene memorizzata.",
            )
            if not accepted:
                return None
            try:
                return self.config_store.unlock(password)
            except ConfigStoreError as exc:
                message = str(exc)
            if self.config_store.backup_path.exists():
                message += (
                    "\n\nCopia di sicurezza cifrata disponibile: "
                    f"{self.config_store.backup_path}"
                )
            action = self.view.ask_unlock_failed(message)
            if action == "reset":
                self._delete_all_configurations()
            if action != "retry":
                return None

    def _delete_all_configurations(self):
        if not self.view.confirm(
            "Elimina tutte le configurazioni",
            "Eliminare definitivamente tutte le configurazioni salvate e le "
            "relative copie di sicurezza? Non potranno essere recuperate.",
        ):
            return
        try:
            self.config_store.delete()
        except ConfigStoreError as exc:
            self.view.show_warning("Eliminazione non riuscita", str(exc))
            return
        self.view.status.setText("Configurazioni eliminate.")
        self.view.log.append("Configurazioni eliminate.")

    @Slot()
    def open_config_manager(self):
        try:
            vault = self._unlock_configurations()
        except ConfigStoreError as exc:
            self.view.show_warning("Configurazioni non disponibili", str(exc))
            return
        if vault is None:
            return
        dialog = ConfigManagerDialog(self.view)
        try:
            manager = ConfigManagerController(
                dialog, vault, self.view.connection.configuration()
            )
            dialog.exec()
        finally:
            vault.close()
            dialog.deleteLater()
        if manager.selected is None:
            return
        name, config = manager.selected
        self.view.connection.set_configuration(config)
        message = f"Configurazione «{name}» caricata."
        self.view.status.setText(message)
        self.view.log.append(message)

    def cancel_scan(self):
        if self._scan_active and self.worker:
            worker = self.worker
            operation = "scansione"
        elif self._comparison_active and self.comparison_worker:
            worker = self.comparison_worker
            operation = "confronto"
        else:
            return
        if worker:
            self.view.cancel_action.setEnabled(False)
            self.view.status.setText("Annullamento in corso...")
            self.view.log.append(f"Richiesta di annullamento {operation} inviata.")
            worker.cancel()

    @Slot()
    def request_close(self):
        if self._closing:
            return
        if not self._scan_active and not self._comparison_active:
            self.view.allow_close()
            return

        self._closing = True
        self.view.start_action.setEnabled(False)
        self.view.compare_action.setEnabled(False)
        self.view.cancel_action.setEnabled(False)
        self.view.status.setText("Annullamento operazione per chiusura...")
        self.view.log.append("Chiusura richiesta: annullamento dell'operazione.")
        if self.worker and self._scan_active:
            self.worker.cancel()
        if self.comparison_worker and self._comparison_active:
            self.comparison_worker.cancel()

    @Slot()
    def on_worker_finished(self):
        self._scan_active = False
        self._finish_close_if_ready()

    @Slot()
    def on_comparison_worker_finished(self):
        self._comparison_active = False
        self._finish_close_if_ready()

    def _finish_close_if_ready(self):
        if self._closing and not self._scan_active and not self._comparison_active:
            if self.worker:
                self.worker.wait()
            if self.comparison_worker:
                self.comparison_worker.wait()
            self.view.allow_close()
            self.view.close()
        elif not self._closing:
            self.view.start_action.setEnabled(True)
            self.view.compare_action.setEnabled(True)
            self.view.cancel_action.setEnabled(False)

    @Slot()
    def shutdown(self):
        if self.worker and self._scan_active:
            self.worker.cancel()
            self.worker.wait()
            self._scan_active = False
        if self.comparison_worker and self._comparison_active:
            self.comparison_worker.cancel()
            self.comparison_worker.wait()
            self._comparison_active = False

    def start_scan(self):
        if self._scan_active or self._comparison_active:
            return
        cfg = self.view.connection.configuration()
        if not all((cfg["host"], cfg["username"], cfg["remote_root"],
                    cfg["local_root"], cfg["database"], cfg["key_file"])):
            self.view.status.setText("Compila tutti i campi.")
            return

        self.view.start_action.setEnabled(False)
        self.view.compare_action.setEnabled(False)
        self.view.cancel_action.setEnabled(True)
        self.view.progress.setValue(0)
        self.view.log.clear()
        self._last_phase_message = None
        self.view.summary.setText("Scansione in corso...")
        self.view.status.setText("Avvio...")
        self.worker = ScanWorker(cfg)
        self.worker.progress.connect(self.on_progress)
        self.worker.completed.connect(self.on_completed)
        self.worker.failed.connect(self.on_failed)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.finished.connect(self.on_worker_finished)
        self._scan_active = True
        self.worker.start()

    def start_comparison(self):
        if self._scan_active or self._comparison_active:
            return
        database_path = Path(self.view.database.text().strip()).expanduser()
        if not database_path.is_file():
            message = f"Database non trovato: {database_path}"
            self.view.status.setText(message)
            self.view.log.append(message)
            self.view.show_warning("Database non trovato", message)
            return

        default_report = default_report_path(database_path)
        output_path = self.view.choose_report_path(default_report)
        if not output_path:
            return
        if Path(output_path).suffix.lower() != ".xlsx":
            output_path = f"{output_path}.xlsx"

        self.view.start_action.setEnabled(False)
        self.view.compare_action.setEnabled(False)
        self.view.cancel_action.setEnabled(True)
        self.view.progress.setValue(0)
        self.view.log.clear()
        self._last_phase_message = None
        self.view.summary.setText("Confronto in corso...")
        self.view.status.setText("Avvio confronto...")

        self.comparison_worker = ComparisonWorker(database_path, output_path)
        self.comparison_worker.progress.connect(self.on_progress)
        self.comparison_worker.completed.connect(self.on_comparison_completed)
        self.comparison_worker.failed.connect(self.on_comparison_failed)
        self.comparison_worker.cancelled.connect(self.on_comparison_cancelled)
        self.comparison_worker.finished.connect(
            self.on_comparison_worker_finished
        )
        self._comparison_active = True
        self.comparison_worker.start()

    @Slot(int, str)
    def on_progress(self, value, message):
        if self._closing:
            return
        if value < 0:
            self.view.progress.setRange(0, 0)
        else:
            if self.view.progress.maximum() == 0:
                self.view.progress.setRange(0, 100)
            self.view.progress.setValue(value)
        self.view.status.setText(message)
        if not message.startswith((
            "Hash locale:", "Hash remoto SFTP:", "Directory SFTP:"
        )):
            if message != self._last_phase_message:
                self.view.log.append(message)
                self._last_phase_message = message

    @Slot(object)
    def on_completed(self, result):
        if self._closing:
            return
        self.view.start_action.setEnabled(True)
        self.view.cancel_action.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        comp = result["comparison"]
        summary = (
            f"Scansione: {result['scan_id']}\n"
            f"File elaborati: {result['local_ok']} locali, {result['remote_ok']} remoti.\n"
            f"Identici (SHA-256): {comp['identical']}\n"
            f"Solo remoti: {len(comp['only_remote'])}\n"
            f"Solo locali: {len(comp['only_local'])}\n"
            f"Hash differenti: {len(comp['different'])}\n"
            f"Non verificati: {len(comp['unverified'])}"
        )
        self.view.summary.setText(summary)
        self.view.log.append(summary)
        self.view.log.append(f"Rapporto Excel: {result['report_path']}")
        if result["local_errors"] or result["remote_errors"]:
            self.view.log.append("\nERRORI:")
            for error in result["local_errors"][:30] + result["remote_errors"][:30]:
                self.view.log.append(error)
            self.view.status.setText("Completato con errori: verifica il registro.")
        else:
            self.view.status.setText("Completato correttamente.")

        for title, items in (
            ("Presenti solo sul server", comp["only_remote"]),
            ("Presenti solo in locale", comp["only_local"]),
            ("Hash differenti", comp["different"]),
            ("Non verificati per errori di lettura", comp["unverified"]),
        ):
            if items:
                self.view.log.append("\n" + title + ":")
                self.view.log.append("\n".join(items[:500]))

    @Slot(object)
    def on_comparison_completed(self, result):
        if self._closing:
            return
        comparison = result["comparison"]
        summary = (
            f"Confronto database: scansione {result['scan_id']}\n"
            f"File remoti: {comparison['remote_count']}; "
            f"file locali: {comparison['local_count']}.\n"
            f"Identici: {comparison['identical']}; "
            f"solo remoti: {len(comparison['only_remote'])}; "
            f"solo locali: {len(comparison['only_local'])}; "
            f"differenti: {len(comparison['different'])}; "
            f"non verificati: {len(comparison['unverified'])}.\n"
            f"Stato scansione: {comparison['status_label']}"
            f" (inizio: {comparison['started_at'] or 'non disponibile'}).\n"
            + "".join(f"ATTENZIONE: {text}\n" for text in comparison["warnings"])
            +
            f"Rapporto Excel: {result['report_path']}"
        )
        self.view.summary.setText(summary)
        self.view.log.append(summary)
        if comparison["warnings"] or comparison["unverified"]:
            self.view.status.setText(
                "Rapporto creato con avvisi: verifica il riepilogo."
            )
        else:
            self.view.status.setText("Confronto e rapporto Excel completati.")

    @Slot(str)
    def on_comparison_failed(self, message):
        if self._closing:
            return
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        first_line = message.splitlines()[0] if message else "Errore non specificato"
        self.view.status.setText(f"Confronto non completato. {first_line}")
        self.view.log.append("ERRORE:\n" + message)

    @Slot()
    def on_comparison_cancelled(self):
        if self._closing:
            return
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        self.view.progress.setValue(0)
        self.view.status.setText("Confronto annullato.")
        self.view.log.append("Confronto annullato.")
        self.view.summary.setText("Confronto annullato.")

    @Slot(str)
    def on_failed(self, message):
        if self._closing:
            return
        self.view.start_action.setEnabled(True)
        self.view.compare_action.setEnabled(True)
        self.view.cancel_action.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        first_line = message.splitlines()[0] if message else "Errore non specificato"
        self.view.status.setText(f"Scansione non completata. {first_line}")
        self.view.log.append("ERRORE:\n" + message)

    @Slot()
    def on_cancelled(self):
        if self._closing:
            return
        self.view.start_action.setEnabled(True)
        self.view.compare_action.setEnabled(True)
        self.view.cancel_action.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        self.view.progress.setValue(0)
        self.view.status.setText(
            "Scansione annullata; hash completi salvati nel database."
        )
        self.view.log.append(
            "Scansione annullata. Gli hash in corso sono stati interrotti; "
            "i risultati completi nel buffer sono stati salvati nel database."
        )
        self.view.summary.setText("Scansione annullata.")
