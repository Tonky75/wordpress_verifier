import io
import os
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from models import i18n
from models.hasher import (
    CHUNK_SIZE,
    SFTP_MAX_CONCURRENT_REQUESTS,
    SFTP_READ_WINDOW_SIZE,
    digest_sftp_stream,
    digest_stream,
)
from workers.scan_worker import (
    SFTP_CHANNEL_TIMEOUT,
    SFTP_LIST_READ_AHEADS,
    ScanWorker,
    local_inventory,
    remote_inventory,
)

i18n.set_language("it")


class RecordingDatabase:
    def __init__(self):
        self.batches = []

    def insert_many(self, _table, rows):
        self.batches.append(list(rows))


class ScanWorkerInventoryTests(unittest.TestCase):
    def test_digest_stream_returns_expected_hashes(self):
        size, sha256, crc32 = digest_stream(io.BytesIO(b"abc"))

        self.assertEqual(size, 3)
        self.assertEqual(
            sha256,
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )
        self.assertEqual(crc32, "352441c2")

    def test_sftp_digest_reads_in_bounded_pipelined_windows(self):
        class FakeSFTPFile:
            def __init__(self, content):
                self.content = content
                self.position = 0
                self.readv_calls = []

            def readv(self, chunks, max_concurrent_prefetch_requests):
                offset, length = chunks[0]
                self.readv_calls.append(
                    (offset, length, max_concurrent_prefetch_requests)
                )
                block = self.content[offset:offset + length]
                self.position = offset + len(block)
                yield block

            def read(self, size):
                block = self.content[self.position:self.position + size]
                self.position += len(block)
                return block

        content = b"x" * (SFTP_READ_WINDOW_SIZE + 17)
        stream = FakeSFTPFile(content)
        request_limit = SFTP_MAX_CONCURRENT_REQUESTS // 4

        result = digest_sftp_stream(
            stream, len(content), max_concurrent_requests=request_limit
        )
        expected = digest_stream(io.BytesIO(content))

        self.assertEqual(result, expected)
        self.assertEqual(
            stream.readv_calls,
            [
                (0, SFTP_READ_WINDOW_SIZE, request_limit),
                (
                    SFTP_READ_WINDOW_SIZE,
                    len(content) - SFTP_READ_WINDOW_SIZE,
                    request_limit,
                ),
            ],
        )

    def test_digest_stream_checks_cancellation_between_chunks(self):
        stream = io.BytesIO(b"x" * (CHUNK_SIZE * 2))
        checks = 0

        def cancel_after_first_chunk():
            nonlocal checks
            checks += 1
            if checks == 2:
                raise RuntimeError("cancelled")

        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            digest_stream(stream, cancel_after_first_chunk)

        self.assertEqual(stream.tell(), CHUNK_SIZE)

    def test_cancel_closes_all_active_ssh_clients(self):
        class FakeClient:
            closed = False

            def close(self):
                self.closed = True

        worker = ScanWorker({"parallel": 1})
        clients = [FakeClient(), FakeClient()]
        worker._active_clients.extend(clients)

        worker.cancel()

        self.assertTrue(all(client.closed for client in clients))

    def test_local_inventory_skips_symlinks(self):
        with tempfile.TemporaryDirectory() as root:
            target = os.path.join(root, "target.txt")
            with open(target, "w", encoding="utf-8") as file:
                file.write("content")
            link = os.path.join(root, "link.txt")
            try:
                os.symlink(target, link)
            except (NotImplementedError, OSError) as exc:
                self.skipTest(f"Symlinks are unavailable: {exc}")

            self.assertEqual(local_inventory(root, lambda: None), [target])

    def test_local_inventory_skips_named_pipes(self):
        with tempfile.TemporaryDirectory() as root:
            pipe = os.path.join(root, "blocked-pipe")
            try:
                os.mkfifo(pipe)
            except (AttributeError, NotImplementedError, OSError) as exc:
                self.skipTest(f"Named pipes are unavailable: {exc}")

            self.assertEqual(local_inventory(root, lambda: None), [])

    def test_local_inventory_propagates_walk_errors(self):
        def fail_walk(_root, onerror):
            onerror(PermissionError("access denied"))

        with patch("workers.scan_worker.os.walk", side_effect=fail_walk):
            with self.assertRaisesRegex(PermissionError, "access denied"):
                local_inventory("/unreadable", lambda: None)

    def test_remote_inventory_reports_directory_on_timeout(self):
        class FakeSFTP:
            def __init__(self):
                self.calls = []

            def listdir_iter(self, folder, read_aheads):
                self.calls.append((folder, read_aheads))
                if folder == "/blog":
                    yield SimpleNamespace(
                        filename="wp-content",
                        st_mode=stat.S_IFDIR,
                    )
                else:
                    raise TimeoutError()

        sftp = FakeSFTP()
        with self.assertRaisesRegex(
            TimeoutError,
            rf"/blog/wp-content.*{SFTP_CHANNEL_TIMEOUT} secondi",
        ):
            list(remote_inventory(
                sftp, "/blog", lambda: None, lambda *_args: None
            ))

        self.assertEqual(
            sftp.calls,
            [
                ("/blog", SFTP_LIST_READ_AHEADS),
                ("/blog/wp-content", SFTP_LIST_READ_AHEADS),
            ],
        )

    def test_hash_results_flush_once_after_inventory_finishes(self):
        worker = ScanWorker({"parallel": 1})
        database = RecordingDatabase()
        worker._database = database

        result = worker.process_hashes(
            range(5),
            lambda value: (value,),
            "local_files",
            "test hash",
            0,
            40,
            total=5,
        )

        self.assertEqual(result[0], 5)
        self.assertEqual(len(database.batches), 1)
        self.assertCountEqual(database.batches[0], [(0,), (1,), (2,), (3,), (4,)])


if __name__ == "__main__":
    unittest.main()
