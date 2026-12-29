"""Asynchronous HTTP client for the existing v2rayA service.

Design notes
------------
* Uses Qt's QNetworkAccessManager, so every request runs on the Qt event loop
  and never blocks the UI.  There are no background worker threads.
* Authentication matches v2rayA's own web UI: the JWT returned by
  ``POST /api/login`` is sent as the raw ``Authorization`` header value.
* Credentials and tokens are never logged.  Error messages are humanised and
  URLs are redacted before they can reach the UI (see errors.py).
* Only operations verified in v2rayA 2.4.20's router are exposed here.
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit, urlunsplit

from PyQt6.QtCore import QByteArray, QObject, QTimer, QUrl
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .. import APP_VERSION
from ..diagnostics import diag
from .errors import (
    BACKEND_ERROR,
    BAD_RESPONSE,
    BUSY,
    CANCELLED,
    INVALID_CREDENTIALS,
    NO_ACCOUNTS,
    NOT_FOUND,
    NOT_V2RAYA,
    OFFLINE,
    TIMEOUT,
    UNAUTHORIZED,
    ApiError,
    humanize_backend_message,
    infer_kind_from_message,
    redact_urls,
)
from .models import PROXY_OUTBOUND, Which

SuccessCallback = Callable[[Any], None]
ErrorCallback = Callable[[ApiError], None]


def normalize_backend_url(raw: str) -> str:
    """Validate and normalise a v2rayA base address.

    Accepts "127.0.0.1:2017" as a convenience, requires http/https and rejects
    embedded credentials, query strings and fragments.  A trailing slash or a
    trailing "/api" is removed so that endpoint joining is predictable.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("Enter the v2rayA backend address.")
    if any(ch.isspace() for ch in text):
        raise ValueError("The backend address can't contain spaces.")
    if "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Use an http:// or https:// backend address.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Remove the username and password from the backend address.")
    if parts.query or parts.fragment:
        raise ValueError("Remove the query string or fragment from the backend address.")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("The backend port is invalid (use 1–65535).") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("The backend port is invalid (use 1–65535).")
    host = parts.hostname
    if not host:
        raise ValueError("Enter a backend host such as 127.0.0.1:2017.")
    if any(ch.isspace() for ch in host):
        raise ValueError("The backend host is invalid.")
    netloc = parts.netloc
    if not netloc:
        raise ValueError("Enter a backend host such as 127.0.0.1:2017.")
    path = parts.path.rstrip("/")
    if path.endswith("/api"):
        path = path[:-4].rstrip("/")
    if path and not path.startswith("/"):
        path = "/" + path
    return urlunsplit((scheme, netloc, path, "", ""))


def display_host(base_url: str) -> str:
    try:
        parts = urlsplit(base_url)
        return parts.netloc or base_url
    except Exception:
        return base_url


@dataclass
class _Pending:
    reply: QNetworkReply
    timer: QTimer
    path: str
    method: str
    auth: bool
    generation: int
    on_success: SuccessCallback | None
    on_error: ErrorCallback | None
    done: bool = False
    timed_out: bool = False


class BackendClient(QObject):
    """A small async API client for v2rayA 2.4.20.

    Public endpoint wrappers accept ``on_success(data)`` and ``on_error(ApiError)``.
    None of the wrappers retry write operations; the controller owns retry and
    duplicate-request policy.
    """

    # Timeouts in milliseconds.
    T_READ = 8_000
    T_LOGIN = 12_000
    T_MUTATION = 35_000
    T_IMPORT = 125_000
    T_SETTINGS = 45_000
    T_LATENCY_PING = 45_000
    T_LATENCY_HTTP = 120_000
    T_GFW_UPDATE = 125_000

    def __init__(self, base_url: str = "http://127.0.0.1:2017", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._nam = QNetworkAccessManager(self)
        self._base_url = normalize_backend_url(base_url)
        self._token = ""
        self._generation = 0
        self._pending: dict[QNetworkReply, _Pending] = {}
        self._closed = False

    # ------------------------------------------------------------------ state
    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def token(self) -> str:
        return self._token

    def set_base_url(self, base_url: str) -> str:
        normalized = normalize_backend_url(base_url)
        self._generation += 1
        self.abort_all()
        self._base_url = normalized
        self._token = ""
        return normalized

    def set_token(self, token: str | None) -> None:
        self._token = (token or "").strip()

    def clear_token(self) -> None:
        self._token = ""

    def shutdown(self) -> None:
        """Abort all in-flight requests.  Never talks to the backend."""
        self._closed = True
        self._generation += 1
        self.abort_all()

    def abort_all(self) -> None:
        for reply, pending in list(self._pending.items()):
            pending.done = True
            try:
                pending.timer.stop()
                pending.timer.deleteLater()
            except RuntimeError:
                pass
            self._pending.pop(reply, None)
            try:
                if not reply.isFinished():
                    reply.abort()
                reply.deleteLater()
            except RuntimeError:
                pass

    # ---------------------------------------------------------------- request
    def request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        timeout_ms: int = T_READ,
        on_success: SuccessCallback | None = None,
        on_error: ErrorCallback | None = None,
    ) -> None:
        if self._closed:
            self._emit_error(None, ApiError(CANCELLED, "The application is shutting down."), 0)
            return
        method = method.upper()
        # Diagnostics log only the fixed endpoint path, never query parameters
        # (latency requests carry node ids there) or request bodies.
        diag("backend.request", method=method, path=path, timeout_ms=int(timeout_ms))
        url = self._build_url(path, params)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(QByteArray(b"Accept"), QByteArray(b"application/json"))
        request.setRawHeader(QByteArray(b"User-Agent"), QByteArray(f"V2RayA-Desktop/{APP_VERSION}".encode()))
        data = b""
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json; charset=utf-8")
        if auth and self._token:
            request.setRawHeader(QByteArray(b"Authorization"), QByteArray(self._token.encode("utf-8")))
            if method != "GET":
                # Matches v2rayA's own UI and lets its request cache recognise
                # duplicate mutations.  The value is random and not a secret.
                request.setRawHeader(
                    QByteArray(b"X-V2raya-Request-Id"),
                    QByteArray(secrets.token_urlsafe(12).encode("ascii")),
                )

        if method == "GET":
            reply = self._nam.get(request)
        elif method == "POST":
            reply = self._nam.post(request, QByteArray(data))
        elif method == "PUT":
            reply = self._nam.put(request, QByteArray(data))
        elif method == "PATCH":
            reply = self._nam.sendCustomRequest(request, QByteArray(b"PATCH"), QByteArray(data))
        elif method == "DELETE":
            reply = self._nam.sendCustomRequest(request, QByteArray(b"DELETE"), QByteArray(data))
        else:
            self._emit_error(None, ApiError(BACKEND_ERROR, f"Unsupported HTTP method: {method}"), 0)
            return

        timer = QTimer(self)
        timer.setSingleShot(True)
        pending = _Pending(
            reply=reply,
            timer=timer,
            path=path,
            method=method,
            auth=auth,
            generation=self._generation,
            on_success=on_success,
            on_error=on_error,
        )
        self._pending[reply] = pending
        reply.finished.connect(lambda p=pending: self._on_finished(p))
        timer.timeout.connect(lambda p=pending: self._on_timeout(p))
        timer.start(max(250, int(timeout_ms)))

    def _build_url(self, path: str, params: dict[str, Any] | None = None) -> str:
        if not path.startswith("/"):
            path = "/" + path
        url = self._base_url + path
        if params:
            url += "?" + urlencode(params)
        return url

    # ---------------------------------------------------------------- responses
    def _live(self, pending: _Pending | None) -> bool:
        if self._closed or pending is None or pending.done:
            return False
        if pending.generation != self._generation:
            return False
        return True

    def _emit_error(self, pending: _Pending | None, error: ApiError, generation: int) -> None:
        if self._closed or generation != self._generation:
            return
        if pending is not None:
            if pending.done or pending.generation != self._generation:
                return
            callback = pending.on_error
        else:
            callback = None
        if callback is not None:
            callback(error)

    def _emit_success(self, pending: _Pending, data: Any) -> None:
        if pending.done or pending.generation != self._generation or self._closed:
            return
        if pending.on_success is not None:
            pending.on_success(data)

    def _finish_error(self, pending: _Pending, error: ApiError) -> None:
        if pending.done or pending.generation != self._generation or self._closed:
            return
        pending.done = True
        try:
            pending.timer.stop()
            pending.timer.deleteLater()
        except RuntimeError:
            pass
        self._pending.pop(pending.reply, None)
        if pending.on_error is not None:
            pending.on_error(error)

    def _on_timeout(self, pending: _Pending) -> None:
        if pending.done:
            return
        pending.timed_out = True
        reply = pending.reply
        self._pending.pop(reply, None)
        pending.done = True
        try:
            pending.timer.stop()
            pending.timer.deleteLater()
        except RuntimeError:
            pass
        try:
            if not reply.isFinished():
                reply.abort()
            reply.deleteLater()
        except RuntimeError:
            pass
        error = ApiError(
            TIMEOUT,
            "v2rayA didn't respond in time. It may still be busy applying the last change.",
            detail=f"{pending.method} {pending.path} timed out",
        )
        diag("backend.response", method=pending.method, path=pending.path, result="timeout")
        if pending.generation == self._generation and not self._closed and pending.on_error:
            pending.on_error(error)

    def _on_finished(self, pending: _Pending) -> None:
        reply = pending.reply
        if pending.done:
            return
        self._pending.pop(reply, None)
        pending.done = True
        try:
            pending.timer.stop()
            pending.timer.deleteLater()
        except RuntimeError:
            pass

        status_attr = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        status = int(status_attr) if status_attr is not None else None
        network_error = reply.error()
        try:
            raw = bytes(reply.readAll())
        except Exception:
            raw = b""
        reply.deleteLater()

        if pending.generation != self._generation or self._closed:
            return

        error, data = self._interpret(pending, status, network_error, raw)
        diag(
            "backend.response",
            method=pending.method,
            path=pending.path,
            result=("error:" + error.kind) if error is not None else "success",
            status=status,
        )
        if error is not None:
            if pending.on_error is not None:
                pending.on_error(error)
            return
        if pending.on_success is not None:
            pending.on_success(data)

    def _interpret(
        self, pending: _Pending, status: int | None, network_error: QNetworkReply.NetworkError, raw: bytes
    ) -> tuple[ApiError | None, Any]:
        # No HTTP status means the request never reached an HTTP server.
        if status is None:
            if network_error == QNetworkReply.NetworkError.OperationCanceledError:
                return ApiError(CANCELLED, "The request was cancelled."), None
            if network_error == QNetworkReply.NetworkError.TimeoutError:
                return ApiError(TIMEOUT, "v2rayA didn't respond in time. Check the backend address and try again."), None
            host = display_host(self._base_url)
            return (
                ApiError(
                    OFFLINE,
                    f"Couldn't reach v2rayA at {host}. Check that the service is running.",
                    detail=f"network error: {network_error.name if hasattr(network_error, 'name') else network_error}",
                    status=None,
                ),
                None,
            )

        text = raw.decode("utf-8", errors="replace") if raw else ""
        obj: Any = None
        parse_ok = False
        if text.strip():
            try:
                obj = json.loads(text)
                parse_ok = isinstance(obj, dict)
            except (ValueError, TypeError):
                parse_ok = False

        code = str(obj.get("code", "")) if isinstance(obj, dict) else ""
        message = obj.get("message") if isinstance(obj, dict) else None
        message_text = str(message).strip() if message is not None else ""
        detail = redact_urls(message_text) if message_text else f"HTTP {status}"
        data = obj.get("data") if isinstance(obj, dict) else None

        if status == 401:
            if isinstance(data, dict) and data.get("first") is True:
                return (
                    ApiError(
                        NO_ACCOUNTS,
                        "v2rayA has no admin account yet. Create one to get started.",
                        detail=detail,
                        status=status,
                    ),
                    None,
                )
            message_out = humanize_backend_message(message_text) if message_text else "Your session has expired. Sign in again."
            kind = NO_ACCOUNTS if pending.path.endswith("/api/login") and isinstance(data, dict) and data.get("first") else UNAUTHORIZED
            if kind != UNAUTHORIZED:
                message_out = "v2rayA has no admin account yet. Create one to get started."
            return ApiError(kind, message_out, detail=detail, status=status, code=code), None

        if parse_ok and code == "SUCCESS" and 200 <= status < 300:
            return None, data

        if status == 404:
            if pending.path.rstrip("/") == "/api/version":
                return (
                    ApiError(
                        NOT_V2RAYA,
                        "That address answered, but it doesn't look like a v2rayA service.",
                        detail=detail,
                        status=status,
                    ),
                    None,
                )
            return (
                ApiError(
                    NOT_FOUND,
                    "This v2rayA version doesn't support that operation (HTTP 404).",
                    detail=detail,
                    status=status,
                    code=code,
                ),
                None,
            )

        if parse_ok and code and code != "SUCCESS":
            lowered = message_text.lower()
            if pending.path.rstrip("/") == "/api/login" and "wrong username or password" in lowered:
                return (
                    ApiError(INVALID_CREDENTIALS, "Incorrect username or password.", detail=detail, status=status, code=code),
                    None,
                )
            kind = infer_kind_from_message(message_text)
            friendly = humanize_backend_message(message_text)
            if kind == UNAUTHORIZED:
                friendly = friendly or "Your session has expired. Sign in again."
            if status >= 500 and kind == BACKEND_ERROR:
                friendly = "v2rayA ran into an internal error. Check the v2rayA service log for details."
            return ApiError(kind, friendly, detail=detail, status=status, code=code), None

        if not parse_ok:
            if pending.path.rstrip("/") == "/api/version":
                return (
                    ApiError(
                        NOT_V2RAYA,
                        "That address answered, but it doesn't look like a v2rayA service.",
                        detail=f"non-JSON response (HTTP {status})",
                        status=status,
                    ),
                    None,
                )
            return (
                ApiError(
                    BAD_RESPONSE,
                    "v2rayA sent an unexpected response. Check the backend address and version.",
                    detail=f"non-JSON response (HTTP {status})",
                    status=status,
                ),
                None,
            )

        friendly = humanize_backend_message(message_text) if message_text else "v2rayA couldn't complete that request."
        kind = infer_kind_from_message(message_text)
        if pending.path.rstrip("/") == "/api/login" and kind == BACKEND_ERROR:
            kind = INVALID_CREDENTIALS
        return ApiError(kind, friendly, detail=detail, status=status, code=code), None

    # ------------------------------------------------------------- API wrappers
    def get_version(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/version", auth=False, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def get_account(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/account", auth=False, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def login(self, username: str, password: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "POST",
            "/api/login",
            body={"username": username, "password": password},
            auth=False,
            timeout_ms=self.T_LOGIN,
            on_success=on_success,
            on_error=on_error,
        )

    def register(self, username: str, password: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "POST",
            "/api/account",
            body={"username": username, "password": password},
            auth=False,
            timeout_ms=self.T_LOGIN,
            on_success=on_success,
            on_error=on_error,
        )

    def get_touch(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/touch", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def get_ports(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/ports", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def get_setting(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/setting", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def connect(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("POST", "/api/v2ray", auth=True, timeout_ms=self.T_MUTATION, on_success=on_success, on_error=on_error)

    def disconnect(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("DELETE", "/api/v2ray", auth=True, timeout_ms=self.T_MUTATION, on_success=on_success, on_error=on_error)

    def select_proxy(self, which: Which, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        payload = {
            "outbound": PROXY_OUTBOUND,
            "touches": [which.to_payload()],
        }
        self.request(
            "PUT",
            "/api/outboundConnections",
            body=payload,
            auth=True,
            timeout_ms=self.T_MUTATION,
            on_success=on_success,
            on_error=on_error,
        )

    def import_config(self, text: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "POST",
            "/api/import",
            body={"url": text},
            auth=True,
            timeout_ms=self.T_IMPORT,
            on_success=on_success,
            on_error=on_error,
        )

    def delete_touches(self, touches: list[Which], on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        payload = {"touches": [{"id": w.id, "_type": w.type} for w in touches]}
        self.request(
            "DELETE",
            "/api/touch",
            body=payload,
            auth=True,
            timeout_ms=self.T_MUTATION,
            on_success=on_success,
            on_error=on_error,
        )

    def update_subscription(self, subscription_id: int, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        payload = {"id": subscription_id, "_type": "subscription"}
        self.request(
            "PUT",
            "/api/subscription",
            body=payload,
            auth=True,
            timeout_ms=self.T_IMPORT,
            on_success=on_success,
            on_error=on_error,
        )

    def patch_subscription(
        self,
        subscription_id: int,
        remarks: str,
        address: str,
        auto_select: bool,
        on_success: SuccessCallback,
        on_error: ErrorCallback,
    ) -> None:
        """Rename a subscription group via v2rayA's PATCH /api/subscription.

        v2rayA only changes manual metadata here (remarks, address, autoSelect);
        the imported nodes and the subscription identity are untouched.  The
        address is passed through unchanged because it is a required field of
        the backend's Subscription struct.
        """
        payload = {
            "subscription": {
                "id": int(subscription_id),
                "_type": "subscription",
                "remarks": remarks,
                "address": address,
                "autoSelect": bool(auto_select),
            }
        }
        self.request(
            "PATCH",
            "/api/subscription",
            body=payload,
            auth=True,
            timeout_ms=self.T_MUTATION,
            on_success=on_success,
            on_error=on_error,
        )

    # ---------------------------------------------------------- latency tests
    def ping_latency(
        self,
        whiches: list[dict[str, Any]],
        on_success: SuccessCallback,
        on_error: ErrorCallback,
    ) -> None:
        """Ping nodes through v2rayA's own /api/pingLatency operation.

        `whiches` is a minimal list such as
        [{"id": 1, "_type": "server", "sub": None}, ...]; the backend returns
        the same entries with the legacy `pingLatency` field filled in.
        """
        payload = json.dumps(whiches, ensure_ascii=False, separators=(",", ":"))
        self.request(
            "GET",
            "/api/pingLatency",
            params={"whiches": payload},
            auth=True,
            timeout_ms=self.T_LATENCY_PING,
            on_success=on_success,
            on_error=on_error,
        )

    def http_latency(
        self,
        whiches: list[dict[str, Any]],
        on_success: SuccessCallback,
        on_error: ErrorCallback,
        test_url: str = "",
    ) -> None:
        """HTTP latency through v2rayA's separate /api/httpLatency operation."""
        payload = json.dumps(whiches, ensure_ascii=False, separators=(",", ":"))
        params: dict[str, Any] = {"whiches": payload}
        if test_url:
            params["testUrl"] = test_url
        self.request(
            "GET",
            "/api/httpLatency",
            params=params,
            auth=True,
            timeout_ms=self.T_LATENCY_HTTP,
            on_success=on_success,
            on_error=on_error,
        )

    # ---------------------------------------------------------------- settings
    def update_setting(self, setting: dict[str, Any], on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        """Replace the backend Setting with a full object (PUT /api/setting)."""
        self.request(
            "PUT",
            "/api/setting",
            body=setting,
            auth=True,
            timeout_ms=self.T_SETTINGS,
            on_success=on_success,
            on_error=on_error,
        )

    def update_ports(self, ports: dict[str, Any], on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        """Replace the backend Ports object (PUT /api/ports)."""
        self.request(
            "PUT",
            "/api/ports",
            body=ports,
            auth=True,
            timeout_ms=self.T_SETTINGS,
            on_success=on_success,
            on_error=on_error,
        )

    def get_routing_a(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/routingA", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def update_routing_a(self, routing_a: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "PUT",
            "/api/routingA",
            body={"routingA": routing_a},
            auth=True,
            timeout_ms=self.T_SETTINGS,
            on_success=on_success,
            on_error=on_error,
        )

    def get_domains_excluded(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/domainsExcluded", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def update_domains_excluded(self, domains: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "PUT",
            "/api/domainsExcluded",
            body={"domains": domains},
            auth=True,
            timeout_ms=self.T_SETTINGS,
            on_success=on_success,
            on_error=on_error,
        )

    def get_remote_gfwlist_version(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request("GET", "/api/remoteGFWListVersion", auth=True, timeout_ms=self.T_READ, on_success=on_success, on_error=on_error)

    def update_gfwlist(self, download_link: str, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "PUT",
            "/api/gfwList",
            body={"downloadLink": download_link},
            auth=True,
            timeout_ms=self.T_GFW_UPDATE,
            on_success=on_success,
            on_error=on_error,
        )

    def delete_gfwlist(self, on_success: SuccessCallback, on_error: ErrorCallback) -> None:
        self.request(
            "DELETE",
            "/api/gfwList",
            auth=True,
            timeout_ms=self.T_SETTINGS,
            on_success=on_success,
            on_error=on_error,
        )
