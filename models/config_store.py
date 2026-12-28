import base64
import binascii
import hmac
import json
import os
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from models.i18n import tr

# La versione 1 conteneva una sola configurazione, la 2 un elenco con nomi.
LEGACY_CONFIG_VERSION = 1
CONFIG_VERSION = 2
CIPHER_NAME = "AES-256-GCM"
KDF_NAME = "scrypt"
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SALT_SIZE = 16
NONCE_SIZE = 12
KEY_SIZE = 32
MAX_CONFIG_FILE_SIZE = 2 * 1024 * 1024
MAX_CONFIG_PAYLOAD_SIZE = 1024 * 1024
MAX_PROFILE_NAME_LENGTH = 100
MIN_MASTER_PASSWORD_LENGTH = 12
ASSOCIATED_DATA = {
    LEGACY_CONFIG_VERSION: b"wordpress-backup-verifier-config-v1",
    CONFIG_VERSION: b"wordpress-backup-verifier-config-v2",
}

REQUIRED_FIELDS = {
    "host",
    "port",
    "username",
    "key_file",
    "remote_root",
    "local_root",
    "database",
    "parallel",
}
OPTIONAL_FIELDS = {"key_passphrase"}
TEXT_FIELDS = {
    "host",
    "username",
    "key_file",
    "remote_root",
    "local_root",
    "database",
    "key_passphrase",
}


class ConfigStoreError(Exception):
    pass


class ConfigAuthenticationError(ConfigStoreError):
    pass


def config_directory():
    """Return the user's directory for the application's own files."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = (
            Path(appdata).expanduser()
            if appdata
            else Path.home() / "AppData" / "Roaming"
        )
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg_config = os.environ.get("XDG_CONFIG_HOME")
        base = (
            Path(xdg_config)
            if xdg_config and Path(xdg_config).is_absolute()
            else Path.home() / ".config"
        )
    return base / "wordpress-backup-verifier"


def default_config_path():
    return config_directory() / "config.enc.json"


def _validate_config(config):
    if not isinstance(config, dict):
        raise ConfigStoreError(tr("config.not_object"))
    keys = set(config)
    if not REQUIRED_FIELDS.issubset(keys) or keys - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        raise ConfigStoreError(tr("config.invalid_fields"))
    for field in TEXT_FIELDS & keys:
        if not isinstance(config[field], str):
            raise ConfigStoreError(tr("config.field_not_text", field=field))
        if len(config[field]) > 4096:
            raise ConfigStoreError(tr("config.field_too_long", field=field))
    if type(config["port"]) is not int or not 1 <= config["port"] <= 65535:
        raise ConfigStoreError(tr("config.invalid_port"))
    if type(config["parallel"]) is not int or not 1 <= config["parallel"] <= 16:
        raise ConfigStoreError(tr("config.invalid_parallel"))
    for field in REQUIRED_FIELDS - {"port", "parallel"}:
        if not config[field].strip():
            raise ConfigStoreError(tr("config.field_empty", field=field))


def _validate_password(master_password):
    if not isinstance(master_password, str) or (
        len(master_password) < MIN_MASTER_PASSWORD_LENGTH
    ):
        raise ConfigStoreError(
            tr("config.password_too_short", minimum=MIN_MASTER_PASSWORD_LENGTH)
        )


def _validate_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ConfigStoreError(tr("config.name_empty"))
    if name != name.strip() or not name.isprintable():
        raise ConfigStoreError(tr("config.name_invalid"))
    if len(name) > MAX_PROFILE_NAME_LENGTH:
        raise ConfigStoreError(tr("config.name_too_long"))


def _parse_profiles(payload):
    if (
        not isinstance(payload, dict)
        or set(payload) != {"profiles"}
        or not isinstance(payload["profiles"], list)
    ):
        raise ConfigStoreError(tr("config.invalid_list"))
    profiles = {}
    seen = set()
    for entry in payload["profiles"]:
        if not isinstance(entry, dict) or set(entry) != {"name", "config"}:
            raise ConfigStoreError(tr("config.invalid_list"))
        _validate_name(entry["name"])
        _validate_config(entry["config"])
        if entry["name"].casefold() in seen:
            raise ConfigStoreError(tr("config.duplicate_names"))
        seen.add(entry["name"].casefold())
        profiles[entry["name"]] = entry["config"]
    return profiles


class ConfigVault:
    """Unlocked configurations.

    Holds the derived key, not the master password, until close() is called.
    """

    def __init__(self, store, key, salt, profiles, revision):
        self._store = store
        self._key = key
        self._salt = salt
        self._profiles = profiles
        # Contenuto del file all'ultima lettura o scrittura: rileva le
        # modifiche fatte nel frattempo da un'altra istanza.
        self._revision = revision

    @property
    def profiles(self):
        return {name: dict(config) for name, config in self._profiles.items()}

    def save_profile(self, name, config, previous_name=None):
        """Add a profile, or replace and possibly rename ``previous_name``."""
        _validate_name(name)
        _validate_config(config)
        profiles = {
            key: value for key, value in self._profiles.items()
            if key != previous_name
        }
        if name.casefold() in {key.casefold() for key in profiles}:
            raise ConfigStoreError(tr("config.name_exists", name=name))
        profiles[name] = dict(config)
        self._commit(profiles)

    def delete_profile(self, name):
        self._commit({
            key: value for key, value in self._profiles.items() if key != name
        })

    def change_password(self, current_password, new_password):
        current_key = self._store._derive_key(current_password, self._salt)
        if not hmac.compare_digest(current_key, self._require_key()):
            raise ConfigAuthenticationError(tr("config.wrong_current_password"))
        _validate_password(new_password)
        salt = os.urandom(SALT_SIZE)
        key = self._store._derive_key(new_password, salt)
        self._commit(self._profiles, key, salt)
        # Le copie precedenti si aprirebbero ancora con la vecchia password.
        try:
            self._store._write_atomically(self._store.backup_path, self._revision)
            self._store.legacy_backup_path.unlink(missing_ok=True)
        except (ConfigStoreError, OSError) as exc:
            raise ConfigStoreError(tr("config.backup_not_updated", error=exc)) from exc

    def close(self):
        self._key = None
        self._profiles = {}

    def _require_key(self):
        if self._key is None:
            raise ConfigStoreError(tr("config.locked"))
        return self._key

    def _commit(self, profiles, key=None, salt=None, backup=True):
        key = key or self._require_key()
        salt = salt or self._salt
        data = self._store._encrypt(profiles, key, salt)
        current = self._store._read_file() if self._store.exists() else None
        if current != self._revision:
            raise ConfigStoreError(tr("config.modified_elsewhere"))
        if backup and current is not None:
            self._store._write_atomically(self._store.backup_path, current)
        self._store._write_atomically(self._store.path, data)
        self._profiles = profiles
        self._key = key
        self._salt = salt
        self._revision = data


class ConfigStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_config_path()
        self.backup_path = self.path.with_name(self.path.name + ".bak")
        self.legacy_backup_path = self.path.with_name(self.path.name + ".v1.bak")

    def exists(self):
        return self.path.exists() or self.path.is_symlink()

    def delete(self):
        """Delete the encrypted file together with its backup copies."""
        try:
            self.path.unlink()
            self.backup_path.unlink(missing_ok=True)
            self.legacy_backup_path.unlink(missing_ok=True)
        except OSError as exc:
            raise ConfigStoreError(tr("config.delete_failed", error=exc)) from exc

    def create(self, master_password):
        """Return an empty vault; the file is written at the first save."""
        _validate_password(master_password)
        salt = os.urandom(SALT_SIZE)
        return ConfigVault(
            self, self._derive_key(master_password, salt), salt, {}, None
        )

    def unlock(self, master_password):
        if not isinstance(master_password, str) or not master_password:
            raise ConfigAuthenticationError(tr("config.no_password"))
        encoded = self._read_file()
        envelope = self._parse_envelope(encoded)
        salt = self._decode_base64(envelope["salt"], SALT_SIZE, "salt")
        nonce = self._decode_base64(envelope["nonce"], NONCE_SIZE, "nonce")
        ciphertext = self._decode_base64(
            envelope["ciphertext"], None, tr("config.encrypted_content")
        )
        key = self._derive_key(master_password, salt)
        try:
            plaintext = AESGCM(key).decrypt(
                nonce, ciphertext, ASSOCIATED_DATA[envelope["version"]]
            )
        except InvalidTag as exc:
            raise ConfigAuthenticationError(tr("config.wrong_password")) from exc

        try:
            payload = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConfigStoreError(tr("config.invalid_decrypted")) from exc
        if envelope["version"] == LEGACY_CONFIG_VERSION:
            _validate_config(payload)
            vault = ConfigVault(self, key, salt, {}, encoded)
            self._write_atomically(self.legacy_backup_path, encoded)
            vault._commit({tr("profiles.imported_name"): payload}, backup=False)
            return vault
        return ConfigVault(self, key, salt, _parse_profiles(payload), encoded)

    def _read_file(self):
        if self.path.is_symlink():
            raise ConfigStoreError(tr("config.symlink"))
        try:
            file_stat = self.path.stat()
            if not stat.S_ISREG(file_stat.st_mode):
                raise ConfigStoreError(tr("config.not_regular"))
            if file_stat.st_size > MAX_CONFIG_FILE_SIZE:
                raise ConfigStoreError(tr("config.file_too_large"))
            if os.name != "nt" and file_stat.st_mode & 0o077:
                raise ConfigStoreError(tr("config.permissions"))
            return self.path.read_bytes()
        except OSError as exc:
            raise ConfigStoreError(tr("config.read_failed", error=exc)) from exc

    @staticmethod
    def _encrypt(profiles, key, salt):
        try:
            plaintext = json.dumps(
                {"profiles": [
                    {"name": name, "config": config}
                    for name, config in profiles.items()
                ]},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise ConfigStoreError(tr("config.serialize_failed")) from exc
        if len(plaintext) > MAX_CONFIG_PAYLOAD_SIZE:
            raise ConfigStoreError(tr("config.content_too_large"))
        nonce = os.urandom(NONCE_SIZE)
        ciphertext = AESGCM(key).encrypt(
            nonce, plaintext, ASSOCIATED_DATA[CONFIG_VERSION]
        )
        return json.dumps(
            {
                "version": CONFIG_VERSION,
                "cipher": CIPHER_NAME,
                "kdf": {
                    "name": KDF_NAME,
                    "n": SCRYPT_N,
                    "r": SCRYPT_R,
                    "p": SCRYPT_P,
                },
                "salt": base64.b64encode(salt).decode("ascii"),
                "nonce": base64.b64encode(nonce).decode("ascii"),
                "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")

    @staticmethod
    def _derive_key(master_password, salt):
        password_bytes = unicodedata.normalize("NFC", master_password).encode("utf-8")
        try:
            return Scrypt(
                salt=salt,
                length=KEY_SIZE,
                n=SCRYPT_N,
                r=SCRYPT_R,
                p=SCRYPT_P,
            ).derive(password_bytes)
        except MemoryError as exc:
            raise ConfigStoreError(tr("config.no_memory")) from exc

    @staticmethod
    def _decode_base64(value, expected_size, label):
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, TypeError, ValueError) as exc:
            raise ConfigStoreError(tr("config.invalid_value", label=label)) from exc
        if expected_size is not None and len(decoded) != expected_size:
            raise ConfigStoreError(tr("config.invalid_length", label=label))
        return decoded

    @staticmethod
    def _parse_envelope(encoded):
        try:
            envelope = json.loads(encoded.decode("ascii"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConfigStoreError(tr("config.invalid_json")) from exc
        if not isinstance(envelope, dict) or set(envelope) != {
            "version", "cipher", "kdf", "salt", "nonce", "ciphertext"
        }:
            raise ConfigStoreError(tr("config.unknown_format"))
        if (
            type(envelope["version"]) is not int
            or envelope["version"] not in ASSOCIATED_DATA
            or envelope["cipher"] != CIPHER_NAME
        ):
            raise ConfigStoreError(tr("config.unsupported_version"))
        kdf = envelope["kdf"]
        if (
            not isinstance(kdf, dict)
            or set(kdf) != {"name", "n", "r", "p"}
            or kdf["name"] != KDF_NAME
            or any(type(kdf[field]) is not int for field in ("n", "r", "p"))
            or (kdf["n"], kdf["r"], kdf["p"])
            != (SCRYPT_N, SCRYPT_R, SCRYPT_P)
        ):
            raise ConfigStoreError(tr("config.unsupported_kdf"))
        if not all(
            isinstance(envelope[field], str)
            for field in ("salt", "nonce", "ciphertext")
        ):
            raise ConfigStoreError(tr("config.invalid_values"))
        return envelope

    @staticmethod
    def _write_atomically(path, data):
        temp_path = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                os.chmod(path.parent, 0o700)
            fd, temp_name = tempfile.mkstemp(
                prefix=".config-", suffix=".tmp", dir=path.parent
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name != "nt":
                os.chmod(temp_path, 0o600)
            os.replace(temp_path, path)
            if os.name != "nt":
                dir_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        except OSError as exc:
            raise ConfigStoreError(tr("config.write_failed", error=exc)) from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
