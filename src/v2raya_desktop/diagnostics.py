"""Opt-in, lightweight diagnostics for window and backend lifecycle events.

Nothing is written unless the ``V2RAYA_DESKTOP_LOG`` environment variable is
set.  Set it to ``1`` (or ``stderr``) for timestamped lines on stderr, or to a
file path (recommended) to append to that file.  Production runs stay silent.

Callers must only pass non-sensitive fields: event names, page names, HTTP
methods and endpoint paths, counts, booleans, and durations.  Credentials,
session tokens, request bodies, subscription URLs, and server addresses are
never logged here.  Request query strings are not included either; the backend
client logs only the fixed API path.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

#: Environment variable that enables diagnostics.
LOG_ENV = "V2RAYA_DESKTOP_LOG"
_TRUTHY = {"1", "true", "yes", "on", "stderr"}
_MAX_VALUE = 200


def enabled() -> bool:
    return bool(os.environ.get(LOG_ENV, "").strip())


def _clean(value: object) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    return text[:_MAX_VALUE]


def diag(event: str, **fields: object) -> None:
    """Append one diagnostic line when enabled; never raise into app code."""
    target = os.environ.get(LOG_ENV, "").strip()
    if not target:
        return
    parts = [time.strftime("%Y-%m-%dT%H:%M:%S"), _clean(event)]
    for key in sorted(fields):
        value = fields[key]
        if value is None:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        parts.append(f"{key}={_clean(value)}")
    line = " ".join(parts) + "\n"
    try:
        if target.lower() in _TRUTHY:
            sys.stderr.write(line)
            sys.stderr.flush()
        else:
            path = Path(target).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
    except OSError:
        # Diagnostics must never break the UI or prevent shutdown.
        pass
