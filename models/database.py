import sqlite3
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

    def compare(self, scan_id):
        with self.connect() as con:
            remote = {
                (row[0].rstrip("/") + "/" if row[0] else "") + row[1]: row[2]
                for row in con.execute(
                    "SELECT file_path, file_name, sha256 FROM remote_files WHERE scan_id=?",
                    (scan_id,))
            }
            local = {
                (row[0].replace("\\", "/").rstrip("/") + "/" if row[0] else "") + row[1]: row[2]
                for row in con.execute(
                    "SELECT file_path, file_name, sha256 FROM local_files WHERE scan_id=?",
                    (scan_id,))
            }
        only_remote = sorted(remote.keys() - local.keys())
        only_local = sorted(local.keys() - remote.keys())
        different = sorted(
            p for p in remote.keys() & local.keys() if remote[p] != local[p]
        )
        same = len(remote.keys() & local.keys()) - len(different)
        return {
            "remote_count": len(remote),
            "local_count": len(local),
            "only_remote": only_remote,
            "only_local": only_local,
            "different": different,
            "identical": same,
        }
