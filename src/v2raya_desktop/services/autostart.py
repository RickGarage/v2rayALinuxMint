"""User-local XDG autostart entry management.

The entry is only ever created or removed at the user's explicit request from
Settings.  Nothing here interacts with v2rayA or system services.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .. import APP_DESCRIPTION, APP_ID, APP_NAME
from ..paths import PROJECT_ROOT, autostart_dir
from ..utils.desktop import desktop_exec_line

OWNED_MARKER = "X-V2RayA-Desktop-Owned=true"


class AutostartError(RuntimeError):
    pass


class AutostartManager:
    def __init__(self, entry_path: Path | None = None) -> None:
        self.path = Path(entry_path) if entry_path is not None else autostart_dir() / f"{APP_ID}.desktop"

    def _launch_arguments(self, minimized: bool) -> list[str]:
        main_script = PROJECT_ROOT / "src" / "main.py"
        args = [str(Path(sys.executable).resolve()), str(main_script)]
        if minimized:
            args.append("--minimized")
        return args

    def build_entry(self, minimized: bool = False) -> str:
        exec_line = desktop_exec_line(self._launch_arguments(minimized))
        return (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Version=1.0\n"
            f"Name={APP_NAME}\n"
            "GenericName=VPN Client\n"
            f"Comment=Start {APP_NAME} at login — {APP_DESCRIPTION}\n"
            f"Exec={exec_line}\n"
            f"Icon={APP_ID}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            f"{OWNED_MARKER}\n"
            "X-V2RayA-Desktop-Autostart=true\n"
        )

    def is_enabled(self) -> bool:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return False
        return OWNED_MARKER in text and "X-V2RayA-Desktop-Autostart=true" in text

    def _write(self, minimized: bool) -> None:
        if self.path.exists() and not self.is_owned():
            raise AutostartError(
                f"A file at {self.path} was not created by {APP_NAME}. It was left untouched."
            )
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
            tmp.write_text(self.build_entry(minimized), encoding="utf-8")
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except OSError as exc:
            raise AutostartError(f"Couldn't update the login item at {self.path}.") from exc

    def is_owned(self) -> bool:
        try:
            return OWNED_MARKER in self.path.read_text(encoding="utf-8")
        except OSError:
            return False

    def enable(self, minimized: bool = False) -> None:
        self._write(minimized)

    def disable(self) -> None:
        if not self.path.exists():
            return
        if not self.is_owned():
            raise AutostartError(
                f"A file at {self.path} was not created by {APP_NAME}. It was left untouched."
            )
        try:
            self.path.unlink()
        except OSError as exc:
            raise AutostartError(f"Couldn't remove the login item at {self.path}.") from exc

    def sync_minimized(self, minimized: bool) -> None:
        if self.is_enabled():
            self._write(minimized)
