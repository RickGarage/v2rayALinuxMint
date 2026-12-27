"""System tray icon, with real status and connect/disconnect actions."""
from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QObject, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from ..backend.client import display_host
from ..services.controller import BackendController
from ..utils.formatting import truncate
from . import icons
from .theme import current_theme, qcolor, theme_manager


class TrayController(QObject):
    def __init__(
        self,
        controller: BackendController,
        show_window: Callable[[], None],
        quit_app: Callable[[], None],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self._show_window = show_window
        self._quit_app = quit_app
        self.available = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray: QSystemTrayIcon | None = None
        self._last_tone = "muted"
        if not self.available:
            return
        self.tray = QSystemTrayIcon(self)
        self.menu = QMenu()
        self.status_action = self.menu.addAction("Checking…")
        self.status_action.setEnabled(False)
        self.menu.addSeparator()
        self.open_action = self.menu.addAction("Open V2RayA Desktop")
        self.open_action.triggered.connect(lambda _checked=False: self._show_window())
        self.connect_action = self.menu.addAction("Connect")
        self.connect_action.triggered.connect(self._toggle_connection)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit V2RayA Desktop")
        self.quit_action.triggered.connect(lambda _checked=False: self._quit_app())
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._on_activated)
        self.controller.state_changed.connect(self.update)
        theme_manager().changed.connect(self._on_theme_changed)
        self.update()
        # Show only after the status icon and tooltip are set.
        self.tray.show()

    # ------------------------------------------------------------------ helpers
    def _tone_for_state(self) -> tuple[str, str, str]:
        """Return (tone, state text, tooltip text)."""
        c = self.controller
        if not c.is_authenticated:
            if c.backend_state == "checking":
                return "accent", "Checking backend…", "Waiting for v2rayA"
            if c.backend_state == "incompatible":
                return "error", "Backend error", "The backend address isn't v2rayA"
            if c.backend_state == "offline":
                return "warning", "Backend offline", "v2rayA is unreachable"
            return "muted", "Signed out", "Sign in to v2rayA"
        if c.backend_state == "checking":
            return "accent", "Checking backend…", "Waiting for v2rayA"
        if c.backend_state == "incompatible":
            return "error", "Backend error", "The backend address isn't v2rayA"
        if c.backend_state == "offline":
            if c.running:
                return "warning", "Reconnecting…", "Lost contact with v2rayA; retrying"
            return "warning", "Backend offline", "v2rayA is unreachable"
        state = c.connection_state
        name = c.selected_name
        if state == "connected":
            label = f"Connected · {truncate(name, 30)}" if name else "Connected"
            return "success", label, f"Connected via {name}" if name else "Connected"
        if state == "connecting":
            return "accent", "Connecting…", "Starting the tunnel"
        if state == "disconnecting":
            return "accent", "Disconnecting…", "Stopping the tunnel"
        if state == "reconnecting":
            return "warning", "Reconnecting…", "Waiting for network connectivity"
        if state == "error":
            return "error", "Connection error", c.operation_error or "The last action failed"
        return "muted", "Disconnected", "The tunnel is off"

    def _status_icon(self, tone: str) -> QIcon:
        t = current_theme()
        color = {
            "success": QColor(t.success),
            "accent": QColor(t.accent),
            "warning": QColor(t.warning),
            "error": QColor(t.error),
            "muted": QColor(t.text_muted),
        }.get(tone, QColor(t.text_muted))
        result = QIcon()
        for dpr in (1, 2):
            pm = QPixmap(64 * dpr, 64 * dpr)
            pm.setDevicePixelRatio(float(dpr))
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            base = icons.app_icon_pixmap(64, dpr)
            p.drawPixmap(QRectF(0, 0, 64, 64), base, QRectF(0, 0, 64, 64))
            p.setPen(QPen(QColor(t.sidebar), 3.0))
            p.setBrush(color)
            p.drawEllipse(QRectF(47.0, 47.0, 14.0, 14.0))
            p.end()
            result.addPixmap(pm)
        return result

    # ------------------------------------------------------------------- update
    def update(self) -> None:
        if self.tray is None:
            return
        c = self.controller
        tone, state_text, tooltip = self._tone_for_state()
        self.status_action.setText(f"●  {state_text}")
        self.status_action.setToolTip(tooltip)
        if c.is_authenticated:
            if c.running:
                if c.busy_action == "disconnect":
                    connect_text, connect_enabled = "Disconnecting…", False
                elif c.busy_action == "select":
                    connect_text, connect_enabled = "Switching server…", False
                elif c.busy_action == "connect":
                    connect_text, connect_enabled = "Connecting…", False
                else:
                    connect_text, connect_enabled = "Disconnect", c.can_disconnect and c.backend_state == "online"
            else:
                if c.busy_action == "connect":
                    connect_text, connect_enabled = "Connecting…", False
                elif c.busy_action:
                    connect_text, connect_enabled = "Connect", False
                else:
                    connect_text, connect_enabled = "Connect", c.can_connect
            self.connect_action.setText(connect_text)
            self.connect_action.setEnabled(bool(connect_enabled))
        else:
            self.connect_action.setText("Connect")
            self.connect_action.setEnabled(False)
        icon_tone = tone
        if self._last_tone != icon_tone or self.tray.icon().isNull():
            self._last_tone = icon_tone
            self.tray.setIcon(self._status_icon(icon_tone))
        self.tray.setToolTip(f"V2RayA Desktop — {state_text}")
        self.open_action.setText("Open V2RayA Desktop")

    def _on_theme_changed(self) -> None:
        self._last_tone = ""
        self.update()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.MiddleClick):
            self._show_window()

    def _toggle_connection(self) -> None:
        c = self.controller
        if c.busy_action is not None:
            return
        if c.running:
            c.disconnect()
        else:
            c.connect()

    def show_message(self, title: str, message: str, kind: str = "info") -> None:
        if self.tray is None:
            return
        icon = QSystemTrayIcon.MessageIcon.Warning if kind == "error" else QSystemTrayIcon.MessageIcon.Information
        try:
            self.tray.showMessage(title, message, icon, 3600)
        except Exception:
            pass

    def hide(self) -> None:
        if self.tray is not None:
            self.tray.hide()
