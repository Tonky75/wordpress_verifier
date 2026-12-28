import os
import posixpath
import stat
import threading
import traceback
import uuid
from datetime import datetime, timezone
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import paramiko
from PySide6.QtCore import QThread, Signal

from models.database import STATUS_CANCELLED, STATUS_FAILED, Database
from models.hasher import (
    SFTP_MAX_CONCURRENT_REQUESTS,
    digest_sftp_stream,
    digest_stream,
    iso_from_epoch,
)
from models.i18n import tr
from models.report import default_report_path, generate_comparison_report

SFTP_CHANNEL_TIMEOUT = 120
SFTP_LIST_READ_AHEADS = 1
# Attese in secondi prima di ogni nuovo tentativo dopo un errore di connessione.
SFTP_RETRY_DELAYS = (1, 5)

def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

def local_inventory(root, check_cancelled):
    result = []

    def raise_walk_error(error):
        raise error

    for current, dirs, names in os.walk(root, onerror=raise_walk_error):
        check_cancelled()
        dirs[:] = sorted(
            name for name in dirs
            if not os.path.islink(os.path.join(current, name))
        )
        for name in sorted(names):
            path = os.path.join(current, name)
            if stat.S_ISREG(os.stat(path, follow_symlinks=False).st_mode):
                result.append(path)
    return result

def remote_inventory(sftp, root, check_cancelled, report_directory):
    """Yield remote files as they are discovered, without retaining the inventory."""
    discovered = 0

    def walk(folder):
        nonlocal discovered
        check_cancelled()
        report_directory(folder, discovered)
        entries = iter(sftp.listdir_iter(
            folder, read_aheads=SFTP_LIST_READ_AHEADS
        ))
        while True:
            check_cancelled()
            try:
                attr = next(entries)
            except StopIteration:
                break
            except TimeoutError as exc:
                raise TimeoutError(
                    tr(
                        "error.list_timeout",
                        folder=repr(folder),
                        seconds=SFTP_CHANNEL_TIMEOUT,
                    )
                ) from exc
            except Exception as exc:
                raise RuntimeError(
                    tr(
                        "error.list_failed",
                        folder=repr(folder),
                        type=type(exc).__name__,
                        error=exc,
                    )
                ) from exc
            path = posixpath.join(folder, attr.filename)
            if attr.filename in (".", ".."):
                continue
            mode = attr.st_mode
            if stat.S_ISDIR(mode):
                yield from walk(path)
            elif stat.S_ISREG(mode):
                discovered += 1
                yield path, attr

    yield from walk(root)


class ScanCancelled(Exception):
    pass


class RemoteConnectionLost(Exception):
    """The SFTP server can no longer be reached: the scan cannot continue."""


def is_connection_error(exc, client, sftp):
    """Tell a broken connection from an error about a single file."""
    if isinstance(exc, (
        paramiko.SSHException, paramiko.SFTPError,
        EOFError, TimeoutError, ConnectionError,
    )):
        return True
    transport = client.get_transport()
    return (
        transport is None
        or not transport.is_active()
        or sftp.get_channel().closed
    )


class ScanWorker(QThread):
    progress = Signal(int, str)
    # Aggiornamenti per file o directory, da non scrivere nel registro.
    file_progress = Signal(int, str)
    completed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, config):
        super().__init__()
        self.config = config
        self._done = 0
        self._total = 1
        self._progress_base = 0
        self._progress_span = 99
        self._indeterminate = False
        self._discovered = 0
        self._lock = threading.Lock()
        self._phase = tr("phase.start_worker")
        self._cancel_event = threading.Event()
        self._client_lock = threading.Lock()
        self._active_clients = []
        self._database = None
        self._scan_id = None

    def cancel(self):
        self._cancel_event.set()
        with self._client_lock:
            clients = list(self._active_clients)
        for client in clients:
            try:
                client.close()
            except Exception:
                pass

    def check_cancelled(self):
        if self._cancel_event.is_set():
            raise ScanCancelled(tr("error.scan_cancelled"))

    def connect_ssh(self, report_phase=False, progress_value=40):
        self.check_cancelled()
        cfg = self.config
        client = paramiko.SSHClient()
        with self._client_lock:
            self._active_clients.append(client)
        try:
            self.check_cancelled()
            if report_phase:
                self.set_phase(
                    tr(
                        "phase.ssh_connecting",
                        host=cfg["host"],
                        port=cfg["port"],
                    ), progress_value
                )
            client.load_system_host_keys()
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                hostname=cfg["host"], port=cfg["port"], username=cfg["username"],
                key_filename=os.path.expanduser(cfg["key_file"]),
                passphrase=cfg.get("key_passphrase") or None,
                look_for_keys=False, allow_agent=False,
                timeout=25, banner_timeout=25, auth_timeout=25
            )
            self.check_cancelled()
            if report_phase:
                self.set_phase(
                    tr("phase.ssh_connected"), progress_value
                )
            return client
        except Exception as exc:
            self.release_client(client)
            if self._cancel_event.is_set():
                raise ScanCancelled(tr("error.scan_cancelled")) from exc
            raise

    def release_client(self, client):
        with self._client_lock:
            if client in self._active_clients:
                self._active_clients.remove(client)
        try:
            client.close()
        except Exception:
            pass

    def close_active_clients(self):
        with self._client_lock:
            clients = list(self._active_clients)
        for client in clients:
            self.release_client(client)

    def set_phase(self, message, value=0):
        self._phase = message
        self.progress.emit(value, message)

    def tick(self, label):
        with self._lock:
            self._done += 1
            if self._indeterminate:
                pct = -1
                message = (
                    tr(
                        "progress.hash_discovering",
                        label=label,
                        done=self._done,
                        found=self._discovered,
                    )
                )
            else:
                pct = min(
                    self._progress_base + self._progress_span,
                    self._progress_base + int(self._done * self._progress_span / self._total),
                )
                message = tr(
                    "progress.hash",
                    label=label,
                    done=self._done,
                    total=self._total,
                )
            self.file_progress.emit(pct, message)

    def process_hashes(
        self, items, hash_function, table, label, progress_base, progress_span,
        total=None, error_row=None,
    ):
        """Hash with bounded parallel work and persist completed rows in batches.

        ``error_row(item, message)`` builds the database row for a file that
        could not be read.
        """
        buffer_size = max(1, int(self.config["parallel"]) * 20)
        self._done = 0
        self._discovered = 0
        self._total = max(1, total or 1)
        self._progress_base = progress_base
        self._progress_span = progress_span
        self._indeterminate = total is None

        iterator = iter(items)
        pending = set()
        items_by_future = {}
        rows = []
        error_rows = []
        errors = []
        successful = 0
        discovered = 0
        exhausted = False
        total_reported = False
        pipeline_error = None

        def flush_rows():
            if error_rows:
                self._database.insert_errors(error_rows)
                error_rows.clear()
            if not rows:
                return
            count = len(rows)
            self._database.insert_many(table, rows)
            rows.clear()
            if self._indeterminate:
                pct = -1
            else:
                pct = min(
                    progress_base + progress_span,
                    progress_base + int(
                        self._done * progress_span / self._total
                    ),
                )
            key = (
                "phase.batch_local" if table == "local_files"
                else "phase.batch_remote"
            )
            self.progress.emit(pct, tr(key, count=count))

        with ThreadPoolExecutor(max_workers=self.config["parallel"]) as pool:
            try:
                while pending or not exhausted:
                    if self._cancel_event.is_set():
                        exhausted = True
                        for future in pending:
                            future.cancel()
                    else:
                        while not exhausted and len(pending) < buffer_size:
                            if self._cancel_event.is_set():
                                exhausted = True
                                break
                            try:
                                item = next(iterator)
                            except StopIteration:
                                exhausted = True
                                break
                            except Exception as exc:
                                if self._cancel_event.is_set():
                                    exhausted = True
                                    break
                                pipeline_error = exc
                                exhausted = True
                                self.set_phase(
                                    tr(
                                        "phase.inventory_failed",
                                        type=type(exc).__name__,
                                        error=exc,
                                    ),
                                    -1 if self._indeterminate else progress_base,
                                )
                                for future in pending:
                                    future.cancel()
                                break
                            if self._cancel_event.is_set():
                                exhausted = True
                                break
                            discovered += 1
                            self._discovered = discovered
                            future = pool.submit(hash_function, item)
                            items_by_future[future] = item
                            pending.add(future)

                    if exhausted and not total_reported:
                        total_reported = True
                        if not self._cancel_event.is_set():
                            self._total = max(1, total or discovered)
                            self._indeterminate = False
                            self.progress.emit(
                                min(
                                    progress_base + progress_span,
                                    progress_base + int(
                                        self._done * progress_span / self._total
                                    ),
                                ),
                                tr(
                                    "phase.inventory_interrupted"
                                    if pipeline_error
                                    else "phase.inventory_completed",
                                    count=discovered,
                                ),
                            )

                    if not pending:
                        break

                    completed, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in completed:
                        item = items_by_future.pop(future)
                        if future.cancelled():
                            continue
                        try:
                            row = future.result()
                        except ScanCancelled:
                            if not self._cancel_event.is_set():
                                errors.append(tr("error.hash_interrupted"))
                        except RemoteConnectionLost as exc:
                            if pipeline_error is None:
                                pipeline_error = exc
                                self.set_phase(
                                    str(exc),
                                    -1 if self._indeterminate else progress_base,
                                )
                            exhausted = True
                            for other in pending:
                                other.cancel()
                        except Exception as exc:
                            # Dopo un annullamento gli errori derivano dalla
                            # chiusura delle connessioni, non dai file.
                            if not self._cancel_event.is_set():
                                message = f"{type(exc).__name__}: {exc}"
                                errors.append(f"{item}: {message}")
                                if error_row is not None:
                                    row = error_row(item, message)
                                    errors[-1] = f"{row[3]}: {message}"
                                    error_rows.append(row)
                        else:
                            rows.append(row)
                            successful += 1
                        self.tick(label)
                        if len(rows) >= buffer_size:
                            flush_rows()

                flush_rows()
                if pipeline_error is not None:
                    raise pipeline_error
            except Exception:
                for future in pending:
                    future.cancel()
                raise

        return successful, errors, discovered, self._cancel_event.is_set()

    def run(self):
        try:
            self._run_scan()
        except ScanCancelled:
            self._record_interruption(STATUS_CANCELLED)
            self.cancelled.emit()
        except Exception as exc:
            details = traceback.format_exc()
            self._record_interruption(STATUS_FAILED)
            self.failed.emit(
                tr(
                    "error.details",
                    phase=self._phase,
                    type=type(exc).__name__,
                    error=exc,
                    details=details,
                )
            )
        finally:
            self.close_active_clients()

    def _record_interruption(self, status):
        if self._scan_id is None:
            return
        try:
            self._database.interrupt_scan(self._scan_id, status, now_iso())
        except Exception:
            # Lo stato resta "running", letto comunque come incompleto: non
            # nascondere l'errore che ha fermato la scansione.
            pass

    def _run_scan(self):
        cfg = self.config
        self.set_phase(tr("phase.validating"))
        local_root = os.path.abspath(os.path.expanduser(cfg["local_root"]))
        if not os.path.isdir(local_root):
            raise RuntimeError(tr("error.local_folder_missing", path=local_root))
        if not os.path.isfile(os.path.expanduser(cfg["key_file"])):
            raise RuntimeError(tr("error.key_missing"))

        scan_id = str(uuid.uuid4())
        timestamp = now_iso()

        self.set_phase(tr("phase.database"))
        db = Database(cfg["database"])
        db.initialize()
        self._database = db
        db.start_scan(scan_id, timestamp)
        self._scan_id = scan_id
        self.check_cancelled()

        self.set_phase(tr("phase.local_inventory"))
        local_paths = local_inventory(local_root, self.check_cancelled)
        self.set_phase(tr("phase.local_inventory_done", count=len(local_paths)))

        def hash_local(path):
            self.check_cancelled()
            st = os.stat(path, follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode):
                raise OSError(tr("error.not_regular_file", path=path))
            with open(path, "rb") as stream:
                size, sha, crc = digest_stream(stream, self.check_cancelled)
            rel = os.path.relpath(path, local_root)
            parent = os.path.dirname(rel)
            birth = getattr(st, "st_birthtime", None)
            return (
                scan_id, timestamp, parent, os.path.basename(path), path,
                size, iso_from_epoch(birth), iso_from_epoch(st.st_mtime), sha, crc
            )

        def local_error(path, message):
            return (
                scan_id, "local", os.path.relpath(path, local_root), path, message
            )

        self.set_phase(tr("phase.local_hash", count=len(local_paths)))
        local_result = self.process_hashes(
            local_paths, hash_local, "local_files", tr("progress.local_hash"), 0, 40,
            total=len(local_paths), error_row=local_error,
        )
        self.set_phase(
            tr("phase.local_hash_done", done=local_result[0], total=len(local_paths)),
            40,
        )

        self.check_cancelled()

        self.set_phase(tr("phase.remote_scan"), -1)
        # La chiave host deve già essere presente in known_hosts.
        inv_client = self.connect_ssh(report_phase=True, progress_value=-1)
        inv_sftp = None
        remote_clients = []
        remote_clients_lock = threading.Lock()
        remote_thread_state = threading.local()

        def wait_before_retry(delay):
            self._cancel_event.wait(delay)
            self.check_cancelled()

        def open_remote_connection():
            client = self.connect_ssh()
            try:
                sftp = client.open_sftp()
                sftp.get_channel().settimeout(SFTP_CHANNEL_TIMEOUT)
                self.check_cancelled()
            except Exception:
                self.release_client(client)
                raise
            with remote_clients_lock:
                remote_clients.append((client, sftp))
            return client, sftp

        def thread_connection():
            """Return this thread's connection, opening it when necessary."""
            connection = getattr(remote_thread_state, "connection", None)
            if connection is not None:
                return connection
            for delay in (*SFTP_RETRY_DELAYS, None):
                try:
                    connection = open_remote_connection()
                    break
                except ScanCancelled:
                    raise
                except Exception as exc:
                    self.check_cancelled()
                    # Ripetere un'autenticazione rifiutata può far bloccare
                    # l'indirizzo dal server.
                    if delay is None or isinstance(exc, (
                        paramiko.AuthenticationException,
                        paramiko.BadHostKeyException,
                    )):
                        raise RemoteConnectionLost(
                            tr(
                                "error.connection_lost",
                                type=type(exc).__name__,
                                error=exc,
                            )
                        ) from exc
                wait_before_retry(delay)
            remote_thread_state.connection = connection
            return connection

        def discard_thread_connection():
            connection = remote_thread_state.connection
            remote_thread_state.connection = None
            with remote_clients_lock:
                remote_clients.remove(connection)
            self.release_client(connection[0])

        def hash_remote(item):
            for delay in (*SFTP_RETRY_DELAYS, None):
                self.check_cancelled()
                client, sftp = thread_connection()
                try:
                    return hash_remote_file(sftp, item)
                except ScanCancelled:
                    raise
                except Exception as exc:
                    self.check_cancelled()
                    if not is_connection_error(exc, client, sftp):
                        raise
                    discard_thread_connection()
                    if delay is None:
                        raise
                wait_before_retry(delay)

        def hash_remote_file(sftp, item):
            path, listed_attr = item
            with sftp.open(path, "rb") as stream:
                if listed_attr.st_size is None or listed_attr.st_size < 0:
                    size, sha, crc = digest_stream(
                        stream, self.check_cancelled
                    )
                else:
                    size, sha, crc = digest_sftp_stream(
                        stream,
                        listed_attr.st_size,
                        self.check_cancelled,
                        max_concurrent_requests=max(
                            1,
                            SFTP_MAX_CONCURRENT_REQUESTS // self.config["parallel"],
                        ),
                    )
            rel = posixpath.relpath(path, cfg["remote_root"])
            parent = posixpath.dirname(rel)
            if parent == ".":
                parent = ""
            return (
                scan_id, timestamp, parent, posixpath.basename(path), path,
                size, None, iso_from_epoch(listed_attr.st_mtime), sha, crc
            )

        def remote_error(item, message):
            path = item[0]
            return (
                scan_id, "remote", posixpath.relpath(path, cfg["remote_root"]),
                path, message,
            )

        try:
            self.check_cancelled()
            self.set_phase(tr("phase.sftp_opening"), -1)
            try:
                inv_sftp = inv_client.open_sftp()
            except Exception as exc:
                if self._cancel_event.is_set():
                    raise ScanCancelled(tr("error.scan_cancelled")) from exc
                raise
            inv_sftp.get_channel().settimeout(SFTP_CHANNEL_TIMEOUT)
            self.set_phase(
                tr("phase.sftp_open", path=cfg["remote_root"]), -1
            )

            def report_remote_directory(folder, files_found):
                self.check_cancelled()
                self._phase = tr(
                    "progress.directory", folder=folder, found=files_found
                )
                self.file_progress.emit(-1, self._phase)

            remote_items = remote_inventory(
                inv_sftp, cfg["remote_root"], self.check_cancelled,
                report_remote_directory,
            )
            remote_result = self.process_hashes(
                remote_items, hash_remote, "remote_files", tr("progress.remote_hash"),
                40, 40, error_row=remote_error,
            )
        finally:
            if inv_sftp is not None:
                try:
                    inv_sftp.close()
                except Exception:
                    pass
            self.release_client(inv_client)
            for client, sftp in remote_clients:
                try:
                    sftp.close()
                except Exception:
                    pass
                self.release_client(client)

        self.check_cancelled()
        db.complete_scan(scan_id, now_iso())
        self.set_phase(tr("phase.report"), 80)

        def report_progress(phase, done, total):
            if phase == "comparison":
                value = 80 + int(10 * done / max(total, 1))
                label = tr("progress.comparison")
            else:
                value = 90 + int(9 * done / max(total, 1))
                label = tr("progress.export")
            self.progress.emit(value, f"{label}: {done}/{total}")

        report_output = default_report_path(cfg["database"])
        comparison, report_path = generate_comparison_report(
            db,
            report_output,
            scan_id=scan_id,
            check_cancelled=self.check_cancelled,
            progress_callback=report_progress,
        )
        self.progress.emit(100, tr("phase.completed"))
        self.completed.emit({
            "scan_id": scan_id,
            "local_ok": local_result[0],
            "remote_ok": remote_result[0],
            "local_errors": local_result[1],
            "remote_errors": remote_result[1],
            "comparison": comparison,
            "report_path": report_path,
        })
