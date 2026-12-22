"""Persistent JSON settings store for the Ubuntu GTK shell with legacy migration."""

import json
import os
from dataclasses import asdict
from pathlib import Path

from gi.repository import GLib
from otter_sidecar.domain.model import Options
from otter_sidecar.i18n import normalize_language


class SidecarSettingsStore:
    """Loads and atomically saves `Options` and the app language in XDG config
    (`~/.config/otter/sidecar.json`)."""

    def __init__(self, environ=os.environ):
        config_root = Path(GLib.get_user_config_dir())
        # OTTER_CONFIG_DIR keeps tests away from the user's real settings.
        override = environ.get("OTTER_CONFIG_DIR")
        self.path = (Path(override) if override else config_root / "otter") / "sidecar.json"
        # Settings saved before the app was renamed from MyApp; read once, then saved under otter.
        self.legacy_path = self.path if override else config_root / "myapp" / "sidecar.json"

    def _read(self) -> object:
        source = self.path if self.path.exists() else self.legacy_path
        try:
            return json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def load(self) -> Options | None:
        try:
            return Options.parse(self._read())
        except (ValueError, TypeError):
            return None

    def load_language(self) -> str:
        """The language picked in the settings, or "" to follow the system."""
        values = self._read()
        language = values.get("language") if isinstance(values, dict) else None
        return (normalize_language(language) or "") if isinstance(language, str) else ""

    def save(self, options: Options, language: str = "") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        values = asdict(options) | {"language": language}
        temporary.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
