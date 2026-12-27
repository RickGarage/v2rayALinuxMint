"""Detect the XFCE/GNOME desktop's light/dark preference.

Qt 6.4 (as shipped on Linux Mint 22.3) does not expose QStyleHints.colorScheme,
so this module asks the XFCE settings daemon first, then GNOME's gsettings,
then GTK settings files, and finally falls back to the app's dark default.
The watcher polls only while the user has selected the "System" theme.
"""
from __future__ import annotations

import configparser
import os
import subprocess
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..paths import home_dir

Runner = Callable[[list[str]], str | None]


def _run_command(command: list[str], timeout: float = 1.0) -> str | None:
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.strip()
    return text or None


def _theme_from_name(name: str | None) -> str | None:
    if not name:
        return None
    lowered = name.strip().lower()
    if not lowered:
        return None
    if "dark" in lowered or "black" in lowered:
        return "dark"
    if "light" in lowered or "white" in lowered:
        return "light"
    # Most GTK themes default to light when they do not say "dark".
    return "light"


def _gtk_settings_theme(paths: list[Path]) -> str | None:
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        parser = configparser.ConfigParser()
        parser.read_string("[settings]\n" + text)
        if not parser.has_section("settings"):
            continue
        section = parser["settings"]
        prefer = section.get("gtk-application-prefer-dark-theme", "").strip().lower()
        if prefer in {"1", "true", "yes"}:
            return "dark"
        theme = section.get("gtk-theme-name", "").strip()
        theme_result = _theme_from_name(theme)
        if theme_result:
            return theme_result
    return None


def detect_system_theme(runner: Runner | None = None) -> str:
    """Return "dark" or "light" using desktop settings, defaulting to dark."""
    run = runner or _run_command

    # XFCE stores the active GTK theme in xsettings.
    xfce_theme = run(["xfconf-query", "-c", "xsettings", "-p", "/Net/ThemeName"])
    result = _theme_from_name(xfce_theme)
    if result:
        return result

    # GNOME / Cinnamon / MATE style settings.
    scheme = run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"])
    if scheme and "prefer-dark" in scheme.lower():
        return "dark"
    gtk_theme = run(["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"])
    if gtk_theme:
        cleaned = gtk_theme.strip().strip("'\"").strip()
        result = _theme_from_name(cleaned)
        if result:
            return result

    env_theme = os.environ.get("GTK_THEME", "")
    result = _theme_from_name(env_theme)
    if result:
        return result

    config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(home_dir() / ".config")))
    file_theme = _gtk_settings_theme(
        [
            config_home / "gtk-3.0" / "settings.ini",
            config_home / "gtk-4.0" / "settings.ini",
        ]
    )
    if file_theme:
        return file_theme
    return "dark"


class SystemThemeWatcher(QObject):
    """Watches the desktop preference while the "System" theme is active."""

    changed = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None, interval_ms: int = 30_000) -> None:
        super().__init__(parent)
        self._last = ""
        self._enabled = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._poll)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if enabled:
            self._poll(emit_always=True)
            self._timer.start()
        else:
            self._timer.stop()

    def refresh_now(self) -> None:
        if self._enabled:
            self._poll(emit_always=False)

    def _poll(self, emit_always: bool = False) -> None:
        theme = detect_system_theme()
        if emit_always or theme != self._last:
            self._last = theme
            self.changed.emit(theme)
