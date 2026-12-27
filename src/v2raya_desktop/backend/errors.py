"""Errors raised by the v2rayA client.

Messages here are safe to display: they never contain an Authorization header,
password, session token, or a raw subscription/share URL.  Raw upstream messages
are only kept for local diagnostics after redaction.
"""
from __future__ import annotations

from dataclasses import dataclass

OFFLINE = "offline"
TIMEOUT = "timeout"
UNAUTHORIZED = "unauthorized"
INVALID_CREDENTIALS = "invalid_credentials"
NO_ACCOUNTS = "no_accounts"
BUSY = "busy"
NOT_FOUND = "not_found"
NOT_V2RAYA = "not_v2raya"
BAD_RESPONSE = "bad_response"
BACKEND_ERROR = "backend_error"
CANCELLED = "cancelled"


@dataclass
class ApiError(Exception):
    kind: str
    message: str
    detail: str = ""
    status: int | None = None
    code: str = ""

    def __str__(self) -> str:  # pragma: no cover - debugging convenience only
        return f"{self.kind}: {self.message}"

    @property
    def retryable(self) -> bool:
        return self.kind in {OFFLINE, TIMEOUT, BUSY}

    @property
    def is_auth(self) -> bool:
        return self.kind in {UNAUTHORIZED, NO_ACCOUNTS}


def redact_urls(text: str, limit: int = 220) -> str:
    """Strip credentials, paths, queries and fragments from any URLs in text.

    Backend errors can echo an import URL (which may contain a subscription
    token or a share-link UUID).  This helper keeps diagnostics useful without
    ever copying those secrets into the UI or logs.
    """
    import re

    if not text:
        return ""

    def _replace(match: re.Match[str]) -> str:
        scheme = match.group(1)
        host = match.group(2)
        return f"{scheme}://{host}/…"

    # scheme://userinfo@host/path?query#frag ; group 2 is host[:port]
    pattern = re.compile(
        r"\b(https?|wss?|socks5?|vmess|vless|ss|ssr|trojan|tuic|hysteria2?|anytls|wireguard)://"
        r"(?:[^\s/@]+@)?([^/\s?#]+)[^\s]*",
        re.IGNORECASE,
    )
    cleaned = pattern.sub(_replace, text)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def humanize_backend_message(message: str) -> str:
    """Translate common v2rayA error strings into calm, actionable English."""
    raw = (message or "").strip()
    lowered = raw.lower()
    if not raw:
        return "v2rayA couldn't complete that request."
    known = [
        ("wrong username or password", "Incorrect username or password."),
        ("no server is selected", "No server is selected yet. Choose a server first."),
        ("register closed", "v2rayA already has an account. Sign in instead."),
        ("username exists", "That username is already in use."),
        ("length of password should be between", "Passwords must be 6–32 characters long."),
        ("bad request", "v2rayA rejected the request because some data was invalid."),
        ("invalid index", "That item no longer exists. Refresh the list and try again."),
        ("mux should be between", "Mux concurrency must be between 1 and 1024."),
        ("cannot find gfwlist files", "That routing mode needs GFWList data. Update GFWList in Routing first, or choose another mode."),
        ("ports duplicate", "Two enabled ports are the same. Give each inbound a unique port."),
        ("port is occupied", "That port is already in use on this machine. Choose a different port."),
        ("address already in use", "That port is already in use on this machine. Choose a different port."),
        ("failed to save the latency", "v2rayA couldn't save the latency test results."),
        ("routinga", "RoutingA rejected those rules. Check the rule syntax and try again."),
        ("id exceed range", "That item no longer exists. Refresh the list and try again."),
        ("cannot be deleted", "That item can't be deleted while it is in use."),
        ("already exists", "That item already exists in v2rayA."),
        ("no such file", "A file v2rayA needs is missing."),
        ("geoip.dat", "v2rayA is missing its geoip.dat/geosite.dat files."),
        ("failed to resolve subscription", "v2rayA couldn't download that subscription. Check the address and try again."),
        ("failed to resolve addresses", "v2rayA couldn't read those configuration lines."),
        ("failed to resolve", "v2rayA couldn't resolve that configuration."),
        ("invalid server", "That server configuration isn't valid."),
        ("connection refused", "v2rayA couldn't connect to the requested destination."),
        ("no route to host", "The destination is unreachable from this machine."),
        ("i/o timeout", "The request timed out."),
        ("failed to start", "v2rayA couldn't start the core. Check that a server is selected and its configuration is valid."),
        ("failed to stop", "v2rayA couldn't stop the core."),
        ("permission denied", "v2rayA was denied permission for that operation."),
        ("updating", "v2rayA is busy applying another change. Try again in a moment."),
        ("processing", "v2rayA is busy applying another change. Try again in a moment."),
        ("expired token", "Your session has expired. Sign in again."),
        ("token is expired", "Your session has expired. Sign in again."),
        ("signature is invalid", "Your session is no longer valid. Sign in again."),
        ("no token present", "Your session has expired. Sign in again."),
        ("unauthorized", "Your session has expired. Sign in again."),
    ]
    for needle, friendly in known:
        if needle in lowered:
            return friendly
    safe = redact_urls(raw)
    return f"v2rayA reported: {safe}" if safe else "v2rayA couldn't complete that request."


def infer_kind_from_message(message: str) -> str:
    lowered = (message or "").lower()
    if any(x in lowered for x in ("no token present", "expired token", "token is expired", "signature is invalid", "unauthorized")):
        return UNAUTHORIZED
    if any(x in lowered for x in ("processing", "updating")):
        return BUSY
    return BACKEND_ERROR
