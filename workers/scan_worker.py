import os
import posixpath
import stat
import threading
import traceback
import uuid
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

import paramiko
from PySide6.QtCore import QThread, Signal

from models.database import Database
from models.hasher import digest_stream, iso_from_epoch

def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

def local_inventory(root, check_cancelled):
    result = []
    for current, dirs, names in os.walk(root):
        check_cancelled()
        dirs.sort()
        names.sort()
        for name in names:
            result.append(os.path.join(current, name))
    return result

def remote_inventory(sftp, root, check_cancelled, report_directory):
    result = []
    def walk(folder):
        check_cancelled()
        report_directory(folder, len(result))
        for attr in sftp.listdir_attr(folder):
            check_cancelled()
            path = posixpath.join(folder, attr.filename)
            if attr.filename in (".", ".."):
                continue
            mode = attr.st_mode
            if stat.S_ISDIR(mode):
                walk(path)
            elif stat.S_ISREG(mode):
                result.append((path, attr))
    walk(root)
    return result


class ScanCancelled(Exception):
    pass

class ScanWorker(QThread):
    progress = Signal(int, str)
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
        self._lock = threading.Lock()
        self._phase = "Avvio worker"
        self._cancel_event = threading.Event()
        self._client_lock = threading.Lock()
        self._active_clients = []
        self._database = None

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
            raise ScanCancelled("Scansione annullata dall'utente.")

    def connect_ssh(self, report_phase=False):
        cfg = self.config
        client = paramiko.SSHClient()
        with self._client_lock:
            self._active_clients.append(client)
        try:
            if report_phase:
                self.set_phase(
                    f"Connessione SSH a {cfg['host']}:{cfg['port']} "
                    "(DNS, rete, autenticazione)...", 40
                )
            client.load_system_host_keys()
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                hostname=cfg["host"], port=cfg["port"], username=cfg["username"],
                key_filename=os.path.expanduser(cfg["key_file"]),
                look_for_keys=False, allow_agent=False,
                timeout=25, banner_timeout=25, auth_timeout=25
            )
            self.check_cancelled()
            if report_phase:
                self.set_phase("SSH connesso. Apertura del canale SFTP...", 40)
            return client
        except Exception:
            self.release_client(client)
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
            pct = min(
                self._progress_base + self._progress_span,
                self._progress_base + int(self._done * self._progress_span / self._total),
            )
            message = f"{label}: {self._done}/{self._total} file elaborati..."
            self.progress.emit(pct, message)

    def run(self):
        try:
            self._run_scan()
        except Exception as exc:
            if self._cancel_event.is_set() or isinstance(exc, ScanCancelled):
                try:
                    if self._database is not None:
                        self._database.clear_files()
                except Exception as cleanup_exc:
                    self.failed.emit(
                        f"Annullamento non riuscito a completare la pulizia del database: "
                        f"{type(cleanup_exc).__name__}: {cleanup_exc}"
                    )
                else:
                    self.cancelled.emit()
                return
            details = traceback.format_exc()
            self.failed.emit(
                f"Fase: {self._phase}\n"
                f"{type(exc).__name__}: {exc}\n\n{details}"
            )
        finally:
            self.close_active_clients()

    def _run_scan(self):
        cfg = self.config
        self.set_phase("Inizializzazione e pulizia del database...")
        db = Database(cfg["database"])
        db.initialize()
        self._database = db
        db.clear_files()
        self.check_cancelled()

        self.set_phase("Validazione cartelle e chiave...")
        local_root = os.path.abspath(os.path.expanduser(cfg["local_root"]))
        if not os.path.isdir(local_root):
            raise RuntimeError(f"Cartella locale non trovata: {local_root}")
        if not os.path.isfile(os.path.expanduser(cfg["key_file"])):
            raise RuntimeError("File della chiave privata non trovato.")

        scan_id = str(uuid.uuid4())
        timestamp = now_iso()

        self.set_phase("Lettura inventario locale...")
        local_paths = local_inventory(local_root, self.check_cancelled)
        self.set_phase(f"Inventario locale completato: {len(local_paths)} file trovati.")

        self._total = max(1, len(local_paths))
        self._done = 0
        self._progress_base = 0
        self._progress_span = 40

        def hash_local(path):
            st = os.stat(path, follow_symlinks=False)
            with open(path, "rb") as stream:
                size, sha, crc = digest_stream(stream, self._cancel_event.is_set)
            rel = os.path.relpath(path, local_root)
            parent = os.path.dirname(rel)
            birth = getattr(st, "st_birthtime", None)
            return (
                scan_id, timestamp, parent, os.path.basename(path), path,
                size, iso_from_epoch(birth), iso_from_epoch(st.st_mtime), sha, crc
            )

        def run_local():
            rows = []
            errors = []
            with ThreadPoolExecutor(max_workers=cfg["parallel"]) as pool:
                futures = [pool.submit(hash_local, p) for p in local_paths]
                for future in as_completed(futures):
                    if self._cancel_event.is_set():
                        for pending in futures:
                            pending.cancel()
                        self.check_cancelled()
                    try:
                        rows.append(future.result())
                    except Exception as exc:
                        errors.append(str(exc))
                    self.tick("Hash locale")
            self.check_cancelled()
            if rows:
                db.insert_many("local_files", rows)
            return len(rows), errors

        self.set_phase(f"Calcolo hash locali: {len(local_paths)} file...")
        local_result = run_local()
        self.set_phase(
            f"Hash locali completati: {local_result[0]}/{len(local_paths)} file salvati nel database.",
            40,
        )

        self.check_cancelled()
        self.set_phase("Connessione SSH e lettura inventario remoto...", 40)
        # La chiave host deve già essere presente in known_hosts.
        inv_client = self.connect_ssh(report_phase=True)
        inv_sftp = None
        try:
            self.set_phase("Apertura canale SFTP...", 40)
            inv_sftp = inv_client.open_sftp()
            inv_sftp.get_channel().settimeout(25)
            self.set_phase(
                f"Canale SFTP aperto. Lettura inventario di {cfg['remote_root']}...", 40
            )

            def report_remote_directory(folder, files_found):
                self.check_cancelled()
                self.set_phase(
                    f"Directory SFTP: {folder} ({files_found} file trovati)", 40
                )

            remote_items = remote_inventory(
                inv_sftp, cfg["remote_root"], self.check_cancelled,
                report_remote_directory,
            )
        finally:
            if inv_sftp is not None:
                try:
                    inv_sftp.close()
                except Exception:
                    pass
            self.release_client(inv_client)

        self.check_cancelled()
        self.set_phase(f"Inventario remoto completato: {len(remote_items)} file trovati.", 40)
        self._total = max(1, len(remote_items))
        self._done = 0
        self._progress_base = 40
        self._progress_span = 59

        remote_thread_state = threading.local()
        remote_clients = []
        remote_clients_lock = threading.Lock()

        def hash_remote(item):
            self.check_cancelled()
            path, listed_attr = item
            if not hasattr(remote_thread_state, "client"):
                client = self.connect_ssh()
                try:
                    sftp = client.open_sftp()
                    sftp.get_channel().settimeout(25)
                except Exception:
                    self.release_client(client)
                    raise
                remote_thread_state.client = client
                remote_thread_state.sftp = sftp
                with remote_clients_lock:
                    remote_clients.append((client, sftp))
            sftp = remote_thread_state.sftp
            attr = sftp.stat(path)
            with sftp.open(path, "rb") as stream:
                size, sha, crc = digest_stream(stream, self._cancel_event.is_set)
            rel = posixpath.relpath(path, cfg["remote_root"])
            parent = posixpath.dirname(rel)
            if parent == ".":
                parent = ""
            return (
                scan_id, timestamp, parent, posixpath.basename(path), path,
                size, None, iso_from_epoch(attr.st_mtime), sha, crc
            )

        def run_remote():
            rows = []
            errors = []
            try:
                with ThreadPoolExecutor(max_workers=cfg["parallel"]) as pool:
                    futures = [pool.submit(hash_remote, item) for item in remote_items]
                    for future in as_completed(futures):
                        if self._cancel_event.is_set():
                            for pending in futures:
                                pending.cancel()
                            self.check_cancelled()
                        try:
                            rows.append(future.result())
                        except Exception as exc:
                            errors.append(str(exc))
                        self.tick("Hash remoto SFTP")
            finally:
                for client, sftp in remote_clients:
                    try:
                        sftp.close()
                    except Exception:
                        pass
                    self.release_client(client)
            self.check_cancelled()
            if rows:
                db.insert_many("remote_files", rows)
            return len(rows), errors

        self.set_phase(f"Calcolo hash remoti: {len(remote_items)} file...", 40)
        remote_result = run_remote()

        self.check_cancelled()
        self.set_phase("Confronto dei risultati nel database...", 99)
        comparison = db.compare(scan_id)
        self.progress.emit(100, "Scansione e confronto completati.")
        self.completed.emit({
            "scan_id": scan_id,
            "local_ok": local_result[0],
            "remote_ok": remote_result[0],
            "local_errors": local_result[1],
            "remote_errors": remote_result[1],
            "comparison": comparison,
        })
