import tempfile
import unittest
from pathlib import Path

from models import i18n
from models.database import Database

i18n.set_language("it")


class DatabaseTests(unittest.TestCase):
    def test_file_tables_match_and_comparison_uses_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "scan.sqlite3")
            database.initialize()

            with database.connect() as connection:
                remote_columns = connection.execute(
                    "PRAGMA table_info(remote_files)"
                ).fetchall()
                local_columns = connection.execute(
                    "PRAGMA table_info(local_files)"
                ).fetchall()
            self.assertEqual(remote_columns, local_columns)

            scan_id = "scan-1"
            timestamp = "2026-12-21T12:00:00+01:00"

            def row(
                parent, name, full_path, sha256, size=10, modified=None,
                crc="00000000",
            ):
                return (
                    scan_id,
                    timestamp,
                    parent,
                    name,
                    full_path,
                    size,
                    None,
                    modified,
                    sha256,
                    crc,
                )

            database.insert_many(
                "remote_files",
                [
                    row("", "index.php", "/blog/index.php", "same"),
                    row("wp-content", "old.jpg", "/blog/wp-content/old.jpg", "remote"),
                    row("", "remote-only.txt", "/blog/remote-only.txt", "remote-only"),
                    row(
                        "", "same-content.txt", "/blog/same-content.txt",
                        "same-content",
                        modified="2026-12-20T12:00:00+01:00",
                    ),
                    row(
                        "", "crc-diff.txt", "/blog/crc-diff.txt",
                        "same-sha", crc="remote-crc",
                    ),
                    row(
                        "", "size-diff.txt", "/blog/size-diff.txt",
                        "same-sha", size=11,
                    ),
                ],
            )
            database.insert_many(
                "local_files",
                [
                    row("", "index.php", "/backup/index.php", "same"),
                    row("wp-content", "old.jpg", "/backup/wp-content/old.jpg", "local"),
                    row("", "local-only.txt", "/backup/local-only.txt", "local-only"),
                    row(
                        "", "same-content.txt", "/backup/same-content.txt",
                        "same-content",
                        modified="2026-12-21T12:00:00+01:00",
                    ),
                    row(
                        "", "crc-diff.txt", "/backup/crc-diff.txt",
                        "same-sha", crc="local-crc",
                    ),
                    row(
                        "", "size-diff.txt", "/backup/size-diff.txt",
                        "same-sha", size=10,
                    ),
                ],
            )

            comparison = database.compare(scan_id)

            self.assertEqual(comparison["identical"], 2)
            self.assertEqual(
                comparison["different"],
                ["crc-diff.txt", "size-diff.txt", "wp-content/old.jpg"],
            )
            substantive_differences = {
                item["path"]: item["fields"]
                for item in comparison["differences"]
            }
            self.assertNotIn("same-content.txt", substantive_differences)
            self.assertEqual(substantive_differences["crc-diff.txt"], ["CRC32"])
            self.assertEqual(substantive_differences["size-diff.txt"], ["Dimensione"])
            self.assertEqual(comparison["only_remote"], ["remote-only.txt"])
            self.assertEqual(comparison["only_local"], ["local-only.txt"])

    def test_insert_many_rejects_untrusted_table_names(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "scan.sqlite3")
            database.initialize()

            with self.assertRaisesRegex(ValueError, "Tabella non valida"):
                database.insert_many("remote_files; DROP TABLE local_files", [])


if __name__ == "__main__":
    unittest.main()
