#!/usr/bin/env python3
"""Launch V2RayA Desktop from the source directory.

Usage:
    python3 src/main.py [--minimized] [--backend-url URL]
"""
from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _run() -> int:
    try:
        from v2raya_desktop.app import main
    except ModuleNotFoundError as exc:
        missing = getattr(exc, "name", "") or ""
        if missing.startswith("PyQt6"):
            print(
                "V2RayA Desktop needs PyQt6. On Linux Mint / Ubuntu install it with:\n"
                "    sudo apt install python3-pyqt6 python3-pyqt6.qtsvg\n"
                "Optionally install python3-keyring to remember your session securely.",
                file=sys.stderr,
            )
            return 2
        raise
    return int(main(sys.argv))


if __name__ == "__main__":
    raise SystemExit(_run())
