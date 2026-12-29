"""Pure formatting helpers shared by UI and services."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

from ..backend.models import protocol_display

_BYTE_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def format_bytes(value: float | int | None, digits: int = 1) -> str:
    """Format a byte count with binary units (1 KB = 1024 B)."""
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        number = 0.0
    if not math.isfinite(number) or number < 0:
        number = 0.0
    if number < 1:
        return "0 B"
    idx = 0
    while number >= 1024 and idx < len(_BYTE_UNITS) - 1:
        number /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(round(number))} B"
    if number >= 100:
        return f"{number:.0f} {_BYTE_UNITS[idx]}"
    if number >= 10:
        return f"{number:.{max(0, digits - 1)}f} {_BYTE_UNITS[idx]}"
    return f"{number:.{digits}f} {_BYTE_UNITS[idx]}"


def format_rate(bytes_per_second: float | None) -> str:
    return f"{format_bytes(bytes_per_second, 1)}/s"


def format_duration(seconds: float | None) -> str:
    total = max(0, int(seconds or 0))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours >= 100:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_relative_time(when: datetime | None, *, now: datetime | None = None) -> str:
    if when is None:
        return ""
    if when.tzinfo is not None:
        when = when.astimezone().replace(tzinfo=None)
    ref = now or datetime.now()
    if ref.tzinfo is not None:
        ref = ref.astimezone().replace(tzinfo=None)
    delta = (ref - when).total_seconds()
    if delta < 0:
        delta = 0
    if delta < 5:
        return "just now"
    if delta < 60:
        return f"{int(delta)} sec ago"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} hr ago"
    return when.strftime("%b %d")


def format_compact_timestamp(value: str | None) -> str:
    """Best-effort friendly rendering of v2rayA's subscription status string."""
    raw = (value or "").strip()
    if not raw:
        return ""
    normalized = raw.replace("T", " ").replace("Z", "").strip()
    normalized = re.sub(r"\.\d+$", "", normalized)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(normalized, fmt)
            return f"Updated {dt.strftime('%b %d, %H:%M')}"
        except ValueError:
            continue
    return raw


def format_data_gb(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 100:
        return f"{value:.0f} GB"
    if value >= 10:
        return f"{value:.1f} GB"
    return f"{value:.2f} GB"


def format_quota_gb(value: float | None) -> str:
    """Format a decimal-GB quota value using readable KB/MB/GB/TB units.

    Provider metadata is parsed into decimal GB (v2rayA prints ``GB`` values).
    Small allowances are clearer as MB/KB, large ones as TB, while the common
    range keeps the familiar GB spelling.  None is shown as an em dash; a real
    reported zero is shown as 0 GB.
    """
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number) or number < 0:
        return "—"
    if number == 0:
        return "0 GB"
    if number >= 1000:
        return f"{number / 1000:.2f} TB"
    if number >= 100:
        return f"{number:.0f} GB"
    if number >= 10:
        return f"{number:.1f} GB"
    if number >= 1:
        return f"{number:.2f} GB"
    if number >= 0.001:
        return f"{number * 1000:.1f} MB"
    return f"{number * 1_000_000:.0f} KB"


def format_percent(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 99.95:
        return "100%"
    if value < 0.1 and value > 0:
        return "<0.1%"
    return f"{value:.1f}%"


def truncate(text: str, max_chars: int, ellipsis: str = "…") -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - len(ellipsis))].rstrip() + ellipsis


def clean_single_line(text: str | None) -> str:
    return " ".join((text or "").split())


def human_protocol(net: str | None) -> str:
    return protocol_display(net or "")


_ROUTING_PROFILES = {
    "whitelist": "Allowlist",
    "gfwlist": "GFWList",
    "custom": "Custom rules",
    "routingA": "RoutingA",
}
_TRANSPARENT_MODES = {
    "close": "Off",
    "proxy": "All traffic",
    "whitelist": "Allowlist",
    "gfwlist": "GFWList",
    "pac": "Follow routing rules",
}
_TRANSPARENT_TYPES = {
    "redirect": "Redirect",
    "tproxy": "TPROXY",
    "tun": "TUN",
    "system_proxy": "System proxy",
}


def routing_summary(setting: dict[str, Any] | None) -> tuple[str, str]:
    """Return (routing_profile, transparent_proxy) labels from /api/setting."""
    s = setting or {}
    profile = _ROUTING_PROFILES.get(str(s.get("pacMode", "")), str(s.get("pacMode") or "Unknown"))
    transparent_raw = str(s.get("transparent", "close") or "close")
    transparent = _TRANSPARENT_MODES.get(transparent_raw, transparent_raw or "Unknown")
    if transparent_raw != "close":
        kind = _TRANSPARENT_TYPES.get(str(s.get("transparentType", "")), "")
        if kind:
            transparent = f"{transparent} · {kind}"
    return profile, transparent


def absolute_time_label() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z").strip()


def iso_timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
