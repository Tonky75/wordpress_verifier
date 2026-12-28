import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS remote_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    full_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    creation_date TEXT,
    modified_date TEXT,
    sha256 TEXT NOT NULL,
    crc32 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_remote_scan_path
    ON remote_files(scan_id, full_path);

CREATE TABLE IF NOT EXISTS local_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    full_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    creation_date TEXT,
    modified_date TEXT,
    sha256 TEXT NOT NULL,
    crc32 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_local_scan_path
    ON local_files(scan_id, full_path);

CREATE TABLE IF NOT EXISTS scans (
    scan_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id TEXT NOT NULL,
    side TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    full_path TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_errors_scan
    ON scan_errors(scan_id);
"""

STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_CANCELLED = "cancelled"
STATUS_FAILED = "failed"

# Una scansione ancora "running" quando viene letta è stata interrotta
# bruscamente, ad esempio da un arresto dell'applicazione.
STATUS_LABELS = {
    STATUS_RUNNING: "Interrotta",
    STATUS_COMPLETED: "Completa",
    STATUS_CANCELLED: "Annullata",
    STATUS_FAILED: "Non riuscita",
    None: "Sconosciuto",
}
SCAN_TABLES = ("remote_files", "local_files", "scan_errors", "scans")

class Database:
    def __init__(self, filename):
        self.filename = str(Path(filename).expanduser())
        Path(self.filename).parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        con = sqlite3.connect(self.filename, timeout=60)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=60000")
        return con

    def initialize(self):
        with self.connect() as con:
            con.executescript(SCHEMA)

    def start_scan(self, scan_id, started_at):
        """Register a scan, discarding older incomplete ones only.

        The last completed scan is kept until the new one completes.
        """
        with self.connect() as con:
            for table in SCAN_TABLES:
                con.execute(
                    f"""DELETE FROM {table} WHERE scan_id IN (
                        SELECT scan_id FROM scans WHERE status<>?)""",
                    (STATUS_COMPLETED,),
                )
            con.execute(
                "INSERT INTO scans (scan_id, started_at, status) VALUES (?, ?, ?)",
                (scan_id, started_at, STATUS_RUNNING),
            )

    def complete_scan(self, scan_id, finished_at):
        """Mark a scan as completed and discard every other scan."""
        with self.connect() as con:
            con.execute(
                "UPDATE scans SET status=?, finished_at=? WHERE scan_id=?",
                (STATUS_COMPLETED, finished_at, scan_id),
            )
            for table in SCAN_TABLES:
                con.execute(f"DELETE FROM {table} WHERE scan_id<>?", (scan_id,))

    def interrupt_scan(self, scan_id, status, finished_at):
        """Record why a scan stopped, unless it had already completed."""
        with self.connect() as con:
            con.execute(
                """UPDATE scans SET status=?, finished_at=?
                   WHERE scan_id=? AND status=?""",
                (status, finished_at, scan_id, STATUS_RUNNING),
            )

    def insert_errors(self, rows):
        with self.connect() as con:
            con.executemany(
                """INSERT INTO scan_errors
                   (scan_id, side, relative_path, full_path, message)
                   VALUES (?, ?, ?, ?, ?)""",
                rows,
            )

    @staticmethod
    def _has_scan_tables(con):
        """Databases created by earlier versions lack the status tables."""
        found = con.execute(
            """SELECT COUNT(*) FROM sqlite_master
               WHERE type='table' AND name IN ('scans', 'scan_errors')"""
        ).fetchone()[0]
        return found == 2

    def insert_many(self, table, rows):
        if table not in ("remote_files", "local_files"):
            raise ValueError("Tabella non valida")
        sql = f"""INSERT INTO {table}
        (scan_id, timestamp, file_path, file_name, full_path, size,
         creation_date, modified_date, sha256, crc32)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
        with self.connect() as con:
            con.executemany(sql, rows)

    def latest_scan_id(self):
        """Return the last completed scan, or else the most recent one."""
        with self.connect() as con:
            scans = []
            if self._has_scan_tables(con):
                scans = con.execute(
                    "SELECT scan_id, started_at, status FROM scans"
                ).fetchall()
            rows = con.execute("""
                SELECT scan_id, MAX(timestamp) AS last_seen
                FROM (
                    SELECT scan_id, timestamp FROM remote_files
                    UNION ALL
                    SELECT scan_id, timestamp FROM local_files
                )
                GROUP BY scan_id
            """).fetchall()
        completed = [row[:2] for row in scans if row[2] == STATUS_COMPLETED]
        rows = completed or rows + [row[:2] for row in scans]
        if not rows:
            return None
        return max(
            rows,
            key=lambda row: datetime.fromisoformat(row[1]).timestamp(),
        )[0]

    def compare_detailed(
        self, scan_id=None, check_cancelled=None, progress_callback=None
    ):
        automatic = scan_id is None
        if automatic:
            scan_id = self.latest_scan_id()
        if scan_id is None:
            raise ValueError("Il database non contiene risultati di scansione.")

        with self.connect() as con:
            remote_rows = con.execute(
                """SELECT file_path, file_name, full_path, size,
                          creation_date, modified_date, sha256, crc32
                   FROM remote_files WHERE scan_id=?""",
                (scan_id,),
            ).fetchall()
            local_rows = con.execute(
                """SELECT file_path, file_name, full_path, size,
                          creation_date, modified_date, sha256, crc32
                   FROM local_files WHERE scan_id=?""",
                (scan_id,),
            ).fetchall()
            scan = None
            error_rows = []
            newer_incomplete = False
            if self._has_scan_tables(con):
                scan = con.execute(
                    "SELECT status, started_at FROM scans WHERE scan_id=?",
                    (scan_id,),
                ).fetchone()
                error_rows = con.execute(
                    """SELECT side, relative_path, full_path, message
                       FROM scan_errors WHERE scan_id=?""",
                    (scan_id,),
                ).fetchall()
                # start_scan e complete_scan garantiscono che una scansione
                # incompleta accanto a una completa sia sempre più recente.
                newer_incomplete = automatic and con.execute(
                    "SELECT 1 FROM scans WHERE scan_id<>? AND status<>?",
                    (scan_id, STATUS_COMPLETED),
                ).fetchone() is not None

        status, started_at = scan or (None, None)
        incomplete = status not in (None, STATUS_COMPLETED)
        warnings = []
        if incomplete:
            warnings.append(
                "Scansione incompleta: i file trovati su un solo lato sono "
                "indicati come non verificati."
            )
        elif status is None:
            warnings.append(
                "Stato della scansione sconosciuto (database di una versione "
                "precedente): i risultati potrebbero essere incompleti."
            )
        elif newer_incomplete:
            warnings.append(
                "La scansione più recente non è stata completata: questi "
                "risultati sono dell'ultima scansione completa."
            )

        def as_map(rows, is_local):
            records = {}
            for row in rows:
                parent = row[0].replace("\\", "/") if is_local else row[0]
                parent = parent.rstrip("/")
                relative_path = f"{parent}/{row[1]}" if parent else row[1]
                records[relative_path] = {
                    "full_path": row[2],
                    "size": row[3],
                    "creation_date": row[4],
                    "modified_date": row[5],
                    "sha256": row[6],
                    "crc32": row[7],
                }
            return records

        remote = as_map(remote_rows, is_local=False)
        local = as_map(local_rows, is_local=True)
        errors = {"remote": {}, "local": {}}
        for side, path, full_path, message in error_rows:
            if side == "local":
                path = path.replace("\\", "/")
            errors[side][path] = message
            # Il file esiste, ma dimensione e hash non sono disponibili.
            (remote if side == "remote" else local)[path] = {
                "full_path": full_path,
                "size": None,
                "creation_date": None,
                "modified_date": None,
                "sha256": None,
                "crc32": None,
            }
        only_remote = []
        only_local = []
        unverified = []
        paths = sorted(remote.keys() | local.keys())
        differences = []
        different = []
        identical = 0
        progress_step = max(1, len(paths) // 100)

        for index, path in enumerate(paths, start=1):
            if check_cancelled is not None:
                check_cancelled()
            remote_record = remote.get(path)
            local_record = local.get(path)
            read_errors = [
                f"{label}: {errors[side][path]}"
                for side, label in (
                    ("remote", "Lettura remota non riuscita"),
                    ("local", "Lettura locale non riuscita"),
                )
                if path in errors[side]
            ]
            if remote_record is None or local_record is None:
                if remote_record is None:
                    kind, group = "Solo locale", only_local
                    absence = "Assente sul server"
                else:
                    kind, group = "Solo remoto", only_remote
                    absence = "Assente in locale"
                if incomplete:
                    kind, group = "Non verificato", unverified
                    absence += " non confermato (scansione incompleta)"
                group.append(path)
                differences.append({
                    "path": path,
                    "kind": kind,
                    "fields": [absence, *read_errors],
                    "remote": remote_record,
                    "local": local_record,
                })
            elif read_errors:
                unverified.append(path)
                differences.append({
                    "path": path,
                    "kind": "Non verificato",
                    "fields": read_errors,
                    "remote": remote_record,
                    "local": local_record,
                })
            else:
                changed_fields = []
                for field, label in (
                    ("size", "Dimensione"),
                    ("sha256", "SHA-256"),
                    ("crc32", "CRC32"),
                ):
                    if remote_record[field] != local_record[field]:
                        changed_fields.append(label)

                if changed_fields:
                    different.append(path)
                    differences.append({
                        "path": path,
                        "kind": "Differenze",
                        "fields": changed_fields,
                        "remote": remote_record,
                        "local": local_record,
                    })
                else:
                    identical += 1

            if progress_callback is not None and (
                index % progress_step == 0 or index == len(paths)
            ):
                progress_callback(index, len(paths))

        return {
            "scan_id": scan_id,
            "started_at": started_at,
            "status_label": STATUS_LABELS.get(status, status),
            "warnings": warnings,
            "remote_count": len(remote),
            "local_count": len(local),
            "only_remote": only_remote,
            "only_local": only_local,
            "different": different,
            "unverified": unverified,
            "differences": differences,
            "identical": identical,
        }

    def compare(self, scan_id):
        return self.compare_detailed(scan_id)
