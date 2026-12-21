import base64
import binascii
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


CONFIG_VERSION = 1
CIPHER_NAME = "AES-256-GCM"
KDF_NAME = "scrypt"
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SALT_SIZE = 16
NONCE_SIZE = 12
KEY_SIZE = 32
MAX_CONFIG_FILE_SIZE = 128 * 1024
MAX_CONFIG_PAYLOAD_SIZE = 64 * 1024
MIN_MASTER_PASSWORD_LENGTH = 12
ASSOCIATED_DATA = b"wordpress-backup-verifier-config-v1"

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


def default_config_path():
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
    return base / "wordpress-backup-verifier" / "config.enc.json"


def _validate_config(config):
    if not isinstance(config, dict):
        raise ConfigStoreError("La configurazione deve essere un oggetto JSON.")
    keys = set(config)
    if not REQUIRED_FIELDS.issubset(keys) or keys - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        raise ConfigStoreError("La configurazione contiene campi non validi.")
    for field in TEXT_FIELDS & keys:
        if not isinstance(config[field], str):
            raise ConfigStoreError(f"Il campo {field} deve essere testo.")
        if len(config[field]) > 4096:
            raise ConfigStoreError(f"Il campo {field} è troppo lungo.")
    if type(config["port"]) is not int or not 1 <= config["port"] <= 65535:
        raise ConfigStoreError("La porta configurata non è valida.")
    if type(config["parallel"]) is not int or not 1 <= config["parallel"] <= 16:
        raise ConfigStoreError("Il parallelismo configurato non è valido.")
    for field in REQUIRED_FIELDS - {"port", "parallel"}:
        if not config[field].strip():
            raise ConfigStoreError(f"Il campo {field} non può essere vuoto.")


class ConfigStore:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_config_path()

    def exists(self):
        return self.path.exists() or self.path.is_symlink()

    def delete(self):
        try:
            self.path.unlink()
        except OSError as exc:
            raise ConfigStoreError(
                f"Impossibile eliminare la configurazione cifrata: {exc}"
            ) from exc

    def save(self, config, master_password):
        _validate_config(config)
        if not isinstance(master_password, str) or (
            len(master_password) < MIN_MASTER_PASSWORD_LENGTH
        ):
            raise ConfigStoreError(
                f"La password principale deve contenere almeno "
                f"{MIN_MASTER_PASSWORD_LENGTH} caratteri."
            )

        salt = os.urandom(SALT_SIZE)
        nonce = os.urandom(NONCE_SIZE)
        key = self._derive_key(master_password, salt)
        try:
            plaintext = json.dumps(
                config,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise ConfigStoreError(
                "Impossibile serializzare la configurazione."
            ) from exc
        if len(plaintext) > MAX_CONFIG_PAYLOAD_SIZE:
            raise ConfigStoreError("La configurazione è troppo grande.")
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, ASSOCIATED_DATA)
        envelope = {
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
        }
        data = json.dumps(
            envelope, sort_keys=True, separators=(",", ":")
        ).encode("ascii")
        self._write_atomically(data)

    def load(self, master_password):
        if not isinstance(master_password, str) or not master_password:
            raise ConfigAuthenticationError("Password principale non inserita.")
        if self.path.is_symlink():
            raise ConfigStoreError(
                "Il file di configurazione non può essere un collegamento simbolico."
            )
        try:
            file_stat = self.path.stat()
            if not stat.S_ISREG(file_stat.st_mode):
                raise ConfigStoreError(
                    "Il percorso della configurazione non è un file regolare."
                )
            if file_stat.st_size > MAX_CONFIG_FILE_SIZE:
                raise ConfigStoreError("Il file di configurazione è troppo grande.")
            if os.name != "nt" and file_stat.st_mode & 0o077:
                raise ConfigStoreError(
                    "Permessi non sicuri sul file cifrato: impostare chmod 600."
                )
            encoded = self.path.read_bytes()
        except OSError as exc:
            raise ConfigStoreError(
                f"Impossibile leggere la configurazione cifrata: {exc}"
            ) from exc

        envelope = self._parse_envelope(encoded)
        salt = self._decode_base64(envelope["salt"], SALT_SIZE, "salt")
        nonce = self._decode_base64(envelope["nonce"], NONCE_SIZE, "nonce")
        ciphertext = self._decode_base64(
            envelope["ciphertext"], None, "contenuto cifrato"
        )
        key = self._derive_key(master_password, salt)
        try:
            plaintext = AESGCM(key).decrypt(
                nonce, ciphertext, ASSOCIATED_DATA
            )
        except InvalidTag as exc:
            raise ConfigAuthenticationError(
                "Password errata oppure file cifrato alterato."
            ) from exc

        try:
            config = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConfigStoreError(
                "Il contenuto decifrato non è una configurazione JSON valida."
            ) from exc
        _validate_config(config)
        return config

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
            raise ConfigStoreError(
                "Memoria insufficiente per derivare la chiave di cifratura."
            ) from exc

    @staticmethod
    def _decode_base64(value, expected_size, label):
        try:
            decoded = base64.b64decode(value, validate=True)
        except (binascii.Error, TypeError, ValueError) as exc:
            raise ConfigStoreError(
                f"Campo non valido nel file cifrato: {label}."
            ) from exc
        if expected_size is not None and len(decoded) != expected_size:
            raise ConfigStoreError(
                f"Lunghezza non valida nel file cifrato: {label}."
            )
        return decoded

    @staticmethod
    def _parse_envelope(encoded):
        try:
            envelope = json.loads(encoded.decode("ascii"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConfigStoreError(
                "Il file di configurazione cifrato non è un JSON valido."
            ) from exc
        if not isinstance(envelope, dict) or set(envelope) != {
            "version", "cipher", "kdf", "salt", "nonce", "ciphertext"
        }:
            raise ConfigStoreError(
                "Il formato del file di configurazione non è riconosciuto."
            )
        if (
            type(envelope["version"]) is not int
            or envelope["version"] != CONFIG_VERSION
            or envelope["cipher"] != CIPHER_NAME
        ):
            raise ConfigStoreError(
                "Versione o algoritmo di cifratura non supportati."
            )
        kdf = envelope["kdf"]
        if (
            not isinstance(kdf, dict)
            or set(kdf) != {"name", "n", "r", "p"}
            or kdf["name"] != KDF_NAME
            or any(type(kdf[field]) is not int for field in ("n", "r", "p"))
            or (kdf["n"], kdf["r"], kdf["p"])
            != (SCRYPT_N, SCRYPT_R, SCRYPT_P)
        ):
            raise ConfigStoreError(
                "Parametri di derivazione della chiave non supportati."
            )
        if not all(
            isinstance(envelope[field], str)
            for field in ("salt", "nonce", "ciphertext")
        ):
            raise ConfigStoreError(
                "Il file di configurazione cifrato contiene valori non validi."
            )
        return envelope

    def _write_atomically(self, data):
        temp_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                os.chmod(self.path.parent, 0o700)
            fd, temp_name = tempfile.mkstemp(
                prefix=".config-", suffix=".tmp", dir=self.path.parent
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name != "nt":
                os.chmod(temp_path, 0o600)
            os.replace(temp_path, self.path)
            if os.name != "nt":
                dir_fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        except OSError as exc:
            raise ConfigStoreError(
                f"Impossibile salvare la configurazione cifrata: {exc}"
            ) from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
