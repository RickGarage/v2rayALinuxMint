"""Small, local, user-only application settings store.

The store deliberately contains no credentials.  Sessions live in the system
keyring (see credentials.py); only preferences are written here, mode 0600.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..backend.client import normalize_backend_url
from ..paths import config_dir

THEMES = ("dark", "light", "system")
PAGES = ("dashboard", "servers", "traffic", "settings", "about")
DEFAULT_BACKEND_URL = "http://127.0.0.1:2017"


@dataclass
class AppSettings:
    theme: str = "dark"
    backend_url: str = DEFAULT_BACKEND_URL
    minimize_to_tray: bool = True
    launch_at_startup: bool = False
    start_minimized: bool = False
    sidebar_collapsed: bool = False
    last_page: str = "dashboard"
    window_width: int = 1200
    window_height: int = 700
    window_maximized: bool = False
    servers_view_mode: str = "list"
    servers_grid_columns: int = 2

    def copy(self) -> "AppSettings":
        return replace(self)

    def validate(self) -> "AppSettings":
        if self.theme not in THEMES:
            self.theme = "dark"
        try:
            self.backend_url = normalize_backend_url(self.backend_url)
        except ValueError:
            self.backend_url = DEFAULT_BACKEND_URL
        if self.last_page not in PAGES:
            self.last_page = "dashboard"
        if self.servers_view_mode not in ("list", "grid"):
            self.servers_view_mode = "list"
        try:
            columns = int(self.servers_grid_columns)
        except (TypeError, ValueError):
            columns = 2
        self.servers_grid_columns = max(1, min(3, columns))
        # Tolerate hand-edited or corrupt numeric values instead of crashing on
        # startup; fall back to the default window size when conversion fails.
        for name, default, low, high in (
            ("window_width", 1200, 940, 4000),
            ("window_height", 700, 640, 3000),
        ):
            try:
                value = int(getattr(self, name))
            except (TypeError, ValueError):
                value = default
            setattr(self, name, max(low, min(high, value)))
        for name in ("minimize_to_tray", "launch_at_startup", "start_minimized", "sidebar_collapsed", "window_maximized"):
            setattr(self, name, bool(getattr(self, name)))
        return self


class SettingsStore:
    def __init__(self, directory: Path | None = None, default_backend_url: str | None = None) -> None:
        self.directory = Path(directory) if directory is not None else config_dir()
        self.path = self.directory / "settings.json"
        self._default_backend_url = (default_backend_url or DEFAULT_BACKEND_URL).strip() or DEFAULT_BACKEND_URL
        self.settings = AppSettings()
        self.load_warning = ""
        self.load()

    def load(self) -> AppSettings:
        self.settings = AppSettings(backend_url=self._default_backend_url)
        if not self.path.exists():
            self.settings.validate()
            return self.settings
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.load_warning = f"Settings file couldn't be read ({type(exc).__name__}); using defaults."
            self.settings.validate()
            return self.settings
        if not isinstance(raw, dict):
            self.load_warning = "Settings file has an unexpected shape; using defaults."
            self.settings.validate()
            return self.settings
        known = {f.name for f in fields(AppSettings)}
        values = {k: v for k, v in raw.items() if k in known}
        if not values.get("backend_url"):
            values["backend_url"] = self._default_backend_url
        try:
            loaded = AppSettings(**{**asdict(AppSettings(backend_url=self._default_backend_url)), **values})
        except TypeError:
            loaded = AppSettings(backend_url=self._default_backend_url)
            self.load_warning = "Settings file had invalid values; using defaults."
        self.settings = loaded.validate()
        return self.settings

    def save(self) -> None:
        self.settings.validate()
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self.directory, 0o700)
            except OSError:
                pass
            payload = json.dumps(asdict(self.settings), indent=2, sort_keys=True) + "\n"
            fd, tmp_name = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=str(self.directory))
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_name, self.path)
            finally:
                try:
                    if os.path.exists(tmp_name):
                        os.unlink(tmp_name)
                except OSError:
                    pass
        except OSError:
            # Preferences are nice-to-have; a read-only home must not crash the app.
            pass

    def update(self, **changes: Any) -> AppSettings:
        data = asdict(self.settings)
        for key, value in changes.items():
            if key in data:
                data[key] = value
        self.settings = AppSettings(**data).validate()
        self.save()
        return self.settings

    def backup_corrupt(self) -> Path | None:
        if not self.path.exists():
            return None
        try:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            target = self.path.with_name(f"settings.json.corrupt-{stamp}")
            self.path.replace(target)
            return target
        except OSError:
            return None
