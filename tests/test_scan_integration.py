import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook

from models import i18n
from workers.scan_worker import ScanWorker

i18n.set_language("it")


class FakeSFTPStream:
    def __init__(self, content):
        self.content = content
        self.position = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def readv(self, chunks, max_concurrent_prefetch_requests):
        offset, length = chunks[0]
        block = self.content[offset:offset + length]
        self.position = offset + len(block)
        yield block

    def read(self, size):
        block = self.content[self.position:self.position + size]
        self.position += len(block)
        return block


class FakeSFTP:
    def __init__(self, content):
        self.content = content

    def get_channel(self):
        return self

    def settimeout(self, _timeout):
        pass

    def listdir_iter(self, folder, read_aheads):
        if folder != "/blog" or read_aheads != 1:
            raise AssertionError("Unexpected remote inventory request")
        yield SimpleNamespace(
            filename="site.txt",
            st_mode=stat.S_IFREG | 0o644,
            st_size=len(self.content),
            st_mtime=1_700_000_000,
        )

    def open(self, path, _mode):
        if path != "/blog/site.txt":
            raise AssertionError("Unexpected remote file")
        return FakeSFTPStream(self.content)

    def close(self):
        pass


class FakeSSHClient:
    def __init__(self, content):
        self.content = content
        self.connect_calls = []

    def load_system_host_keys(self):
        pass

    def set_missing_host_key_policy(self, _policy):
        pass

    def connect(self, **kwargs):
        self.connect_calls.append(kwargs)

    def open_sftp(self):
        return FakeSFTP(self.content)

    def close(self):
        pass


class ScanIntegrationTests(unittest.TestCase):
    def test_worker_scans_hashes_and_compares_local_and_remote_files(self):
        content = b"same WordPress backup content"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local_root = root / "local"
            local_root.mkdir()
            local_file = local_root / "site.txt"
            local_file.write_bytes(content)
            os.utime(local_file, (1_700_000_000, 1_700_000_000))
            key_file = root / "key"
            key_file.touch()
            database_file = root / "scan.sqlite3"

            worker = ScanWorker({
                "host": "test.example",
                "port": 22,
                "username": "test",
                "key_file": str(key_file),
                "key_passphrase": "test SSH key passphrase",
                "remote_root": "/blog",
                "local_root": str(local_root),
                "database": str(database_file),
                "parallel": 1,
            })
            results = []
            clients = []
            worker.completed.connect(results.append)

            def create_client():
                client = FakeSSHClient(content)
                clients.append(client)
                return client

            with patch(
                "workers.scan_worker.paramiko.SSHClient",
                side_effect=create_client,
            ):
                worker._run_scan()

            self.assertEqual(len(results), 1)
            self.assertTrue(clients)
            self.assertTrue(all(
                call["passphrase"] == "test SSH key passphrase"
                for client in clients
                for call in client.connect_calls
            ))
            self.assertEqual(results[0]["comparison"]["identical"], 1)
            self.assertEqual(results[0]["comparison"]["only_remote"], [])
            self.assertEqual(results[0]["comparison"]["only_local"], [])
            self.assertEqual(results[0]["comparison"]["different"], [])
            report_path = Path(results[0]["report_path"])
            self.assertTrue(report_path.is_file())
            workbook = load_workbook(report_path, read_only=True, data_only=True)
            self.addCleanup(workbook.close)
            self.assertEqual(
                workbook["Riepilogo"]["B6"].value,
                1,
            )


if __name__ == "__main__":
    unittest.main()
