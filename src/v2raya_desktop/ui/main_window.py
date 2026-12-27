"""Main window: login/shell switching, navigation, offline banner, tray, and quit."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QCloseEvent, QGuiApplication, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..backend.client import display_host
from ..diagnostics import diag
from ..paths import icon_path
from ..services.controller import BackendController
from ..services.network_stats import NetworkStatsService
from ..services.proxy_health import ProxyHealthService, endpoints_from_ports
from .components import ActionButton, IconWidget, ToastOverlay, label
from .dialogs import ConfirmDialog
from .login_page import LoginPage
from .pages.about import AboutPage
from .pages.dashboard import DashboardPage
from .pages.servers import ServersPage
from .pages.settings import SettingsPage
from .pages.traffic import TrafficPage
from .sidebar import Sidebar
from .tray import TrayController

PAGE_TITLES = {
    "dashboard": "Dashboard",
    "servers": "Servers",
    "traffic": "Traffic",
    "settings": "Settings",
    "about": "About",
}


class MainWindow(QMainWindow):
    def __init__(
        self,
        controller: BackendController,
        network_stats: NetworkStatsService,
        proxy_health: ProxyHealthService,
        *,
        tray_available: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.network_stats = network_stats
        self.proxy_health = proxy_health
        self.settings_store = controller.settings
        self.settings = controller.settings.settings
        self._quitting = False
        self._started = False
        self._was_authenticated = False
        self._tray_tip_shown = False
        self._auto_checked_sig: tuple | None = None
        self._current_page = "dashboard"
        self._tray_available = bool(tray_available and QSystemTrayIcon.isSystemTrayAvailable())
        self._tray: TrayController | None = None
        self._shortcuts: list[QShortcut] = []

        self.setWindowTitle(APP_NAME)
        self._set_window_icon()
        self.setMinimumSize(1040, 640)
        self._restore_geometry()
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        if self._tray_available:
            self._tray = TrayController(controller, self.show_window, self.quit_application, self)
            self._tray_available = bool(self._tray.available)

        initial_page = self.settings.last_page if self.settings.last_page in PAGE_TITLES else "dashboard"
        self._navigate(initial_page, persist=False)
        self._on_controller_changed()
        self._sync_auth_view()
        window_id = id(self)
        diag("window.created", window_id=window_id, initial_page=initial_page, tray=bool(self._tray_available))
        self.destroyed.connect(lambda *_args, wid=window_id: diag("window.destroyed", window_id=wid))

    # ------------------------------------------------------------------ geometry
    def _set_window_icon(self) -> None:
        icon = QIcon()
        for size in (16, 24, 32, 48, 64, 128, 256):
            path = icon_path(size)
            if Path(path).exists():
                icon.addFile(str(path))
        if icon.isNull():
            icon = QIcon(str(icon_path()))
        self.setWindowIcon(icon)
        QApplication.setWindowIcon(icon)

    def _restore_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        width = int(self.settings.window_width or 1200)
        height = int(self.settings.window_height or 700)
        if avail is not None:
            width = min(max(width, 1040), max(1040, avail.width()))
            height = min(max(height, 640), max(640, avail.height()))
        self._normal_size = QSize(width, height)
        self.resize(width, height)
        if avail is not None:
            x = avail.x() + max(0, (avail.width() - width) // 2)
            y = avail.y() + max(0, (avail.height() - height) // 2)
            self.move(x, y)

    def _save_geometry(self) -> None:
        try:
            maximized = self.isMaximized()
            if maximized or self.isFullScreen():
                normal = self.normalGeometry()
                width = normal.width() if normal.width() >= 1040 else self._normal_size.width()
                height = normal.height() if normal.height() >= 640 else self._normal_size.height()
            else:
                width, height = self.width(), self.height()
            self.settings_store.update(
                window_width=int(width),
                window_height=int(height),
                window_maximized=bool(maximized and not self.isFullScreen()),
            )
        except Exception:
            pass

    # --------------------------------------------------------------------- build
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("AppRoot")
        central.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(central)
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        self.stack = QStackedWidget(central)
        central_layout.addWidget(self.stack)
        self.login_page = LoginPage(self.controller, self.stack)
        self.stack.addWidget(self.login_page)

        self.shell = QWidget(self.stack)
        self.shell.setObjectName("AppRoot")
        self.shell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell_layout = QHBoxLayout(self.shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.sidebar = Sidebar(self.shell, collapsed=bool(self.settings.sidebar_collapsed))
        shell_layout.addWidget(self.sidebar, 0)

        self.content_area = QWidget(self.shell)
        self.content_area.setObjectName("ContentArea")
        self.content_area.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell_layout.addWidget(self.content_area, 1)
        content_layout = QVBoxLayout(self.content_area)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Offline banner
        self._banner_wrap = QWidget(self.content_area)
        banner_wrap_layout = QVBoxLayout(self._banner_wrap)
        banner_wrap_layout.setContentsMargins(30, 16, 30, 0)
        banner_wrap_layout.setSpacing(0)
        self.offline_banner = QFrame(self._banner_wrap)
        self.offline_banner.setObjectName("OfflineBanner")
        self.offline_banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        banner_layout = QHBoxLayout(self.offline_banner)
        banner_layout.setContentsMargins(14, 9, 12, 9)
        banner_layout.setSpacing(10)
        banner_layout.addWidget(IconWidget("alert", "warning", 18, self.offline_banner), 0, Qt.AlignmentFlag.AlignVCenter)
        self.offline_banner_label = label("", "Body", wrap=True)
        banner_layout.addWidget(self.offline_banner_label, 1)
        self.offline_retry_button = ActionButton("Retry now", "SecondaryButton", icon_name="refresh", height=32)
        self.offline_retry_button.clicked.connect(self._retry_backend)
        banner_layout.addWidget(self.offline_retry_button, 0, Qt.AlignmentFlag.AlignVCenter)
        banner_wrap_layout.addWidget(self.offline_banner)
        self._banner_wrap.hide()
        content_layout.addWidget(self._banner_wrap)

        self.pages_stack = QStackedWidget(self.content_area)
        content_layout.addWidget(self.pages_stack, 1)

        self.dashboard_page = DashboardPage(self.controller, self.network_stats, self.proxy_health)
        self.servers_page = ServersPage(self.controller)
        self.traffic_page = TrafficPage(self.controller, self.network_stats)
        self.settings_page = SettingsPage(self.controller, self.proxy_health, self._tray_available)
        self.about_page = AboutPage(self.controller)
        self.pages: dict[str, QWidget] = {
            "dashboard": self.dashboard_page,
            "servers": self.servers_page,
            "traffic": self.traffic_page,
            "settings": self.settings_page,
            "about": self.about_page,
        }
        for page in self.pages.values():
            self.pages_stack.addWidget(page)

        self.stack.addWidget(self.shell)
        self.stack.setCurrentWidget(self.login_page)

        self.toast = ToastOverlay(central)
        self.toast.raise_()

    def _connect_signals(self) -> None:
        c = self.controller
        c.state_changed.connect(self._on_controller_changed)
        c.toast.connect(self._show_toast)
        self.sidebar.page_requested.connect(self._navigate)
        self.sidebar.collapsed_changed.connect(self._on_sidebar_collapsed)
        self.sidebar.logout_requested.connect(self._confirm_logout)
        for page in self.pages.values():
            if hasattr(page, "toast_requested"):
                page.toast_requested.connect(self._show_toast)  # type: ignore[attr-defined]
            if hasattr(page, "navigate_requested"):
                page.navigate_requested.connect(self._navigate)  # type: ignore[attr-defined]

    def _setup_shortcuts(self) -> None:
        for index, key in enumerate(("dashboard", "servers", "traffic", "settings", "about"), start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda k=key: self._shortcut_navigate(k))
            self._shortcuts.append(shortcut)
        refresh = QShortcut(QKeySequence("Ctrl+R"), self)
        refresh.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        refresh.activated.connect(self._shortcut_refresh)
        self._shortcuts.append(refresh)

    # -------------------------------------------------------------- startup/show
    def start(self, *, start_minimized: bool = False) -> None:
        if self._started:
            return
        self._started = True
        if start_minimized and self._tray_available and self._tray is not None:
            self.controller.set_window_visible(False)
            self.controller.start()
            return
        if self.settings_store.settings.window_maximized:
            self.showMaximized()
            self.controller.set_window_visible(True)
        else:
            self.show_window(activate=False)
        self.controller.start()

    def show_window(self, activate: bool = True) -> None:
        """Show/raise the one persistent window without recreating or re-mapping it.

        Calling show() on an already-visible window is unnecessary and can cause
        a visible flash on some X11 window managers/compositors, so only the
        needed state transition is performed.  A second launch/tray activation
        reuses this same window and preserves its page, size, position and state.
        """
        was_visible = self.isVisible()
        was_minimized = self.isMinimized()
        if was_minimized:
            self.showNormal()
            if not self.isVisible():
                self.show()
        elif not was_visible:
            self.show()
        if activate:
            self.raise_()
            self.activateWindow()
        self.controller.set_window_visible(True)
        diag(
            "window.show_requested",
            was_visible=was_visible,
            was_minimized=was_minimized,
            activate=bool(activate),
            page=self._current_page,
        )

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.controller.set_window_visible(not self.isMinimized())
        diag("window.shown", page=self._current_page, minimized=self.isMinimized(), quitting=self._quitting)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self.controller.set_window_visible(False)
        diag("window.hidden", page=self._current_page, quitting=self._quitting)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                self.controller.set_window_visible(False)
                diag("window.state", minimized=True, page=self._current_page)
            elif self.isVisible():
                self.controller.set_window_visible(True)
                diag("window.state", minimized=False, visible=True, page=self._current_page)

    # ------------------------------------------------------------------ navigation
    def _shortcut_navigate(self, page: str) -> None:
        if not self.controller.is_authenticated:
            return
        if self.stack.currentWidget() is not self.shell:
            return
        self._navigate(page)

    def _navigate(self, page: str, persist: bool = True) -> None:
        if page not in self.pages:
            page = "dashboard"
        self._current_page = page
        self.pages_stack.setCurrentIndex(list(self.pages).index(page))
        self.sidebar.set_active(page)
        if persist:
            self.settings_store.update(last_page=page)
        self._update_window_title()
        self._update_offline_banner()
        diag("window.navigate", page=page, persist=bool(persist))

    def _on_sidebar_collapsed(self, collapsed: bool, user_initiated: bool) -> None:
        if user_initiated:
            self.settings_store.update(sidebar_collapsed=bool(collapsed))

    def _update_window_title(self) -> None:
        if self.controller.is_authenticated:
            self.setWindowTitle(f"{PAGE_TITLES.get(self._current_page, 'Dashboard')} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)

    # ------------------------------------------------------------------ auth view
    def _sync_auth_view(self) -> None:
        authenticated = self.controller.is_authenticated
        target = self.shell if authenticated else self.login_page
        if self.stack.currentWidget() is not target:
            self.stack.setCurrentWidget(target)
            if authenticated and self.isVisible():
                self.activateWindow()
        self._update_window_title()

    def _sync_sidebar(self) -> None:
        c = self.controller
        version = c.version.version if c.version and c.version.version else ""
        if c.backend_state == "online":
            self.sidebar.set_backend_status("online", version)
        elif c.backend_state == "checking":
            self.sidebar.set_backend_status("checking")
        elif c.backend_state == "incompatible":
            self.sidebar.set_backend_status("incompatible")
        else:
            self.sidebar.set_backend_status("offline", version, "Retrying automatically")
        self.sidebar.set_signed_in(c.is_authenticated)
        self.sidebar.set_logout_enabled(c.is_authenticated and not c.busy_action)
        self.sidebar.set_active(self._current_page)

    def _update_offline_banner(self) -> None:
        c = self.controller
        visible = c.is_authenticated and c.backend_state in {"offline", "incompatible"} and self.stack.currentWidget() is self.shell
        self._banner_wrap.setVisible(bool(visible))
        if not visible:
            return
        host = display_host(c.backend_url)
        if c.backend_state == "incompatible":
            text = f"The service at {host} answered, but it didn't respond like v2rayA. Controls are disabled until this is resolved."
        else:
            text = f"Can't reach v2rayA at {host}. Showing the last known state and retrying automatically."
            if c.running:
                text += " Your tunnel may still be active."
        self.offline_banner_label.setText(text)
        self.offline_retry_button.setEnabled(not c.manual_refreshing and not c.mutation_in_flight)
        self.offline_retry_button.setText("Retrying…" if c.manual_refreshing else "Retry now")

    def _sync_endpoints(self) -> None:
        c = self.controller
        endpoints = endpoints_from_ports(c.ports)
        if endpoints != self.proxy_health.endpoints:
            self.proxy_health.set_endpoints(endpoints)
        if not c.is_authenticated:
            self._auto_checked_sig = None
            return
        if self.proxy_health.checking:
            return
        sig = tuple((ep.key, ep.address) for ep in self.proxy_health.endpoints)
        if sig and sig != self._auto_checked_sig:
            self._auto_checked_sig = sig
            self.proxy_health.check_now()

    def _on_controller_changed(self) -> None:
        c = self.controller
        authenticated = c.is_authenticated
        if authenticated:
            if not self._was_authenticated:
                self._was_authenticated = True
                self._navigate(self._current_page, persist=False)
        else:
            if self._was_authenticated:
                self._was_authenticated = False
            self._auto_checked_sig = None
        self._sync_auth_view()
        self._sync_sidebar()
        self._update_offline_banner()
        self._sync_endpoints()
        if authenticated:
            if not self.network_stats.active:
                self.network_stats.start()
        else:
            if self.network_stats.active:
                self.network_stats.stop()

    def _retry_backend(self) -> None:
        self.controller.retry_backend()

    # ------------------------------------------------------------------- toast
    def _show_toast(self, message: str, kind: str = "info") -> None:
        if self.isVisible() and not self.isMinimized() and not self._quitting:
            self.toast.show_message(message, kind)
        elif self._tray is not None and self._tray.available and not self._quitting:
            self._tray.show_message(APP_NAME, message, kind)

    # -------------------------------------------------------------------- logout
    def _confirm_logout(self) -> None:
        if self.controller.mutation_in_flight:
            self._show_toast("Wait for the current action to finish before signing out.", "info")
            return
        dialog = ConfirmDialog(
            self,
            "Sign out of V2RayA Desktop?",
            "This forgets the saved session in this app. It does not disconnect your VPN, stop the v2rayA service, or change any v2rayA settings.",
            confirm_text="Sign out",
            icon_name="logout",
            tone="warning",
            width=470,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.logout()

    # ----------------------------------------------------------------- shortcuts
    def _shortcut_refresh(self) -> None:
        c = self.controller
        if c.is_authenticated:
            c.refresh_now(manual=True, on_done=self._shortcut_refresh_done)
        else:
            c.retry_backend()

    def _shortcut_refresh_done(self, ok: bool, message: str) -> None:
        if ok:
            self._show_toast(message or "Refreshed from v2rayA.", "success")
        elif message:
            self._show_toast(message, "error")

    # ------------------------------------------------------------------- quitting
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        diag("window.close_requested", page=self._current_page, quitting=self._quitting)
        if self._quitting:
            event.accept()
            return
        self._save_geometry()
        if self._tray_available and self._tray is not None and self.settings_store.settings.minimize_to_tray:
            event.ignore()
            self.hide()
            self.controller.set_window_visible(False)
            diag("window.close_to_tray", page=self._current_page)
            if not self._tray_tip_shown:
                self._tray_tip_shown = True
                self._tray.show_message(
                    APP_NAME,
                    "Still running in the tray. Your VPN connection keeps running — use the tray menu to reopen or quit.",
                    "info",
                )
            return
        event.accept()
        QTimer.singleShot(0, self.quit_application)

    def quit_application(self) -> None:
        """Quit only this client.  Deliberately never calls v2rayA to disconnect."""
        if self._quitting:
            return
        self._quitting = True
        diag("window.quit", page=self._current_page)
        self._save_geometry()
        self.controller.set_window_visible(False)
        self.controller.shutdown()
        self.network_stats.stop()
        if self._tray is not None:
            self._tray.hide()
        self.hide()
        diag("app.shutdown_complete")
        QApplication.quit()
