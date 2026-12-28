from pathlib import Path

from PySide6.QtCore import QObject, Slot

from controllers.config_manager_controller import (
    ConfigManagerController,
    prompt_new_password,
)
from models.config_store import ConfigStore, ConfigStoreError
from models.i18n import tr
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
                tr("unlock.title"),
                tr("unlock.text"),
            )
            if not accepted:
                return None
            try:
                return self.config_store.unlock(password)
            except ConfigStoreError as exc:
                message = str(exc)
            if self.config_store.backup_path.exists():
                message += tr(
                    "unlock.backup_available", path=self.config_store.backup_path
                )
            action = self.view.ask_unlock_failed(message)
            if action == "reset":
                self._delete_all_configurations()
            if action != "retry":
                return None

    def _delete_all_configurations(self):
        if not self.view.confirm(
            tr("unlock.reset_title"),
            tr("unlock.reset_question"),
        ):
            return
        try:
            self.config_store.delete()
        except ConfigStoreError as exc:
            self.view.show_warning(tr("common.delete_failed"), str(exc))
            return
        self.view.status.setText(tr("unlock.reset_done"))
        self.view.log.append(tr("unlock.reset_done"))

    @Slot()
    def open_config_manager(self):
        try:
            vault = self._unlock_configurations()
        except ConfigStoreError as exc:
            self.view.show_warning(tr("unlock.unavailable"), str(exc))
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
        message = tr("profiles.loaded", name=name)
        self.view.status.setText(message)
        self.view.log.append(message)

    def cancel_scan(self):
        if self._scan_active and self.worker:
            worker = self.worker
            request = tr("log.cancel_scan")
        elif self._comparison_active and self.comparison_worker:
            worker = self.comparison_worker
            request = tr("log.cancel_comparison")
        else:
            return
        if worker:
            self.view.cancel_action.setEnabled(False)
            self.view.status.setText(tr("status.cancelling"))
            self.view.log.append(request)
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
        self.view.status.setText(tr("status.closing"))
        self.view.log.append(tr("log.closing"))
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
            self.view.status.setText(tr("status.fill_fields"))
            return

        self.view.start_action.setEnabled(False)
        self.view.compare_action.setEnabled(False)
        self.view.cancel_action.setEnabled(True)
        self.view.progress.setValue(0)
        self.view.log.clear()
        self._last_phase_message = None
        self.view.summary.setText(tr("status.scanning"))
        self.view.status.setText(tr("status.starting"))
        self.worker = ScanWorker(cfg)
        self.worker.progress.connect(self.on_progress)
        self.worker.file_progress.connect(self.on_file_progress)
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
            message = tr("error.database_missing", path=database_path)
            self.view.status.setText(message)
            self.view.log.append(message)
            self.view.show_warning(tr("error.database_missing_title"), message)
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
        self.view.summary.setText(tr("status.comparing"))
        self.view.status.setText(tr("status.starting_comparison"))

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
        """Show an operation phase and record it in the log."""
        if self._closing:
            return
        self.on_file_progress(value, message)
        if message != self._last_phase_message:
            self.view.log.append(message)
            self._last_phase_message = message

    @Slot(int, str)
    def on_file_progress(self, value, message):
        """Show frequent updates, which would flood the log."""
        if self._closing:
            return
        if value < 0:
            self.view.progress.setRange(0, 0)
        else:
            if self.view.progress.maximum() == 0:
                self.view.progress.setRange(0, 100)
            self.view.progress.setValue(value)
        self.view.status.setText(message)

    @Slot(object)
    def on_completed(self, result):
        if self._closing:
            return
        self.view.start_action.setEnabled(True)
        self.view.cancel_action.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        comp = result["comparison"]
        summary = tr(
            "summary.scan",
            scan_id=result["scan_id"],
            local=result["local_ok"],
            remote=result["remote_ok"],
            identical=comp["identical"],
            only_remote=len(comp["only_remote"]),
            only_local=len(comp["only_local"]),
            different=len(comp["different"]),
            unverified=len(comp["unverified"]),
        )
        self.view.summary.setText(summary)
        self.view.log.append(summary)
        self.view.log.append(tr("summary.report", path=result["report_path"]))
        if result["local_errors"] or result["remote_errors"]:
            self.view.log.append(tr("log.errors"))
            for error in result["local_errors"][:30] + result["remote_errors"][:30]:
                self.view.log.append(error)
            self.view.status.setText(tr("status.completed_errors"))
        else:
            self.view.status.setText(tr("status.completed"))

        for title, items in (
            (tr("log.only_remote"), comp["only_remote"]),
            (tr("log.only_local"), comp["only_local"]),
            (tr("log.different"), comp["different"]),
            (tr("log.unverified"), comp["unverified"]),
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
            tr(
                "summary.comparison",
                scan_id=result["scan_id"],
                remote=comparison["remote_count"],
                local=comparison["local_count"],
                identical=comparison["identical"],
                only_remote=len(comparison["only_remote"]),
                only_local=len(comparison["only_local"]),
                different=len(comparison["different"]),
                unverified=len(comparison["unverified"]),
                status=comparison["status_label"],
                started=comparison["started_at"] or tr("common.not_available"),
            )
            + "".join(
                tr("summary.warning", text=text) for text in comparison["warnings"]
            )
            + tr("summary.report", path=result["report_path"])
        )
        self.view.summary.setText(summary)
        self.view.log.append(summary)
        if comparison["warnings"] or comparison["unverified"]:
            self.view.status.setText(tr("status.report_warnings"))
        else:
            self.view.status.setText(tr("status.comparison_completed"))

    @Slot(str)
    def on_comparison_failed(self, message):
        if self._closing:
            return
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        first_line = message.splitlines()[0] if message else tr("error.unspecified")
        self.view.status.setText(tr("status.comparison_failed", error=first_line))
        self.view.log.append(tr("log.error") + message)

    @Slot()
    def on_comparison_cancelled(self):
        if self._closing:
            return
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        self.view.progress.setValue(0)
        self.view.status.setText(tr("status.comparison_cancelled"))
        self.view.log.append(tr("status.comparison_cancelled"))
        self.view.summary.setText(tr("status.comparison_cancelled"))

    @Slot(str)
    def on_failed(self, message):
        if self._closing:
            return
        self.view.start_action.setEnabled(True)
        self.view.compare_action.setEnabled(True)
        self.view.cancel_action.setEnabled(False)
        if self.view.progress.maximum() == 0:
            self.view.progress.setRange(0, 100)
        first_line = message.splitlines()[0] if message else tr("error.unspecified")
        self.view.status.setText(tr("status.scan_failed", error=first_line))
        self.view.log.append(tr("log.error") + message)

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
        self.view.status.setText(tr("status.scan_cancelled"))
        self.view.log.append(tr("log.scan_cancelled"))
        self.view.summary.setText(tr("summary.scan_cancelled"))
