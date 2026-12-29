"""Application state and backend orchestration.

Responsibilities:
  * connect to the existing v2rayA service and authenticate (JWT in keyring)
  * poll /api/touch gently and recover from backend restarts
  * perform connect/disconnect via /api/v2ray
  * select a server through the default "proxy" outbound group
  * import/delete configurations and update subscriptions with confirmations
  * keep the UI truthful: never report success the backend did not return
  * never stop, start, or reconfigure the v2rayA system service itself

No method here writes credentials to logs or disk; only the session token is
kept (in the system keyring when available, otherwise in memory).
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable, Literal
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ..backend.client import BackendClient, normalize_backend_url
from ..backend.errors import (
    BACKEND_ERROR,
    BUSY,
    CANCELLED,
    INVALID_CREDENTIALS,
    NO_ACCOUNTS,
    NOT_V2RAYA,
    OFFLINE,
    TIMEOUT,
    UNAUTHORIZED,
    ApiError,
)
from ..backend.models import (
    PROXY_OUTBOUND,
    BackendSnapshot,
    ProxyPorts,
    ServerInfo,
    SubscriptionInfo,
    TouchData,
    VersionInfo,
    Which,
)
from .backend_settings import (
    merge_ports,
    merge_setting,
    validate_ports_patch,
    validate_setting_patch,
)
from .credentials import CredentialStore
from .latency import LatencyTester
from .settings import SettingsStore

AuthState = Literal["checking", "unauthenticated", "authenticated"]
BackendState = Literal["checking", "online", "offline", "incompatible"]
ConnectionState = Literal["disconnected", "connected", "connecting", "reconnecting", "error", "disconnecting"]
MUTATION_BUSY = {
    "connect",
    "disconnect",
    "select",
    "import",
    "add_subscription",
    "delete",
    "delete_many",
    "update_subscription",
    "rename_subscription",
    "latency",
    "apply_setting",
    "apply_ports",
    "apply_routing",
    "apply_domains",
    "update_gfwlist",
}


def validate_subscription_name(value: str) -> str:
    name = " ".join((value or "").split())
    if not name:
        raise ValueError("Give the subscription a name.")
    if len(name) > 80:
        raise ValueError("Use at most 80 characters for the subscription name.")
    return name


def validate_subscription_url(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Enter a subscription URL.")
    if any(ch.isspace() for ch in raw):
        raise ValueError("The subscription URL can't contain spaces or line breaks.")
    try:
        parts = urlsplit(raw)
        _ = parts.port
    except ValueError:
        raise ValueError("Enter a complete subscription URL, including the host.") from None
    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError("The subscription URL must start with http:// or https://.")
    if not parts.hostname:
        raise ValueError("Enter a complete subscription URL, including the host.")
    return raw


class BackendController(QObject):
    state_changed = pyqtSignal()
    toast = pyqtSignal(str, str)  # message, kind: success | error | info

    def __init__(
        self,
        settings: SettingsStore,
        credentials: CredentialStore | None = None,
        *,
        backend_url_override: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.credentials = credentials or CredentialStore()
        initial_url = normalize_backend_url(backend_url_override or settings.settings.backend_url)
        self.backend_url = initial_url
        self.client = BackendClient(initial_url, self)
        self._epoch = 0
        self._shutting_down = False
        self._window_visible = True

        self.auth_state: AuthState = "checking"
        self.backend_state: BackendState = "checking"
        self.backend_error = ""
        self.version: VersionInfo | None = None
        self.has_accounts: bool | None = None
        self.touch = TouchData()
        self.ports = ProxyPorts(loaded=False)
        self.ports_loaded = False
        self.running = False
        self.network_paused = False
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action: str | None = None
        self.last_added_subscription_id: int | None = None
        self.login_busy = False
        self.login_error = ""
        self.login_notice = ""
        self.session_persisted = False
        self.last_sync: datetime | None = None
        self.last_sync_ok = False
        self.routing_setting: dict[str, Any] | None = None
        self.backend_setting: dict[str, Any] | None = None
        self.routing_a: str | None = None
        self.domains_excluded: str | None = None
        self.local_gfwlist_version = ""
        self.remote_gfwlist_version = ""
        self._connected_mono: float | None = None
        self._connected_since: datetime | None = None

        self._poll_timer = QTimer(self)
        self._poll_timer.setSingleShot(True)
        self._poll_timer.timeout.connect(self._poll_tick)
        self._boot_timer = QTimer(self)
        self._boot_timer.setSingleShot(True)
        self._boot_timer.timeout.connect(self._auto_retry_boot)

        self._boot_inflight = False
        self._poll_inflight = False
        self._manual_refresh_inflight = False
        self._ports_inflight = False
        self._setting_inflight = False
        self._config_inflight = False
        self._ports_callbacks: list[Callable[[bool, str], None]] = []
        self.latency_tester = LatencyTester(self)
        self._offline_retries = 0
        self._seq = 0
        self._last_applied_seq = 0

    # ------------------------------------------------------------- properties
    @property
    def is_authenticated(self) -> bool:
        return self.auth_state == "authenticated"

    @property
    def is_offline(self) -> bool:
        return self.backend_state in {"offline", "incompatible"}

    @property
    def is_busy(self) -> bool:
        return self.busy_action is not None

    @property
    def mutation_in_flight(self) -> bool:
        return self.busy_action in MUTATION_BUSY

    @property
    def manual_refreshing(self) -> bool:
        return self._manual_refresh_inflight

    @property
    def connected_since(self) -> datetime | None:
        return self._connected_since

    def connected_duration_seconds(self) -> float:
        if self._connected_mono is None:
            return 0.0
        return max(0.0, time.monotonic() - self._connected_mono)

    @property
    def proxy_selected(self):
        return self.touch.proxy_selections()

    @property
    def primary_selection(self):
        return self.touch.primary_selection()

    @property
    def selected_name(self) -> str:
        primary = self.primary_selection
        return primary.display_name if primary else ""

    @property
    def connection_state(self) -> ConnectionState:
        if self.busy_action in {"connect"} or (self.busy_action == "select" and self.running):
            return "connecting"
        if self.busy_action == "disconnect":
            return "disconnecting"
        if self.backend_state in {"offline", "incompatible"}:
            return "reconnecting" if self.running else "disconnected"
        if self.operation_error and not self.running:
            return "error"
        if self.running:
            return "reconnecting" if self.network_paused else "connected"
        return "disconnected"

    @property
    def can_connect(self) -> bool:
        if self.auth_state != "authenticated" or self.backend_state != "online" or self.busy_action:
            return False
        return bool(self.touch.proxy_selections())

    @property
    def can_disconnect(self) -> bool:
        if self.auth_state != "authenticated" or self.backend_state != "online" or self.busy_action:
            return False
        return self.running

    @property
    def session_storage_label(self) -> str:
        if not self.session_persisted:
            return "Not stored (session only)" if not self.credentials.available else "Not remembered"
        return self.credentials.backend_description

    @property
    def endpoints(self):
        from .proxy_health import endpoints_from_ports

        return endpoints_from_ports(self.ports)

    # ----------------------------------------------------------------- startup
    def start(self) -> None:
        """Begin the initial backend check.  Safe to call once."""
        self._check_backend()


    def shutdown(self) -> None:
        """Stop timers and abort local requests.  Never calls the backend."""
        self._shutting_down = True
        self._epoch += 1
        self._poll_timer.stop()
        self._boot_timer.stop()
        self._boot_inflight = False
        self._poll_inflight = False
        self._manual_refresh_inflight = False
        self.latency_tester.reset(notify=False)
        self.client.shutdown()

    def set_window_visible(self, visible: bool) -> None:
        visible = bool(visible)
        if visible == self._window_visible:
            return
        self._window_visible = visible
        if self.auth_state == "authenticated" and self.backend_state == "online":
            self._schedule_poll(1200 if visible else 15000)

    # -------------------------------------------------------- backend bootstrap
    def _check_backend(self, show_checking: bool = True) -> None:
        if self._shutting_down or self._boot_inflight:
            return
        self._boot_timer.stop()
        self._boot_inflight = True
        if show_checking:
            self.backend_state = "checking"
            self.backend_error = ""
            if self.auth_state != "authenticated":
                self.auth_state = "checking"
        epoch = self._epoch
        self.state_changed.emit()
        self.client.get_version(
            lambda data: self._on_version(data, epoch),
            lambda error: self._on_boot_error(error, epoch),
        )

    def _on_version(self, data: Any, epoch: int) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.version = VersionInfo.from_dict(data if isinstance(data, dict) else {})
        if not self.version.version:
            self._boot_inflight = False
            self.backend_state = "incompatible"
            self.backend_error = "That address answered, but it didn't report a v2rayA version."
            self.auth_state = "unauthenticated"
            self.state_changed.emit()
            return
        self.has_accounts = bool(self.version.has_accounts)
        self.client.get_account(
            lambda account_data: self._on_account(account_data, epoch),
            lambda _error: self._on_account(None, epoch),
        )

    def _on_account(self, data: Any, epoch: int) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        if isinstance(data, dict) and "hasAnyAccounts" in data:
            self.has_accounts = bool(data.get("hasAnyAccounts"))
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self._resolve_auth(epoch)

    def _resolve_auth(self, epoch: int) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        if self.has_accounts is False:
            self.auth_state = "unauthenticated"
            self._boot_inflight = False
            self.state_changed.emit()
            return
        stored_token = self.credentials.load(self.backend_url) or ""
        token = self.client.token or stored_token
        if not token:
            self.auth_state = "unauthenticated"
            self.session_persisted = False
            self._boot_inflight = False
            self.state_changed.emit()
            return
        if not self.client.token and stored_token:
            self.session_persisted = True
        self.client.set_token(token)
        self.auth_state = "checking"
        self.state_changed.emit()
        self._load_authenticated_session(epoch, context="boot")

    def _load_authenticated_session(self, epoch: int, *, context: str, on_done: Callable[[bool, str], None] | None = None) -> None:
        """Validate the current token by loading /api/touch, then start polling."""
        seq = self._next_seq()
        self.client.get_touch(
            lambda data: self._on_session_touch(data, epoch, seq, context, on_done),
            lambda error: self._on_session_error(error, epoch, context, on_done),
        )

    def _on_session_touch(self, data: Any, epoch: int, seq: int, context: str, on_done: Callable[[bool, str], None] | None) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self._apply_touch_payload(data, seq)
        self.auth_state = "authenticated"
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self._boot_inflight = False
        self._boot_timer.stop()
        self.login_busy = False
        self.login_error = ""
        self.login_notice = ""
        self.has_accounts = True
        self.last_sync = datetime.now()
        self.last_sync_ok = True
        self._fetch_ports(epoch)
        if self._config_inflight:
            self._config_inflight = False
        self.refresh_backend_config()
        self._schedule_poll()
        self.state_changed.emit()
        if on_done is not None:
            on_done(True, "")

    def _on_session_error(self, error: ApiError, epoch: int, context: str, on_done: Callable[[bool, str], None] | None) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self._boot_inflight = False
        self.login_busy = False
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._clear_token()
            self.credentials.delete(self.backend_url)
            self.session_persisted = False
            self.auth_state = "unauthenticated"
            self._boot_inflight = False
            if error.kind == NO_ACCOUNTS:
                self.has_accounts = False
                self.login_notice = "v2rayA no longer has an admin account. Create one to continue."
            else:
                self.login_notice = "Your session expired. Sign in again."
            self.login_error = ""
            self._clear_session_data()
            self.state_changed.emit()
            if on_done is not None:
                on_done(False, self.login_notice)
            return
        if error.kind in {OFFLINE, TIMEOUT}:
            self.backend_state = "offline"
            self.backend_error = error.message
            self.auth_state = "unauthenticated"
            self._offline_retries = min(self._offline_retries + 1, 8)
            self.login_error = ""
            self._schedule_boot_retry()
            self.state_changed.emit()
            if on_done is not None:
                on_done(False, error.message)
            return
        if error.kind == BUSY and context == "boot":
            self.auth_state = "checking"
            self.login_error = ""
            self._schedule_boot_retry(1500)
            self.state_changed.emit()
            return
        self.backend_state = "online"
        self.auth_state = "unauthenticated"
        self.login_error = error.message
        self.login_notice = "" if context == "login" else error.message
        self.state_changed.emit()
        if on_done is not None:
            on_done(False, error.message)

    def _on_boot_error(self, error: ApiError, epoch: int) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self._boot_inflight = False
        self.auth_state = "unauthenticated"
        self.login_busy = False
        if error.kind == NOT_V2RAYA:
            self.backend_state = "incompatible"
            self.backend_error = error.message
            self._boot_timer.stop()
        elif error.kind == CANCELLED:
            return
        else:
            self.backend_state = "offline"
            self.backend_error = error.message
            self._offline_retries = min(self._offline_retries + 1, 8)
            self._schedule_boot_retry()
        self.state_changed.emit()

    def _schedule_boot_retry(self, delay_ms: int | None = None) -> None:
        if self._shutting_down or self.auth_state == "authenticated" or self.backend_state == "incompatible":
            return
        if delay_ms is None:
            delay_ms = self._offline_delay()
        self._boot_timer.start(int(delay_ms))

    def _auto_retry_boot(self) -> None:
        if self._shutting_down or self.auth_state == "authenticated":
            return
        if self.backend_state == "incompatible":
            return
        self._check_backend(show_checking=False)

    def retry_backend(self) -> None:
        """Retry now: reconnect the session or re-probe the backend."""
        if self._shutting_down:
            return
        if self.auth_state == "authenticated":
            self.refresh_now(manual=True)
            return
        self._boot_timer.stop()
        self._offline_retries = 0
        self.login_error = ""
        self.backend_state = "checking"
        self.auth_state = "checking"
        self.backend_error = ""
        self.state_changed.emit()
        if not self._boot_inflight:
            self._check_backend()

    # --------------------------------------------------------------- auth actions
    def login(self, username: str, password: str, remember: bool, on_done: Callable[[bool, str], None]) -> None:
        if self._shutting_down or self.login_busy:
            on_done(False, "Sign-in is already in progress.")
            return
        if self.auth_state == "authenticated":
            on_done(True, "")
            return
        if self.backend_state != "online":
            message = "v2rayA isn't reachable right now. Reconnect to the backend and try again."
            self.login_error = message
            self.state_changed.emit()
            on_done(False, message)
            return
        username = (username or "").strip()
        password = password or ""
        if not username or not password:
            self.login_error = "Enter your username and password."
            self.state_changed.emit()
            on_done(False, self.login_error)
            return
        self._boot_timer.stop()
        self.login_busy = True
        self.login_error = ""
        self.emit_state()
        epoch = self._epoch
        self.client.login(
            username,
            password,
            lambda data: self._on_login_success(data, epoch, remember, on_done),
            lambda error: self._on_login_error(error, epoch, on_done),
        )

    def register(self, username: str, password: str, remember: bool, on_done: Callable[[bool, str], None]) -> None:
        if self._shutting_down or self.login_busy:
            on_done(False, "A request is already in progress.")
            return
        if self.backend_state != "online":
            message = "v2rayA isn't reachable right now. Reconnect to the backend and try again."
            self.login_error = message
            self.state_changed.emit()
            on_done(False, message)
            return
        username = (username or "").strip()
        password = password or ""
        if not username or not password:
            self.login_error = "Choose a username and password."
            self.state_changed.emit()
            on_done(False, self.login_error)
            return
        if not (6 <= len(password) <= 32):
            self.login_error = "Passwords must be 6–32 characters long."
            self.state_changed.emit()
            on_done(False, self.login_error)
            return
        self._boot_timer.stop()
        self.login_busy = True
        self.login_error = ""
        self.emit_state()
        epoch = self._epoch
        self.client.register(
            username,
            password,
            lambda data: self._on_login_success(data, epoch, remember, on_done),
            lambda error: self._on_login_error(error, epoch, on_done),
        )

    def _on_login_success(self, data: Any, epoch: int, remember: bool, on_done: Callable[[bool, str], None]) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        token = ""
        if isinstance(data, dict):
            token = str(data.get("token") or "").strip()
        if not token:
            self.login_busy = False
            self.login_error = "v2rayA didn't return a session token. Try again."
            self.state_changed.emit()
            on_done(False, self.login_error)
            return
        self.client.set_token(token)
        if remember:
            self.session_persisted = self.credentials.save(self.backend_url, token)
        else:
            self.credentials.delete(self.backend_url)
            self.session_persisted = False
        self.login_notice = ""
        self.auth_state = "checking"
        self.state_changed.emit()
        self._load_authenticated_session(epoch, context="login", on_done=on_done)

    def _on_login_error(self, error: ApiError, epoch: int, on_done: Callable[[bool, str], None]) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.login_busy = False
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self.has_accounts = False if error.kind == NO_ACCOUNTS else self.has_accounts
            self.login_error = error.message
            self.login_notice = ""
            self.state_changed.emit()
            on_done(False, error.message)
            return
        if error.kind in {OFFLINE, TIMEOUT}:
            self.backend_state = "offline"
            self.backend_error = error.message
            self._offline_retries = min(self._offline_retries + 1, 8)
            self.login_error = ""
            self._schedule_boot_retry()
            self.state_changed.emit()
            on_done(False, error.message)
            return
        if error.kind == INVALID_CREDENTIALS:
            self.login_error = "Incorrect username or password."
        else:
            self.login_error = error.message
        self.state_changed.emit()
        on_done(False, self.login_error)

    def logout(self) -> bool:
        """Forget the local session.  Deliberately leaves v2rayA untouched."""
        if self.mutation_in_flight:
            self.toast.emit("Wait for the current action to finish before signing out.", "info")
            return False
        self._epoch += 1
        self._poll_timer.stop()
        self._boot_timer.stop()
        self.client.abort_all()
        self._boot_inflight = False
        self._poll_inflight = False
        self._manual_refresh_inflight = False
        self._ports_inflight = False
        self._setting_inflight = False
        self._config_inflight = False
        self._clear_token()
        self.credentials.delete(self.backend_url)
        self.session_persisted = False
        self.auth_state = "unauthenticated"
        self.login_busy = False
        self.login_error = ""
        self.login_notice = ""
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action = None
        self._clear_session_data()
        self.state_changed.emit()
        return True

    def clear_login_error(self) -> None:
        if self.login_error and not self.login_busy:
            self.login_error = ""
            self.state_changed.emit()

    def _clear_token(self) -> None:
        self.client.clear_token()

    # ------------------------------------------------------------------- polling
    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _offline_delay(self) -> int:
        delays = (2000, 4000, 8000, 15000)
        return delays[min(self._offline_retries, len(delays) - 1)]

    def _schedule_poll(self, delay_ms: int | None = None) -> None:
        self._poll_timer.stop()
        if self._shutting_down or self.auth_state != "authenticated":
            return
        if delay_ms is None:
            if self.backend_state != "online":
                delay_ms = self._offline_delay()
            else:
                delay_ms = 4000 if self._window_visible else 12000
        self._poll_timer.start(int(delay_ms))

    def _poll_tick(self) -> None:
        if self._shutting_down or self.auth_state != "authenticated":
            return
        if self.busy_action is not None or self._poll_inflight:
            self._schedule_poll(1200)
            return
        self._poll_inflight = True
        epoch = self._epoch
        seq = self._next_seq()
        self.client.get_touch(
            lambda data: self._on_poll_touch(data, epoch, seq),
            lambda error: self._on_poll_error(error, epoch, seq),
        )

    def _on_poll_touch(self, data: Any, epoch: int, seq: int) -> None:
        self._poll_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        applied = self._apply_touch_payload(data, seq)
        if not applied:
            self._schedule_poll(900 if self.busy_action else None)
            return
        was_offline = self.backend_state != "online"
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self.last_sync = datetime.now()
        self.last_sync_ok = True
        if not self.ports_loaded:
            self._fetch_ports(epoch)
        self._schedule_poll()
        self.state_changed.emit()
        del was_offline

    def _on_poll_error(self, error: ApiError, epoch: int, seq: int) -> None:
        self._poll_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)
            return
        if error.kind == BUSY:
            self._schedule_poll(1500)
            return
        self.backend_state = "offline"
        self.backend_error = error.message
        self.last_sync_ok = False
        self._offline_retries = min(self._offline_retries + 1, 8)
        self._schedule_poll(self._offline_delay())
        self.state_changed.emit()

    def _expire_session(self, error: ApiError) -> None:
        self._epoch += 1
        self._poll_timer.stop()
        self._boot_timer.stop()
        self.client.abort_all()
        self._boot_inflight = False
        self._poll_inflight = False
        self._manual_refresh_inflight = False
        self._ports_inflight = False
        self._setting_inflight = False
        self._config_inflight = False
        self._clear_token()
        self.credentials.delete(self.backend_url)
        self.session_persisted = False
        self.auth_state = "unauthenticated"
        self.backend_state = "online"
        self.backend_error = ""
        self.login_busy = False
        self.login_error = ""
        self.busy_action = None
        self.operation_error = ""
        self.operation_error_kind = ""
        if error.kind == NO_ACCOUNTS:
            self.has_accounts = False
            self.login_notice = "v2rayA no longer has an admin account. Create one to continue."
        else:
            self.login_notice = "Your session expired. Sign in again."
        self._clear_session_data()
        self.state_changed.emit()

    def refresh_now(self, manual: bool = True, on_done: Callable[[bool, str], None] | None = None) -> None:
        """Reload /api/touch on demand (also used by the Offline banner Retry)."""
        if self._shutting_down:
            if on_done:
                on_done(False, "The application is shutting down.")
            return
        if self.auth_state != "authenticated":
            self.retry_backend()
            if on_done:
                on_done(False, "Reconnecting to v2rayA…")
            return
        if self.busy_action is not None and self.busy_action != "latency":
            if on_done:
                on_done(False, "Wait for the current action to finish.")
            return
        if self._manual_refresh_inflight:
            if on_done:
                on_done(False, "A refresh is already in progress.")
            return
        self._manual_refresh_inflight = True
        if manual:
            self.state_changed.emit()
        epoch = self._epoch
        seq = self._next_seq()
        self.client.get_touch(
            lambda data: self._on_manual_touch(data, epoch, seq, on_done),
            lambda error: self._on_manual_error(error, epoch, on_done),
        )

    def _on_manual_touch(self, data: Any, epoch: int, seq: int, on_done: Callable[[bool, str], None] | None) -> None:
        self._manual_refresh_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        applied = self._apply_touch_payload(data, seq)
        if applied:
            self.backend_state = "online"
            self.backend_error = ""
            self._offline_retries = 0
            self.last_sync = datetime.now()
            self.last_sync_ok = True
            if not self.ports_loaded:
                self._fetch_ports(epoch)
            self._schedule_poll()
        self.state_changed.emit()
        if on_done:
            if applied:
                on_done(True, "Refreshed from v2rayA.")
            else:
                on_done(False, "A newer update arrived while refreshing, so that result was kept.")

    def _on_manual_error(self, error: ApiError, epoch: int, on_done: Callable[[bool, str], None] | None) -> None:
        self._manual_refresh_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)
            if on_done:
                on_done(False, "Your session expired. Sign in again.")
            return
        if error.kind == BUSY:
            self._schedule_poll(1500)
            self.state_changed.emit()
            if on_done:
                on_done(False, error.message)
            return
        self.backend_state = "offline"
        self.backend_error = error.message
        self.last_sync_ok = False
        self._offline_retries = min(self._offline_retries + 1, 8)
        self._schedule_poll(self._offline_delay())
        self.state_changed.emit()
        if on_done:
            on_done(False, error.message)

    def _apply_touch_payload(self, data: Any, seq: int) -> bool:
        if seq < self._last_applied_seq:
            return False
        self._last_applied_seq = seq
        snap = BackendSnapshot.from_touch_payload(data if isinstance(data, dict) else {})
        previous_running = self.running
        self.touch = snap.touch
        self.running = snap.running
        self.network_paused = snap.network_paused
        self.latency_tester.note_nodes(self.touch)
        now = datetime.now()
        if self.running:
            if self._connected_mono is None:
                self._connected_mono = time.monotonic()
                self._connected_since = now
            if self.operation_error and self.operation_error_kind == "connect":
                self.operation_error = ""
                self.operation_error_kind = ""
        else:
            self._connected_mono = None
            self._connected_since = None
        del previous_running
        return True

    def _clear_session_data(self) -> None:
        self.touch = TouchData()
        self.running = False
        self.network_paused = False
        self._connected_mono = None
        self._connected_since = None
        self.ports = ProxyPorts(loaded=False)
        self.ports_loaded = False
        self.routing_setting = None
        self.backend_setting = None
        self.routing_a = None
        self.domains_excluded = None
        self.local_gfwlist_version = ""
        self.remote_gfwlist_version = ""
        self._config_inflight = False
        self._ports_callbacks = []
        self.latency_tester.reset(notify=False)
        self.last_sync = None
        self.last_sync_ok = False
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action = None
        self._poll_timer.stop()
        self._last_applied_seq = self._seq

    # ------------------------------------------------------------ latency bridge
    def end_latency_busy(self) -> None:
        """Called by LatencyTester when its queue drains; releases the guard."""
        if self._shutting_down:
            return
        if self.busy_action == "latency":
            self.busy_action = None
            self.last_sync_ok = True
            self._schedule_poll(700)
            self.state_changed.emit()

    def expire_latency_session(self, error: ApiError) -> None:
        """A latency request hit 401: clear the queue and expire the session."""
        self.latency_tester.reset(notify=False)
        if self.busy_action == "latency":
            self.busy_action = None
        self._expire_session(error)

    def dismiss_operation_error(self) -> None:
        if self.operation_error and not self.busy_action:
            self.operation_error = ""
            self.operation_error_kind = ""
            self.state_changed.emit()

    # ------------------------------------------------------- connect / disconnect
    def connect(self) -> bool:
        if self._shutting_down:
            return False
        if self.auth_state != "authenticated" or self.backend_state != "online":
            self.toast.emit("v2rayA is unavailable. Reconnect to the backend first.", "error")
            return False
        if self.busy_action is not None:
            return False
        if self.running:
            return False
        if not self.touch.proxy_selections():
            self.operation_error = "Choose a server before connecting."
            self.operation_error_kind = "no_selection"
            self.state_changed.emit()
            return False
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action = "connect"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.connect(
            lambda data: self._on_connection_success(data, epoch, seq, "connect"),
            lambda error: self._on_connection_error(error, epoch, "connect"),
        )
        return True

    def disconnect(self) -> bool:
        if self._shutting_down:
            return False
        if self.auth_state != "authenticated" or self.backend_state != "online":
            self.toast.emit("v2rayA is unavailable. Reconnect to the backend first.", "error")
            return False
        if self.busy_action is not None:
            return False
        if not self.running:
            return False
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action = "disconnect"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.disconnect(
            lambda data: self._on_connection_success(data, epoch, seq, "disconnect"),
            lambda error: self._on_connection_error(error, epoch, "disconnect"),
        )
        return True

    def _on_connection_success(self, data: Any, epoch: int, seq: int, action: str) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        applied = self._apply_touch_payload(data, seq)
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self.last_sync = datetime.now()
        self.last_sync_ok = applied
        if action == "connect":
            if self.running:
                name = self.selected_name or "your server"
                self.toast.emit(f"Connected · {name}", "success")
            else:
                self.operation_error = "v2rayA accepted the request but didn't report a running connection. Try refreshing."
                self.operation_error_kind = "connect"
                self.toast.emit("v2rayA didn't report a running connection.", "error")
        else:
            if self.running:
                self.operation_error = "v2rayA accepted the request but the connection is still running. Try again."
                self.operation_error_kind = "disconnect"
                self.toast.emit("The connection is still running. Try again.", "error")
            else:
                self.toast.emit("Disconnected from v2rayA.", "success")
        self._schedule_poll(2500)
        self.state_changed.emit()

    def _on_connection_error(self, error: ApiError, epoch: int, action: str) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)
            return
        if error.kind == OFFLINE:
            self.backend_state = "offline"
            self.backend_error = error.message
            self.last_sync_ok = False
            self._offline_retries = min(self._offline_retries + 1, 8)
            if action == "connect":
                self.operation_error = error.message
                self.operation_error_kind = "connect"
            self._schedule_poll(self._offline_delay())
            self.toast.emit(error.message, "error")
            self.state_changed.emit()
            return
        if error.kind == TIMEOUT:
            # The backend may still be working.  Do not claim it is offline;
            # verify with the next touch poll instead.
            if action == "connect":
                self.operation_error = error.message
                self.operation_error_kind = "connect"
            self._schedule_poll(1500)
            self.toast.emit(error.message, "error")
            self.state_changed.emit()
            return
        if action == "connect":
            self.operation_error = error.message
            self.operation_error_kind = "connect"
        self._schedule_poll(1600)
        self.toast.emit(error.message, "error")
        self.state_changed.emit()

    # ------------------------------------------------------- server selection
    def select_server(self, server: ServerInfo, on_done: Callable[[bool, str], None] | None = None) -> bool:
        if self._shutting_down:
            return False
        if self.auth_state != "authenticated" or self.backend_state != "online":
            message = "v2rayA is currently unavailable."
            if on_done:
                on_done(False, message)
            else:
                self.toast.emit(message, "error")
            return False
        if self.busy_action is not None:
            if on_done:
                on_done(False, "Wait for the current action to finish.")
            return False
        which = server.to_which(PROXY_OUTBOUND)
        proxy_keys = [w.key() for w in self.touch.connected if (w.outbound or PROXY_OUTBOUND) == PROXY_OUTBOUND]
        all_selected_keys = [w.key() for w in self.touch.connected]
        if which.key() in all_selected_keys and len(proxy_keys) == 1 and len(all_selected_keys) == 1:
            if on_done:
                on_done(True, f"{server.display_name} is already selected.")
            return True
        self.operation_error = ""
        self.operation_error_kind = ""
        self.busy_action = "select"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        was_running = self.running
        self.state_changed.emit()
        self.client.select_proxy(
            which,
            lambda data: self._on_select_success(data, epoch, seq, server, was_running, on_done),
            lambda error: self._on_select_error(error, epoch, server, on_done),
        )
        return True

    def _on_select_success(
        self,
        data: Any,
        epoch: int,
        seq: int,
        server: ServerInfo,
        was_running: bool,
        on_done: Callable[[bool, str], None] | None,
    ) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        applied = self._apply_touch_payload(data, seq)
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self.last_sync = datetime.now()
        self.last_sync_ok = applied
        if was_running or self.running:
            message = f"Switched to {server.display_name}."
        else:
            message = f"Selected {server.display_name}."
        if applied:
            self.toast.emit(message, "success")
        self._schedule_poll(2500)
        self.state_changed.emit()
        if on_done:
            on_done(True, message)

    def _on_select_error(self, error: ApiError, epoch: int, server: ServerInfo, on_done: Callable[[bool, str], None] | None) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)
            if on_done:
                on_done(False, "Your session expired. Sign in again.")
            return
        if error.kind == OFFLINE:
            self.backend_state = "offline"
            self.backend_error = error.message
            self.last_sync_ok = False
            self._offline_retries = min(self._offline_retries + 1, 8)
            self._schedule_poll(self._offline_delay())
        else:
            # Timeout / busy: let the next poll establish the truth.
            self._schedule_poll(1500)
        self.toast.emit(error.message, "error")
        self.state_changed.emit()
        if on_done:
            on_done(False, error.message)

    # --------------------------------------------------- configuration mutations
    def _mutation_guard(self) -> str | None:
        if self._shutting_down:
            return "The application is shutting down."
        if self.auth_state != "authenticated" or self.backend_state != "online":
            return "v2rayA is currently unavailable."
        if self.busy_action is not None:
            return "Wait for the current action to finish."
        return None

    def add_configuration(self, text: str, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        content = (text or "").strip()
        if not content:
            on_done(False, "Paste a share link or subscription URL first.")
            return False
        self.busy_action = "import"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.import_config(
            content,
            lambda data: self._on_mutation_success(data, epoch, seq, "import", on_done),
            lambda error: self._on_mutation_error(error, epoch, "import", on_done),
        )
        return True

    def delete_configuration(self, which: Which, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        if which.type not in {"server", "subscription"} or which.id <= 0:
            on_done(False, "That item can't be removed.")
            return False
        self.busy_action = "delete"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.delete_touches(
            [which],
            lambda data: self._on_mutation_success(data, epoch, seq, "delete", on_done),
            lambda error: self._on_mutation_error(error, epoch, "delete", on_done),
        )
        return True

    def delete_configurations(self, whiches: list[Which], on_done: Callable[[bool, str], None]) -> bool:
        """Delete several *manual* servers in one backend request.

        Subscription nodes are deliberately rejected here: v2rayA 2.4.20's
        DELETE /api/touch skips ``subscriptionServer`` entries, so removing a
        single imported node is not supported.  Subscriptions are removed only
        through their own explicit group action, never as a side effect.
        """
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        if any(w.type == "subscription" for w in whiches):
            on_done(False, "Subscription groups are removed from the Subscriptions tab.")
            return False
        if any(w.type == "subscriptionServer" for w in whiches):
            on_done(False, "Subscription nodes can't be deleted individually; remove their whole subscription group from Subscriptions.")
            return False
        items: list[Which] = []
        seen: set[int] = set()
        for w in whiches:
            if w.type != "server" or w.id <= 0:
                on_done(False, "Only manual server configurations can be removed in bulk.")
                return False
            if w.id in seen:
                continue
            seen.add(w.id)
            items.append(Which(type="server", id=w.id, outbound=PROXY_OUTBOUND))
        if not items:
            on_done(False, "Select at least one manual server to remove.")
            return False
        self.busy_action = "delete_many"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        count = len(items)
        message = f"{count} configuration{'s' if count != 1 else ''} removed."
        self.client.delete_touches(
            items,
            lambda data: self._on_mutation_success(data, epoch, seq, "delete_many", on_done, success_message=message),
            lambda error: self._on_mutation_error(error, epoch, "delete_many", on_done),
        )
        return True

    def update_subscription(self, subscription_id: int, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        if subscription_id <= 0:
            on_done(False, "That subscription can't be updated.")
            return False
        self.busy_action = "update_subscription"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.update_subscription(
            subscription_id,
            lambda data: self._on_mutation_success(data, epoch, seq, "update_subscription", on_done),
            lambda error: self._on_mutation_error(error, epoch, "update_subscription", on_done),
        )
        return True

    def rename_subscription(self, subscription_id: int, name: str, on_done: Callable[[bool, str], None]) -> bool:
        """Rename a subscription group's v2rayA remarks; nodes and URL stay."""
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        sub = self.touch.subscription_by_id(subscription_id)
        if sub is None:
            on_done(False, "That subscription no longer exists. Refresh the list and try again.")
            return False
        try:
            clean_name = validate_subscription_name(name)
        except ValueError as exc:
            on_done(False, str(exc))
            return False
        if clean_name == sub.label:
            on_done(True, "Subscription name unchanged.")
            return True
        self.busy_action = "rename_subscription"
        self.last_sync_ok = False
        epoch = self._epoch
        seq = self._next_seq()
        self.state_changed.emit()
        self.client.patch_subscription(
            sub.id,
            clean_name,
            sub.address,
            sub.auto_select,
            lambda data: self._on_mutation_success(data, epoch, seq, "rename_subscription", on_done),
            lambda error: self._on_mutation_error(error, epoch, "rename_subscription", on_done),
        )
        return True

    def add_subscription(self, name: str, url: str, on_done: Callable[[bool, str], None]) -> bool:
        """Import a subscription URL, then store its user-friendly name.

        Uses v2rayA's own import endpoint (source of truth for nodes and
        metadata) and PATCH /api/subscription for the group name.  Success is
        reported only after the import succeeds; a naming failure is surfaced
        as a warning because the imported group still exists and can be renamed
        later.  URLs are never logged or stored locally by this method.
        """
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        try:
            clean_name = validate_subscription_name(name)
            clean_url = validate_subscription_url(url)
        except ValueError as exc:
            on_done(False, str(exc))
            return False
        if any((sub.address or "").strip() == clean_url for sub in self.touch.subscriptions):
            on_done(False, "That subscription URL is already added. Refresh it instead of adding it again.")
            return False
        self.busy_action = "add_subscription"
        self.last_sync_ok = False
        self.last_added_subscription_id = None
        epoch = self._epoch
        seq = self._next_seq()
        prior_ids = {sub.id for sub in self.touch.subscriptions}
        self.state_changed.emit()

        def import_ok(data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                return
            applied = self._apply_touch_payload(data, seq)
            self.backend_state = "online"
            self.backend_error = ""
            self._offline_retries = 0
            self.last_sync = datetime.now()
            self.last_sync_ok = applied
            new_subs = [sub for sub in self.touch.subscriptions if sub.id not in prior_ids]
            if not new_subs:
                self.busy_action = None
                self._schedule_poll(2500)
                self.state_changed.emit()
                on_done(False, "v2rayA imported the URL but didn't create a subscription group. Check the address or add it as a share link.")
                return
            target = new_subs[-1]
            self.last_added_subscription_id = target.id
            if not target.address:
                # Extremely defensive: a subscription without its address can't
                # be renamed safely with PATCH; keep the imported group as-is.
                self._finish_added_subscription(target.id, "Subscription added, but its name couldn't be saved. Rename it from Subscriptions.", epoch, on_done)
                return

            def patch_ok(patch_data: Any) -> None:
                if epoch != self._epoch or self._shutting_down:
                    return
                self._on_mutation_success(patch_data, epoch, seq, "add_subscription", on_done)

            def patch_err(error: ApiError) -> None:
                if epoch != self._epoch or self._shutting_down:
                    return
                self.busy_action = None
                if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
                    self._expire_session(error)
                    on_done(True, "Subscription added, but its name couldn't be saved because your session expired. Rename it after signing in.")
                    return
                self._schedule_poll(2500)
                self.state_changed.emit()
                on_done(True, f"Subscription imported, but its name couldn't be saved: {error.message} You can rename it from Subscriptions.")

            self.client.patch_subscription(
                target.id,
                clean_name,
                target.address,
                target.auto_select,
                patch_ok,
                patch_err,
            )

        def import_err(error: ApiError) -> None:
            self._on_mutation_error(error, epoch, "add_subscription", on_done)

        self.client.import_config(clean_url, import_ok, import_err)
        return True

    def _finish_added_subscription(self, subscription_id: int, message: str, epoch: int, on_done: Callable[[bool, str], None]) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        self.last_sync = datetime.now()
        self._schedule_poll(2500)
        self.state_changed.emit()
        on_done(True, message)

    def _on_mutation_success(
        self,
        data: Any,
        epoch: int,
        seq: int,
        action: str,
        on_done: Callable[[bool, str], None],
        *,
        success_message: str | None = None,
    ) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        applied = self._apply_touch_payload(data, seq)
        self.backend_state = "online"
        self.backend_error = ""
        self._offline_retries = 0
        self.last_sync = datetime.now()
        self.last_sync_ok = applied
        self._schedule_poll(2500)
        self.state_changed.emit()
        messages = {
            "import": "Configuration imported.",
            "delete": "Configuration removed.",
            "delete_many": "Configurations removed.",
            "update_subscription": "Subscription updated.",
            "rename_subscription": "Subscription renamed.",
            "add_subscription": "Subscription added.",
        }
        on_done(True, success_message or messages.get(action, "Done."))

    def _on_mutation_error(self, error: ApiError, epoch: int, action: str, on_done: Callable[[bool, str], None]) -> None:
        if epoch != self._epoch or self._shutting_down:
            return
        self.busy_action = None
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)
            on_done(False, "Your session expired. Sign in again.")
            return
        if error.kind == OFFLINE:
            self.backend_state = "offline"
            self.backend_error = error.message
            self.last_sync_ok = False
            self._offline_retries = min(self._offline_retries + 1, 8)
            self._schedule_poll(self._offline_delay())
        elif error.kind in {TIMEOUT, BUSY}:
            self._schedule_poll(1500)
        self.state_changed.emit()
        on_done(False, error.message)

    # -------------------------------------------------------------- diagnostics
    def refresh_backend_config(self, on_done: Callable[[bool, str], None] | None = None) -> None:
        """Read the live backend settings and routing lists (GET-only).

        Fetches /api/setting, /api/routingA, /api/domainsExcluded and the
        remote GFWList version.  Values are stored on the controller so the
        Settings page can display the real current configuration; nothing is
        written and no core restart is triggered by this method.
        """
        if self._shutting_down:
            if on_done:
                on_done(False, "The application is shutting down.")
            return
        if self.auth_state != "authenticated" or self.backend_state != "online":
            if on_done:
                on_done(False, "v2rayA is currently unavailable.")
            return
        if self.busy_action is not None:
            if on_done:
                on_done(False, "Wait for the current action to finish.")
            return
        if self._config_inflight:
            if on_done:
                on_done(False, "Backend settings are already being loaded.")
            return
        self._config_inflight = True
        epoch = self._epoch
        state: dict[str, Any] = {"pending": 4, "errors": [], "finished": False}

        def finish(required: bool, ok: bool, message: str, error: ApiError | None = None) -> None:
            if state["finished"]:
                return
            if epoch != self._epoch or self._shutting_down:
                state["finished"] = True
                self._config_inflight = False
                if on_done:
                    on_done(False, "The backend changed while settings were loading.")
                return
            if error is not None and error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
                state["finished"] = True
                self._config_inflight = False
                self._expire_session(error)
                if on_done:
                    on_done(False, "Your session expired. Sign in again.")
                return
            if not ok and required:
                state["errors"].append(message or "Couldn't read the backend settings.")
            state["pending"] -= 1
            if state["pending"] <= 0:
                state["finished"] = True
                self._config_inflight = False
                self.state_changed.emit()
                if on_done:
                    if state["errors"]:
                        on_done(False, state["errors"][0])
                    else:
                        on_done(True, "")

        def on_setting(data: Any) -> None:
            setting = data.get("setting") if isinstance(data, dict) else None
            if not isinstance(setting, dict):
                finish(True, False, "v2rayA returned an unexpected settings payload.")
                return
            self.backend_setting = setting
            self.routing_setting = setting
            if isinstance(data, dict):
                self.local_gfwlist_version = str(data.get("localGFWListVersion") or "")
            finish(True, True, "")

        def on_setting_error(error: ApiError) -> None:
            finish(True, False, error.message, error)

        def on_routing_a(data: Any) -> None:
            if isinstance(data, dict):
                self.routing_a = str(data.get("routingA") or "")
            finish(True, True, "")

        def on_routing_a_error(error: ApiError) -> None:
            finish(True, False, error.message, error)

        def on_domains(data: Any) -> None:
            if isinstance(data, dict):
                self.domains_excluded = str(data.get("domains") or "")
            finish(True, True, "")

        def on_domains_error(error: ApiError) -> None:
            finish(True, False, error.message, error)

        def on_remote(data: Any) -> None:
            if isinstance(data, dict):
                self.remote_gfwlist_version = str(data.get("remoteGFWListVersion") or "")
            finish(False, True, "")

        def on_remote_error(error: ApiError) -> None:
            finish(False, False, error.message, error)

        self.client.get_setting(on_setting, on_setting_error)
        self.client.get_routing_a(on_routing_a, on_routing_a_error)
        self.client.get_domains_excluded(on_domains, on_domains_error)
        self.client.get_remote_gfwlist_version(on_remote, on_remote_error)

    def refresh_routing_info(self, on_done: Callable[[bool, str], None] | None = None) -> None:
        """Backwards-compatible alias used by diagnostics."""
        self.refresh_backend_config(on_done)

    # ----------------------------------------------------------------- helpers
    def _fetch_ports(self, epoch: int) -> None:
        if self._ports_inflight or self._shutting_down:
            return
        self._ports_inflight = True
        self.client.get_ports(
            lambda data: self._on_ports(data, epoch),
            lambda error: self._on_ports_error(error, epoch),
        )

    def _on_ports(self, data: Any, epoch: int) -> None:
        self._ports_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        if isinstance(data, dict):
            self.ports = ProxyPorts.from_dict(data)
            self.ports_loaded = True
            self.state_changed.emit()

    def _on_ports_error(self, error: ApiError, epoch: int) -> None:
        self._ports_inflight = False
        if epoch != self._epoch or self._shutting_down:
            return
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self._expire_session(error)

    # ----------------------------------------------------- backend configuration
    def _backend_service_port(self) -> int | None:
        try:
            parts = urlsplit(self.backend_url)
            return parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError:
            return None

    def _config_mutation_succeeded(self, on_done: Callable[[bool, str], None], message: str) -> None:
        """Release the mutation guard and refresh the live state in the background."""
        if self._shutting_down:
            on_done(False, "The application is shutting down.")
            return
        self.busy_action = None
        self.last_sync_ok = True
        self.state_changed.emit()
        self._schedule_poll(700)
        self.refresh_backend_config()
        on_done(True, message)

    def _config_mutation_failed(self, epoch: int, error: ApiError, on_done: Callable[[bool, str], None]) -> None:
        if epoch != self._epoch or self._shutting_down:
            on_done(False, "The backend changed before the change could be applied.")
            return
        if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
            self.busy_action = None
            self._expire_session(error)
            on_done(False, "Your session expired. Sign in again.")
            return
        self.busy_action = None
        self.last_sync_ok = False
        self.state_changed.emit()
        self._schedule_poll(800)
        # UpdateSetting can stop the core when it returns an error; re-read
        # both the setting and the touch state so the UI reflects reality.
        self.refresh_backend_config()
        on_done(False, error.message or "The change could not be applied.")

    def apply_backend_setting(self, patch: dict[str, Any], on_done: Callable[[bool, str], None]) -> bool:
        """Apply a validated patch to /api/setting without clobbering other values.

        Always reads the current Setting first, merges only the patch keys, and
        sends the full object.  The backend restarts the core if it is running.
        """
        payload = dict(patch or {})
        error_text = validate_setting_patch(payload)
        if error_text:
            on_done(False, error_text)
            return False
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        self.busy_action = "apply_setting"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def on_fresh(data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            setting = data.get("setting") if isinstance(data, dict) else None
            if not isinstance(setting, dict):
                self._config_mutation_failed(epoch, ApiError("bad_response", "v2rayA returned an unexpected settings payload."), on_done)
                return
            merged = merge_setting(setting, payload)

            def put_ok(_data: Any) -> None:
                if epoch != self._epoch or self._shutting_down:
                    on_done(False, "The backend changed before the change could be applied.")
                    return
                self.backend_setting = dict(merged)
                self.routing_setting = dict(merged)
                self._config_mutation_succeeded(on_done, "Settings saved and applied.")

            def put_err(error: ApiError) -> None:
                self._config_mutation_failed(epoch, error, on_done)

            self.client.update_setting(merged, put_ok, put_err)

        def fresh_err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.get_setting(on_fresh, fresh_err)
        return True

    def apply_backend_ports(self, patch: dict[str, Any], on_done: Callable[[bool, str], None]) -> bool:
        """Apply validated inbound port changes, preserving all untouched values."""
        payload = dict(patch or {})
        error_text = validate_ports_patch(payload, service_port=self._backend_service_port())
        if error_text:
            on_done(False, error_text)
            return False
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        self.busy_action = "apply_ports"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def on_fresh(data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            if not isinstance(data, dict):
                self._config_mutation_failed(epoch, ApiError("bad_response", "v2rayA returned an unexpected ports payload."), on_done)
                return
            merged = merge_ports(data, payload)
            # Validate the complete merged object too: a changed port can
            # collide with an untouched existing port.
            merged_error = validate_ports_patch(merged, service_port=None)
            if merged_error:
                self._config_mutation_failed(epoch, ApiError(BACKEND_ERROR, merged_error), on_done)
                return
            service_port = self._backend_service_port()
            if service_port and any(merged.get(key) == service_port for key in payload if key in ("socks5", "http", "socks5WithPac", "httpWithPac", "vmess")):
                self._config_mutation_failed(
                    epoch,
                    ApiError(BACKEND_ERROR, f"That port is the v2rayA web service port ({service_port}). Choose another port."),
                    on_done,
                )
                return

            def put_ok(_data: Any) -> None:
                if epoch != self._epoch or self._shutting_down:
                    on_done(False, "The backend changed before the change could be applied.")
                    return
                self.ports = ProxyPorts.from_dict(merged)
                self.ports_loaded = True
                self._config_mutation_succeeded(on_done, "Ports saved and applied.")
                # Confirm the live values; this also refreshes derived endpoints.
                self._fetch_ports(epoch)

            def put_err(error: ApiError) -> None:
                self._config_mutation_failed(epoch, error, on_done)
                self._fetch_ports(epoch)

            self.client.update_ports(merged, put_ok, put_err)

        def fresh_err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.get_ports(on_fresh, fresh_err)
        return True

    def apply_routing_a(self, routing_a: str, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        text = str(routing_a or "")
        self.busy_action = "apply_routing"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def ok(_data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            self.routing_a = text
            self._config_mutation_succeeded(
                on_done,
                "RoutingA rules saved. They apply the next time v2rayA generates the core config (for example on reconnect).",
            )

        def err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.update_routing_a(text, ok, err)
        return True

    def apply_domains_excluded(self, domains: str, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        text = str(domains or "")
        self.busy_action = "apply_domains"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def ok(_data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            self.domains_excluded = text
            self._config_mutation_succeeded(
                on_done,
                "Excluded domains saved. They apply the next time v2rayA generates the core config.",
            )

        def err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.update_domains_excluded(text, ok, err)
        return True

    def update_gfwlist(self, download_link: str, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        link = str(download_link or "").strip()
        if link and not (link.startswith("http://") or link.startswith("https://")):
            on_done(False, "Enter an http:// or https:// download link, or leave it empty for the default source.")
            return False
        self.busy_action = "update_gfwlist"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def ok(data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            if isinstance(data, dict) and data.get("localGFWListVersion"):
                self.local_gfwlist_version = str(data.get("localGFWListVersion"))
            self._config_mutation_succeeded(on_done, "GFWList updated.")

        def err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.update_gfwlist(link, ok, err)
        return True

    def delete_gfwlist(self, on_done: Callable[[bool, str], None]) -> bool:
        guard = self._mutation_guard()
        if guard:
            on_done(False, guard)
            return False
        self.busy_action = "update_gfwlist"
        self.last_sync_ok = False
        self.state_changed.emit()
        epoch = self._epoch

        def ok(_data: Any) -> None:
            if epoch != self._epoch or self._shutting_down:
                on_done(False, "The backend changed before the change could be applied.")
                return
            self.local_gfwlist_version = ""
            self._config_mutation_succeeded(on_done, "Local GFWList data removed.")

        def err(error: ApiError) -> None:
            self._config_mutation_failed(epoch, error, on_done)

        self.client.delete_gfwlist(ok, err)
        return True

    # ------------------------------------------------------------ backend address
    def set_backend_url(self, url: str) -> str:
        """Change and persist the backend address, then probe it."""
        normalized = normalize_backend_url(url)
        if normalized == self.backend_url:
            self.retry_backend()
            return normalized
        self._epoch += 1
        self._poll_timer.stop()
        self._boot_timer.stop()
        self.client.abort_all()
        self._boot_inflight = False
        self._poll_inflight = False
        self._manual_refresh_inflight = False
        self._ports_inflight = False
        self._setting_inflight = False
        self._config_inflight = False
        self.client.set_base_url(normalized)
        self.backend_url = normalized
        self.settings.update(backend_url=normalized)
        self.version = None
        self.has_accounts = None
        self.backend_state = "checking"
        self.backend_error = ""
        self.auth_state = "checking"
        self.login_busy = False
        self.login_error = ""
        self.login_notice = ""
        self.session_persisted = False
        self._offline_retries = 0
        self._last_applied_seq = self._seq
        self._clear_session_data()
        self.state_changed.emit()
        self._check_backend()
        return normalized

    def emit_state(self) -> None:
        self.state_changed.emit()
