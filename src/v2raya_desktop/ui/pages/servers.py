"""Server and subscription management."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...backend.models import SERVER, SUBSCRIPTION, SUBSCRIPTION_SERVER, PROXY_OUTBOUND, ServerInfo, SubscriptionInfo, Which
from ...services.controller import BackendController
from ...services.latency import HTTP, HTTP_HIGH_MS, PING, PING_HIGH_MS, LatencyResult, node_key_for_server, server_which
from ...utils.formatting import format_compact_timestamp
from ..components import (
    ActionButton,
    Card,
    IconBadge,
    IconButton,
    Pill,
    label,
)
from ..dialogs import (
    AddConfigurationDialog,
    ConfirmDialog,
    DeleteConfigurationDialog,
    UpdateSubscriptionDialog,
)
from ..theme import current_theme, qcolor, theme_manager
from .common import EmptyState, PageHeader, ScrollPage


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class SelectMark(QWidget):
    def __init__(self, active: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active = active
        self.setFixedSize(22, 22)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        theme_manager().changed.connect(self.update)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(2.0, 2.0, 18.0, 18.0)
        if self._active:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawEllipse(rect)
            pen = QPen(QColor(t.on_accent if t.dark else "#FFFFFF"), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath()
            path.moveTo(6.8, 11.2)
            path.lineTo(9.8, 14.1)
            path.lineTo(15.2, 8.6)
            p.drawPath(path)
        else:
            p.setPen(QPen(qcolor(t.border_strong), 1.4))
            p.setBrush(qcolor(t.card, 0.4))
            p.drawEllipse(rect)
        p.end()


_LATENCY_ERROR_TEXT = {
    "timeout": "Timeout",
    "unsupported": "Unsupported",
    "bad_response": "Bad response",
    "invalid": "Invalid response",
    "not_stable": "Not stable",
    "system_error": "System error",
    "dns": "DNS failed",
    "busy": "v2rayA busy",
    "no_result": "No result",
    "failed": "Failed",
}


def _latency_parts(result: LatencyResult | None, method: str) -> tuple[str, str, str, bool]:
    """Return (label, tone, tooltip, loading) for a latency result."""
    res = result or LatencyResult()
    if res.state == "queued":
        return "Queued", "accent", "Waiting in the testing queue.", True
    if res.state == "testing":
        return "Testing…", "accent", "v2rayA is testing this node.", True
    if res.state == "success" and res.ms is not None:
        high = PING_HIGH_MS if method == PING else HTTP_HIGH_MS
        tone = "warning" if res.ms >= high else "success"
        return f"{res.ms} ms", tone, f"Measured by v2rayA: {res.ms} ms ({'high' if res.ms >= high else 'normal'} latency).", False
    if res.state == "error":
        label = _LATENCY_ERROR_TEXT.get(res.error, "Failed")
        detail = res.detail.strip()
        if res.error == "no_result":
            detail = "v2rayA returned no result for this node."
        return label, "error", detail or "The test did not return a result.", False
    return "Not tested", "neutral", "Run a test to measure this node.", False


class ServerRow(QFrame):
    use_requested = pyqtSignal(object)
    delete_requested = pyqtSignal(object)
    ping_requested = pyqtSignal(object)
    http_requested = pyqtSignal(object)

    def __init__(
        self,
        server: ServerInfo,
        *,
        active: bool,
        can_select: bool,
        can_delete: bool,
        standalone: bool,
        ping_result: LatencyResult | None = None,
        http_result: LatencyResult | None = None,
        can_test: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.server = server
        self._active = active
        self._can_test = bool(can_test)
        self._can_select = bool(can_select)
        self._can_delete = bool(can_delete)
        self._clickable = can_select and not active
        self.ping_result = ping_result or LatencyResult()
        self.http_result = http_result or LatencyResult()
        self.saved_pill: Pill | None = None
        self._saved_ping = ""
        self.setObjectName("ServerRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setProperty("active", "true" if active else "false")
        self.setMinimumHeight(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(server.display_name)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 10, 12, 10)
        layout.setSpacing(10)
        layout.addWidget(SelectMark(active, self), 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(IconBadge("globe" if server.net else "server", "accent" if active else "neutral", size=38, icon_size=18, parent=self), 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        name = label(server.display_name, "ValueM", wrap=True)
        address = label(server.address or "Address unavailable", "MonoSecondary", wrap=True)
        text_col.addWidget(name)
        text_col.addWidget(address)
        self.badge_row = QHBoxLayout()
        self.badge_row.setContentsMargins(0, 3, 0, 0)
        self.badge_row.setSpacing(6)
        self.badge_row.addWidget(Pill(server.protocol_label, "accent", height=20))
        if active:
            self.badge_row.addWidget(Pill("Selected", "accent", height=20, dot=True))
        self.badge_row.addStretch(1)
        text_col.addLayout(self.badge_row)

        # Independent real backend test results, plus their run controls.
        latency_row = QHBoxLayout()
        latency_row.setContentsMargins(0, 4, 0, 0)
        latency_row.setSpacing(7)
        self.ping_pill = Pill("Ping: Not tested", "neutral", dot=True, height=22)
        self.http_pill = Pill("HTTP: Not tested", "neutral", dot=True, height=22)
        latency_row.addWidget(self.ping_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        latency_row.addWidget(self.http_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        latency_row.addStretch(1)
        text_col.addLayout(latency_row)

        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 3, 0, 0)
        button_row.setSpacing(6)
        self.ping_button = ActionButton("Ping test", "GhostButton", icon_name="activity", height=28)
        self.http_button = ActionButton("HTTP test", "GhostButton", icon_name="globe", height=28)
        self.ping_button.setAccessibleName(f"Test Ping for {server.display_name}")
        self.http_button.setAccessibleName(f"Test HTTP latency for {server.display_name}")
        self.ping_button.clicked.connect(lambda: self.ping_requested.emit(server))
        self.http_button.clicked.connect(lambda: self.http_requested.emit(server))
        button_row.addWidget(self.ping_button, 0, Qt.AlignmentFlag.AlignVCenter)
        button_row.addWidget(self.http_button, 0, Qt.AlignmentFlag.AlignVCenter)
        button_row.addStretch(1)
        text_col.addLayout(button_row)
        layout.addLayout(text_col, 1)

        self.use_button = ActionButton("Selected" if active else "Use", "SecondaryButton", icon_name="check" if active else None, height=34)
        self.use_button.clicked.connect(lambda: self.use_requested.emit(server))
        layout.addWidget(self.use_button, 0, Qt.AlignmentFlag.AlignVCenter)
        if standalone:
            self.delete_button = IconButton("trash", "Remove server", variant="IconButtonDanger", size=32, icon_size=16, parent=self)
            self.delete_button.clicked.connect(lambda: self.delete_requested.emit(server))
            layout.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            self.delete_button = None

        self.set_saved_ping(server.ping_latency)
        # Apply the initial latency/action state without creating any widgets.
        self.update_latency_state(
            self.ping_result,
            self.http_result,
            can_test=self._can_test,
            can_select=self._can_select,
            can_delete=self._can_delete,
        )

    # --------------------------------------------------------- in-place updates
    def set_saved_ping(self, value: str) -> None:
        """Update the “Saved ping” badge in place (no row rebuild)."""
        value = str(value or "").strip()
        if value == self._saved_ping:
            return
        self._saved_ping = value
        if value:
            if self.saved_pill is None:
                self.saved_pill = Pill(f"Saved ping {value}", "neutral", height=20, parent=self)
                self.saved_pill.setToolTip(
                    "Latency value stored by v2rayA from an earlier test. It is not updated by the Ping/HTTP tests below until a test finishes."
                )
                # protocol pill is first; keep the saved badge next to it.
                self.badge_row.insertWidget(1, self.saved_pill)
            else:
                self.saved_pill.set(f"Saved ping {value}")
            self.saved_pill.show()
        elif self.saved_pill is not None:
            self.saved_pill.hide()
            self.saved_pill.setParent(None)
            self.saved_pill.deleteLater()
            self.saved_pill = None

    def update_latency_state(
        self,
        ping_result: LatencyResult | None,
        http_result: LatencyResult | None,
        *,
        can_test: bool,
        can_select: bool,
        can_delete: bool,
    ) -> None:
        """Update results and action buttons in place while preserving widget identity/focus."""
        self.ping_result = ping_result or LatencyResult()
        self.http_result = http_result or LatencyResult()
        self._can_test = bool(can_test)
        self._can_select = bool(can_select)
        self._can_delete = bool(can_delete)
        self._clickable = bool(can_select and not self._active)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._clickable else Qt.CursorShape.ArrowCursor)
        self.setToolTip("Click to use this server" if self._clickable else "")
        self._apply_latency_widgets()
        self.use_button.setEnabled(bool(can_select and not self._active))
        if self.delete_button is not None:
            self.delete_button.setEnabled(bool(can_delete))

    def _apply_latency_widgets(self) -> None:
        ping_text, ping_tone, ping_tip, ping_loading = _latency_parts(self.ping_result, PING)
        http_text, http_tone, http_tip, http_loading = _latency_parts(self.http_result, HTTP)
        self.ping_pill.set(f"Ping: {ping_text}", ping_tone, dot=True)
        self.ping_pill.setToolTip(ping_tip)
        self.ping_pill.setAccessibleName(f"Ping result for {self.server.display_name}: {ping_text}")
        self.http_pill.set(f"HTTP: {http_text}", http_tone, dot=True)
        self.http_pill.setToolTip(http_tip)
        self.http_pill.setAccessibleName(f"HTTP result for {self.server.display_name}: {http_text}")

        ping_label = "Queued…" if self.ping_result.state == "queued" else "Testing…" if ping_loading else "Ping test"
        http_label = "Queued…" if self.http_result.state == "queued" else "Testing…" if http_loading else "HTTP test"
        self.ping_button.setText(ping_label)
        self.http_button.setText(http_label)
        self.ping_button.setEnabled(bool(self._can_test and not ping_loading))
        self.http_button.setEnabled(bool(self._can_test and not http_loading))
        if not self._can_test and not ping_loading:
            self.ping_button.setToolTip("Latency tests need a signed-in online v2rayA with no other operation running.")
        elif ping_loading:
            self.ping_button.setToolTip("A Ping test for this node is already queued or running.")
        else:
            self.ping_button.setToolTip(f"Run v2rayA's Ping test for {self.server.display_name}.")
        if not self._can_test and not http_loading:
            self.http_button.setToolTip("Latency tests need a signed-in online v2rayA with no other operation running.")
        elif http_loading:
            self.http_button.setToolTip("An HTTP test for this node is already queued or running.")
        else:
            self.http_button.setToolTip(f"Run v2rayA's HTTP latency test for {self.server.display_name}.")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._clickable and self.rect().contains(event.position().toPoint()):
            self.use_requested.emit(self.server)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ServersPage(ScrollPage):
    toast_requested = pyqtSignal(str, str)

    def __init__(self, controller: BackendController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._query = ""
        self._sig = None
        self._list_built = False
        self._row_widgets: list[ServerRow] = []
        self._subscription_action_buttons: list[QWidget] = []

        self.refresh_button = ActionButton("Refresh", "SecondaryButton", icon_name="refresh", height=36)
        self.refresh_button.clicked.connect(self._refresh)
        self.add_button = ActionButton("Add configuration", "PrimaryButton", icon_name="plus", height=36)
        self.add_button.clicked.connect(self._add_configuration)
        header = PageHeader(
            "Servers",
            "Choose the node that carries your traffic.",
            [self.refresh_button, self.add_button],
        )
        self.body.addWidget(header)
        self.body.addSpacing(18)

        # Current selection summary
        self.summary = Card("SelectedBanner", self)
        summary_layout = QHBoxLayout(self.summary)
        summary_layout.setContentsMargins(16, 12, 16, 12)
        summary_layout.setSpacing(12)
        self.summary_badge = IconBadge("servers", "accent", size=38, icon_size=18, parent=self.summary)
        summary_layout.addWidget(self.summary_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        summary_text = QVBoxLayout()
        summary_text.setContentsMargins(0, 0, 0, 0)
        summary_text.setSpacing(2)
        summary_text.addWidget(label("CURRENT SELECTION", "CardEyebrow"))
        self.summary_title = label("No server selected", "ValueM", wrap=True)
        self.summary_sub = label("Pick a node below to set the default proxy group.", "Small", wrap=True)
        summary_text.addWidget(self.summary_title)
        summary_text.addWidget(self.summary_sub)
        summary_layout.addLayout(summary_text, 1)
        self.summary_pill = Pill("None", "neutral", dot=True, height=24, parent=self.summary)
        summary_layout.addWidget(self.summary_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        self.body.addWidget(self.summary)
        self.body.addSpacing(14)

        # Search toolbar
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(12)
        from ..components import IconLineEdit

        self.search_field = IconLineEdit("Search by name, address, or protocol", icon_name="search", height=40)
        self.search_field.line_edit.setClearButtonEnabled(True)
        self.search_field.line_edit.textChanged.connect(self._on_search)
        toolbar.addWidget(self.search_field, 1)
        self.count_label = label("", "Hint")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        toolbar.addWidget(self.count_label, 0)
        self.body.addLayout(toolbar)
        self.body.addSpacing(10)
        self.body.addLayout(self._build_latency_bar())
        self.body.addSpacing(4)
        self.latency_note = label(
            "Latency tests use v2rayA's own Ping and HTTP operations — the app never measures latency itself. "
            "Ping can briefly pause transparent proxying; HTTP tests may briefly restart a test core, so an active tunnel can blip.",
            "Hint",
            wrap=True,
        )
        self.body.addWidget(self.latency_note)
        self.body.addSpacing(2)
        # Inline safety notice.  It is updated in place and never opens a window:
        # v2rayA's own tests may briefly affect a live tunnel, so the user is told
        # before clicking a test button rather than through a modal dialog.
        self.latency_live_note = label("", "Hint", wrap=True)
        self.latency_live_note.setAccessibleName("Latency test connection notice")
        self.body.addWidget(self.latency_live_note)
        self.body.addSpacing(14)

        # Dynamic list
        self._list_host = QWidget(self.content)
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(0)
        self.body.addWidget(self._list_host)
        self.scope_note = label(
            "Selecting a node sets v2rayA's default “proxy” group. Routing rules and other proxy groups are left untouched.",
            "Hint",
            wrap=True,
        )
        self.body.addSpacing(14)
        self.body.addWidget(self.scope_note)
        self.body.addStretch(1)

        self.controller.state_changed.connect(self._on_controller_changed)
        self._refresh_ui()

    # ----------------------------------------------------------------- controller
    def _on_controller_changed(self) -> None:
        self._refresh_ui()

    def _data_sig(self):
        c = self.controller
        t = c.touch
        # Latency progress/results, saved-latency badges, batch state and a
        # manual refresh are deliberately NOT part of the rebuild signature.
        # They update their existing widgets in place, so a Ping/HTTP test or a
        # refresh never destroys/recreates the server rows or steals focus.
        # The *non-latency* busy state still rebuilds rows when e.g. Use/Delete
        # is in progress; latency itself is represented as "no blocking busy"
        # so entering/leaving a test does not rebuild the list.
        busy_key = c.busy_action if c.busy_action not in (None, "latency") else None
        return (
            self._query,
            c.backend_state,
            busy_key,
            c.running,
            c.network_paused,
            tuple((w.key()) for w in t.connected),
            tuple((s.id, s.name, s.address, s.net) for s in t.servers),
            tuple(
                (
                    sub.id,
                    sub.remarks,
                    sub.host,
                    sub.status,
                    sub.info,
                    tuple((s.id, s.name, s.address, s.net) for s in sub.servers),
                )
                for sub in t.subscriptions
            ),
        )

    def _refresh_ui(self) -> None:
        c = self.controller
        online = c.backend_state == "online"
        busy = c.busy_action is not None
        self._update_summary()
        self.refresh_button.setEnabled(not busy and not c.manual_refreshing)
        self.refresh_button.setText("Refreshing…" if c.manual_refreshing else "Refresh")
        self.add_button.setEnabled(online and not busy)
        self.add_button.setToolTip("Add a share link or subscription" if online else "v2rayA is currently unavailable")
        self._sync_latency_controls()
        sig = self._data_sig()
        if sig != self._sig:
            self._sig = sig
            self._rebuild_list()
        # Always update results/actions in place afterwards.  This is cheap and
        # preserves widget identity, focus, scroll position, and the open page.
        self._update_rows_in_place()

    def _update_summary(self) -> None:
        c = self.controller
        selected = c.proxy_selected
        online = c.backend_state == "online"
        if selected:
            primary = selected[0]
            if len(selected) > 1:
                self.summary_title.setText(f"{primary.display_name}  +{len(selected) - 1} more")
                self.summary_sub.setText(f"{primary.source} · load-balanced group of {len(selected)} nodes")
            else:
                self.summary_title.setText(primary.display_name)
                self.summary_sub.setText(f"{primary.address}  ·  {primary.source}")
            if c.running and c.network_paused:
                self.summary_pill.set("Reconnecting", "warning", dot=True)
                self.summary_badge.set_icon("shield", "warning")
            elif c.running:
                self.summary_pill.set("In use", "success", dot=True)
                self.summary_badge.set_icon("shield-check", "success")
            elif c.operation_error and not online:
                self.summary_pill.set("Offline", "warning", dot=True)
                self.summary_badge.set_icon("shield", "warning")
            else:
                self.summary_pill.set("Selected", "accent", dot=True)
                self.summary_badge.set_icon("shield-check", "accent")
        else:
            self.summary_title.setText("No server selected")
            self.summary_sub.setText("Pick a node below to set the default proxy group.")
            self.summary_pill.set("None", "neutral", dot=True)
            self.summary_badge.set_icon("servers", "accent")

    def _on_search(self, text: str) -> None:
        self._query = (text or "").strip().lower()
        sig = self._data_sig()
        if sig != self._sig:
            self._sig = sig
            self._rebuild_list()
            self._update_rows_in_place()

    # --------------------------------------------------------------------- rows
    def _filtered(self):
        c = self.controller
        t = c.touch
        q = self._query

        def matches(server: ServerInfo) -> bool:
            if not q:
                return True
            haystack = " ".join((server.name, server.address, server.net, server.protocol_label)).lower()
            return q in haystack

        manual: list[ServerInfo] = []
        for s in t.servers:
            if matches(s):
                manual.append(s)

        subscriptions: list[tuple[SubscriptionInfo, list[ServerInfo], bool]] = []
        for sub in t.subscriptions:
            name_match = bool(q) and any(q in part.lower() for part in (sub.remarks, sub.label, sub.host, sub.address))
            if not q:
                chosen = list(sub.servers)
                include = True
            elif name_match:
                chosen = list(sub.servers)
                include = True
            else:
                chosen = [s for s in sub.servers if matches(s)]
                include = bool(chosen)
            if include:
                subscriptions.append((sub, chosen, name_match))
        return manual, subscriptions

    def _rebuild_list(self) -> None:
        _clear_layout(self._list_layout)
        self._row_widgets = []
        self._subscription_action_buttons = []
        c = self.controller
        t = c.touch
        online = c.backend_state == "online"
        busy = c.busy_action is not None
        total_nodes = t.server_count
        manual, subscriptions = self._filtered()
        shown_nodes = len(manual) + sum(len(nodes) for _sub, nodes, _nm in subscriptions)
        lat = c.latency_tester
        batch_running = any(lat.batch_active.values())
        can_test = bool(online and c.is_authenticated and c.busy_action in (None, "latency") and not batch_running)

        if self._query:
            self.count_label.setText(f"{shown_nodes} of {total_nodes} node{'s' if total_nodes != 1 else ''}")
        else:
            parts = []
            if t.servers:
                parts.append(f"{len(t.servers)} manual")
            if t.subscriptions:
                parts.append(f"{len(t.subscriptions)} subscription{'s' if len(t.subscriptions) != 1 else ''}")
            self.count_label.setText(" · ".join(parts) if parts else "Nothing imported yet")

        if total_nodes == 0 and not t.subscriptions:
            self._show_empty(
                "servers",
                "No configurations yet",
                "Import a server share link or a subscription URL. v2rayA supports VMess, VLESS, Shadowsocks, Trojan, TUIC and more.",
                "Add configuration" if online else "Retry connection",
                "plus" if online else "refresh",
                self._add_configuration if online else self.controller.retry_backend,
            )
            self.scope_note.hide()
            return
        if self._query and shown_nodes == 0:
            self._show_empty(
                "search",
                "Nothing matches",
                f"No servers match “{self._query}”. Try a different name, address, or protocol.",
                "Clear search",
                None,
                self._clear_search,
            )
            self.scope_note.hide()
            return

        self.scope_note.show()
        if manual:
            self._add_manual_header(len(manual))
            for server in manual:
                row = self._make_row(server, standalone=True, online=online, busy=busy, can_test=can_test)
                self._row_widgets.append(row)
                self._list_layout.addWidget(row)
                self._list_layout.addSpacing(8)
            self._list_layout.addSpacing(8)

        for sub, nodes, name_match in subscriptions:
            self._add_subscription_header(sub, len(nodes), online=online, busy=busy)
            if not nodes:
                empty = label("This subscription currently has no nodes. Try updating it." if not self._query else "No nodes in this subscription match your search.", "Small", wrap=True)
                empty.setContentsMargins(4, 2, 4, 8)
                self._list_layout.addWidget(empty)
            for server in nodes:
                row = self._make_row(server, standalone=False, online=online, busy=busy, can_test=can_test)
                self._row_widgets.append(row)
                self._list_layout.addWidget(row)
                self._list_layout.addSpacing(8)
            self._list_layout.addSpacing(10)

    def _show_empty(self, icon_name: str, title: str, body: str, action_text: str, action_icon: str | None, callback) -> None:
        state = EmptyState(icon_name, title, body, action_text, action_icon, tone="accent", parent=self._list_host)
        if state.action_button is not None:
            state.action_button.clicked.connect(callback)
        self._list_layout.addWidget(state)

    def _make_row(self, server: ServerInfo, *, standalone: bool, online: bool, busy: bool, can_test: bool = False) -> ServerRow:
        c = self.controller
        active = c.touch.is_selected(server, PROXY_OUTBOUND)
        can_select = online and not busy
        can_delete = online and not busy
        which = server_which(server)
        row = ServerRow(
            server,
            active=active,
            can_select=can_select,
            can_delete=can_delete,
            standalone=standalone,
            ping_result=c.latency_tester.result_for(PING, which),
            http_result=c.latency_tester.result_for(HTTP, which),
            can_test=can_test,
            parent=self._list_host,
        )
        row.use_requested.connect(self._use_server)
        row.ping_requested.connect(lambda s: self._test_server(s, PING))
        row.http_requested.connect(lambda s: self._test_server(s, HTTP))
        if standalone:
            row.delete_requested.connect(self._delete_server)
        return row

    def _add_manual_header(self, count: int) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(3, 2, 3, 8)
        row.setSpacing(8)
        row.addWidget(label("Manual configurations", "SectionTitle"))
        row.addWidget(Pill(str(count), "neutral", height=20), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        self._list_layout.addLayout(row)

    def _add_subscription_header(self, sub: SubscriptionInfo, shown_count: int, *, online: bool, busy: bool) -> None:
        row_widget = QWidget(self._list_host)
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(3, 2, 3, 8)
        row.setSpacing(10)
        row.addWidget(IconBadge("globe", "accent", size=34, icon_size=17, parent=row_widget), 0, Qt.AlignmentFlag.AlignVCenter)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(7)
        title = label(sub.label, "SectionTitle", wrap=True)
        title_row.addWidget(title)
        count_text = f"{shown_count}" if shown_count == sub.server_count else f"{shown_count} of {sub.server_count}"
        title_row.addWidget(Pill(f"{count_text} node{'s' if shown_count != 1 else ''}", "neutral", height=20), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        text_col.addLayout(title_row)
        detail_parts = []
        if sub.remarks and sub.host:
            detail_parts.append(sub.host)
        updated = format_compact_timestamp(sub.status)
        if updated:
            detail_parts.append(updated)
        if detail_parts:
            text_col.addWidget(label("  ·  ".join(detail_parts), "Hint", wrap=True))
        row.addLayout(text_col, 1)

        update_button = ActionButton("Update", "GhostButton", icon_name="refresh", height=30)
        update_button.setEnabled(online and not busy)
        update_button.setToolTip("Fetch the latest nodes from this subscription's provider.")
        update_button.clicked.connect(lambda _checked=False, s=sub: self._update_subscription(s))
        self._subscription_action_buttons.append(update_button)
        row.addWidget(update_button, 0, Qt.AlignmentFlag.AlignVCenter)
        delete_button = IconButton("trash", "Remove subscription", variant="IconButtonDanger", size=32, icon_size=16, parent=row_widget)
        delete_button.setEnabled(online and not busy)
        delete_button.setToolTip("Remove this subscription and its nodes from v2rayA")
        delete_button.clicked.connect(lambda _checked=False, s=sub: self._delete_subscription(s))
        self._subscription_action_buttons.append(delete_button)
        row.addWidget(delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._list_layout.addWidget(row_widget)

    # ------------------------------------------------------------ latency tests
    def _build_latency_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.ping_all_button = ActionButton("Ping all", "SecondaryButton", icon_name="activity", height=34)
        self.ping_all_button.clicked.connect(lambda: self._test_all(PING))
        self.http_all_button = ActionButton("HTTP all", "SecondaryButton", icon_name="globe", height=34)
        self.http_all_button.clicked.connect(lambda: self._test_all(HTTP))
        bar.addWidget(self.ping_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.http_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
        bar.addSpacing(4)
        self.latency_status = label("", "Hint")
        self.latency_status.setAccessibleName("Latency test status")
        bar.addWidget(self.latency_status, 1, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _sync_latency_controls(self) -> None:
        c = self.controller
        lat = c.latency_tester
        online = c.backend_state == "online"
        total_nodes = c.touch.server_count
        batch_running = any(lat.batch_active.values())
        allowed = bool(
            c.is_authenticated
            and online
            and c.busy_action is None
            and not lat.busy
            and total_nodes > 0
        )
        self.ping_all_button.setEnabled(allowed)
        self.http_all_button.setEnabled(allowed)
        if lat.batch_active.get(PING):
            self.ping_all_button.setText("Testing Ping…")
        else:
            self.ping_all_button.setText("Ping all")
        if lat.batch_active.get(HTTP):
            self.http_all_button.setText("Testing HTTP…")
        else:
            self.http_all_button.setText("HTTP all")
        if not online or not c.is_authenticated:
            tip = "Connect to v2rayA before testing nodes."
        elif total_nodes == 0:
            tip = "Import a server or subscription before testing."
        elif batch_running:
            tip = "A batch test is already running. Wait for it to finish."
        elif lat.busy:
            tip = "Latency tests are running. Wait for the queue to finish before starting a batch."
        elif c.busy_action is not None:
            tip = "Wait for the current operation to finish before testing."
        else:
            tip = "Test every node using v2rayA's own %s operation. %s"
            self.ping_all_button.setToolTip(tip % ("Ping", "Ping briefly pauses transparent proxying."))
            self.http_all_button.setToolTip(tip % ("HTTP latency", "HTTP tests may briefly restart a test core and blip an active tunnel."))
        if not allowed:
            self.ping_all_button.setToolTip(tip if "tip" in locals() else "Latency tests are unavailable right now.")
            self.http_all_button.setToolTip(self.ping_all_button.toolTip())
        if lat.batch_active.get(PING):
            status = "Testing all nodes with Ping…"
        elif lat.batch_active.get(HTTP):
            status = "Testing all nodes with HTTP…"
        elif lat.busy:
            status = f"Testing… {lat.queue_length} request{'s' if lat.queue_length != 1 else ''} queued or running"
        else:
            status = ""
        self.latency_status.setText(status)
        if c.running:
            self.latency_live_note.setText(
                "Connected: v2rayA's Ping test may briefly pause transparent proxying and the HTTP test may briefly restart a test core. "
                "The tunnel stays connected and each result updates inline below."
            )
        else:
            self.latency_live_note.setText("Tests run on v2rayA and update each node inline below.")

    def _update_rows_in_place(self) -> None:
        """Refresh latency results and action states without rebuilding rows."""
        c = self.controller
        lat = c.latency_tester
        online = c.backend_state == "online"
        busy = c.busy_action is not None
        batch_running = any(lat.batch_active.values())
        can_test = bool(online and c.is_authenticated and c.busy_action in (None, "latency") and not batch_running)
        can_select = online and not busy
        can_delete = online and not busy
        current_nodes = {node_key_for_server(server): server for server in c.touch.all_servers()}
        for row in self._row_widgets:
            current = current_nodes.get(node_key_for_server(row.server))
            if current is not None:
                row.set_saved_ping(current.ping_latency)
            which = server_which(row.server)
            row.update_latency_state(
                lat.result_for(PING, which),
                lat.result_for(HTTP, which),
                can_test=can_test,
                can_select=can_select,
                can_delete=can_delete,
            )
        for button in self._subscription_action_buttons:
            button.setEnabled(bool(online and not busy))

    def _test_all(self, method: str) -> None:
        c = self.controller
        nodes = list(c.touch.all_servers())
        if not nodes:
            self.toast_requested.emit("There are no nodes to test.", "info")
            return
        self._run_latency(method, nodes, batch=True)

    def _test_server(self, server: ServerInfo, method: str) -> None:
        self._run_latency(method, [server], batch=False)

    def _run_latency(self, method: str, servers: list[ServerInfo], *, batch: bool) -> None:
        c = self.controller
        if c._shutting_down or not c.is_authenticated or c.backend_state != "online":
            self.toast_requested.emit("Connect to v2rayA before testing nodes.", "info")
            return
        if c.busy_action not in (None, "latency"):
            self.toast_requested.emit("Wait for the current operation to finish before testing.", "info")
            return
        lat = c.latency_tester
        if batch and lat.busy:
            self.toast_requested.emit("Latency tests are already running. Wait for them to finish.", "info")
            return
        if any(lat.batch_active.values()):
            self.toast_requested.emit("A batch test is already running. Wait for it to finish.", "info")
            return
        nodes = [s for s in servers if s.type in (SERVER, SUBSCRIPTION_SERVER)]
        if not nodes:
            self.toast_requested.emit("There are no nodes to test.", "info")
            return
        # Tests always run inline: no dialog, popup, new top-level window, or
        # toast is created here.  The persistent inline notice above the list
        # explains the possible brief effect while the tunnel is connected.
        whiches = [server_which(s) for s in nodes]
        if method == PING:
            started = lat.enqueue_ping(whiches, batch=batch)
        else:
            started = lat.enqueue_http(whiches, batch=batch)
        if not started:
            self.toast_requested.emit("The latency test couldn't be started.", "error")

    # ------------------------------------------------------------------ actions
    def _clear_search(self) -> None:
        self.search_field.clear()

    def _refresh(self) -> None:
        self.controller.refresh_now(manual=True, on_done=self._refresh_done)

    def _refresh_done(self, ok: bool, message: str) -> None:
        if ok:
            self.toast_requested.emit(message or "Refreshed from v2rayA.", "success")
        elif message:
            self.toast_requested.emit(message, "error")

    def _add_configuration(self) -> None:
        if not self.controller.is_authenticated or self.controller.backend_state != "online":
            self.toast_requested.emit("v2rayA is currently unavailable.", "error")
            return
        dialog = AddConfigurationDialog(self.window(), self.controller)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.toast_requested.emit(dialog.result_message or "Configuration imported.", "success")

    def _use_server(self, server: ServerInfo) -> None:
        c = self.controller
        if c.busy_action is not None or not c.is_authenticated or c.backend_state != "online":
            return
        if c.touch.is_selected(server, PROXY_OUTBOUND):
            return
        selected = c.proxy_selected
        if c.running:
            dialog = ConfirmDialogSwitch(
                self.window(),
                server.display_name,
                "This replaces the current selection in v2rayA's default proxy group. v2rayA will restart the tunnel, so your connection may drop briefly.",
                "Switch server",
            )
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
        elif len(selected) > 1:
            dialog = ConfirmDialogSwitch(
                self.window(),
                server.display_name,
                "This replaces the current load-balanced group with just this node. It won't connect until you press Connect.",
                "Use this server",
            )
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
        self.controller.select_server(server)

    def _delete_server(self, server: ServerInfo) -> None:
        c = self.controller
        if c.busy_action is not None or c.backend_state != "online":
            return
        dialog = DeleteConfigurationDialog(self.window(), c, Which(type="server", id=server.id, outbound=PROXY_OUTBOUND), server.display_name)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.toast_requested.emit(dialog.result_message or "Server removed.", "success")

    def _delete_subscription(self, sub: SubscriptionInfo) -> None:
        c = self.controller
        if c.busy_action is not None or c.backend_state != "online":
            return
        dialog = DeleteConfigurationDialog(self.window(), c, Which(type=SUBSCRIPTION, id=sub.id, outbound=PROXY_OUTBOUND), sub.label)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.toast_requested.emit(dialog.result_message or "Subscription removed.", "success")

    def _update_subscription(self, sub: SubscriptionInfo) -> None:
        c = self.controller
        if c.busy_action is not None or c.backend_state != "online":
            return
        dialog = UpdateSubscriptionDialog(self.window(), c, sub.id, sub.label)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.toast_requested.emit(dialog.result_message or "Subscription updated.", "success")


# Imported late to keep the page's top-level imports focused on layout primitives.
from ..dialogs import ConfirmDialog as _ConfirmDialog  # noqa: E402


def ConfirmDialogSwitch(parent: QWidget, name: str, message: str, confirm_text: str) -> _ConfirmDialog:
    return _ConfirmDialog(
        parent,
        f"Switch to “{name}”?",
        message,
        confirm_text=confirm_text,
        icon_name="refresh",
        tone="warning",
        width=480,
    )
