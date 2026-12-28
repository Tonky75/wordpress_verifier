import errno
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import paramiko
from openpyxl import load_workbook

from models import i18n
from models.database import Database
from models.report import generate_comparison_report
from tests.test_scan_integration import FakeSFTPStream
from workers.scan_worker import ScanWorker

i18n.set_language("it")

FILES = {"a.txt": b"aaa", "b.txt": b"bbb", "c.txt": b"ccc"}


class FakeServer:
    """In-memory SFTP server with configurable failures."""

    def __init__(self, files=FILES):
        self.files = dict(files)
        self.connections = 0
        self.max_connections = None
        self.connect_error = OSError("unreachable")
        self.denied = set()
        self.drops = {}
        self.on_open = None

    def client(self):
        return FakeClient(self)


class FakeClient:
    def __init__(self, server):
        self.server = server
        self.closed = False

    def load_system_host_keys(self):
        pass

    def set_missing_host_key_policy(self, _policy):
        pass

    def connect(self, **_kwargs):
        self.server.connections += 1
        limit = self.server.max_connections
        if limit is not None and self.server.connections > limit:
            raise self.server.connect_error

    def get_transport(self):
        return self

    def is_active(self):
        return not self.closed

    def open_sftp(self):
        return FakeSFTP(self)

    def close(self):
        self.closed = True


class FakeSFTP:
    def __init__(self, client):
        self.client = client
        self.server = client.server

    @property
    def closed(self):
        return self.client.closed

    def get_channel(self):
        return self

    def settimeout(self, _timeout):
        pass

    def close(self):
        pass

    def listdir_iter(self, _folder, read_aheads):
        for name, content in self.server.files.items():
            yield SimpleNamespace(
                filename=name, st_mode=stat.S_IFREG | 0o644,
                st_size=len(content), st_mtime=1_700_000_000,
            )

    def open(self, path, _mode):
        name = path.rsplit("/", 1)[-1]
        if self.server.on_open is not None:
            self.server.on_open(name)
        if self.closed:
            raise OSError("Socket is closed")
        if self.server.drops.get(name, 0) > 0:
            self.server.drops[name] -= 1
            self.client.close()
            raise OSError("Socket is closed")
        if name in self.server.denied:
            raise PermissionError(errno.EACCES, "Permission denied")
        return FakeSFTPStream(self.server.files[name])


class ScanReliabilityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.local_root = self.root / "local"
        self.local_root.mkdir()
        for name, content in FILES.items():
            (self.local_root / name).write_bytes(content)
        (self.root / "key").touch()
        self.database = Database(self.root / "scan.sqlite3")
        delays = patch("workers.scan_worker.SFTP_RETRY_DELAYS", (0, 0))
        delays.start()
        self.addCleanup(delays.stop)

    def scan(self, server, prepare=None, **overrides):
        worker = ScanWorker({
            "host": "test.example", "port": 22, "username": "test",
            "key_file": str(self.root / "key"), "remote_root": "/blog",
            "local_root": str(self.local_root),
            "database": self.database.filename, "parallel": 1, **overrides,
        })
        outcome = SimpleNamespace(completed=[], failed=[], cancelled=[])
        worker.completed.connect(outcome.completed.append)
        worker.failed.connect(outcome.failed.append)
        worker.cancelled.connect(lambda: outcome.cancelled.append(True))
        if prepare is not None:
            prepare(worker)
        with patch(
            "workers.scan_worker.paramiko.SSHClient", side_effect=server.client
        ):
            worker.run()
        return outcome

    def manual_report(self):
        return generate_comparison_report(
            self.database, self.root / "manual.xlsx"
        )

    def test_unreadable_remote_file_is_unverified_not_missing(self):
        server = FakeServer()
        server.denied.add("b.txt")

        result = self.scan(server).completed[0]

        comparison = result["comparison"]
        self.assertEqual(comparison["unverified"], ["b.txt"])
        self.assertEqual(comparison["only_local"], [])
        self.assertEqual(comparison["identical"], 2)
        self.assertEqual(server.connections, 2)
        self.assertRegex(
            Path(result["report_path"]).name,
            r"^\d{4}-\d{2}-\d{2}-\d{6}-report_confronto\.xlsx$",
        )
        # Anche il rapporto rigenerato dal database conserva l'errore.
        for path in (result["report_path"], self.manual_report()[1]):
            workbook = load_workbook(path, read_only=True)
            self.addCleanup(workbook.close)
            rows = list(workbook["Differenze"].iter_rows(
                min_row=2, values_only=True
            ))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][:2], ("b.txt", "Non verificato"))
            self.assertIn("Permission denied", rows[0][2])

    def test_unreadable_local_file_is_unverified_not_missing(self):
        real_open = open

        def deny_local(path, *args, **kwargs):
            if str(path) == str(self.local_root / "b.txt"):
                raise PermissionError(errno.EACCES, "Permission denied")
            return real_open(path, *args, **kwargs)

        with patch(
            "workers.scan_worker.open", side_effect=deny_local, create=True
        ):
            comparison = self.scan(FakeServer()).completed[0]["comparison"]

        self.assertEqual(comparison["unverified"], ["b.txt"])
        self.assertEqual(comparison["only_remote"], [])

    def test_unreadable_remote_file_absent_locally_is_still_missing(self):
        (self.local_root / "b.txt").unlink()
        server = FakeServer()
        server.denied.add("b.txt")

        comparison = self.scan(server).completed[0]["comparison"]

        self.assertEqual(comparison["only_remote"], ["b.txt"])
        self.assertEqual(len(comparison["differences"][0]["fields"]), 2)

    def test_dropped_connection_is_reopened(self):
        server = FakeServer()
        server.drops["b.txt"] = 1

        result = self.scan(server).completed[0]

        self.assertEqual(result["comparison"]["identical"], 3)
        self.assertEqual(result["remote_errors"], [])
        self.assertEqual(server.connections, 3)

    def test_file_that_always_drops_connection_does_not_affect_others(self):
        server = FakeServer()
        server.drops["b.txt"] = 99

        comparison = self.scan(server).completed[0]["comparison"]

        self.assertEqual(comparison["unverified"], ["b.txt"])
        self.assertEqual(comparison["identical"], 2)

    def test_unreachable_server_fails_scan_instead_of_reporting_missing(self):
        server = FakeServer()
        server.drops["b.txt"] = 1
        server.max_connections = 2

        outcome = self.scan(server)

        self.assertEqual(outcome.completed, [])
        self.assertIn("Connessione SFTP non ristabilita", outcome.failed[0])
        comparison, _ = self.manual_report()
        self.assertEqual(comparison["status_label"], "Non riuscita")
        self.assertEqual(comparison["only_local"], [])
        self.assertEqual(comparison["unverified"], ["b.txt", "c.txt"])

    def test_rejected_authentication_is_not_retried(self):
        server = FakeServer()
        server.max_connections = 1
        server.connect_error = paramiko.AuthenticationException("rejected")

        self.assertEqual(len(self.scan(server).failed), 1)
        self.assertEqual(server.connections, 2)

    def test_failed_scans_preserve_last_completed_scan(self):
        completed_id = self.scan(FakeServer()).completed[0]["scan_id"]
        unreachable = FakeServer()
        unreachable.max_connections = 0

        self.assertEqual(
            len(self.scan(FakeServer(), key_file="/missing").failed), 1
        )
        for _ in range(2):
            self.assertEqual(len(self.scan(unreachable).failed), 1)

        comparison, _ = self.manual_report()
        self.assertEqual(comparison["scan_id"], completed_id)
        self.assertEqual(comparison["identical"], 3)
        self.assertIn("più recente", comparison["warnings"][0])

        new_id = self.scan(FakeServer()).completed[0]["scan_id"]
        comparison, _ = self.manual_report()
        self.assertEqual(comparison["scan_id"], new_id)
        self.assertEqual(comparison["warnings"], [])
        with self.database.connect() as connection:
            self.assertEqual(
                connection.execute("SELECT scan_id FROM scans").fetchall(),
                [(new_id,)],
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM remote_files"
                ).fetchone(),
                (3,),
            )

    def test_cancelled_scan_is_marked_incomplete(self):
        server = FakeServer()

        def cancel_on_second_file(worker):
            server.on_open = (
                lambda name: worker.cancel() if name == "b.txt" else None
            )

        outcome = self.scan(server, prepare=cancel_on_second_file)

        self.assertEqual(outcome.cancelled, [True])
        self.assertEqual(outcome.completed + outcome.failed, [])
        comparison, _ = self.manual_report()
        self.assertEqual(comparison["status_label"], "Annullata")
        self.assertEqual(comparison["only_local"], [])
        with self.database.connect() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM scan_errors"
                ).fetchone(),
                (0,),
            )


if __name__ == "__main__":
    unittest.main()
