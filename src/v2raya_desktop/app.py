"""Application entry point, single-instance handling, and runtime wiring."""
from __future__ import annotations

import argparse
import hashlib
import os
import signal
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, QTimer, Qt, QIODevice
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from . import APP_DESCRIPTION, APP_ID, APP_NAME, APP_VERSION
from .backend.client import normalize_backend_url
from .diagnostics import diag
from .paths import config_dir, icon_path, runtime_dir
from .services.controller import BackendController
from .services.credentials import CredentialStore
from .services.network_stats import NetworkStatsService
from .services.proxy_health import ProxyHealthService
from .services.settings import DEFAULT_BACKEND_URL, SettingsStore
from .ui.main_window import MainWindow
from .ui.theme import init_theme_manager


@dataclass
class RuntimeOptions:
    minimized: bool = False
    backend_url: str | None = None


class DesktopRuntime(QObject):
    """Everything the running app owns, cleanly separable for tests."""

    def __init__(self, app: QApplication, options: RuntimeOptions, *, settings: SettingsStore | None = None, credentials: CredentialStore | None = None) -> None:
        super().__init__(app)
        self.app = app
        self.options = options
        default_url = os.environ.get("V2RAYA_DESKTOP_BACKEND_URL", "").strip() or None
        self.settings_store = settings or SettingsStore(default_backend_url=default_url)
        self.credentials = credentials or CredentialStore()
        self.theme_manager = init_theme_manager(app, self.settings_store)
        self.controller = BackendController(
            self.settings_store,
            self.credentials,
            backend_url_override=options.backend_url,
            parent=self,
        )
        self.network_stats = NetworkStatsService(self)
        self.proxy_health = ProxyHealthService(self)
        tray_available = bool(QSystemTrayIcon.isSystemTrayAvailable())
        self.window = MainWindow(
            self.controller,
            self.network_stats,
            self.proxy_health,
            tray_available=tray_available,
        )
        self._single_instance: SingleInstance | None = None
        self.app.aboutToQuit.connect(self.shutdown)
        diag("app.runtime_created", app_version=APP_VERSION, minimized=bool(options.minimized))
        if self.settings_store.load_warning:
            print(f"V2RayA Desktop: {self.settings_store.load_warning}", file=sys.stderr)

    def attach_single_instance(self, server: QLocalServer) -> None:
        self._single_instance = SingleInstance(server, self.show_window, self)
        self.app.aboutToQuit.connect(self._single_instance.close)
        diag("instance.server_attached")

    def show_window(self) -> None:
        self.window.show_window()

    def start(self) -> None:
        self.window.start(start_minimized=bool(self.options.minimized))

    def shutdown(self) -> None:
        diag("app.shutdown")
        try:
            self.network_stats.stop()
        except Exception:
            pass
        try:
            self.controller.shutdown()
        except Exception:
            pass


class SingleInstance(QObject):
    """Raises the existing window when a second copy is launched."""

    def __init__(self, server: QLocalServer, on_raise, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.server = server
        self._on_raise = on_raise
        self.server.newConnection.connect(self._on_connection)

    def _on_connection(self) -> None:
        diag("instance.raise_requested")
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                continue
            try:
                if socket.waitForReadyRead(150):
                    socket.readAll()
            except Exception:
                pass
            try:
                socket.disconnectFromServer()
                socket.deleteLater()
            except Exception:
                pass
        self._on_raise()

    def close(self) -> None:
        try:
            self.server.close()
        except Exception:
            pass


def instance_server_name() -> str:
    override = os.environ.get("V2RAYA_DESKTOP_SOCKET", "").strip()
    if override:
        return override
    try:
        uid = os.getuid()
    except AttributeError:
        uid = 0
    digest = hashlib.sha256(str(config_dir()).encode("utf-8")).hexdigest()[:12]
    return f"v2raya-desktop-{uid}-{digest}"


def raise_existing_instance(name: str) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(name, QIODevice.OpenModeFlag.WriteOnly)
    if not socket.waitForConnected(250):
        return False
    diag("instance.existing_found", socket=name)
    try:
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(250)
    except Exception:
        pass
    try:
        socket.disconnectFromServer()
    except Exception:
        pass
    return True


def _new_instance_server() -> QLocalServer:
    server = QLocalServer()
    option = getattr(QLocalServer.SocketOption, "UserAccessOption", None)
    if option is not None:
        try:
            server.setSocketOptions(option)
        except Exception:
            pass
    return server


def acquire_single_instance(name: str) -> tuple[QLocalServer | None, bool]:
    """Return ``(server, existing_instance_running)``.

    Launches can race: two processes may both fail the initial raise before
    either has bound the socket.  The loser of the subsequent listen() must
    retry raising the winner instead of immediately removing the socket.  The
    previous unconditional removeServer() could steal a live socket and leave
    two main windows running.  A stale socket is removed only after several
    failed raise attempts, and the raise is retried once more afterwards.
    """
    if raise_existing_instance(name):
        return None, True
    for attempt in range(4):
        server = _new_instance_server()
        if server.listen(name):
            diag("instance.server_listening", socket=name, attempt=attempt + 1)
            return server, False
        server.close()
        # Someone else may have bound the socket in the meantime.
        if raise_existing_instance(name):
            diag("instance.lost_race")
            return None, True
        time.sleep(0.1)
    # No live instance answered repeatedly: treat the socket as stale.
    QLocalServer.removeServer(name)
    server = _new_instance_server()
    if server.listen(name):
        diag("instance.server_listening", socket=name, attempt=5, stale=False)
        return server, False
    server.close()
    if raise_existing_instance(name):
        diag("instance.lost_race")
        return None, True
    diag("instance.server_failed", socket=name)
    return None, False


def start_single_instance_server(name: str) -> QLocalServer | None:
    """Backward-compatible helper returning only the server (or None)."""
    server, _existing = acquire_single_instance(name)
    return server


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="v2raya-desktop",
        description=f"{APP_NAME} — {APP_DESCRIPTION}",
    )
    parser.add_argument("--version", action="store_true", help="print the application version and exit")
    parser.add_argument("--minimized", action="store_true", help="start hidden in the system tray (requires a tray)")
    parser.add_argument("--backend-url", metavar="URL", default=None, help="v2rayA base address for this run (default: saved setting or http://127.0.0.1:2017)")
    parser.add_argument("--allow-multiple", action="store_true", help="development: bypass single-instance handling")
    args = parser.parse_args(argv)
    if args.backend_url:
        try:
            args.backend_url = normalize_backend_url(args.backend_url)
        except ValueError as exc:
            parser.error(f"--backend-url: {exc}")
    return args


def build_application(argv: list[str]) -> QApplication:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setApplicationVersion(APP_VERSION)
    try:
        QGuiApplication.setDesktopFileName(APP_ID)
    except Exception:
        pass
    app.setQuitOnLastWindowClosed(False)
    icon_path_value = icon_path()
    try:
        from PyQt6.QtGui import QIcon

        icon = QIcon()
        for size in (16, 24, 32, 48, 64, 128, 256):
            candidate = icon_path(size)
            if Path(candidate).exists():
                icon.addFile(str(candidate))
        if icon.isNull() and Path(icon_path_value).exists():
            icon = QIcon(str(icon_path_value))
        app.setWindowIcon(icon)
    except Exception:
        pass
    return app


def install_signal_handlers(app: QApplication) -> None:
    def _quit(*_args) -> None:
        app.quit()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _quit)
        except (ValueError, OSError):
            pass
    # Let Python run signal handlers while the Qt event loop is idle.
    pulse = QTimer()
    pulse.setInterval(500)
    pulse.timeout.connect(lambda: None)
    pulse.start()
    app._signal_pulse = pulse  # type: ignore[attr-defined]


def install_excepthook() -> None:
    def _hook(exc_type, exc, tb) -> None:
        # Never include request payloads or tokens; Python tracebacks show code
        # locations and messages only.
        print("V2RayA Desktop: unexpected error", file=sys.stderr)
        traceback.print_exception(exc_type, exc, tb)

    sys.excepthook = _hook


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    args = parse_args(argv[1:])
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    install_excepthook()
    app = build_application(argv)
    install_signal_handlers(app)

    diag("app.main_start", app_version=APP_VERSION)
    single_instance = True
    if args.allow_multiple or os.environ.get("V2RAYA_DESKTOP_ALLOW_MULTI") == "1":
        single_instance = False
    server: QLocalServer | None = None
    name = instance_server_name()
    if single_instance:
        server, existing = acquire_single_instance(name)
        if existing:
            # Never create a window in a secondary process; the existing
            # instance was asked to raise its own window and keep its state.
            diag("instance.secondary_exit", socket=name)
            return 0

    options = RuntimeOptions(minimized=bool(args.minimized), backend_url=args.backend_url)
    runtime = DesktopRuntime(app, options)
    if server is not None:
        runtime.attach_single_instance(server)
    runtime.start()
    diag("app.event_loop_start")
    code = int(app.exec())
    diag("app.exit", code=code)
    return code
