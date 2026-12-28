import json
from pathlib import Path

from models.config_store import config_directory
from models.i18n import AUTOMATIC, write_file

MAX_SETTINGS_SIZE = 64 * 1024


class Settings:
    """Preferences needed before unlocking anything: stored in plain text.

    Only the interface language is kept here, never connection data.
    """

    def __init__(self, directory=None):
        directory = Path(directory) if directory else config_directory()
        self.path = directory / "settings.json"
        self.languages_dir = directory / "languages"

    def language(self):
        """Return the chosen language code; a damaged file means automatic."""
        try:
            if self.path.stat().st_size > MAX_SETTINGS_SIZE:
                return AUTOMATIC
            value = json.loads(self.path.read_text(encoding="utf-8"))["language"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return AUTOMATIC
        return value if isinstance(value, str) else AUTOMATIC

    def save_language(self, code):
        write_file(self.path, json.dumps({"language": code}) + "\n")
