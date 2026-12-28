import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from models import i18n
from models.config_store import (
    ConfigAuthenticationError,
    ConfigStore,
    ConfigStoreError,
)

i18n.set_language("it")


def legacy_file(config, password):
    """Build a file as written by the single-configuration version."""
    salt, nonce = os.urandom(16), os.urandom(12)
    key = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())
    ciphertext = AESGCM(key).encrypt(
        nonce, json.dumps(config).encode(), b"wordpress-backup-verifier-config-v1"
    )
    return json.dumps({
        "version": 1,
        "cipher": "AES-256-GCM",
        "kdf": {"name": "scrypt", "n": 2**15, "r": 8, "p": 1},
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(ciphertext).decode(),
    }).encode()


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

    def save_one(self):
        vault = self.store.create(self.master_password)
        vault.save_profile("Blog", self.config)
        return vault

    def write_envelope(self, envelope):
        self.path.write_text(json.dumps(envelope), encoding="ascii")
        if os.name != "nt":
            self.path.chmod(0o600)

    def test_round_trip_encrypts_profiles_and_restricts_permissions(self):
        other = {**self.config, "host": "other.example.test"}
        vault = self.save_one()
        vault.save_profile("Sito cliente", other)

        for path in (self.path, self.store.backup_path):
            encoded = path.read_text(encoding="ascii")
            for secret in (
                self.master_password, "Blog", self.config["username"],
                self.config["key_passphrase"],
            ):
                self.assertNotIn(secret, encoded)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            self.store.unlock(self.master_password).profiles,
            {"Blog": self.config, "Sito cliente": other},
        )
        if os.name != "nt":
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_each_save_uses_a_new_nonce(self):
        vault = self.save_one()
        first = json.loads(self.path.read_text())["nonce"]
        vault.save_profile("Blog", self.config, previous_name="Blog")

        self.assertNotEqual(first, json.loads(self.path.read_text())["nonce"])

    def test_creating_a_vault_writes_nothing_until_first_save(self):
        self.store.create(self.master_password)

        self.assertFalse(self.store.exists())

    def test_rename_delete_and_duplicate_names(self):
        vault = self.save_one()
        vault.save_profile("Secondo", self.config)
        with self.assertRaisesRegex(ConfigStoreError, "Esiste già"):
            vault.save_profile("BLOG", self.config, previous_name="Secondo")
        vault.save_profile("Rinominato", self.config, previous_name="Secondo")
        vault.delete_profile("Blog")

        self.assertEqual(
            list(self.store.unlock(self.master_password).profiles),
            ["Rinominato"],
        )

    def test_failed_write_leaves_memory_and_file_unchanged(self):
        vault = self.save_one()
        before = self.path.read_bytes()
        with patch("models.config_store.os.replace", side_effect=OSError("full")):
            with self.assertRaises(ConfigStoreError):
                vault.save_profile("Altro", self.config)

        self.assertEqual(list(vault.profiles), ["Blog"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_concurrent_modification_is_not_overwritten(self):
        first = self.save_one()
        second = self.store.unlock(self.master_password)
        second.save_profile("Altro", self.config)

        with self.assertRaisesRegex(ConfigStoreError, "modificato"):
            first.delete_profile("Blog")

        self.assertEqual(
            set(self.store.unlock(self.master_password).profiles),
            {"Blog", "Altro"},
        )

    def test_change_password_reencrypts_backups(self):
        self.path.write_bytes(legacy_file(self.config, self.master_password))
        self.path.chmod(0o600)
        vault = self.store.unlock(self.master_password)
        with self.assertRaises(ConfigAuthenticationError):
            vault.change_password("incorrect password", "another long password")

        vault.change_password(self.master_password, "another long password")

        self.assertFalse(self.store.legacy_backup_path.exists())
        for path in (self.path, self.store.backup_path):
            store = ConfigStore(path)
            with self.assertRaises(ConfigAuthenticationError):
                store.unlock(self.master_password)
            self.assertEqual(
                len(store.unlock("another long password").profiles), 1
            )
        vault.save_profile("Dopo", self.config)
        self.assertEqual(
            len(self.store.unlock("another long password").profiles), 2
        )

    def test_closed_vault_cannot_be_used(self):
        vault = self.save_one()
        vault.close()

        self.assertEqual(vault.profiles, {})
        with self.assertRaisesRegex(ConfigStoreError, "sbloccate"):
            vault.save_profile("Altro", self.config)

    def test_legacy_file_is_migrated_and_kept_as_backup(self):
        original = legacy_file(self.config, self.master_password)
        self.path.write_bytes(original)
        self.path.chmod(0o600)
        with self.assertRaises(ConfigAuthenticationError):
            self.store.unlock("incorrect master password")
        self.assertEqual(self.path.read_bytes(), original)

        self.store.unlock(self.master_password)

        self.assertEqual(self.store.legacy_backup_path.read_bytes(), original)
        self.assertEqual(json.loads(self.path.read_text())["version"], 2)
        self.assertEqual(
            self.store.unlock(self.master_password).profiles,
            {"Configurazione importata": self.config},
        )

    def test_wrong_master_password_is_rejected(self):
        self.save_one()

        with self.assertRaises(ConfigAuthenticationError):
            self.store.unlock("incorrect master password")

    def test_modified_ciphertext_and_version_are_rejected(self):
        self.save_one()
        envelope = json.loads(self.path.read_text(encoding="ascii"))
        self.write_envelope({**envelope, "version": 1})
        with self.assertRaises(ConfigAuthenticationError):
            self.store.unlock(self.master_password)

        ciphertext = bytearray(base64.b64decode(envelope["ciphertext"]))
        ciphertext[0] ^= 1
        envelope["ciphertext"] = base64.b64encode(ciphertext).decode("ascii")
        self.write_envelope(envelope)
        with self.assertRaises(ConfigAuthenticationError):
            self.store.unlock(self.master_password)

    def test_unsupported_kdf_parameters_are_rejected_before_derivation(self):
        self.save_one()
        envelope = json.loads(self.path.read_text(encoding="ascii"))
        envelope["kdf"]["n"] *= 2
        self.write_envelope(envelope)

        with self.assertRaisesRegex(ConfigStoreError, "Parametri"):
            self.store.unlock(self.master_password)

    def test_short_master_password_and_incomplete_config_are_rejected(self):
        with self.assertRaisesRegex(ConfigStoreError, "almeno"):
            self.store.create("too-short")
        vault = self.store.create(self.master_password)
        with self.assertRaisesRegex(ConfigStoreError, "non può essere vuoto"):
            vault.save_profile("Blog", {**self.config, "host": " "})
        with self.assertRaisesRegex(ConfigStoreError, "nome"):
            vault.save_profile("", self.config)
        self.assertFalse(self.store.exists())

    def test_symlinked_config_is_rejected(self):
        self.save_one()
        link_path = Path(self.temp_dir.name) / "linked.enc.json"
        try:
            link_path.symlink_to(self.path)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"Symlinks are unavailable: {exc}")

        with self.assertRaisesRegex(ConfigStoreError, "collegamento simbolico"):
            ConfigStore(link_path).unlock(self.master_password)

    @unittest.skipIf(os.name == "nt", "Unix file permission bits are not portable")
    def test_world_readable_config_is_rejected(self):
        self.save_one()
        self.path.chmod(0o644)

        with self.assertRaisesRegex(ConfigStoreError, "Permessi non sicuri"):
            self.store.unlock(self.master_password)

    def test_delete_removes_file_and_backups_only(self):
        self.save_one().save_profile("Altro", self.config)
        unrelated = Path(self.temp_dir.name) / "other.txt"
        unrelated.touch()

        self.store.delete()

        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [unrelated])


if __name__ == "__main__":
    unittest.main()
