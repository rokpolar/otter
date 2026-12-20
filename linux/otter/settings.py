"""Persistent JSON settings store for the Ubuntu GTK shell with legacy migration."""

import json
import os
from dataclasses import asdict
from pathlib import Path

from gi.repository import GLib
from otter_sidecar.domain.model import Options


class SidecarSettingsStore:
    """Loads and atomically saves `Options` in XDG config (`~/.config/otter/sidecar.json`)."""

    def __init__(self, environ=os.environ):
        config_root = Path(GLib.get_user_config_dir())
        # OTTER_CONFIG_DIR keeps tests away from the user's real settings.
        override = environ.get("OTTER_CONFIG_DIR")
        self.path = (Path(override) if override else config_root / "otter") / "sidecar.json"
        # Settings saved before the app was renamed from MyApp; read once, then saved under otter.
        self.legacy_path = self.path if override else config_root / "myapp" / "sidecar.json"

    def load(self) -> Options | None:
        source = self.path if self.path.exists() else self.legacy_path
        if not source.exists():
            return None
        try:
            return Options.parse(json.loads(source.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None

    def save(self, options: Options) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(options), ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
