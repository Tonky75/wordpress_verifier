"""Interface texts, read from ``key = text`` files.

Built-in languages live in the ``lang`` directory of the application; users can
add their own files. English is complete and is the fallback for every text
that a language file lacks or gets wrong.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

LANG_DIR = Path(__file__).resolve().parent.parent / "lang"
LANG_SUFFIX = ".lang"
FALLBACK_LANGUAGE = "en"
BUILTIN_LANGUAGES = ("it", "en")
AUTOMATIC = "auto"
MAX_LANGUAGE_FILE_SIZE = 1024 * 1024

_CODE = re.compile(r"[a-z]{2,3}(?:[-_][A-Za-z0-9]{1,16}){0,3}")
_KEY = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)+")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


class LanguageError(Exception):
    """A language file cannot be used; ``reason`` is a text key."""

    def __init__(self, reason, **params):
        super().__init__(reason)
        self.reason = reason
        self.params = params

    def __str__(self):
        return tr(self.reason, **self.params)


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    path: Path
    builtin: bool


@dataclass
class LanguageFile:
    """Usable texts of a file, and what had to be ignored."""

    texts: dict
    invalid_lines: list = field(default_factory=list)
    unknown_keys: list = field(default_factory=list)
    wrong_placeholders: list = field(default_factory=list)
    missing_keys: list = field(default_factory=list)


def is_valid_code(code):
    return _CODE.fullmatch(code) is not None


def base_language(code):
    """Return "it" for "it-custom"."""
    return re.split("[-_]", code)[0]


def _unescape(value):
    return re.sub(
        r"\\([n\\])", lambda match: "\n" if match[1] == "n" else "\\", value
    )


def _escape(value):
    return value.replace("\\", "\\\\").replace("\n", "\\n")


def _parse(content):
    entries = {}
    invalid_lines = []
    for number, line in enumerate(content.split("\n"), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not _KEY.fullmatch(key):
            invalid_lines.append(number)
            continue
        value = _unescape(value.strip())
        # Un valore vuoto è un testo non ancora tradotto.
        if value.strip():
            entries[key] = value
    return entries, invalid_lines


def _read(path):
    try:
        with open(path, "rb") as stream:
            data = stream.read(MAX_LANGUAGE_FILE_SIZE + 1)
    except OSError as exc:
        raise LanguageError("language.error_read", error=exc) from exc
    if len(data) > MAX_LANGUAGE_FILE_SIZE:
        raise LanguageError("language.error_size")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LanguageError("language.error_encoding") from exc


def _load_builtin(code):
    return _parse(_read(LANG_DIR / f"{code}{LANG_SUFFIX}"))[0]


def read_language_file(path):
    """Read and check a file against the English texts."""
    reference = _load_builtin(FALLBACK_LANGUAGE)
    # Istruzioni del modello: non fanno parte dei testi da tradurre.
    del reference["language.template_help"]
    entries, invalid_lines = _parse(_read(path))
    result = LanguageFile({}, invalid_lines)
    for key, value in entries.items():
        if key not in reference:
            result.unknown_keys.append(key)
        elif set(_PLACEHOLDER.findall(value)) != set(
            _PLACEHOLDER.findall(reference[key])
        ):
            result.wrong_placeholders.append(key)
        else:
            result.texts[key] = value
    result.missing_keys = [key for key in reference if key not in entries]
    if not result.texts:
        raise LanguageError("language.error_empty")
    return result


def available_languages(user_dir=None):
    """List built-in languages, then the usable files in ``user_dir``."""
    languages = [
        Language(
            code, _load_builtin(code)["language.name"],
            LANG_DIR / f"{code}{LANG_SUFFIX}", True,
        )
        for code in BUILTIN_LANGUAGES
    ]
    if user_dir is None:
        return languages
    try:
        paths = sorted(Path(user_dir).glob(f"*{LANG_SUFFIX}"))
    except OSError:
        return languages
    for path in paths:
        code = path.name.removesuffix(LANG_SUFFIX)
        if not is_valid_code(code) or code in BUILTIN_LANGUAGES:
            continue
        try:
            texts = read_language_file(path).texts
        except LanguageError:
            continue
        languages.append(
            Language(code, texts.get("language.name", code), path, False)
        )
    return languages


def resolve_language(setting, system_languages, languages):
    """Choose the language: the user's choice, or else the system's.

    Any system language other than Italian gives English.
    """
    if setting in {language.code for language in languages}:
        return setting
    first = next(iter(system_languages), "")
    return "it" if base_language(first.lower()) == "it" else FALLBACK_LANGUAGE


_texts = None
_language = FALLBACK_LANGUAGE


def set_language(code, languages=None):
    """Activate a language. Unusable files leave the fallback texts."""
    global _texts, _language
    texts = _load_builtin(FALLBACK_LANGUAGE)
    base = base_language(code)
    if base in BUILTIN_LANGUAGES:
        texts.update(_load_builtin(base))
    for language in languages or ():
        if language.code == code and not language.builtin:
            try:
                texts.update(read_language_file(language.path).texts)
            except LanguageError:
                pass
    _texts, _language = texts, code


def current_language():
    return _language


def tr(key, /, **params):
    """Return the text for ``key`` with its placeholders filled in."""
    if _texts is None:
        set_language(FALLBACK_LANGUAGE)
    # Sostituzione semplice, non str.format: un file esterno non deve poter
    # raggiungere gli attributi degli oggetti.
    return _PLACEHOLDER.sub(
        lambda match: str(params.get(match[1], match[0])), _texts.get(key, key)
    )


def export_template(path):
    """Write every current text to a file ready to be translated."""
    if _texts is None:
        set_language(FALLBACK_LANGUAGE)
    lines = [f"# {line}".rstrip() for line in tr("language.template_help").split("\n")]
    section = None
    for key, value in _texts.items():
        if key == "language.template_help":
            continue
        if key.split(".")[0] != section:
            section = key.split(".")[0]
            lines.append("")
        lines.append(f"{key} = {_escape(value)}")
    write_file(path, "\n".join(lines) + "\n")


def import_language(source, user_dir):
    """Copy a checked file among the user's languages."""
    checked = read_language_file(source)
    target = import_target(source, user_dir)
    content = _read(source)
    if Path(source).resolve() != target.resolve():
        write_file(target, content)
    return checked


def import_target(source, user_dir):
    """Return where a file would be imported, checking its name."""
    name = Path(source).name
    code = name.removesuffix(LANG_SUFFIX)
    if not name.endswith(LANG_SUFFIX) or not is_valid_code(code):
        raise LanguageError("language.error_name", name=name)
    if code in BUILTIN_LANGUAGES:
        raise LanguageError("language.error_reserved", name=name, code=code)
    return Path(user_dir) / name


def write_file(path, content):
    """Write a UTF-8 text file without leaving it half written."""
    path = Path(path)
    temp_path = path.with_name(f".{path.name}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(temp_path, path)
    except OSError as exc:
        raise LanguageError("language.error_write", error=exc) from exc
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
