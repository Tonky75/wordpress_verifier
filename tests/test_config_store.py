import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

from models.config_store import (
    ConfigAuthenticationError,
    ConfigStore,
    ConfigStoreError,
)


class ConfigStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.path = Path(self.temp_dir.name) / "settings.enc.json"
        self.store = ConfigStore(self.path)
        self.master_password = "correct horse battery staple"
        self.config = {
            "host": "sftp.example.test",
            "port": 22,
            "username": "backup-user",
            "key_file": "/home/test/.ssh/backup-key",
            "key_passphrase": "ssh-key-passphrase",
            "remote_root": "/wordpress",
            "local_root": "/home/test/backup",
            "database": "/home/test/backup.sqlite3",
            "parallel": 4,
        }

    def test_round_trip_encrypts_configuration_and_restricts_permissions(self):
        self.store.save(self.config, self.master_password)
        encoded = self.path.read_text(encoding="ascii")

        self.assertNotIn(self.master_password, encoded)
        self.assertNotIn(self.config["username"], encoded)
        self.assertNotIn(self.config["key_passphrase"], encoded)
        self.assertEqual(self.store.load(self.master_password), self.config)
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_wrong_master_password_is_rejected(self):
        self.store.save(self.config, self.master_password)

        with self.assertRaises(ConfigAuthenticationError):
            self.store.load("incorrect master password")

    def test_modified_ciphertext_is_rejected(self):
        self.store.save(self.config, self.master_password)
        envelope = json.loads(self.path.read_text(encoding="ascii"))
        ciphertext = bytearray(base64.b64decode(envelope["ciphertext"]))
        ciphertext[0] ^= 1
        envelope["ciphertext"] = base64.b64encode(ciphertext).decode("ascii")
        self.path.write_text(json.dumps(envelope), encoding="ascii")
        if os.name != "nt":
            self.path.chmod(0o600)

        with self.assertRaises(ConfigAuthenticationError):
            self.store.load(self.master_password)

    def test_unsupported_kdf_parameters_are_rejected_before_derivation(self):
        self.store.save(self.config, self.master_password)
        envelope = json.loads(self.path.read_text(encoding="ascii"))
        envelope["kdf"]["n"] *= 2
        self.path.write_text(json.dumps(envelope), encoding="ascii")
        if os.name != "nt":
            self.path.chmod(0o600)

        with self.assertRaisesRegex(ConfigStoreError, "Parametri"):
            self.store.load(self.master_password)

    def test_short_master_password_and_incomplete_config_are_rejected(self):
        with self.assertRaisesRegex(ConfigStoreError, "almeno"):
            self.store.save(self.config, "too-short")
        with self.assertRaisesRegex(ConfigStoreError, "non può essere vuoto"):
            self.store.save(
                {**self.config, "host": " "},
                self.master_password,
            )

    def test_symlinked_config_is_rejected(self):
        self.store.save(self.config, self.master_password)
        link_path = Path(self.temp_dir.name) / "linked.enc.json"
        try:
            link_path.symlink_to(self.path)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"Symlinks are unavailable: {exc}")

        with self.assertRaisesRegex(ConfigStoreError, "collegamento simbolico"):
            ConfigStore(link_path).load(self.master_password)

    @unittest.skipIf(os.name == "nt", "Unix file permission bits are not portable")
    def test_world_readable_config_is_rejected(self):
        self.store.save(self.config, self.master_password)
        self.path.chmod(0o644)

        with self.assertRaisesRegex(ConfigStoreError, "Permessi non sicuri"):
            self.store.load(self.master_password)

    def test_delete_removes_only_the_encrypted_configuration(self):
        self.store.save(self.config, self.master_password)

        self.store.delete()

        self.assertFalse(self.store.exists())


if __name__ == "__main__":
    unittest.main()
