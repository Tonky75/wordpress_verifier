from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Slot

from models.config_store import (
    MIN_MASTER_PASSWORD_LENGTH,
    ConfigStore,
    ConfigStoreError,
)
from models.report import default_report_path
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
        self.view.start_button.clicked.connect(self.start_scan)
        self.view.compare_button.clicked.connect(self.start_comparison)
        self.view.load_config_button.clicked.connect(self.load_configuration)
        self.view.save_config_button.clicked.connect(self.save_configuration)
        self.view.delete_config_button.clicked.connect(
            self.delete_configuration
        )
        self.view.cancel_button.clicked.connect(self.cancel_scan)
        self.view.close_requested.connect(self.request_close)
        if self.config_store.exists():
            QTimer.singleShot(0, self.load_configuration)

    def _configuration_from_view(self):
        return {
            "host": self.view.host.text().strip(),
            "port": self.view.port.value(),
            "username": self.view.username.text().strip(),
            "key_file": self.view.key_file.text().strip(),
            "key_passphrase": self.view.key_passphrase.text(),
            "remote_root": self.view.remote_root.text().strip(),
            "local_root": self.view.local_root.text().strip(),
            "database": self.view.database.text().strip(),
            "parallel": self.view.parallel.value(),
        }

    def _apply_configuration(self, config):
        for field in (
            "host",
            "username",
            "key_file",
            "remote_root",
            "local_root",
            "database",
        ):
            getattr(self.view, field).setText(config[field])
        self.view.key_passphrase.setText(config.get("key_passphrase", ""))
        self.view.port.setValue(config["port"])
        self.view.parallel.setValue(config["parallel"])

    def _new_master_password(self):
        password, accepted = self.view.prompt_password(
            "Crea password principale",
            f"Inserisci una password di almeno "
            f"{MIN_MASTER_PASSWORD_LENGTH} caratteri. Non verrà memorizzata.",
        )
        if not accepted:
            return None
        if len(password) < MIN_MASTER_PASSWORD_LENGTH:
            self.view.show_warning(
                "Password troppo corta",
                f"La password deve contenere almeno "
                f"{MIN_MASTER_PASSWORD_LENGTH} caratteri.",
            )
            return None
        confirmation, confirmed = self.view.prompt_password(
            "Conferma password principale",
            "Reinserisci la password principale.",
        )
        if not confirmed:
            return None
        if password != confirmation:
            self.view.show_warning(
                "Password non coincidenti",
                "Le password inserite non coincidono.",
            )
            return None
        return password

    @Slot()
    def load_configuration(self):
        if not self.config_store.exists():
            self.view.show_warning(
                "Configurazione non trovata",
                "Non è presente una configurazione cifrata da caricare.",
            )
            return
        password, accepted = self.view.prompt_password(
            "Sblocca configurazione",
            "Inserisci la password principale. "
            "La password non viene memorizzata.",
        )
        if not accepted:
            return
        try:
            config = self.config_store.load(password)
        except ConfigStoreError as exc:
            self.view.show_warning("Caricamento non riuscito", str(exc))
            return
        self._apply_configuration(config)
        self.view.status.setText("Configurazione cifrata caricata.")
        self.view.log.append("Configurazione cifrata caricata.")

    @Slot()
    def save_configuration(self):
        config = self._configuration_from_view()
        if not all(
            config[field]
            for field in (
                "host",
                "username",
                "key_file",
                "remote_root",
                "local_root",
                "database",
            )
        ):
            self.view.show_warning(
                "Configurazione incompleta",
                "Compila host, utente, chiave e percorsi prima di salvare.",
            )
            return

        if self.config_store.exists():
            password, accepted = self.view.prompt_password(
                "Aggiorna configurazione cifrata",
                "Inserisci la password principale esistente.",
            )
            if not accepted:
                return
            try:
                self.config_store.load(password)
            except ConfigStoreError as exc:
                self.view.show_warning("Salvataggio non riuscito", str(exc))
                return
        else:
            password = self._new_master_password()
            if password is None:
                return

        try:
            self.config_store.save(config, password)
        except ConfigStoreError as exc:
            self.view.show_warning("Salvataggio non riuscito", str(exc))
            return
        self.view.status.setText("Configurazione cifrata salvata.")
        self.view.log.append("Configurazione cifrata salvata.")
        self.view.show_information(
            "Configurazione salvata",
            "La configurazione è stata cifrata e salvata localmente.",
        )

    @Slot()
    def delete_configuration(self):
        if not self.config_store.exists():
            self.view.show_warning(
                "Configurazione non trovata",
                "Non è presente una configurazione cifrata da eliminare.",
            )
            return
        if not self.view.confirm_delete_config():
            return
        try:
            self.config_store.delete()
        except ConfigStoreError as exc:
            self.view.show_warning("Eliminazione non riuscita", str(exc))
            return
        self.view.status.setText("Configurazione cifrata eliminata.")
        self.view.log.append("Configurazione cifrata eliminata.")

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
            self.view.cancel_button.setEnabled(False)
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
        self.view.start_button.setEnabled(False)
        self.view.compare_button.setEnabled(False)
        self.view.cancel_button.setEnabled(False)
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
            self.view.start_button.setEnabled(True)
            self.view.compare_button.setEnabled(True)
            self.view.cancel_button.setEnabled(False)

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
        cfg = self._configuration_from_view()
        if not all((cfg["host"], cfg["username"], cfg["remote_root"],
                    cfg["local_root"], cfg["database"], cfg["key_file"])):
            self.view.status.setText("Compila tutti i campi.")
            return

        self.view.start_button.setEnabled(False)
        self.view.compare_button.setEnabled(False)
        self.view.cancel_button.setEnabled(True)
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

        self.view.start_button.setEnabled(False)
        self.view.compare_button.setEnabled(False)
        self.view.cancel_button.setEnabled(True)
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
        self.view.start_button.setEnabled(True)
        self.view.cancel_button.setEnabled(False)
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
        self.view.start_button.setEnabled(True)
        self.view.compare_button.setEnabled(True)
        self.view.cancel_button.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        first_line = message.splitlines()[0] if message else "Errore non specificato"
        self.view.status.setText(f"Scansione non completata. {first_line}")
        self.view.log.append("ERRORE:\n" + message)

    @Slot()
    def on_cancelled(self):
        if self._closing:
            return
        self.view.start_button.setEnabled(True)
        self.view.compare_button.setEnabled(True)
        self.view.cancel_button.setEnabled(False)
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
