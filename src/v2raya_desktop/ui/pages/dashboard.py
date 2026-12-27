"""Dashboard: the at-a-glance connection surface."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...backend.client import display_host
from ...services.controller import BackendController
from ...services.network_stats import NetworkSnapshot, NetworkStatsService
from ...services.proxy_health import ProxyHealthService
from ...utils.formatting import format_bytes, format_duration, format_rate
from .. import icons
from ..charts import Sparkline
from ..components import (
    ActionButton,
    Card,
    Dot,
    IconBadge,
    IconButton,
    IconWidget,
    Pill,
    label,
)
from ..power_button import PowerButton
from ..theme import current_theme, qcolor, theme_manager
from .common import PageHeader, ScrollPage

_MAIN_PROXY_KEYS = (("socks5", "SOCKS5"), ("http", "HTTP"))


class ConnectionCard(QFrame):
    """The hero surface: a soft gradient with restrained orbital rings."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tone_role = "accent"
        self._power: PowerButton | None = None
        self.setMinimumHeight(504)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_power(self, power: PowerButton) -> None:
        self._power = power

    def set_tone(self, role: str) -> None:
        if role != self._tone_role:
            self._tone_role = role
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor(t.hero_from))
        gradient.setColorAt(1.0, QColor(t.hero_to))
        p.setPen(QPen(qcolor(t.border, 0.95), 1.0))
        p.setBrush(gradient)
        p.drawRoundedRect(rect, 20.0, 20.0)

        # Faint rings centered on the power button, hinting at an orbit.
        if self._power is not None:
            center = QPointF(self._power.mapTo(self, self._power.rect().center()))
            tone = icons.resolve_color(None, self._tone_role, t)
            glow = QRadialGradient(center, 200.0)
            glow.setColorAt(0.0, qcolor(tone.name(), 0.10))
            glow.setColorAt(0.55, qcolor(tone.name(), 0.04))
            glow.setColorAt(1.0, qcolor(tone.name(), 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(center, 200.0, 200.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for radius, alpha in ((118.0, 0.11), (152.0, 0.075), (190.0, 0.045)):
                p.setPen(QPen(qcolor(tone.name(), alpha), 1.0))
                p.drawEllipse(center, radius, radius)
        p.end()


def _clear_layout(layout) -> None:
    """Remove and delete all widgets, including those nested in sub-layouts."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class DashboardPage(ScrollPage):
    navigate_requested = pyqtSignal(str)
    toast_requested = pyqtSignal(str, str)

    def __init__(
        self,
        controller: BackendController,
        network_stats: NetworkStatsService,
        proxy_health: ProxyHealthService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.network_stats = network_stats
        self.proxy_health = proxy_health
        self._server_sig = None
        self._proxy_sig = None
        self._last_tone = "accent"
        self._connected_timer = QTimer(self)
        self._connected_timer.setInterval(1000)
        self._connected_timer.timeout.connect(self._update_duration)

        self.refresh_button = ActionButton("Refresh", "SecondaryButton", icon_name="refresh", height=36)
        self.refresh_button.clicked.connect(self._on_refresh)
        header = PageHeader("Dashboard", "Your connection at a glance.", [self.refresh_button])
        self.body.addWidget(header)
        self.body.addSpacing(20)

        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)

        # ------------------------------------------------------------- hero
        self.hero = ConnectionCard(self)
        hero_layout = QVBoxLayout(self.hero)
        hero_layout.setContentsMargins(24, 18, 24, 20)
        hero_layout.setSpacing(0)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addWidget(label("CONNECTION", "CardEyebrow"))
        top_row.addStretch(1)
        self.status_pill = Pill("Checking…", "neutral", dot=True, height=26, parent=self.hero)
        top_row.addWidget(self.status_pill)
        hero_layout.addLayout(top_row)
        hero_layout.addStretch(2)

        power_row = QHBoxLayout()
        power_row.setContentsMargins(0, 0, 0, 0)
        power_row.addStretch(1)
        self.power_button = PowerButton(self.hero)
        self.power_button.clicked.connect(self._on_power_clicked)
        self.hero.set_power(self.power_button)
        power_row.addWidget(self.power_button)
        power_row.addStretch(1)
        hero_layout.addLayout(power_row)
        hero_layout.addStretch(3)

        self.hero_headline = label("Ready when you are", "ValueL")
        self.hero_headline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(self.hero_headline)
        hero_layout.addSpacing(5)
        self.hero_sub = label("Connect to your v2rayA service.", "Secondary", wrap=True)
        self.hero_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hero_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hero_layout.addWidget(self.hero_sub)
        hero_layout.addSpacing(8)

        self.duration_row = QWidget(self.hero)
        duration_layout = QHBoxLayout(self.duration_row)
        duration_layout.setContentsMargins(0, 0, 0, 0)
        duration_layout.setSpacing(6)
        duration_layout.addStretch(1)
        duration_layout.addWidget(IconWidget("clock", "secondary", 13, self.duration_row))
        self.duration_label = label("Observed for 00:00:00", "Small")
        self.duration_label.setToolTip(
            "v2rayA does not report when the tunnel started. This duration is measured from when this client first observed the connection."
        )
        self.duration_row.setToolTip(self.duration_label.toolTip())
        duration_layout.addWidget(self.duration_label)
        duration_layout.addStretch(1)
        self.duration_row.hide()
        hero_layout.addWidget(self.duration_row)

        self.hero_actions = QWidget(self.hero)
        actions_layout = QHBoxLayout(self.hero_actions)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        actions_layout.setSpacing(4)
        actions_layout.addStretch(1)
        self.browse_button = ActionButton("Choose a server", "TextButton", height=28)
        self.browse_button.clicked.connect(lambda: self.navigate_requested.emit("servers"))
        actions_layout.addWidget(self.browse_button)
        self.dismiss_button = ActionButton("Dismiss", "TextButton", height=28)
        self.dismiss_button.clicked.connect(self._dismiss_error)
        actions_layout.addWidget(self.dismiss_button)
        actions_layout.addStretch(1)
        self.hero_actions.hide()
        hero_layout.addSpacing(2)
        hero_layout.addWidget(self.hero_actions)

        columns.addWidget(self.hero, 11)

        # -------------------------------------------------------- right column
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(14)
        columns.addLayout(right, 9)

        # Active server card
        active_card = Card("Card", self)
        active_layout = QVBoxLayout(active_card)
        active_layout.setContentsMargins(18, 15, 18, 15)
        active_layout.setSpacing(10)
        active_top = QHBoxLayout()
        active_top.setContentsMargins(0, 0, 0, 0)
        active_top.addWidget(label("ACTIVE SERVER", "CardEyebrow"))
        active_top.addStretch(1)
        self.change_button = ActionButton("Change", "TextButton", height=26)
        self.change_button.clicked.connect(lambda: self.navigate_requested.emit("servers"))
        active_top.addWidget(self.change_button)
        active_layout.addLayout(active_top)
        self._server_body = QVBoxLayout()
        self._server_body.setContentsMargins(0, 0, 0, 0)
        self._server_body.setSpacing(7)
        active_layout.addLayout(self._server_body, 1)
        right.addWidget(active_card, 10)

        # Local proxies card
        proxy_card = Card("Card", self)
        proxy_layout = QVBoxLayout(proxy_card)
        proxy_layout.setContentsMargins(18, 15, 18, 15)
        proxy_layout.setSpacing(6)
        proxy_top = QHBoxLayout()
        proxy_top.setContentsMargins(0, 0, 0, 0)
        proxy_top.addWidget(label("LOCAL PROXIES", "CardEyebrow"))
        proxy_top.addStretch(1)
        self.ports_check_button = IconButton("refresh", "Check local proxy ports", size=28, icon_size=14, icon_role="secondary", parent=proxy_card)
        self.ports_check_button.clicked.connect(self.proxy_health.check_now)
        proxy_top.addWidget(self.ports_check_button)
        proxy_layout.addLayout(proxy_top)
        self._proxy_body = QVBoxLayout()
        self._proxy_body.setContentsMargins(0, 0, 0, 0)
        self._proxy_body.setSpacing(2)
        proxy_layout.addLayout(self._proxy_body)
        self._proxy_footer = label("Not checked yet", "Hint")
        proxy_layout.addSpacing(2)
        proxy_layout.addWidget(self._proxy_footer)
        proxy_layout.addStretch(1)
        right.addWidget(proxy_card, 8)

        # System network card
        network_card = Card("Card", self)
        network_layout = QVBoxLayout(network_card)
        network_layout.setContentsMargins(18, 15, 18, 15)
        network_layout.setSpacing(6)
        net_top = QHBoxLayout()
        net_top.setContentsMargins(0, 0, 0, 0)
        net_top.setSpacing(7)
        net_top.addWidget(label("SYSTEM NETWORK", "CardEyebrow"))
        net_top.addWidget(Pill("SYSTEM-WIDE", "neutral", height=20, parent=network_card))
        net_top.addStretch(1)
        details_button = ActionButton("Details", "TextButton", height=26)
        details_button.clicked.connect(lambda: self.navigate_requested.emit("traffic"))
        net_top.addWidget(details_button)
        network_layout.addLayout(net_top)

        stats_row = QHBoxLayout()
        stats_row.setContentsMargins(0, 2, 0, 0)
        stats_row.setSpacing(12)
        self.down_rate = label("0 B/s", "ValueL")
        self.up_rate = label("0 B/s", "ValueL")
        self.down_total = label("Session 0 B", "Hint")
        self.up_total = label("Session 0 B", "Hint")
        for icon_name, role, caption, rate_label, total_label in (
            ("download", "accent", "Download", self.down_rate, self.down_total),
            ("upload", "success", "Upload", self.up_rate, self.up_total),
        ):
            block = QVBoxLayout()
            block.setContentsMargins(0, 0, 0, 0)
            block.setSpacing(2)
            caption_row = QHBoxLayout()
            caption_row.setContentsMargins(0, 0, 0, 0)
            caption_row.setSpacing(6)
            caption_row.addWidget(IconWidget(icon_name, role, 14))
            caption_row.addWidget(label(caption, "Small"))
            caption_row.addStretch(1)
            block.addLayout(caption_row)
            block.addWidget(rate_label)
            block.addWidget(total_label)
            stats_row.addLayout(block, 1)
        network_layout.addLayout(stats_row)
        self.sparkline = Sparkline(self, height=36)
        network_layout.addWidget(self.sparkline)
        iface_row = QHBoxLayout()
        iface_row.setContentsMargins(0, 0, 0, 0)
        iface_row.setSpacing(6)
        iface_row.addWidget(IconWidget("globe", "muted", 12))
        self.iface_label = label("Waiting for interface…", "Hint")
        self.iface_label.setToolTip("Measured by Linux on the default-route interface. Includes all system traffic, not only proxied flows.")
        iface_row.addWidget(self.iface_label, 1)
        network_layout.addLayout(iface_row)
        network_layout.addStretch(1)
        right.addWidget(network_card, 9)

        self.body.addLayout(columns)
        self.body.addStretch(1)

        self.controller.state_changed.connect(self._update_ui)
        self.proxy_health.changed.connect(self._update_proxy_card)
        self.network_stats.updated.connect(self._on_network)
        self._update_ui()
        self._update_server_card()
        self._update_proxy_card()
        self._on_network(self.network_stats.snapshot)

    # -------------------------------------------------------------- lifecycle
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._update_ui()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._connected_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------ state
    def _on_power_clicked(self) -> None:
        if self.controller.running:
            self.controller.disconnect()
        else:
            self.controller.connect()

    def _dismiss_error(self) -> None:
        self.controller.dismiss_operation_error()

    def _on_refresh(self) -> None:
        self.controller.refresh_now(manual=True, on_done=self._refresh_done)

    def _refresh_done(self, ok: bool, message: str) -> None:
        if ok:
            self.toast_requested.emit(message or "Refreshed from v2rayA.", "success")
        elif message:
            self.toast_requested.emit(message, "error")
        self._update_ui()

    def _update_duration(self) -> None:
        if not self.controller.running or self.controller.network_paused:
            return
        self.duration_label.setText(f"Observed for {format_duration(self.controller.connected_duration_seconds())}")

    def _update_ui(self) -> None:
        c = self.controller
        online = c.backend_state == "online"
        host = display_host(c.backend_url)
        proxy_selected = c.proxy_selected
        has_selection = bool(proxy_selected)
        name = proxy_selected[0].display_name if proxy_selected else "your server"

        # Status pill
        if c.backend_state == "checking":
            pill_text, pill_tone = "Checking", "accent"
        elif c.backend_state == "incompatible":
            pill_text, pill_tone = "Backend error", "error"
        elif c.backend_state == "offline":
            pill_text, pill_tone = ("Reconnecting", "warning") if c.running else ("Backend offline", "warning")
        else:
            state = c.connection_state
            mapping = {
                "connected": ("Connected", "success"),
                "connecting": ("Connecting", "accent"),
                "disconnecting": ("Disconnecting", "accent"),
                "reconnecting": ("Reconnecting", "warning"),
                "error": ("Error", "error"),
                "disconnected": ("Disconnected", "neutral"),
            }
            pill_text, pill_tone = mapping.get(state, ("Disconnected", "neutral"))
        self.status_pill.set(pill_text, pill_tone, dot=True)
        self.hero.set_tone(pill_tone if pill_tone in {"success", "accent", "warning", "error"} else "accent")

        # Power button
        if c.busy_action == "connect":
            p_state, p_label, p_enabled = "connecting", "Connecting…", False
        elif c.busy_action == "select" and c.running:
            p_state, p_label, p_enabled = "connecting", "Switching…", False
        elif c.busy_action == "disconnect":
            p_state, p_label, p_enabled = "connecting", "Disconnecting…", False
        elif c.backend_state == "checking":
            p_state, p_label, p_enabled = "connecting", "Checking…", False
        elif c.backend_state != "online":
            if c.running:
                p_state, p_label, p_enabled = "reconnecting", "Reconnecting…", False
            else:
                p_state, p_label, p_enabled = "offline", "Offline", False
        elif (c.operation_error and not c.running) or c.connection_state == "error":
            p_state, p_label, p_enabled = "error", "Try again", c.can_connect
        elif c.running:
            if c.network_paused:
                p_state, p_label, p_enabled = "reconnecting", "Disconnect", c.can_disconnect
            else:
                p_state, p_label, p_enabled = "connected", "Disconnect", c.can_disconnect
        else:
            p_state, p_label, p_enabled = "disconnected", "Connect", c.can_connect
        self.power_button.set_state(p_state, p_label, p_enabled)
        self.power_button.setAccessibleDescription(self._accessible_description(p_label, pill_text))
        self.power_button.setToolTip(self._power_tooltip(p_label, p_state))

        # Headline, subtitle, action links, duration
        show_duration = False
        show_browse = False
        show_dismiss = False
        if c.backend_state == "checking":
            headline = "Checking the backend…"
            sub = f"Looking for v2rayA at {host}."
        elif c.backend_state == "incompatible":
            headline = "Backend unavailable"
            sub = c.backend_error or f"That address didn't answer like v2rayA."
        elif c.backend_state == "offline":
            if c.running:
                headline = "Reconnecting…"
                sub = c.backend_error or f"Lost contact with v2rayA at {host}. Retrying automatically."
            else:
                headline = "Backend unavailable"
                sub = c.backend_error or f"Can't reach v2rayA at {host}. Retrying automatically."
        elif c.busy_action == "connect":
            headline = "Building your tunnel…"
            sub = f"v2rayA is starting the core with {name}."
        elif c.busy_action == "select" and c.running:
            headline = "Switching routes…"
            sub = "v2rayA is applying your new selection and restarting the tunnel."
        elif c.busy_action == "disconnect":
            headline = "Closing the tunnel…"
            sub = "v2rayA is stopping the core."
        elif c.running and c.network_paused:
            headline = "Waiting for the network…"
            sub = "v2rayA paused the tunnel until connectivity returns. You can still disconnect."
            show_duration = False
        elif c.running:
            headline = "You're protected"
            if len(proxy_selected) > 1:
                sub = f"Traffic is balanced across {len(proxy_selected)} selected nodes."
            elif has_selection:
                sub = f"Traffic is routed through {name}."
            else:
                sub = "v2rayA reports the core is running."
            show_duration = True
        elif c.operation_error and not c.running:
            headline = "That didn't work"
            sub = c.operation_error
            show_dismiss = True
            show_browse = not has_selection
        elif not has_selection:
            headline = "Ready when you are"
            sub = "Choose a server from your configurations to get started."
            show_browse = True
        else:
            headline = "Ready when you are"
            sub = f"Connect to {name} whenever you're ready."
        self.hero_headline.setText(headline)
        self.hero_sub.setText(sub)
        self.duration_row.setVisible(show_duration)
        if show_duration:
            self._update_duration()
            if c.running and not c.network_paused:
                self._connected_timer.start()
            else:
                self._connected_timer.stop()
        else:
            self._connected_timer.stop()
        self.browse_button.setVisible(show_browse)
        self.dismiss_button.setVisible(show_dismiss)
        self.hero_actions.setVisible(show_browse or show_dismiss)
        self.browse_button.setEnabled(online and not c.busy_action)

        # Header action
        self.refresh_button.setEnabled(not c.manual_refreshing and not c.mutation_in_flight)
        self.refresh_button.setText("Refreshing…" if c.manual_refreshing else "Refresh")

        self._update_server_card()
        self._update_proxy_card()

    def _accessible_description(self, label_text: str, pill: str) -> str:
        return f"{pill}. {label_text}."

    def _power_tooltip(self, label_text: str, state: str) -> str:
        if state == "offline":
            return "v2rayA is unreachable. This client will reconnect automatically."
        if state == "reconnecting":
            return "Waiting for the connection to become healthy again."
        if label_text == "Disconnect":
            return "Disconnect the tunnel. The v2rayA service keeps running."
        if label_text == "Try again":
            return "Try connecting again."
        if label_text == "Connect":
            return "Connect using the selected server."
        return ""

    # ------------------------------------------------------------ server card
    def _update_server_card(self) -> None:
        c = self.controller
        selected = c.proxy_selected
        primary = selected[0] if selected else None
        if primary is not None:
            sig = (
                primary.which.key(),
                primary.display_name,
                primary.address,
                primary.net,
                primary.ping_latency,
                primary.source,
                len(selected),
                c.running,
                c.network_paused,
                c.backend_state,
            )
        else:
            other = bool(c.touch.selections())
            sig = (None, other, c.backend_state)
        if sig == self._server_sig:
            return
        self._server_sig = sig
        _clear_layout(self._server_body)
        self.change_button.setVisible(primary is not None)
        if primary is None:
            box = QWidget()
            box_layout = QHBoxLayout(box)
            box_layout.setContentsMargins(0, 6, 0, 0)
            box_layout.setSpacing(12)
            box_layout.addWidget(IconBadge("servers", "accent", size=46, icon_size=22, parent=box), 0, Qt.AlignmentFlag.AlignTop)
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(4)
            text_col.addWidget(label("No server selected", "ValueM", wrap=True))
            extra = ""
            if c.touch.selections():
                extra = " Selections in other proxy groups are left untouched by this client."
            text_col.addWidget(
                label("Pick a node from your configurations. Selecting one sets the default proxy group." + extra, "Small", wrap=True)
            )
            box_layout.addLayout(text_col, 1)
            self._server_body.addWidget(box)
            row = QHBoxLayout()
            row.setContentsMargins(0, 4, 0, 0)
            choose = ActionButton("Choose a server", "SecondaryButton", icon_name="arrow-right", height=34)
            choose.clicked.connect(lambda: self.navigate_requested.emit("servers"))
            row.addWidget(choose)
            row.addStretch(1)
            self._server_body.addLayout(row)
            return

        box = QWidget()
        box_layout = QHBoxLayout(box)
        box_layout.setContentsMargins(0, 4, 0, 0)
        box_layout.setSpacing(12)
        box_layout.addWidget(IconBadge("globe", "accent", size=46, icon_size=22, parent=box), 0, Qt.AlignmentFlag.AlignTop)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        name_label = label(primary.display_name, "ValueM", wrap=True)
        address_label = label(primary.address or "Address unavailable", "MonoSecondary", wrap=True)
        text_col.addWidget(name_label)
        text_col.addWidget(address_label)

        badges_row = QHBoxLayout()
        badges_row.setContentsMargins(0, 3, 0, 0)
        badges_row.setSpacing(6)
        badges_row.addWidget(Pill(primary.protocol_label, "accent", height=22))
        if primary.ping_latency:
            latency = primary.ping_latency
            lp = latency.lower()
            tone = "success" if ("ms" in lp and not any(x in lp for x in ("timeout", "error", "failed"))) else "warning"
            badges_row.addWidget(Pill(latency, tone, height=22))
        if len(selected) > 1:
            badges_row.addWidget(Pill(f"{len(selected)} in group", "neutral", height=22))
        if c.running and not c.network_paused:
            badges_row.addWidget(Pill("In use", "success", height=22, dot=True))
        else:
            badges_row.addWidget(Pill("Selected", "neutral", height=22, dot=True))
        badges_row.addStretch(1)
        text_col.addLayout(badges_row)

        source_row = QHBoxLayout()
        source_row.setContentsMargins(0, 2, 0, 0)
        source_row.setSpacing(6)
        source_row.addWidget(IconWidget("servers", "muted", 13))
        source_label = label(primary.source, "Small")
        source_label.setToolTip("The configuration this node comes from.")
        source_row.addWidget(source_label, 1)
        text_col.addLayout(source_row)
        box_layout.addLayout(text_col, 1)
        self._server_body.addWidget(box)
        if len(selected) > 1:
            more = "Also selected: " + ", ".join(sel.display_name for sel in selected[1:])
            note = label(more, "Hint", wrap=True)
            note.setToolTip("The default 'proxy' group contains more than one node; v2rayA load-balances across them.")
            self._server_body.addWidget(note)

    # ------------------------------------------------------------- proxy card
    def _update_proxy_card(self) -> None:
        health = self.proxy_health
        c = self.controller
        online = c.backend_state == "online"
        endpoints = {ep.key: ep for ep in health.endpoints}
        checking = health.checking
        sig = (
            checking,
            tuple(sorted((k, ep.address, ep.is_default) for k, ep in endpoints.items())),
            tuple((k, health.status_for(k)) for k in ("socks5", "http")),
            health.last_checked,
            c.ports_loaded,
            c.backend_state,
        )
        if sig == self._proxy_sig:
            return
        self._proxy_sig = sig
        _clear_layout(self._proxy_body)
        for key, title in _MAIN_PROXY_KEYS:
            ep = endpoints.get(key)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 1, 0, 1)
            row_layout.setSpacing(8)
            status = health.status_for(key) if ep is not None else None
            if not online:
                dot_role, tip = "muted", "Backend offline"
            elif ep is None:
                dot_role, tip = "muted", "Not configured in v2rayA"
            elif checking:
                dot_role, tip = "accent", "Checking TCP reachability…"
            elif status is True:
                dot_role, tip = "success", "Accepting TCP connections"
            elif status is False:
                dot_role, tip = "error", "Not accepting connections"
            else:
                dot_role, tip = "muted", "Not checked yet"
            dot = Dot(dot_role, 7, row)
            dot.setToolTip(tip)
            row_layout.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            row_layout.addWidget(label(title, "Small"))
            row_layout.addStretch(1)
            if ep is not None:
                addr = label(ep.address, "Mono")
                if ep.is_default:
                    addr.setToolTip("Default v2rayA port; the backend hasn't reported its live ports yet.")
                row_layout.addWidget(addr)
                copy_btn = IconButton("copy", f"Copy {title} address", size=26, icon_size=14, icon_role="secondary", parent=row)
                copy_btn.clicked.connect(lambda _checked=False, a=ep.address: self._copy(a))
                row_layout.addWidget(copy_btn)
            else:
                row_layout.addWidget(label("Not configured", "Hint"))
            self._proxy_body.addWidget(row)
        if checking:
            footer = "Checking TCP reachability…"
        elif health.last_checked is not None:
            footer = f"TCP checked at {health.last_checked.strftime('%H:%M')}"
        else:
            footer = "Not checked yet"
        if not c.ports_loaded:
            footer += " · defaults"
        self._proxy_footer.setText(footer)
        self.ports_check_button.setEnabled(online and not checking)
        self.ports_check_button.setToolTip("Checking…" if checking else "Check local proxy ports")

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.toast_requested.emit(f"Copied {text}", "info")

    # ------------------------------------------------------------ network card
    def _on_network(self, snapshot: NetworkSnapshot) -> None:
        if not snapshot.available:
            self.down_rate.setText("—")
            self.up_rate.setText("—")
            self.down_total.setText("System I/O unavailable")
            self.up_total.setText("")
            self.iface_label.setText(snapshot.error or "Network statistics unavailable")
            self.sparkline.set_samples(())
            return
        self.down_rate.setText(format_rate(snapshot.rx_rate))
        self.up_rate.setText(format_rate(snapshot.tx_rate))
        self.down_total.setText(f"Session {format_bytes(snapshot.rx_total)}")
        self.up_total.setText(f"Session {format_bytes(snapshot.tx_total)}")
        self.iface_label.setText(f"{snapshot.interface} · default route")
        self.sparkline.set_samples(snapshot.samples)
