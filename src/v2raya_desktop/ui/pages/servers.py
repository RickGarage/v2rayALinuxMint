"""Server and subscription management."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...backend.models import (
    PROXY_OUTBOUND,
    SERVER,
    SUBSCRIPTION,
    SUBSCRIPTION_SERVER,
    ServerInfo,
    SubscriptionInfo,
    Which,
)
from ...services.controller import BackendController
from ...services.latency import HTTP, HTTP_HIGH_MS, PING, PING_HIGH_MS, LatencyResult, node_key_for_server, server_which
from ...utils.formatting import truncate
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
    AddSubscriptionDialog,
    BulkDeleteDialog,
    DeleteConfigurationDialog,
    RenameSubscriptionDialog,
    SubscriptionDetailsDialog,
    UpdateSubscriptionDialog,
)
from ..subscription_meta import (
    SubscriptionMetaWidget,
    subscription_last_updated,
    subscription_status,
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


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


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


class SelectionCheckBox(QAbstractButton):
    """Small painted checkbox used for bulk selection (no external icon)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(22, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        theme_manager().changed.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(22, 22)

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(2.0, 2.0, 18.0, 18.0)
        enabled = self.isEnabled()
        hovered = self.underMouse() and enabled
        if self.isChecked():
            color = QColor(t.accent if enabled else t.disabled_bg)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(rect, 5.0, 5.0)
            if enabled:
                pen = QPen(QColor(t.on_accent if t.dark else "#FFFFFF"), 2.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                path = QPainterPath()
                path.moveTo(6.4, 11.2)
                path.lineTo(9.6, 14.2)
                path.lineTo(15.6, 8.3)
                p.drawPath(path)
        else:
            border = QColor(t.disabled_text if not enabled else (t.accent if hovered else t.border_strong))
            p.setPen(QPen(border, 1.6))
            p.setBrush(qcolor(t.card, 0.45))
            p.drawRoundedRect(rect, 5.0, 5.0)
        if self.hasFocus() and enabled:
            ring = QColor(t.accent)
            ring.setAlpha(110)
            p.setPen(QPen(ring, 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), 5.5, 5.5)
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
    selection_toggled = pyqtSignal(object, bool)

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
        layout_mode: str = "list",
        source_text: str = "Manual",
        selection_mode: bool = False,
        selected: bool = False,
        selectable_for_delete: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.server = server
        self.layout_mode = "grid" if layout_mode == "grid" else "list"
        self._active = active
        self._can_test = bool(can_test)
        self._can_select = bool(can_select)
        self._can_delete = bool(can_delete)
        self._selection_mode = bool(selection_mode)
        self._selectable = bool(selectable_for_delete)
        self._selected = bool(selected and selectable_for_delete)
        self._clickable = can_select and not active and not self._selection_mode
        self.ping_result = ping_result or LatencyResult()
        self.http_result = http_result or LatencyResult()
        self.saved_pill: Pill | None = None
        self._saved_ping = ""
        self.setObjectName("ServerRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setProperty("active", "true" if active else "false")
        self.setProperty("selected", "true" if self._selected else "false")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(server.display_name)
        self.source_text = source_text or ("Manual" if server.type == SERVER else (server.sub_label or "Subscription"))

        self.select_check = SelectionCheckBox(self)
        self.select_check.setAccessibleName(f"Select {server.display_name}")
        self.select_check.setChecked(self._selected)
        self.select_check.setVisible(self._selection_mode)
        self.select_check.toggled.connect(self._on_select_toggled)
        self.select_mark = SelectMark(active, self)
        self.avatar = IconBadge(
            "globe" if server.net else "server",
            "accent" if active else "neutral",
            size=38,
            icon_size=18,
            parent=self,
        )
        self.name_label = label(server.display_name, "ValueM", wrap=True)
        self.address_label = label(server.address or "Address unavailable", "MonoSecondary", wrap=True)
        self.source_label = label(f"Source: {truncate(self.source_text, 42)}", "Hint", wrap=True)
        self.source_label.setToolTip(f"Source: {self.source_text}")
        self.source_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.badge_row = QHBoxLayout()
        self.badge_row.setContentsMargins(0, 2, 0, 0)
        self.badge_row.setSpacing(6)
        self.badge_row.addWidget(Pill(server.protocol_label, "accent", height=20))
        if active:
            self.badge_row.addWidget(Pill("Selected", "accent", height=20, dot=True))
        self.badge_row.addStretch(1)

        self.ping_pill = Pill("Ping: Not tested", "neutral", dot=True, height=22)
        self.http_pill = Pill("HTTP: Not tested", "neutral", dot=True, height=22)

        self.ping_button = ActionButton(
            "Ping test" if self.layout_mode == "list" else "Ping",
            "GhostButton",
            icon_name="activity" if self.layout_mode == "list" else None,
            height=28,
        )
        self.http_button = ActionButton(
            "HTTP test" if self.layout_mode == "list" else "HTTP",
            "GhostButton",
            icon_name="globe" if self.layout_mode == "list" else None,
            height=28,
        )
        self.ping_button.setAccessibleName(f"Test Ping for {server.display_name}")
        self.http_button.setAccessibleName(f"Test HTTP latency for {server.display_name}")
        self.ping_button.clicked.connect(lambda: self.ping_requested.emit(server))
        self.http_button.clicked.connect(lambda: self.http_requested.emit(server))

        self.use_button = ActionButton("Selected" if active else "Use", "SecondaryButton", icon_name="check" if active else None, height=32 if self.layout_mode == "grid" else 34)
        self.use_button.clicked.connect(lambda: self.use_requested.emit(server))
        self.delete_button: IconButton | None = None
        if standalone:
            self.delete_button = IconButton("trash", "Remove server", variant="IconButtonDanger", size=32, icon_size=16, parent=self)
            self.delete_button.clicked.connect(lambda: self.delete_requested.emit(server))

        if self.layout_mode == "grid":
            self.setMinimumHeight(166)
            outer = QVBoxLayout(self)
            outer.setContentsMargins(14, 12, 14, 12)
            outer.setSpacing(8)
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(9)
            top.addWidget(self.select_check, 0, Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(self.select_mark, 0, Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignVCenter)
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(2)
            text_col.addWidget(self.name_label)
            text_col.addWidget(self.address_label)
            text_col.addWidget(self.source_label)
            top.addLayout(text_col, 1)
            outer.addLayout(top)
            outer.addLayout(self.badge_row)
            latency_row = QHBoxLayout()
            latency_row.setContentsMargins(0, 0, 0, 0)
            latency_row.setSpacing(6)
            latency_row.addWidget(self.ping_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            latency_row.addWidget(self.http_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            latency_row.addStretch(1)
            outer.addLayout(latency_row)
            action_row = QHBoxLayout()
            action_row.setContentsMargins(0, 0, 0, 0)
            action_row.setSpacing(4)
            action_row.addWidget(self.use_button, 0, Qt.AlignmentFlag.AlignVCenter)
            action_row.addStretch(1)
            action_row.addWidget(self.ping_button, 0, Qt.AlignmentFlag.AlignVCenter)
            action_row.addWidget(self.http_button, 0, Qt.AlignmentFlag.AlignVCenter)
            if self.delete_button is not None:
                action_row.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
            outer.addLayout(action_row)
        else:
            self.setMinimumHeight(76)
            outer = QHBoxLayout(self)
            outer.setContentsMargins(13, 10, 12, 10)
            outer.setSpacing(10)
            outer.addWidget(self.select_check, 0, Qt.AlignmentFlag.AlignVCenter)
            outer.addWidget(self.select_mark, 0, Qt.AlignmentFlag.AlignVCenter)
            outer.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignVCenter)
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(2)
            text_col.addWidget(self.name_label)
            text_col.addWidget(self.address_label)
            text_col.addWidget(self.source_label)
            text_col.addLayout(self.badge_row)
            latency_row = QHBoxLayout()
            latency_row.setContentsMargins(0, 3, 0, 0)
            latency_row.setSpacing(7)
            latency_row.addWidget(self.ping_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            latency_row.addWidget(self.http_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            latency_row.addStretch(1)
            text_col.addLayout(latency_row)
            button_row = QHBoxLayout()
            button_row.setContentsMargins(0, 3, 0, 0)
            button_row.setSpacing(6)
            button_row.addWidget(self.ping_button, 0, Qt.AlignmentFlag.AlignVCenter)
            button_row.addWidget(self.http_button, 0, Qt.AlignmentFlag.AlignVCenter)
            button_row.addStretch(1)
            text_col.addLayout(button_row)
            outer.addLayout(text_col, 1)
            outer.addWidget(self.use_button, 0, Qt.AlignmentFlag.AlignVCenter)
            if self.delete_button is not None:
                outer.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_saved_ping(server.ping_latency)
        self.update_latency_state(
            self.ping_result,
            self.http_result,
            can_test=self._can_test,
            can_select=self._can_select,
            can_delete=self._can_delete,
        )

    # --------------------------------------------------------- in-place updates
    def _set_selected_property(self) -> None:
        value = "true" if self._selected else "false"
        if self.property("selected") != value:
            self.setProperty("selected", value)
            _repolish(self)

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
                self.badge_row.insertWidget(1, self.saved_pill)
            else:
                self.saved_pill.set(f"Saved ping {value}")
            self.saved_pill.show()
        elif self.saved_pill is not None:
            self.saved_pill.hide()
            self.saved_pill.setParent(None)
            self.saved_pill.deleteLater()
            self.saved_pill = None

    def set_selection_state(self, active: bool, *, selected: bool, selectable: bool) -> None:
        self._selection_mode = bool(active)
        self._selectable = bool(selectable)
        self._selected = bool(selected and selectable and active)
        self.select_check.blockSignals(True)
        self.select_check.setVisible(self._selection_mode)
        self.select_check.setChecked(self._selected)
        self.select_check.setEnabled(self._selection_mode and self._selectable)
        self.select_check.blockSignals(False)
        if self._selectable:
            self.select_check.setToolTip("Select this manual configuration for bulk actions.")
            self.select_check.setAccessibleName(f"Select {self.server.display_name}")
        else:
            self.select_check.setToolTip("Subscription nodes can't be deleted individually. Remove the whole subscription group in Subscriptions.")
            self.select_check.setAccessibleName(f"Select {self.server.display_name} (disabled: managed by subscription)")
        self._clickable = bool(self._can_select and not self._active and not self._selection_mode)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._clickable else Qt.CursorShape.ArrowCursor)
        if self._selection_mode:
            self.setToolTip(
                "Click to select this manual server."
                if self._selectable
                else "Subscription nodes are managed by their subscription group."
            )
        else:
            self.setToolTip("Click to use this server" if self._clickable else "")
        self._set_selected_property()
        self._apply_action_states()

    def _on_select_toggled(self, checked: bool) -> None:
        if self._selection_mode and self._selectable:
            self.selection_toggled.emit(self.server, bool(checked))

    def _apply_action_states(self) -> None:
        ping_loading = self.ping_result.state in ("queued", "testing")
        http_loading = self.http_result.state in ("queued", "testing")
        selection = self._selection_mode
        self.use_button.setEnabled(bool(self._can_select and not self._active and not selection))
        if self.delete_button is not None:
            self.delete_button.setEnabled(bool(self._can_delete and not selection))
        self.ping_button.setEnabled(bool(self._can_test and not ping_loading and not selection))
        self.http_button.setEnabled(bool(self._can_test and not http_loading and not selection))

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
        self._clickable = bool(can_select and not self._active and not self._selection_mode)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._clickable else Qt.CursorShape.ArrowCursor)
        self._apply_latency_widgets()
        self._apply_action_states()

    def _apply_latency_widgets(self) -> None:
        ping_text, ping_tone, ping_tip, ping_loading = _latency_parts(self.ping_result, PING)
        http_text, http_tone, http_tip, http_loading = _latency_parts(self.http_result, HTTP)
        self.ping_pill.set(f"Ping: {ping_text}", ping_tone, dot=True)
        self.ping_pill.setToolTip(ping_tip)
        self.ping_pill.setAccessibleName(f"Ping result for {self.server.display_name}: {ping_text}")
        self.http_pill.set(f"HTTP: {http_text}", http_tone, dot=True)
        self.http_pill.setToolTip(http_tip)
        self.http_pill.setAccessibleName(f"HTTP result for {self.server.display_name}: {http_text}")

        if self.layout_mode == "grid":
            ping_label, http_label = "Ping", "HTTP"
        else:
            ping_label = "Queued…" if self.ping_result.state == "queued" else "Testing…" if ping_loading else "Ping test"
            http_label = "Queued…" if self.http_result.state == "queued" else "Testing…" if http_loading else "HTTP test"
        self.ping_button.setText(ping_label)
        self.http_button.setText(http_label)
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
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._selection_mode:
                if self._selectable:
                    self.select_check.toggle()
                event.accept()
                return
            if self._clickable:
                self.use_requested.emit(self.server)
                event.accept()
                return
        super().mouseReleaseEvent(event)


class SubscriptionGroupCard(QFrame):
    """A subscription/group card with metadata, status, and group actions."""

    update_requested = pyqtSignal(object)
    rename_requested = pyqtSignal(object)
    delete_requested = pyqtSignal(object)
    details_requested = pyqtSignal(object)
    toggle_requested = pyqtSignal(object)

    def __init__(
        self,
        sub: SubscriptionInfo,
        *,
        shown_count: int,
        full: bool,
        expanded: bool,
        online: bool,
        busy: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.sub = sub
        self.full = bool(full)
        self.expanded = bool(expanded)
        self.shown_count = int(shown_count)
        self.setObjectName("SubscriptionGroup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(f"Subscription group {sub.label}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(9)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        top.addWidget(IconBadge("servers", "accent", size=36, icon_size=18, parent=self), 0, Qt.AlignmentFlag.AlignTop)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(7)
        self.title_label = label(sub.label, "SectionTitle", wrap=True)
        title_row.addWidget(self.title_label)
        self.status_text, self.status_tone = subscription_status(sub)
        self.status_pill = Pill(self.status_text, self.status_tone, dot=True, height=22)
        title_row.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        count_text = (
            f"{shown_count} node{'s' if shown_count != 1 else ''}"
            if shown_count == sub.server_count
            else f"{shown_count} of {sub.server_count} nodes"
        )
        self.count_pill = Pill(count_text, "neutral", height=22)
        title_row.addWidget(self.count_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        text_col.addLayout(title_row)
        detail_parts = []
        host = (sub.host or "").strip()
        if host:
            detail_parts.append(host)
        if not self.full:
            updated = subscription_last_updated(sub)
            if updated:
                detail_parts.append(updated)
        if detail_parts:
            self.detail_label = label("  ·  ".join(detail_parts), "Hint", wrap=True)
            text_col.addWidget(self.detail_label)
        top.addLayout(text_col, 1)

        self.expand_button: ActionButton | None = None
        self._actions: list[ActionButton | IconButton] = []
        if self.full:
            self.expand_button = ActionButton(
                "Hide servers" if expanded else "View servers",
                "GhostButton",
                icon_name="chevron-down" if expanded else "chevron-right",
                height=32,
            )
            self.expand_button.setToolTip("Show or hide this group's imported servers.")
            self.expand_button.clicked.connect(lambda: self.toggle_requested.emit(sub))
            top.addWidget(self.expand_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        self.meta = SubscriptionMetaWidget(sub, compact=not self.full, parent=self)
        layout.addWidget(self.meta)

        if self.full:
            actions = QHBoxLayout()
            actions.setContentsMargins(0, 2, 0, 0)
            actions.setSpacing(6)
            self.update_button = ActionButton("Refresh", "SecondaryButton", icon_name="refresh", height=34)
            self.update_button.setToolTip("Fetch the latest nodes and metadata from this subscription's provider.")
            self.update_button.clicked.connect(lambda: self.update_requested.emit(sub))
            self.rename_button = ActionButton("Rename", "SecondaryButton", height=34)
            self.rename_button.setToolTip("Change this group's display name in v2rayA.")
            self.rename_button.clicked.connect(lambda: self.rename_requested.emit(sub))
            self.details_button = ActionButton("Details", "SecondaryButton", icon_name="info", height=34)
            self.details_button.setToolTip("View subscription traffic, expiration, and status details.")
            self.details_button.clicked.connect(lambda: self.details_requested.emit(sub))
            self.delete_button = ActionButton("Remove", "DangerGhostButton", icon_name="trash", height=34)
            self.delete_button.setToolTip("Remove this subscription group and its imported nodes from v2rayA.")
            self.delete_button.clicked.connect(lambda: self.delete_requested.emit(sub))
            for button in (self.update_button, self.rename_button, self.details_button, self.delete_button):
                actions.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            actions.addStretch(1)
            layout.addLayout(actions)
            self._actions = [self.update_button, self.rename_button, self.delete_button]
        else:
            self.details_button = IconButton("info", "Subscription details", variant="IconButton", size=32, icon_size=16, parent=self)
            self.details_button.clicked.connect(lambda: self.details_requested.emit(sub))
            self.update_button = IconButton("refresh", "Update subscription", variant="IconButton", size=32, icon_size=16, parent=self)
            self.update_button.clicked.connect(lambda: self.update_requested.emit(sub))
            self.delete_button = IconButton("trash", "Remove subscription and its nodes", variant="IconButtonDanger", size=32, icon_size=16, parent=self)
            self.delete_button.clicked.connect(lambda: self.delete_requested.emit(sub))
            top.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignTop)
            top.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignTop)
            top.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignTop)
            self._actions = [self.update_button, self.delete_button]

        for button in self._actions:
            button.setEnabled(bool(online and not busy))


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
        self._sub_cards: dict[int, SubscriptionGroupCard] = {}
        self._active_tab = "all"
        self._selection_mode = False
        self._selected_manual: set[int] = set()
        self._collapsed_subs: set[int] = set()
        self._pending_scroll_restore: int | None = None
        self._grid_columns = max(1, min(3, int(controller.settings.settings.servers_grid_columns or 2)))
        self._view_mode = controller.settings.settings.servers_view_mode if controller.settings.settings.servers_view_mode in ("list", "grid") else "list"
        self._effective_columns = self._grid_columns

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

        # All / Manual / Subscriptions tabs + add menu
        self._tab_buttons: dict[str, ActionButton] = {}
        tab_bar = QHBoxLayout()
        tab_bar.setContentsMargins(0, 0, 0, 0)
        tab_bar.setSpacing(4)
        self.all_tab_button = self._make_tab_button("all", "All")
        self.manual_tab_button = self._make_tab_button("manual", "Manual")
        self.subscriptions_tab_button = self._make_tab_button("subscriptions", "Subscriptions")
        self._tab_buttons = {"all": self.all_tab_button, "manual": self.manual_tab_button, "subscriptions": self.subscriptions_tab_button}
        for button in self._tab_buttons.values():
            tab_bar.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.add_tab_button = ActionButton("", "TabButton", icon_name="plus", height=36)
        self.add_tab_button.setFixedWidth(42)
        self.add_tab_button.setAccessibleName("Add subscription or share link")
        self.add_tab_button.setToolTip("Add a subscription or a share link")
        self.add_tab_button.clicked.connect(self._show_add_menu)
        tab_bar.addWidget(self.add_tab_button, 0, Qt.AlignmentFlag.AlignVCenter)
        tab_bar.addStretch(1)
        self.body.addLayout(tab_bar)
        self.body.addSpacing(12)

        # Search, count, view selector, column selector, selection mode toggle
        from ..components import IconLineEdit

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.search_field = IconLineEdit("Search servers, groups, or protocols", icon_name="search", height=40)
        self.search_field.line_edit.setClearButtonEnabled(True)
        self.search_field.line_edit.textChanged.connect(self._on_search)
        self.search_field.setMinimumWidth(160)
        toolbar.addWidget(self.search_field, 1)
        self.count_label = label("", "Hint")
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        toolbar.addWidget(self.count_label, 0)
        toolbar.addSpacing(2)
        self.list_view_button = ActionButton("List", "SegmentButton", height=30)
        self.grid_view_button = ActionButton("Grid", "SegmentButton", height=30)
        self.list_view_button.setCheckable(True)
        self.grid_view_button.setCheckable(True)
        self.list_view_button.setAutoExclusive(False)
        self.grid_view_button.setAutoExclusive(False)
        self.list_view_button.setToolTip("Show servers as compact rows.")
        self.grid_view_button.setToolTip("Show servers as cards in columns.")
        self.list_view_button.setAccessibleName("List view")
        self.grid_view_button.setAccessibleName("Grid view")
        self.list_view_button.clicked.connect(lambda: self._set_view_mode("list"))
        self.grid_view_button.clicked.connect(lambda: self._set_view_mode("grid"))
        toolbar.addWidget(self.list_view_button, 0, Qt.AlignmentFlag.AlignVCenter)
        toolbar.addWidget(self.grid_view_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.view_column_box = QWidget(self.content)
        columns_layout = QHBoxLayout(self.view_column_box)
        columns_layout.setContentsMargins(0, 0, 0, 0)
        columns_layout.setSpacing(2)
        columns_layout.addWidget(label("Columns", "Hint"), 0, Qt.AlignmentFlag.AlignVCenter)
        self.column_buttons: dict[int, ActionButton] = {}
        for n in (1, 2, 3):
            button = ActionButton(str(n), "SegmentButton", height=30)
            button.setCheckable(True)
            button.setAutoExclusive(False)
            button.setAccessibleName(f"{n} columns")
            button.clicked.connect(lambda _checked=False, value=n: self._set_grid_columns(value))
            self.column_buttons[n] = button
            columns_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        toolbar.addWidget(self.view_column_box, 0, Qt.AlignmentFlag.AlignVCenter)
        self.select_button = ActionButton("Select", "SecondaryButton", icon_name="check", height=34)
        self.select_button.setToolTip("Select manual configurations to delete in bulk.")
        self.select_button.clicked.connect(self._toggle_selection_mode)
        toolbar.addWidget(self.select_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.body.addLayout(toolbar)
        self.body.addSpacing(10)

        # Compact bulk-selection toolbar (hidden until selection mode is active)
        self.bulk_bar = QFrame(self.content)
        self.bulk_bar.setObjectName("BulkBar")
        self.bulk_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bulk_bar.setVisible(False)
        bulk_layout = QVBoxLayout(self.bulk_bar)
        bulk_layout.setContentsMargins(14, 10, 14, 10)
        bulk_layout.setSpacing(6)
        bulk_row = QHBoxLayout()
        bulk_row.setContentsMargins(0, 0, 0, 0)
        bulk_row.setSpacing(6)
        self.selection_count = label("0 servers selected", "Small")
        self.selection_count.setAccessibleName("Selected servers count")
        bulk_row.addWidget(self.selection_count, 0, Qt.AlignmentFlag.AlignVCenter)
        bulk_row.addStretch(1)
        self.select_all_button = ActionButton("Select All", "GhostButton", height=30)
        self.deselect_all_button = ActionButton("Deselect All", "GhostButton", height=30)
        self.delete_selected_button = ActionButton("Delete Selected", "DangerButton", icon_name="trash", height=30)
        self.select_all_button.setToolTip("Select all visible manual configurations. Subscription nodes are managed by their groups.")
        self.deselect_all_button.setToolTip("Clear the current selection.")
        self.delete_selected_button.setToolTip("Delete the selected manual configurations after confirmation.")
        self.select_all_button.clicked.connect(self._select_all_manual)
        self.deselect_all_button.clicked.connect(self._deselect_all)
        self.delete_selected_button.clicked.connect(self._delete_selected)
        bulk_row.addWidget(self.select_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
        bulk_row.addWidget(self.deselect_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
        bulk_row.addWidget(self.delete_selected_button, 0, Qt.AlignmentFlag.AlignVCenter)
        bulk_layout.addLayout(bulk_row)
        self.selection_hint = label("", "Hint", wrap=True)
        self.selection_hint.setVisible(False)
        bulk_layout.addWidget(self.selection_hint)
        self.body.addWidget(self.bulk_bar)
        self.body.addSpacing(8)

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
        self.latency_live_note = label("", "Hint", wrap=True)
        self.latency_live_note.setAccessibleName("Latency test connection notice")
        self.body.addWidget(self.latency_live_note)
        self.body.addSpacing(14)

        # Dynamic list/grid host.  The layout object itself is persistent so
        # rebuilds never replace the page's scroll content.
        self._list_host = QWidget(self.content)
        self._list_layout = QGridLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setHorizontalSpacing(12)
        self._list_layout.setVerticalSpacing(8)
        self.body.addWidget(self._list_host)
        self.scope_note = label(
            "Selecting a node sets v2rayA's default “proxy” group. Routing rules and other proxy groups are left untouched. "
            "Removing a subscription group removes its imported nodes, but never your manual configurations.",
            "Hint",
            wrap=True,
        )
        self.body.addSpacing(14)
        self.body.addWidget(self.scope_note)
        self.body.addStretch(1)

        self._sync_view_controls()
        self._sync_tab_buttons()
        self.controller.state_changed.connect(self._on_controller_changed)
        self._refresh_ui()

    # ------------------------------------------------------------------- tabs
    def _make_tab_button(self, key: str, text: str) -> ActionButton:
        button = ActionButton(text, "TabButton", height=36)
        button.setCheckable(True)
        button.setAutoExclusive(False)
        button.setProperty("tab_key", key)
        button.clicked.connect(lambda _checked=False, k=key: self._set_tab(k))
        return button

    def _sync_tab_buttons(self) -> None:
        t = self.controller.touch
        for key, button in self._tab_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == self._active_tab)
            button.blockSignals(False)
        self.all_tab_button.setToolTip(f"All configurations ({t.server_count} nodes)")
        self.manual_tab_button.setToolTip(f"Manual configurations ({len(t.servers)})")
        self.subscriptions_tab_button.setToolTip(
            f"Subscriptions ({len(t.subscriptions)} group{'s' if len(t.subscriptions) != 1 else ''})"
        )

    def _set_tab(self, key: str) -> None:
        if key not in self._tab_buttons or key == self._active_tab:
            return
        self._active_tab = key
        if key == "subscriptions" and self._selection_mode:
            self._exit_selection_mode(rebuild=False)
        self._clear_selection()
        self._sync_tab_buttons()
        self._sig = self._data_sig()
        self._rebuild_list(preserve_scroll=False)

    def _show_add_menu(self) -> None:
        menu = QMenu(self)
        add_sub = menu.addAction("Add subscription…")
        add_link = menu.addAction("Add share link…")
        add_sub.triggered.connect(self._add_subscription)
        add_link.triggered.connect(self._add_configuration)
        menu.exec(self.add_tab_button.mapToGlobal(QPoint(0, self.add_tab_button.height() + 4)))

    # ------------------------------------------------------------ view controls
    def _sync_view_controls(self) -> None:
        self.list_view_button.blockSignals(True)
        self.grid_view_button.blockSignals(True)
        self.list_view_button.setChecked(self._view_mode == "list")
        self.grid_view_button.setChecked(self._view_mode == "grid")
        self.list_view_button.blockSignals(False)
        self.grid_view_button.blockSignals(False)
        self.view_column_box.setVisible(self._view_mode == "grid")
        for n, button in self.column_buttons.items():
            button.blockSignals(True)
            button.setChecked(n == self._grid_columns)
            button.blockSignals(False)
            tip = f"Show {n} column{'s' if n != 1 else ''} in Grid view."
            if self._view_mode == "grid" and n == self._grid_columns and n > self._effective_columns:
                tip = f"{n} columns selected; showing {self._effective_columns} to fit this window."
            button.setToolTip(tip)

    def _set_view_mode(self, mode: str) -> None:
        if mode not in ("list", "grid") or mode == self._view_mode:
            self._sync_view_controls()
            return
        self._view_mode = mode
        self.controller.settings.update(servers_view_mode=mode)
        if mode == "grid":
            self._effective_columns = self._compute_effective_columns()
        self._sync_view_controls()
        self._rebuild_list(preserve_scroll=True)

    def _set_grid_columns(self, columns: int) -> None:
        try:
            value = max(1, min(3, int(columns)))
        except (TypeError, ValueError):
            value = 2
        if value == self._grid_columns:
            self._sync_view_controls()
            return
        self._grid_columns = value
        self.controller.settings.update(servers_grid_columns=value)
        if self._view_mode == "grid":
            self._effective_columns = self._compute_effective_columns()
            self._sync_view_controls()
            self._rebuild_list(preserve_scroll=True)
        else:
            self._sync_view_controls()

    def _compute_effective_columns(self) -> int:
        width = 0
        try:
            width = self._list_host.width()
        except RuntimeError:
            width = 0
        if width <= 10:
            width = max(0, self.scroll.viewport().width() - 56)
        gap = 12
        min_card = 280
        fit = max(1, int((width + gap) // (min_card + gap)))
        return max(1, min(self._grid_columns, fit))

    def _sync_responsive_columns(self) -> None:
        if self._view_mode != "grid":
            return
        effective = self._compute_effective_columns()
        if effective == self._effective_columns:
            self._sync_view_controls()
            return
        self._effective_columns = effective
        self._sync_view_controls()
        self._rebuild_list(preserve_scroll=True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._view_mode == "grid":
            QTimer.singleShot(0, self._sync_responsive_columns)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._view_mode == "grid":
            QTimer.singleShot(0, self._sync_responsive_columns)

    # ----------------------------------------------------------------- controller
    def _on_controller_changed(self) -> None:
        self._refresh_ui()

    def _data_sig(self):
        c = self.controller
        t = c.touch
        # Latency progress/results, saved-latency badges, selection state,
        # subscription expansion, and view/column choices are deliberately NOT
        # part of the rebuild signature.  They update pixels in place, so a
        # Ping/HTTP test never destroys/recreates rows, steals focus, or moves
        # the scroll position.
        busy_key = c.busy_action if c.busy_action not in (None, "latency") else None
        return (
            self._active_tab,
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
        if self._selection_mode and (
            not online
            or c.busy_action not in (None, "latency", "delete_many")
            or self._active_tab == "subscriptions"
        ):
            self._exit_selection_mode(rebuild=False)
        self._update_summary()
        # A manual read-only /api/touch refresh is safe while latency tests are
        # running and must not move the scroll position or rebuild rows.
        refresh_allowed = not c.manual_refreshing and (not busy or c.busy_action == "latency")
        self.refresh_button.setEnabled(refresh_allowed)
        self.refresh_button.setText("Refreshing…" if c.manual_refreshing else "Refresh")
        self.add_button.setEnabled(online and not busy)
        self.add_button.setToolTip("Add a share link or subscription" if online else "v2rayA is currently unavailable")
        self.add_tab_button.setEnabled(online and not busy)
        self.list_view_button.setEnabled(True)
        self.grid_view_button.setEnabled(True)
        self._sync_latency_controls()
        self._sync_tab_buttons()
        self._sync_view_controls()
        sig = self._data_sig()
        if sig != self._sig:
            self._sig = sig
            self._rebuild_list(preserve_scroll=True)
        else:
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
        if self._selection_mode:
            self._exit_selection_mode(rebuild=False)
        self._sig = self._data_sig()
        self._rebuild_list(preserve_scroll=False)

    # --------------------------------------------------------------------- rows
    def _filtered(self):
        c = self.controller
        t = c.touch
        q = self._query

        def matches(server: ServerInfo) -> bool:
            if not q:
                return True
            haystack = " ".join((server.name, server.address, server.net, server.protocol_label, server.sub_label)).lower()
            return q in haystack

        manual: list[ServerInfo] = [s for s in t.servers if matches(s)]
        subscriptions: list[tuple[SubscriptionInfo, list[ServerInfo], bool]] = []
        for sub in t.subscriptions:
            name_match = bool(q) and any(q in part.lower() for part in (sub.remarks, sub.label, sub.host))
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

    def _is_sub_expanded(self, sub: SubscriptionInfo) -> bool:
        if self._active_tab == "all":
            return True
        return bool(self._query) or sub.id not in self._collapsed_subs

    def _prune_selection(self) -> None:
        if self._active_tab == "subscriptions" or not self._selection_mode:
            self._selected_manual.clear()
            return
        manual, _subs = self._filtered()
        visible = {s.id for s in manual}
        self._selected_manual &= visible

    def _rebuild_list(self, *, preserve_scroll: bool = True) -> None:
        old_scroll = self.scroll.verticalScrollBar().value() if preserve_scroll else 0
        self._prune_selection()
        self._list_built = True
        _clear_layout(self._list_layout)
        self._row_widgets = []
        self._subscription_action_buttons = []
        self._sub_cards = {}
        c = self.controller
        t = c.touch
        online = c.backend_state == "online"
        busy = c.busy_action is not None
        tab = self._active_tab
        total_nodes = t.server_count
        filtered_manual, filtered_subs = self._filtered()
        manual = filtered_manual if tab in ("all", "manual") else []
        subscriptions = filtered_subs if tab in ("all", "subscriptions") else []
        shown_nodes = len(manual) + sum(len(nodes) for _sub, nodes, _nm in subscriptions)
        lat = c.latency_tester
        batch_running = any(lat.batch_active.values())
        can_test = bool(online and c.is_authenticated and c.busy_action in (None, "latency") and not batch_running)

        if self._query:
            self.count_label.setText(f"{shown_nodes} of {total_nodes} node{'s' if total_nodes != 1 else ''}")
        elif tab == "manual":
            n = len(t.servers)
            self.count_label.setText(f"{n} manual configuration{'s' if n != 1 else ''}")
        elif tab == "subscriptions":
            n = len(t.subscriptions)
            nodes = sum(sub.server_count for sub in t.subscriptions)
            self.count_label.setText(f"{n} subscription{'s' if n != 1 else ''} · {nodes} node{'s' if nodes != 1 else ''}")
        else:
            parts = []
            if t.servers:
                parts.append(f"{len(t.servers)} manual")
            if t.subscriptions:
                parts.append(f"{len(t.subscriptions)} subscription{'s' if len(t.subscriptions) != 1 else ''}")
            self.count_label.setText(" · ".join(parts) if parts else "Nothing imported yet")

        columns = self._effective_columns if self._view_mode == "grid" else 1
        self._list_layout.setHorizontalSpacing(12)
        self._list_layout.setVerticalSpacing(12 if self._view_mode == "grid" else 8)
        for column in range(3):
            self._list_layout.setColumnStretch(column, 1 if column < columns and self._view_mode == "grid" else 0)
            self._list_layout.setColumnMinimumWidth(column, 0)
        grid_row = 0
        grid_col = 0

        def add_full(widget: QWidget) -> None:
            nonlocal grid_row, grid_col
            if grid_col:
                grid_row += 1
                grid_col = 0
            self._list_layout.addWidget(widget, grid_row, 0, 1, columns)
            grid_row += 1

        def add_node(widget: QWidget) -> None:
            nonlocal grid_row, grid_col
            if self._view_mode != "grid" or columns == 1:
                self._list_layout.addWidget(widget, grid_row, 0, 1, 1)
                grid_row += 1
            else:
                self._list_layout.addWidget(widget, grid_row, grid_col, 1, 1)
                grid_col += 1
                if grid_col >= columns:
                    grid_col = 0
                    grid_row += 1

        # ---------------------------------------------------------- empty states
        empty_handled = False
        if tab == "all" and total_nodes == 0 and not t.subscriptions:
            self._show_empty(
                "servers",
                "No configurations yet",
                "Import a server share link or a subscription URL. v2rayA supports VMess, VLESS, Shadowsocks, Trojan, TUIC and more.",
                "Add configuration" if online else "Retry connection",
                "plus" if online else "refresh",
                self._add_configuration if online else self.controller.retry_backend,
                add_full,
            )
            empty_handled = True
        elif tab == "manual" and not t.servers:
            self._show_empty(
                "servers",
                "No manual configurations",
                "Add a share link with the Add configuration button, or use the + tab to add a subscription instead.",
                "Add configuration" if online else "Retry connection",
                "plus" if online else "refresh",
                self._add_configuration if online else self.controller.retry_backend,
                add_full,
            )
            empty_handled = True
        elif tab == "subscriptions" and not t.subscriptions:
            self._show_empty(
                "servers",
                "No subscriptions yet",
                "Add a subscription URL to import its servers as a named group. Traffic and expiration details appear when your provider supplies them.",
                "Add subscription" if online else "Retry connection",
                "plus" if online else "refresh",
                self._add_subscription if online else self.controller.retry_backend,
                add_full,
            )
            empty_handled = True
        elif self._query and shown_nodes == 0 and not (tab == "subscriptions" and subscriptions):
            self._show_empty(
                "search",
                "Nothing matches",
                f"No servers match “{self._query}”. Try a different name, address, group, or protocol.",
                "Clear search",
                None,
                self._clear_search,
                add_full,
            )
            empty_handled = True

        if empty_handled:
            self.scope_note.hide()
        else:
            self.scope_note.show()

        # ------------------------------------------------------- manual section
        if manual:
            self._add_manual_header(len(manual), add_full)
            for server in manual:
                row = self._make_row(
                    server,
                    standalone=True,
                    online=online,
                    busy=busy,
                    can_test=can_test,
                    source_text="Manual",
                    selection_allowed=True,
                )
                self._row_widgets.append(row)
                add_node(row)

        # -------------------------------------------------- subscription sections
        for sub, nodes, _name_match in subscriptions:
            expanded = self._is_sub_expanded(sub)
            full = tab == "subscriptions"
            card = SubscriptionGroupCard(
                sub,
                shown_count=len(nodes),
                full=full,
                expanded=expanded,
                online=online,
                busy=busy,
                parent=self._list_host,
            )
            card.update_requested.connect(self._update_subscription)
            card.rename_requested.connect(self._rename_subscription)
            card.delete_requested.connect(self._delete_subscription)
            card.details_requested.connect(self._show_subscription_details)
            card.toggle_requested.connect(self._toggle_subscription)
            self._sub_cards[sub.id] = card
            self._subscription_action_buttons.extend(card._actions)
            add_full(card)
            show_nodes = expanded if full else True
            if show_nodes:
                if not nodes:
                    note = label(
                        "This subscription currently has no nodes. Try refreshing it from its provider."
                        if not self._query
                        else "No nodes in this subscription match your search.",
                        "Small",
                        wrap=True,
                    )
                    note.setContentsMargins(4, 0, 4, 6)
                    add_full(note)
                for server in nodes:
                    row = self._make_row(
                        server,
                        standalone=False,
                        online=online,
                        busy=busy,
                        can_test=can_test,
                        source_text=sub.label,
                        selection_allowed=False,
                    )
                    self._row_widgets.append(row)
                    add_node(row)

        # Finish a partial grid row before the next rebuild / layout pass.
        _ = grid_row, grid_col
        self._sig = self._data_sig()
        self._sync_view_controls()
        self._update_rows_in_place()
        if preserve_scroll:
            self._restore_scroll(old_scroll)
        else:
            self._pending_scroll_token = object()
            self.scroll.verticalScrollBar().setValue(0)

    def _restore_scroll(self, value: int) -> None:
        token = object()
        self._pending_scroll_token = token

        def apply() -> None:
            if getattr(self, "_pending_scroll_token", None) is not token:
                return
            sb = self.scroll.verticalScrollBar()
            sb.setValue(max(0, min(int(value), sb.maximum())))

        sb = self.scroll.verticalScrollBar()
        sb.setValue(max(0, min(int(value), sb.maximum())))
        QTimer.singleShot(0, apply)

    def _show_empty(self, icon_name: str, title: str, body: str, action_text: str, action_icon: str | None, callback, add_full) -> None:
        state = EmptyState(icon_name, title, body, action_text, action_icon, tone="accent", parent=self._list_host)
        if state.action_button is not None:
            state.action_button.clicked.connect(callback)
        add_full(state)

    def _make_row(
        self,
        server: ServerInfo,
        *,
        standalone: bool,
        online: bool,
        busy: bool,
        can_test: bool = False,
        source_text: str = "Manual",
        selection_allowed: bool = False,
    ) -> ServerRow:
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
            layout_mode=self._view_mode,
            source_text=source_text,
            selection_mode=self._selection_mode,
            selected=bool(standalone and server.id in self._selected_manual),
            selectable_for_delete=bool(standalone and selection_allowed and server.type == SERVER),
            parent=self._list_host,
        )
        row.use_requested.connect(self._use_server)
        row.ping_requested.connect(lambda s: self._test_server(s, PING))
        row.http_requested.connect(lambda s: self._test_server(s, HTTP))
        row.selection_toggled.connect(self._on_row_selection_toggled)
        if standalone:
            row.delete_requested.connect(self._delete_server)
        return row

    def _add_manual_header(self, count: int, add_full) -> None:
        wrapper = QWidget(self._list_host)
        row = QHBoxLayout(wrapper)
        row.setContentsMargins(3, 2, 3, 0)
        row.setSpacing(8)
        row.addWidget(label("Manual configurations", "SectionTitle"))
        row.addWidget(Pill(str(count), "neutral", height=20), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        add_full(wrapper)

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
        allowed = bool(c.is_authenticated and online and c.busy_action is None and not lat.busy and total_nodes > 0)
        self.ping_all_button.setEnabled(allowed)
        self.http_all_button.setEnabled(allowed)
        self.ping_all_button.setText("Testing Ping…" if lat.batch_active.get(PING) else "Ping all")
        self.http_all_button.setText("Testing HTTP…" if lat.batch_active.get(HTTP) else "HTTP all")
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

    def _sync_selection_ui(self) -> None:
        c = self.controller
        online = c.backend_state == "online"
        lat = c.latency_tester
        selection = self._selection_mode
        active_tab_allows = self._active_tab in ("all", "manual")
        self.bulk_bar.setVisible(selection)
        self.select_button.setText("Done" if selection else "Select")
        self.select_button.setToolTip("Leave selection mode." if selection else "Select manual configurations to delete in bulk.")
        self.select_button.setEnabled(
            bool(online and c.busy_action in (None, "latency") and self._active_tab != "subscriptions")
        )
        visible_manual = [row.server for row in self._row_widgets if row.server.type == SERVER]
        has_subscription_rows = any(row.server.type == SUBSCRIPTION_SERVER for row in self._row_widgets)
        selected_count = len(self._selected_manual)
        self.selection_count.setText(f"{selected_count} server{'s' if selected_count != 1 else ''} selected")
        self.select_all_button.setEnabled(bool(selection and online and visible_manual))
        self.deselect_all_button.setEnabled(bool(selection and selected_count > 0))
        can_delete = bool(
            selection
            and selected_count > 0
            and online
            and c.busy_action is None
            and not lat.busy
            and active_tab_allows
        )
        self.delete_selected_button.setEnabled(can_delete)
        if selection and selected_count and not can_delete:
            if c.busy_action == "latency" or lat.busy:
                self.delete_selected_button.setToolTip("Wait for the running latency tests to finish before deleting.")
            else:
                self.delete_selected_button.setToolTip("Deletion is unavailable while v2rayA is offline or another operation is running.")
        else:
            self.delete_selected_button.setToolTip("Delete the selected manual configurations after confirmation.")
        show_hint = bool(selection and has_subscription_rows and self._active_tab == "all")
        self.selection_hint.setVisible(show_hint)
        if show_hint:
            self.selection_hint.setText(
                "Subscription nodes can't be deleted individually by v2rayA 2.4.20. Remove their whole group from the Subscriptions tab. "
                "Select All only selects manual configurations."
            )
        for row in self._row_widgets:
            selectable = bool(row.server.type == SERVER)
            row.set_selection_state(
                selection,
                selected=bool(selectable and row.server.id in self._selected_manual),
                selectable=selectable,
            )

    def _update_rows_in_place(self) -> None:
        """Refresh latency results, selection, and actions without rebuilding rows."""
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
            try:
                button.setEnabled(bool(online and not busy))
            except RuntimeError:
                pass
        self._sync_selection_ui()

    # ------------------------------------------------------------- selection
    def _clear_selection(self) -> None:
        self._selected_manual.clear()

    def _exit_selection_mode(self, *, rebuild: bool = False) -> None:
        was = self._selection_mode
        self._selection_mode = False
        self._selected_manual.clear()
        if was:
            self._sync_selection_ui()
        if rebuild:
            self._sig = self._data_sig()
            self._rebuild_list(preserve_scroll=True)

    def _toggle_selection_mode(self) -> None:
        if self._selection_mode:
            self._exit_selection_mode(rebuild=False)
            return
        c = self.controller
        if c.backend_state != "online" or c.busy_action not in (None, "latency"):
            self.toast_requested.emit("v2rayA is currently unavailable.", "error")
            return
        if self._active_tab == "subscriptions":
            self.toast_requested.emit("Switch to All or Manual to select manual configurations.", "info")
            return
        self._selection_mode = True
        self._selected_manual.clear()
        self._sync_selection_ui()

    def _on_row_selection_toggled(self, server: ServerInfo, checked: bool) -> None:
        if not self._selection_mode or server.type != SERVER:
            return
        if checked:
            self._selected_manual.add(server.id)
        else:
            self._selected_manual.discard(server.id)
        self._sync_selection_ui()

    def _select_all_manual(self) -> None:
        if not self._selection_mode:
            return
        self._selected_manual = {row.server.id for row in self._row_widgets if row.server.type == SERVER}
        self._sync_selection_ui()

    def _deselect_all(self) -> None:
        if not self._selection_mode:
            return
        self._selected_manual.clear()
        self._sync_selection_ui()

    def _delete_selected(self) -> None:
        c = self.controller
        if not self._selection_mode or not self._selected_manual:
            return
        if c.busy_action is not None or c.backend_state != "online":
            self.toast_requested.emit("Wait for the current operation to finish before deleting.", "info")
            return
        selected_servers = [s for s in c.touch.servers if s.id in self._selected_manual]
        if not selected_servers:
            self.toast_requested.emit("The selected configurations no longer exist. Refresh the list.", "info")
            self._sync_selection_ui()
            return
        whiches = [Which(type="server", id=s.id, outbound=PROXY_OUTBOUND) for s in selected_servers]
        names = [s.display_name for s in selected_servers]
        dialog = BulkDeleteDialog(self.window(), c, whiches, names)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._exit_selection_mode(rebuild=False)
            self.toast_requested.emit(dialog.result_message or "Configurations removed.", "success")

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

    def _add_subscription(self) -> None:
        c = self.controller
        if not c.is_authenticated or c.backend_state != "online":
            self.toast_requested.emit("v2rayA is currently unavailable.", "error")
            return
        if c.busy_action is not None:
            self.toast_requested.emit("Wait for the current operation to finish.", "info")
            return
        dialog = AddSubscriptionDialog(self.window(), c)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        message = dialog.result_message or "Subscription added."
        warning = "couldn't" in message.lower() or "imported, but" in message.lower()
        self.toast_requested.emit(message, "info" if warning else "success")
        sub_id = dialog.result_subscription_id
        if sub_id:
            self._collapsed_subs.discard(sub_id)
        # Adding is a deliberate user action: clear the search, show the
        # Subscriptions tab, and reveal the new group.  Latency updates never do
        # any of this.
        self.search_field.blockSignals(True)
        self.search_field.clear()
        self.search_field.blockSignals(False)
        self._query = ""
        self._active_tab = "subscriptions"
        self._selection_mode = False
        self._selected_manual.clear()
        self._sync_tab_buttons()
        self._sig = self._data_sig()
        self._rebuild_list(preserve_scroll=False)
        card = self._sub_cards.get(sub_id) if sub_id else None
        if card is not None:
            QTimer.singleShot(0, lambda c=card: self.scroll.ensureWidgetVisible(c, 0, 24))

    def _rename_subscription(self, sub: SubscriptionInfo) -> None:
        c = self.controller
        if c.busy_action is not None or c.backend_state != "online":
            return
        dialog = RenameSubscriptionDialog(self.window(), c, sub)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.toast_requested.emit(dialog.result_message or "Subscription renamed.", "success")

    def _show_subscription_details(self, sub: SubscriptionInfo) -> None:
        SubscriptionDetailsDialog(self.window(), sub).exec()

    def _toggle_subscription(self, sub: SubscriptionInfo) -> None:
        if sub.id in self._collapsed_subs:
            self._collapsed_subs.discard(sub.id)
        else:
            self._collapsed_subs.add(sub.id)
        self._rebuild_list(preserve_scroll=True)

    def _use_server(self, server: ServerInfo) -> None:
        if self._selection_mode:
            return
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
        if self._selection_mode:
            return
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
            self._collapsed_subs.discard(sub.id)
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
