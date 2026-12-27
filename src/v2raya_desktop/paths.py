"""Filesystem locations used by the application.

All paths are resolved from the user's environment (XDG / HOME), never from a
hard-coded user name.  V2RAYA_DESKTOP_CONFIG_DIR and V2RAYA_DESKTOP_DATA_DIR
can be set to isolate test runs without touching the real profile.
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
UI_ICONS_DIR = ASSETS_DIR / "ui"


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    return Path(value).expanduser()


def home_dir() -> Path:
    override = _env_path("V2RAYA_DESKTOP_HOME")
    if override is not None:
        return override
    env_home = os.environ.get("HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home()


def config_dir() -> Path:
    override = _env_path("V2RAYA_DESKTOP_CONFIG_DIR")
    if override is not None:
        return override
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else home_dir() / ".config"
    return base / "v2raya-desktop"


def data_dir() -> Path:
    override = _env_path("V2RAYA_DESKTOP_DATA_DIR")
    if override is not None:
        return override
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else home_dir() / ".local" / "share"
    return base / "v2raya-desktop"


def autostart_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else home_dir() / ".config"
    return base / "autostart"


def runtime_dir() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        return Path(xdg)
    try:
        import tempfile

        return Path(tempfile.gettempdir())
    except Exception:  # pragma: no cover - extremely defensive
        return Path("/tmp")


def asset_path(*parts: str) -> Path:
    return ASSETS_DIR.joinpath(*parts)


def icon_path(size: int | None = None) -> Path:
    """Return the path of the bundled application icon.

    ``size=None`` returns the original SVG; otherwise the matching generated
    PNG is returned when available, falling back to the SVG.
    """
    if size is None:
        return asset_path("icon.svg")
    candidate = asset_path(f"icon-{int(size)}.png")
    return candidate if candidate.exists() else asset_path("icon.svg")


def ui_icon_path(name: str) -> Path:
    return UI_ICONS_DIR / f"{name}.svg"
