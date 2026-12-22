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
"""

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

    def clear_files(self):
        """Remove all scan results while preserving the database schema."""
        with self.connect() as con:
            con.execute("DELETE FROM remote_files")
            con.execute("DELETE FROM local_files")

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
        with self.connect() as con:
            rows = con.execute("""
                SELECT scan_id, MAX(timestamp) AS last_seen
                FROM (
                    SELECT scan_id, timestamp FROM remote_files
                    UNION ALL
                    SELECT scan_id, timestamp FROM local_files
                )
                GROUP BY scan_id
            """).fetchall()
        if not rows:
            return None
        return max(
            rows,
            key=lambda row: datetime.fromisoformat(row[1]).timestamp(),
        )[0]

    def compare_detailed(
        self, scan_id=None, check_cancelled=None, progress_callback=None
    ):
        if scan_id is None:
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
        only_remote = sorted(remote.keys() - local.keys())
        only_local = sorted(local.keys() - remote.keys())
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
            if remote_record is None:
                differences.append({
                    "path": path,
                    "kind": "Solo locale",
                    "fields": ["Assente sul server"],
                    "remote": None,
                    "local": local_record,
                })
            elif local_record is None:
                differences.append({
                    "path": path,
                    "kind": "Solo remoto",
                    "fields": ["Assente in locale"],
                    "remote": remote_record,
                    "local": None,
                })
            else:
                changed_fields = []
                for field, label in (
                    ("size", "Dimensione"),
                    ("modified_date", "Data modifica"),
                    ("sha256", "SHA-256"),
                    ("crc32", "CRC32"),
                ):
                    if remote_record[field] != local_record[field]:
                        changed_fields.append(label)
                remote_created = remote_record["creation_date"]
                local_created = local_record["creation_date"]
                if (
                    remote_created is not None
                    and local_created is not None
                    and remote_created != local_created
                ):
                    changed_fields.append("Data creazione")

                hashes_match = (
                    remote_record["sha256"] == local_record["sha256"]
                )
                if not hashes_match:
                    different.append(path)

                if changed_fields:
                    differences.append({
                        "path": path,
                        "kind": "Differenze",
                        "fields": changed_fields,
                        "remote": remote_record,
                        "local": local_record,
                    })
                if hashes_match:
                    identical += 1

            if progress_callback is not None and (
                index % progress_step == 0 or index == len(paths)
            ):
                progress_callback(index, len(paths))

        return {
            "scan_id": scan_id,
            "remote_count": len(remote),
            "local_count": len(local),
            "only_remote": only_remote,
            "only_local": only_local,
            "different": different,
            "differences": differences,
            "identical": identical,
        }

    def compare(self, scan_id):
        return self.compare_detailed(scan_id)
