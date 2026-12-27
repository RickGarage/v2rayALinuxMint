"""Settings: appearance, startup, backend, local proxies, and diagnostics."""
from __future__ import annotations

import platform
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QIntValidator, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ... import APP_NAME, APP_VERSION
from ...backend.models import PROXY_OUTBOUND
from ...services.autostart import AutostartError, AutostartManager
from ...services.backend_settings import (
    API_SERVICES,
    AUTO_UPDATE_MODES,
    LOG_LEVELS,
    PAC_MODES,
    PORT_KEYS,
    PORT_LABELS,
    PROXY_UPDATE_MODES,
    SNIFFING_OPTIONS,
    TCP_FAST_OPEN,
    TRANSPARENT_POLICIES,
    TRANSPARENT_TYPES,
    TUN_PROCESS_BACKENDS,
)
from ...services.controller import BackendController
from ...services.proxy_health import ProxyHealthService
from ...services.system_theme import detect_system_theme
from ...utils.formatting import format_compact_timestamp, routing_summary
from .. import icons
from ..components import (
    ActionButton,
    Card,
    CheckBox,
    Dot,
    IconBadge,
    IconButton,
    Pill,
    SelectField,
    ToggleSwitch,
    label,
)
from ..dialogs import BackendAddressDialog, ConfirmDialog
from ..sidebar import NavButton
from ..theme import DARK, FONT_FAMILY, LIGHT, current_theme, qcolor, theme_manager
from .common import PageHeader, ScrollPage

try:
    from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
except Exception:  # pragma: no cover
    PYQT_VERSION_STR = "6"
    QT_VERSION_STR = "6"


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class ThemeChoice(QAbstractButton):
    """A selectable card with a miniature preview of the theme."""

    def __init__(self, key: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._title = title
        self._hovered = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAccessibleName(f"{title} theme")
        self.setAccessibleDescription(f"Use the {title.lower()} appearance")
        self.toggled.connect(lambda _v: self.update())
        theme_manager().changed.connect(self.update)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    @staticmethod
    def _draw_mock(p: QPainter, pal, rect: QRectF) -> None:
        p.fillRect(rect, QColor(pal.bg))
        sidebar = QRectF(rect.x(), rect.y(), rect.width() * 0.27, rect.height())
        p.fillRect(sidebar, QColor(pal.sidebar))
        # Brand mark in the mini sidebar
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.accent))
        p.drawRoundedRect(QRectF(sidebar.x() + 7, sidebar.y() + 8, 8, 8), 2.5, 2.5)
        for i in range(3):
            color = QColor(pal.accent if i == 0 else pal.text_muted)
            color.setAlpha(210 if i == 0 else 120)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(sidebar.x() + 7, sidebar.y() + 24 + i * 9, 15 if i == 0 else 13, 3), 1.5, 1.5)
        # Content card
        card = QRectF(sidebar.right() + 8, rect.y() + 8, rect.width() - sidebar.width() - 18, rect.height() - 16)
        p.setPen(QPen(qcolor(pal.border), 1.0))
        p.setBrush(QColor(pal.card))
        p.drawRoundedRect(card, 5, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(pal.accent))
        p.drawEllipse(QRectF(card.x() + 9, card.y() + 9, 9, 9))
        for i, frac in enumerate((0.42, 0.26)):
            color = QColor(pal.text if i == 0 else pal.text_muted)
            color.setAlpha(160 if i == 0 else 90)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(card.x() + 24, card.y() + 10 + i * 7, (card.width() - 34) * frac, 3), 1.5, 1.5)
        p.setBrush(QColor(pal.card_elevated))
        p.drawRoundedRect(QRectF(card.x() + 8, card.y() + 24, card.width() - 16, 9), 3, 3)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = self.isChecked()
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        bg = qcolor(t.accent, 0.11 if t.dark else 0.08) if selected else (QColor(t.card_hover) if self._hovered else QColor(t.card_elevated))
        border = QColor(t.accent) if selected else qcolor(t.border_strong if self._hovered else t.border)
        p.setPen(QPen(border, 1.4 if selected else 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 14.0, 14.0)

        preview = QRectF(12.0, 12.0, self.width() - 24.0, 56.0)
        clip = QPainterPath()
        clip.addRoundedRect(preview, 8.0, 8.0)
        p.save()
        p.setClipPath(clip)
        if self._key == "system":
            self._draw_mock(p, DARK, preview)
            right = QPainterPath()
            right.addRect(QRectF(preview.center().x(), preview.top(), preview.width() / 2.0, preview.height()))
            p.setClipPath(right, Qt.ClipOperation.IntersectClip)
            self._draw_mock(p, LIGHT, preview)
        else:
            self._draw_mock(p, DARK if self._key == "dark" else LIGHT, preview)
        p.restore()
        p.setPen(QPen(qcolor(t.border, 0.9), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(preview, 8.0, 8.0)

        # Label and selection indicator
        font = QFont(FONT_FAMILY)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        p.setFont(font)
        p.setPen(QColor(t.text if selected else t.text_secondary))
        p.drawText(QRectF(13.0, preview.bottom() + 9.0, self.width() - 44.0, 20.0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._title)
        cx = self.width() - 21.0
        cy = preview.bottom() + 19.0
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawEllipse(QRectF(cx - 7.5, cy - 7.5, 15.0, 15.0))
            pen = QPen(QColor(t.on_accent if t.dark else "#FFFFFF"), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath()
            path.moveTo(cx - 3.4, cy + 0.1)
            path.lineTo(cx - 0.8, cy + 2.7)
            path.lineTo(cx + 3.8, cy - 2.4)
            p.drawPath(path)
        else:
            p.setPen(QPen(qcolor(t.border_strong), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(cx - 6.5, cy - 6.5, 13.0, 13.0))
        if self.hasFocus():
            p.setPen(QPen(qcolor(t.accent, 0.85), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(2.0, 2.0, self.width() - 4.0, self.height() - 4.0), 12.5, 12.5)
        p.end()


def _setting_row(title: str, hint: str, control: QWidget, parent: QWidget | None = None) -> QWidget:
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 11, 0, 11)
    layout.setSpacing(18)
    text_col = QVBoxLayout()
    text_col.setContentsMargins(0, 0, 0, 0)
    text_col.setSpacing(3)
    text_col.addWidget(label(title, "SettingTitle"))
    hint_label = label(hint, "Small", wrap=True)
    hint_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    text_col.addWidget(hint_label)
    layout.addLayout(text_col, 1)
    layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


def _divider(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


def _os_label() -> str:
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.system()


class SettingsPage(QWidget):
    toast_requested = pyqtSignal(str, str)

    SECTIONS = (
        ("general", "General", "settings", "Appearance, startup, backend account, local proxies, and diagnostics."),
        ("operating", "Operating Mode", "shield", "Proxy mode versus VPN mode, the VPN implementation, and interface exclusions."),
        ("core", "Core Settings", "activity", "Logging and TCP behaviour for the v2ray core."),
        ("sniffing", "Sniffing", "wifi", "Domain sniffing, RouteOnly, and excluded domains."),
        ("multiplexing", "Multiplexing", "link", "Mux and its concurrency."),
        ("subscriptions", "Subscriptions", "refresh", "Automatic subscription updates and the preferred mode during updates."),
        ("routing", "Routing", "globe", "Rule-port split mode, GFWList updates, and custom RoutingA rules."),
        ("ports", "Ports & Network", "servers", "Local inbound ports and LAN sharing."),
        ("advanced", "Advanced", "more", "TinyTun options and the v2rayA core API port."),
    )

    def __init__(
        self,
        controller: BackendController,
        proxy_health: ProxyHealthService,
        tray_available: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PageRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.controller = controller
        self.proxy_health = proxy_health
        self.tray_available = bool(tray_available)
        self.settings = controller.settings
        self.autostart = AutostartManager()
        self._diag_running = False
        self._diag_pending = 0
        self._diag_wait_ports = False
        self._diag_last_run: datetime | None = None
        self._last_report = ""
        self._proxy_sig = None
        self._autostart_synced = False
        self._sync_autostart_state()

        # Backend-settings state
        self._category_pages: dict[str, ScrollPage] = {}
        self._category_buttons: dict[str, NavButton] = {}
        self._category_group = QButtonGroup(self)
        self._category_group.setExclusive(True)
        self._active_category = "general"
        self._errors: dict[str, QLabel] = {}
        self._apply_specs: list[tuple[str, ActionButton, str, str, str, str, bool]] = []
        self.apply_buttons: dict[str, ActionButton] = {}
        self._forms_sig = None
        self._loading_forms = False
        self._forms_dirty = False
        self._tun_controls: list[QWidget] = []
        self._api_unknown_services: list[str] = []
        self._last_policy = "proxy"

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 28)
        root.setSpacing(0)
        header = PageHeader(
            "Settings",
            "Appearance and startup, plus the real operating, core, routing, and port settings exposed by v2rayA.",
        )
        root.addWidget(header)
        root.addSpacing(16)

        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(16)

        rail = Card("Card", self)
        rail.setFixedWidth(194)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(8, 11, 8, 11)
        rail_layout.setSpacing(2)
        rail_layout.addWidget(label("CATEGORIES", "CardEyebrow"))
        rail_layout.addSpacing(4)
        for key, title, icon_name, _desc in self.SECTIONS:
            button = NavButton(f"settings_{key}", title, icon_name, "", rail)
            button.setFixedHeight(40)
            button.setToolTip(title)
            button.setAccessibleName(title)
            self._category_group.addButton(button)
            button.clicked.connect(lambda _checked=False, k=key: self.show_category(k))
            self._category_buttons[key] = button
            rail_layout.addWidget(button)
        rail_layout.addStretch(1)
        main_row.addWidget(rail, 0, Qt.AlignmentFlag.AlignTop)

        self._stack = QStackedWidget(self)
        self._stack.setObjectName("SettingsStack")
        main_row.addWidget(self._stack, 1)
        root.addLayout(main_row, 1)

        for key, title, _icon, description in self.SECTIONS:
            page = ScrollPage(self)
            page.body.setContentsMargins(0, 0, 8, 24)
            page.body.addWidget(label(title, "DialogTitle"))
            page.body.addWidget(label(description, "Small", wrap=True))
            page.body.addSpacing(14)
            self._category_pages[key] = page
            self._stack.addWidget(page)

        # General keeps the original page content and all existing controls.
        general = self._category_pages["general"]
        self.content = general.content
        self.body = general.body
        self.scroll = general.scroll

        self._build_appearance()
        self._build_startup()
        self._build_backend()
        self._build_proxies()
        self._build_diagnostics()

        footer = label(
            f"{APP_NAME} {APP_VERSION}  ·  Local-first  ·  Your VPN keeps running when this app closes.",
            "Hint",
            wrap=True,
        )
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addSpacing(18)
        self.body.addWidget(footer)
        self.body.addStretch(1)

        self._build_operating_mode()
        self._build_core_settings()
        self._build_sniffing()
        self._build_multiplexing()
        self._build_subscriptions()
        self._build_routing()
        self._build_ports_network()
        self._build_advanced()

        self._category_buttons["general"].setChecked(True)
        self._stack.setCurrentWidget(general)
        self._wire_form_dirty_signals()

        self.controller.state_changed.connect(self._on_controller_changed)
        self.proxy_health.changed.connect(self._on_health_changed)
        theme_manager().mode_changed.connect(self._on_mode_changed)
        theme_manager().changed.connect(self._on_theme_changed)
        self._sync_theme_choices()
        self._on_controller_changed()
        self._rebuild_proxy_rows()
        self._update_diagnostics()

    # ------------------------------------------------------------- categories
    def show_category(self, key: str) -> None:
        page = self._category_pages.get(key)
        if page is None:
            return
        self._active_category = key
        button = self._category_buttons.get(key)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        self._stack.setCurrentWidget(page)
        page.screenshot_scroll_to_top()
        # Switching categories only changes which persistent page is visible.
        # It deliberately does not re-read or rebuild forms: that would discard
        # unsaved edits and cause visible field churn while navigating.

    # ------------------------------------------------------------- autostart sync
    def _sync_autostart_state(self) -> None:
        actual = self.autostart.is_enabled()
        if self.settings.settings.launch_at_startup != actual:
            self.settings.update(launch_at_startup=actual)

    # ----------------------------------------------------------------- appearance
    def _build_appearance(self) -> None:
        card = Card("Card", self.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 18)
        layout.setSpacing(10)
        layout.addWidget(label("Appearance", "SectionTitle"))
        layout.addWidget(label("Pick a look for the app. “System” follows your XFCE desktop theme and updates when it changes.", "Small", wrap=True))
        layout.addSpacing(4)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        self.theme_choices: dict[str, ThemeChoice] = {}
        for key, title in (("dark", "Dark"), ("light", "Light"), ("system", "System")):
            choice = ThemeChoice(key, title, card)
            self._theme_group.addButton(choice)
            self.theme_choices[key] = choice
            choice.clicked.connect(lambda _checked=False, k=key: self._set_theme(k))
            row.addWidget(choice, 1)
        layout.addLayout(row)
        self.theme_hint = label("", "Hint")
        layout.addWidget(self.theme_hint)
        self.body.addWidget(card)
        self.body.addSpacing(14)

    def _sync_theme_choices(self) -> None:
        manager = theme_manager()
        mode = manager.mode
        for key, choice in self.theme_choices.items():
            choice.blockSignals(True)
            choice.setChecked(key == mode)
            choice.blockSignals(False)
            choice.update()
        self._update_theme_hint()

    def _update_theme_hint(self) -> None:
        manager = theme_manager()
        if manager.mode == "system":
            resolved = "Dark" if manager.effective_name == "dark" else "Light"
            text = f"System currently resolves to the {resolved.lower()} theme."
        else:
            text = f"The {manager.effective_name} theme is active."
        if hasattr(self, "theme_hint"):
            self.theme_hint.setText(text)

    def _set_theme(self, key: str) -> None:
        theme_manager().set_mode(key)
        self._sync_theme_choices()

    def _on_mode_changed(self, _mode: str) -> None:
        self._sync_theme_choices()

    def _on_theme_changed(self) -> None:
        self._update_theme_hint()

    # -------------------------------------------------------------------- startup
    def _build_startup(self) -> None:
        card = Card("Card", self.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 10)
        layout.setSpacing(2)
        layout.addWidget(label("Startup & tray", "SectionTitle"))
        layout.addWidget(label("Optional user-local conveniences. None of these touch the v2rayA service.", "Small", wrap=True))
        layout.addSpacing(4)

        self.launch_toggle = ToggleSwitch(bool(self.settings.settings.launch_at_startup), card)
        self.launch_toggle.setAccessibleName("Launch at startup")
        self.launch_toggle.toggled.connect(self._on_launch_toggled)
        launch_hint = (
            "Adds a user autostart entry at ~/.config/autostart/v2raya-desktop.desktop. "
            "It launches this app after you sign in; v2rayA itself is managed separately."
        )
        layout.addWidget(_setting_row("Launch at startup", launch_hint, self.launch_toggle, card))
        layout.addWidget(_divider(card))

        self.minimize_toggle = ToggleSwitch(bool(self.settings.settings.minimize_to_tray), card)
        self.minimize_toggle.setAccessibleName("Minimize to tray when closing the window")
        self.minimize_toggle.toggled.connect(self._on_minimize_toggled)
        minimize_hint = (
            "Closing the window hides V2RayA Desktop in the system tray instead of quitting. "
            "Your VPN and the v2rayA service always keep running. Use the tray menu's Quit to exit."
            if self.tray_available
            else "No system tray was detected in this session, so closing the window will quit the app. Your VPN keeps running."
        )
        layout.addWidget(_setting_row("Minimize to tray on close", minimize_hint, self.minimize_toggle, card))
        if not self.tray_available:
            self.minimize_toggle.setChecked(False)
            self.minimize_toggle.setEnabled(False)
        layout.addWidget(_divider(card))

        self.start_minimized_toggle = ToggleSwitch(bool(self.settings.settings.start_minimized), card)
        self.start_minimized_toggle.setAccessibleName("Start minimized at login")
        self.start_minimized_toggle.toggled.connect(self._on_start_minimized_toggled)
        start_hint = (
            "At login, start quietly in the tray instead of opening the window. "
            "Requires “Launch at startup” and a working system tray."
        )
        layout.addWidget(_setting_row("Start minimized at login", start_hint, self.start_minimized_toggle, card))
        self._sync_startup_controls()
        self.body.addWidget(card)
        self.body.addSpacing(14)

    def _sync_startup_controls(self) -> None:
        launch = bool(self.settings.settings.launch_at_startup)
        for toggle, value in ((self.launch_toggle, launch),):
            toggle.blockSignals(True)
            toggle.setChecked(value)
            toggle.blockSignals(False)
        self.launch_toggle.setEnabled(True)
        self.minimize_toggle.setEnabled(self.tray_available)
        if not self.tray_available:
            self.minimize_toggle.blockSignals(True)
            self.minimize_toggle.setChecked(False)
            self.minimize_toggle.blockSignals(False)
        self.start_minimized_toggle.setEnabled(bool(launch and self.tray_available))
        self.start_minimized_toggle.blockSignals(True)
        self.start_minimized_toggle.setChecked(bool(self.settings.settings.start_minimized and self.tray_available))
        self.start_minimized_toggle.blockSignals(False)

    def _revert_toggle(self, toggle: ToggleSwitch, previous: bool) -> None:
        toggle.blockSignals(True)
        toggle.setChecked(previous)
        toggle.blockSignals(False)
        toggle.update()

    def _on_launch_toggled(self, checked: bool) -> None:
        try:
            if checked:
                minimized = bool(self.settings.settings.start_minimized and self.tray_available)
                self.autostart.enable(minimized=minimized)
            else:
                self.autostart.disable()
        except AutostartError as exc:
            self._revert_toggle(self.launch_toggle, not checked)
            self.toast_requested.emit(str(exc), "error")
            return
        self.settings.update(launch_at_startup=bool(checked))
        self._sync_startup_controls()
        self.toast_requested.emit(
            "V2RayA Desktop will launch at login." if checked else "Launch at startup disabled.",
            "success",
        )

    def _on_start_minimized_toggled(self, checked: bool) -> None:
        if not self.settings.settings.launch_at_startup or not self.tray_available:
            self._revert_toggle(self.start_minimized_toggle, not checked)
            return
        try:
            self.autostart.sync_minimized(bool(checked))
        except AutostartError as exc:
            self._revert_toggle(self.start_minimized_toggle, not checked)
            self.toast_requested.emit(str(exc), "error")
            return
        self.settings.update(start_minimized=bool(checked))
        self._sync_startup_controls()
        self.toast_requested.emit(
            "At login, the app will start minimized in the tray." if checked else "At login, the app will open normally.",
            "success",
        )

    def _on_minimize_toggled(self, checked: bool) -> None:
        if not self.tray_available:
            self._revert_toggle(self.minimize_toggle, False)
            return
        self.settings.update(minimize_to_tray=bool(checked))
        self.toast_requested.emit(
            "Closing the window will keep V2RayA Desktop in the tray." if checked else "Closing the window will quit V2RayA Desktop. Your VPN stays connected.",
            "info",
        )

    # ------------------------------------------------- backend settings helpers
    def _tinytun_supported(self) -> bool:
        version = self.controller.version
        return bool(version is not None and version.tinytun_supported)

    def _section_card(self, key: str, title: str, subtitle: str = ""):
        page = self._category_pages[key]
        card = Card("Card", page.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 16)
        layout.setSpacing(4)
        layout.addWidget(label(title, "SectionTitle"))
        if subtitle:
            layout.addWidget(label(subtitle, "Small", wrap=True))
        layout.addSpacing(2)
        page.body.addWidget(card)
        page.body.addSpacing(14)
        return card, layout

    def _select(self, options, value: str, *, width: int = 250, name: str = "") -> SelectField:
        field = SelectField(options, value, accessible_name=name or "Select an option")
        field.setFixedWidth(width)
        return field

    def _line(self, text: str = "", *, placeholder: str = "", width: int | None = 150, name: str = "", validator=None) -> QLineEdit:
        edit = QLineEdit()
        edit.setObjectName("SettingInput")
        edit.setText(str(text))
        edit.setPlaceholderText(placeholder)
        edit.setAccessibleName(name or placeholder or "Text value")
        if width is not None:
            edit.setFixedWidth(width)
        if validator is not None:
            edit.setValidator(validator)
        return edit

    def _int_edit(self, text, low: int, high: int, *, width: int = 110, name: str = "", placeholder: str = "") -> QLineEdit:
        edit = self._line(str(text), placeholder=placeholder, width=width, name=name)
        edit.setValidator(QIntValidator(low, high, edit))
        return edit

    def _area(self, text: str = "", *, placeholder: str = "", height: int = 170, name: str = "") -> QPlainTextEdit:
        area = QPlainTextEdit()
        area.setObjectName("CodeArea")
        area.setPlainText(str(text))
        area.setPlaceholderText(placeholder)
        area.setFixedHeight(height)
        area.setAccessibleName(name or placeholder or "Text area")
        return area

    def _ensure_error(self, key: str, layout: QVBoxLayout | None = None) -> QLabel:
        err = self._errors.get(key)
        if err is None:
            err = label("", "InlineError", wrap=True)
            err.hide()
            self._errors[key] = err
        if layout is not None and err.parent() is None:
            layout.addWidget(err)
        elif layout is not None and err not in [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() is not None]:
            # Already parented to another layout in the same card; do not re-add.
            pass
        return err

    def _show_error(self, key: str, message: str) -> None:
        err = self._errors.get(key)
        if err is not None:
            err.setText(message)
            err.show()

    def _clear_error(self, key: str) -> None:
        err = self._errors.get(key)
        if err is not None:
            err.setText("")
            err.hide()

    def _register_button(
        self,
        key: str,
        button: ActionButton,
        default_text: str,
        busy_action: str,
        error_key: str,
        *,
        busy_text: str = "Applying…",
        tun_requires: bool = False,
    ) -> None:
        self._apply_specs.append((key, button, default_text, busy_text, busy_action, error_key, tun_requires))
        self.apply_buttons[key] = button
        handlers = {
            "operating_save": self._apply_operating,
            "core_save": self._apply_core,
            "sniff_save": self._apply_sniffing,
            "domains_save": self._apply_domains,
            "mux_save": self._apply_mux,
            "sub_save": self._apply_subscriptions,
            "routing_save": self._apply_routing,
            "routing_a_save": self._apply_routing_a,
            "ports_save": self._apply_ports,
            "network_save": self._apply_network,
            "tun_save": self._apply_tun,
            "api_save": self._apply_api,
            "gfw_update": self._update_gfwlist,
            "gfw_delete": self._delete_gfwlist,
        }
        handler = handlers.get(key)
        if handler is not None:
            button.clicked.connect(lambda _checked=False, h=handler: h())

    def _add_footer(
        self,
        layout: QVBoxLayout,
        *,
        key: str,
        error_key: str,
        button_text: str = "Save & apply",
        busy_action: str = "apply_setting",
        busy_text: str = "Applying…",
        note: str = "",
        tun_requires: bool = False,
    ) -> ActionButton:
        err = self._ensure_error(error_key, layout)
        # _ensure_error adds to the layout only when newly created; callers
        # always use a fresh error key for a fresh card.
        _ = err
        button = ActionButton(button_text, "PrimaryButton", height=36)
        self._register_button(key, button, button_text, busy_action, error_key, busy_text=busy_text, tun_requires=tun_requires)
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(12)
        if note:
            note_label = label(note, "Hint", wrap=True)
            row.addWidget(note_label, 1)
        else:
            row.addStretch(1)
        row.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(row)
        return button

    def _backend_ready(self, error_key: str) -> bool:
        c = self.controller
        if not c.is_authenticated or c.backend_state != "online":
            self._show_error(error_key, "v2rayA is currently unavailable. Reconnect before changing backend settings.")
            return False
        if c.busy_action is not None:
            self._show_error(error_key, "Wait for the current operation to finish before changing settings.")
            return False
        return True

    def _setting_loaded(self, error_key: str) -> bool:
        if not self._backend_ready(error_key):
            return False
        if not isinstance(self.controller.backend_setting, dict):
            self._show_error(error_key, "The current v2rayA settings haven't been loaded yet. Wait a moment and try again.")
            self.controller.refresh_backend_config()
            return False
        return True

    def _ports_loaded(self, error_key: str) -> bool:
        if not self._backend_ready(error_key):
            return False
        if not self.controller.ports_loaded:
            self._show_error(error_key, "The current v2rayA ports haven't been loaded yet. Wait a moment and try again.")
            try:
                self.controller._fetch_ports(self.controller._epoch)
            except Exception:
                pass
            return False
        return True

    def _confirm_restart(self, title: str, message: str) -> bool:
        dialog = ConfirmDialog(
            self.window(),
            title,
            message,
            confirm_text="Save & apply",
            icon_name="refresh",
            tone="warning",
            danger=False,
            width=510,
        )
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _apply_setting_values(self, key: str, values: dict, *, note: str = "") -> None:
        self._clear_error(key)
        if not self._setting_loaded(key):
            return
        current = self.controller.backend_setting or {}
        changed = {k: v for k, v in values.items() if current.get(k) != v}
        if not changed:
            self.toast_requested.emit("No changes to apply.", "info")
            return
        if self.controller.running:
            message = (
                "v2rayA will rewrite the core configuration and restart the running tunnel to apply this change. "
                "Your connection may drop briefly."
            )
            if note:
                message += "\n\n" + note
            if not self._confirm_restart("Apply these settings while connected?", message):
                return

        def done(ok: bool, msg: str) -> None:
            # The backend answered (success or terminal error): future config
            # refreshes may sync forms again.  Local validation errors return
            # before reaching this callback and keep the user's draft intact.
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.toast_requested.emit(msg or "Settings saved and applied.", "success")
            else:
                self._show_error(key, msg or "The settings couldn't be applied.")
                self.toast_requested.emit(msg or "The settings couldn't be applied.", "error")

        self.controller.apply_backend_setting(changed, done)

    def _apply_port_values(self, key: str, values: dict) -> None:
        self._clear_error(key)
        if not self._ports_loaded(key):
            return
        ports = self.controller.ports
        current = {
            "socks5": ports.socks5,
            "http": ports.http,
            "socks5WithPac": ports.socks5_with_pac,
            "httpWithPac": ports.http_with_pac,
            "vmess": ports.vmess,
        }
        changed = {k: v for k, v in values.items() if k in current and current[k] != v}
        if not changed:
            self.toast_requested.emit("No changes to apply.", "info")
            return
        if self.controller.running:
            message = (
                "v2rayA restarts its core to change listening ports, so the current tunnel will briefly drop and "
                "applications using the old local ports will lose their connection."
            )
            if not self._confirm_restart("Change ports while connected?", message):
                return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.toast_requested.emit(msg or "Ports saved and applied.", "success")
            else:
                self._show_error(key, msg or "The ports couldn't be applied.")
                self.toast_requested.emit(msg or "The ports couldn't be applied.", "error")

        self.controller.apply_backend_ports(changed, done)

    def _parse_int(self, edit: QLineEdit, key: str, name: str, low: int, high: int) -> int | None:
        raw = edit.text().strip()
        try:
            value = int(raw)
        except (TypeError, ValueError):
            self._show_error(key, f"{name} must be a whole number.")
            edit.setFocus()
            edit.selectAll()
            return None
        if value < low or value > high:
            self._show_error(key, f"{name} must be between {low} and {high}.")
            edit.setFocus()
            edit.selectAll()
            return None
        return value

    # ---------------------------------------------------------- operating mode
    def _build_operating_mode(self) -> None:
        card, layout = self._section_card(
            "operating",
            "Operating mode",
            "These are v2rayA's real transparent-proxy settings. The app never emulates a mode: it sends the values to v2rayA and re-reads them.",
        )
        active_row = QHBoxLayout()
        active_row.setContentsMargins(0, 4, 0, 2)
        active_row.setSpacing(8)
        active_row.addWidget(label("Currently active", "SettingTitle"))
        active_row.addStretch(1)
        self.mode_pill = Pill("Loading…", "neutral", dot=True, height=24)
        self.mode_pill.setAccessibleName("Currently active operating mode")
        active_row.addWidget(self.mode_pill)
        layout.addLayout(active_row)
        layout.addWidget(
            label(
                "Proxy mode leaves system traffic alone; apps connect through the local SOCKS5/HTTP ports. "
                "VPN mode makes v2rayA transparently route system traffic (or act as a gateway) using the VPN policy below. "
                "Changing the mode needs v2rayA to manage system routing and may require its root privileges; if v2rayA can't apply it, the error is shown here.",
                "Small",
                wrap=True,
            )
        )
        layout.addSpacing(4)
        self.mode_select = self._select([("proxy", "Proxy mode"), ("vpn", "VPN mode")], "proxy", name="Operating mode")
        self.mode_select.value_changed.connect(lambda _v: self._update_mode_controls())
        layout.addWidget(_setting_row("Mode", "Switch between local proxy mode and system-wide VPN (transparent proxy) mode.", self.mode_select, card))
        layout.addWidget(_divider(card))
        self.policy_select = self._select(self._policy_options(), "proxy", name="VPN traffic policy")
        self.policy_select.value_changed.connect(self._on_policy_changed)
        layout.addWidget(_setting_row("VPN traffic policy", "Only used in VPN mode. “All traffic” routes everything; the other choices use v2rayA's split-routing rules.", self.policy_select, card))
        layout.addWidget(_divider(card))
        self.type_select = self._select(self._type_options("redirect"), "redirect", name="VPN implementation")
        layout.addWidget(_setting_row("VPN implementation", "tproxy supports UDP but is not Docker-friendly; redirect is Docker-friendly but has no UDP. TUN (TinyTun) is offered only when v2rayA reports TinyTun support.", self.type_select, card))
        layout.addWidget(_divider(card))
        self.ipforward_toggle = ToggleSwitch(False, card)
        self.ipforward_toggle.setAccessibleName("IP forwarding")
        layout.addWidget(_setting_row("IP forwarding", "Asks v2rayA to enable kernel IP forwarding (needed when other devices use this machine as a gateway). v2rayA writes the system setting; this may require root privileges.", self.ipforward_toggle, card))
        layout.addWidget(_divider(card))
        self.excluded_interfaces = self._line("", placeholder="docker*,veth*,wg*,ppp*,br-*", width=250, name="Excluded interface prefixes")
        layout.addWidget(_setting_row("Excluded interface prefixes", "For tproxy/redirect: interface name prefixes (comma-separated, wildcards like * allowed) that should bypass the transparent proxy.", self.excluded_interfaces, card))
        self._add_footer(
            layout,
            key="operating_save",
            error_key="operating",
            note="Saving while connected asks for confirmation first; v2rayA restarts the core to apply mode changes.",
        )
        self._update_mode_controls()

    def _policy_options(self, current: str = "") -> list[tuple[str, str]]:
        options = [("proxy", "All traffic"), ("whitelist", "All except CN sites"), ("gfwlist", "GFWList sites only"), ("pac", "Follow rule-port split mode")]
        if current and current not in {"close", *dict(options)}:
            options.append((current, f"{current} (current)"))
        return options

    def _type_options(self, current: str = "") -> list[tuple[str, str]]:
        version = self.controller.version
        if version is not None and version.lite:
            options = [("system_proxy", "system proxy")]
        else:
            options = [("tproxy", "tproxy — UDP; not Docker-friendly"), ("redirect", "redirect — Docker-friendly; no UDP")]
            if self._tinytun_supported():
                options.append(("tun", "tun (TinyTun)"))
        allow_system = not (version and version.is_root and version.os_name in {"linux", "darwin"})
        if allow_system and "system_proxy" not in {v for v, _t in options}:
            options.append(("system_proxy", "system proxy"))
        if current and current not in {v for v, _t in options}:
            options.append((current, f"{current} (current)"))
        return options

    def _on_policy_changed(self, value: str) -> None:
        if value in TRANSPARENT_POLICIES:
            self._last_policy = value

    def _update_mode_controls(self) -> None:
        vpn = self.mode_select.value() == "vpn"
        self.policy_select.setEnabled(vpn)
        self.type_select.setEnabled(vpn)
        self.excluded_interfaces.setEnabled(vpn)
        version = self.controller.version
        if version is not None and version.lite:
            self.ipforward_toggle.setEnabled(False)
            self.ipforward_toggle.setToolTip("IP forwarding is not available in v2rayA's lite variant.")
        else:
            self.ipforward_toggle.setEnabled(True)
            self.ipforward_toggle.setToolTip("")

    # -------------------------------------------------------------------- core
    def _build_core_settings(self) -> None:
        card, layout = self._section_card("core", "Core settings", "Logging and TCP behaviour. v2rayA restarts a running core when these are applied.")
        self.log_level_select = self._select([("trace", "Trace"), ("debug", "Debug"), ("info", "Info"), ("warn", "Warn"), ("error", "Error")], "info", name="Core log level")
        layout.addWidget(_setting_row("Log level", "Verbosity of v2rayA/core logging. Trace and debug are useful while diagnosing a connection; they produce much more log output.", self.log_level_select, card))
        layout.addWidget(_divider(card))
        self.tfo_select = self._select([("default", "Keep system default"), ("yes", "Enabled"), ("no", "Disabled")], "default", name="TCP Fast Open")
        layout.addWidget(_setting_row("TCP Fast Open", "Reduces TCP handshake latency but adds a traffic characteristic and may not work on every kernel. “Keep system default” leaves the decision to v2rayA.", self.tfo_select, card))
        self._add_footer(layout, key="core_save", error_key="core", note="Saving while connected asks for confirmation; v2rayA restarts the core.")

    # ----------------------------------------------------------------- sniffing
    def _build_sniffing(self) -> None:
        card, layout = self._section_card("sniffing", "Sniffing", "Sniffing lets v2rayA inspect inbound traffic to route domains correctly. Disabling it can break some domain-based rules.")
        self.sniff_select = self._select(
            [("disable", "Off"), ("http,tls", "HTTP + TLS"), ("http,tls,quic", "HTTP + TLS + QUIC")],
            "http,tls,quic",
            name="Inbound sniffing",
        )
        self.sniff_select.value_changed.connect(lambda _v: self._update_sniff_controls())
        layout.addWidget(_setting_row("Sniffing", "Which inbound traffic types v2rayA sniffs. The default is HTTP + TLS + QUIC.", self.sniff_select, card))
        layout.addWidget(_divider(card))
        self.route_only_toggle = ToggleSwitch(False, card)
        self.route_only_toggle.setAccessibleName("Route only")
        layout.addWidget(_setting_row("RouteOnly", "When sniffing is on, route using the sniffed domain without changing the destination address. Leave off unless you need it.", self.route_only_toggle, card))
        self._add_footer(layout, key="sniff_save", error_key="sniffing", note="Saving while connected asks for confirmation; v2rayA restarts the core.")

        card2, layout2 = self._section_card("sniffing", "Excluded domains", "Domains that should not be sniffed or routed by domain. One domain per line (for example example.com).")
        self.domains_edit = self._area("", placeholder="example.com\n*.example.net", height=110, name="Excluded domains")
        layout2.addWidget(self.domains_edit)
        self._add_footer(
            layout2,
            key="domains_save",
            error_key="domains",
            button_text="Save excluded domains",
            busy_action="apply_domains",
            note="This separate v2rayA setting is saved immediately and applies when v2rayA next generates the core configuration.",
        )
        self._update_sniff_controls()

    def _update_sniff_controls(self) -> None:
        self.route_only_toggle.setEnabled(self.sniff_select.value() != "disable")
        self.route_only_toggle.setToolTip("" if self.route_only_toggle.isEnabled() else "RouteOnly only applies while sniffing is enabled.")

    # -------------------------------------------------------------- multiplexing
    def _build_multiplexing(self) -> None:
        card, layout = self._section_card("multiplexing", "Multiplexing", "Mux reuses a TCP connection for multiple requests. It is mainly useful for VMess and can reduce throughput for streaming, downloading, and speed tests.")
        self.mux_toggle = ToggleSwitch(False, card)
        self.mux_toggle.setAccessibleName("Multiplexing")
        self.mux_toggle.toggled.connect(lambda _v: self._update_mux_controls())
        layout.addWidget(_setting_row("Mux", "Turn multiplexing on or off for the core.", self.mux_toggle, card))
        layout.addWidget(_divider(card))
        self.mux_input = self._int_edit("8", 1, 1024, width=110, name="Mux concurrency")
        layout.addWidget(_setting_row("Concurrency", "Number of multiplexed connections to keep open (1–1024). Only editable while Mux is on. v2rayA rejects values outside this range.", self.mux_input, card))
        self._add_footer(layout, key="mux_save", error_key="mux", note="Saving while connected asks for confirmation; v2rayA restarts the core.")
        self._update_mux_controls()

    def _update_mux_controls(self) -> None:
        self.mux_input.setEnabled(self.mux_toggle.isChecked())
        self.mux_input.setToolTip("")

    # ------------------------------------------------------------- subscriptions
    def _build_subscriptions(self) -> None:
        card, layout = self._section_card(
            "subscriptions",
            "Subscriptions",
            "Control v2rayA's own subscription updater. The app does not run an update timer or change your update interval behind your back.",
        )
        self.sub_update_mode = self._select(self._auto_update_options(), "none", name="Automatic subscription updates")
        self.sub_update_mode.value_changed.connect(lambda _v: self._update_subscription_controls())
        layout.addWidget(_setting_row("Automatic updates", "Off; update when the v2rayA service starts; or update at a fixed interval. This is v2rayA's setting and ticker.", self.sub_update_mode, card))
        layout.addWidget(_divider(card))
        self.sub_interval = self._int_edit("0", 0, 8760, width=110, name="Subscription update interval (hours)")
        layout.addWidget(_setting_row("Update interval (hours)", "Hours between automatic updates when “At intervals” is selected (1–8760). If auto-update is off, the current value is kept unchanged.", self.sub_interval, card))
        layout.addWidget(_divider(card))
        self.proxy_update_mode = self._select(self._proxy_update_options(), "direct", name="Mode when updating subscriptions and GFWList")
        layout.addWidget(_setting_row("Mode when updating", "Which outbound v2rayA uses when downloading subscriptions and GFWList: direct, through the proxy, or following the rule-port split mode.", self.proxy_update_mode, card))
        self._add_footer(layout, key="sub_save", error_key="subscriptions", note="Saving while connected asks for confirmation; v2rayA restarts the core.")
        self._update_subscription_controls()

    def _auto_update_options(self, current: str = "") -> list[tuple[str, str]]:
        options = [("none", "Off"), ("auto_update", "On service start"), ("auto_update_at_intervals", "At intervals")]
        if current and current not in {v for v, _t in options}:
            options.append((current, f"{current} (current)"))
        return options

    def _proxy_update_options(self, current: str = "", *, direct_label: str = "Direct") -> list[tuple[str, str]]:
        options = [("direct", direct_label), ("proxy", "Through the proxy (global)"), ("pac", "Follow rule-port split mode")]
        if current and current not in {v for v, _t in options}:
            options.append((current, f"{current} (current)"))
        return options

    def _update_subscription_controls(self) -> None:
        self.sub_interval.setEnabled(self.sub_update_mode.value() == "auto_update_at_intervals")
        self.sub_interval.setToolTip("" if self.sub_interval.isEnabled() else "Only used when automatic updates are set to At intervals.")

    # ------------------------------------------------------------------- routing
    def _build_routing(self) -> None:
        card, layout = self._section_card(
            "routing",
            "Rule port and automatic updates",
            "v2rayA's rule port (default 20172) uses a split mode. The custom RoutingA rules below can be used when the rule-port mode is set to “Custom RoutingA rules”.",
        )
        self.pac_mode_select = self._select(
            [("whitelist", "Whitelist — proxy except CN sites"), ("gfwlist", "GFWList — proxy GFWList sites only"), ("routingA", "Custom RoutingA rules")],
            "whitelist",
            width=300,
            name="Rule-port split mode",
        )
        layout.addWidget(_setting_row("Rule-port split mode", "How v2rayA splits traffic arriving on the rule port (HTTP + PAC). RoutingA is the custom rule language.", self.pac_mode_select, card))
        layout.addWidget(_divider(card))
        self.gfw_update_mode = self._select(self._auto_update_options(), "none", name="Automatic GFWList updates")
        self.gfw_update_mode.value_changed.connect(lambda _v: self._update_routing_controls())
        layout.addWidget(_setting_row("Automatic GFWList updates", "Off; update GFWList when the v2rayA service starts; or update at a fixed interval.", self.gfw_update_mode, card))
        layout.addWidget(_divider(card))
        self.gfw_interval = self._int_edit("0", 0, 8760, width=110, name="GFWList update interval (hours)")
        layout.addWidget(_setting_row("GFWList update interval (hours)", "Hours between automatic GFWList updates when “At intervals” is selected (1–8760). If auto-update is off, the current value is kept unchanged.", self.gfw_interval, card))
        self._add_footer(layout, key="routing_save", error_key="routing", note="Saving while connected asks for confirmation; v2rayA restarts the core.")

        card2, layout2 = self._section_card("routing", "GFWList data", "v2rayA downloads and stores GFWList locally. Updating can take a while; removing it can break GFWList-based routing.")
        self.gfw_local_label = label("Local GFWList: unknown", "Small")
        self.gfw_remote_label = label("Latest available: unknown", "Small")
        layout2.addWidget(self.gfw_local_label)
        layout2.addWidget(self.gfw_remote_label)
        layout2.addSpacing(4)
        self.gfw_link = self._line("", placeholder="Optional custom download link (empty = default source)", width=None, name="GFWList download link")
        layout2.addWidget(self.gfw_link)
        gfw_err = self._ensure_error("gfwlist", layout2)
        _ = gfw_err
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(8)
        row.addWidget(label("Manual update now is separate from the automatic-update mode above.", "Hint", wrap=True), 1)
        self.gfw_update_button = ActionButton("Update GFWList", "SecondaryButton", icon_name="download", height=36)
        self._register_button("gfw_update", self.gfw_update_button, "Update GFWList", "update_gfwlist", "gfwlist", busy_text="Updating…")
        self.gfw_delete_button = ActionButton("Remove local", "DangerGhostButton", icon_name="trash", height=36)
        self._register_button("gfw_delete", self.gfw_delete_button, "Remove local", "update_gfwlist", "gfwlist", busy_text="Removing…")
        row.addWidget(self.gfw_update_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.gfw_delete_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout2.addLayout(row)

        card3, layout3 = self._section_card(
            "routing",
            "Custom RoutingA rules",
            "The actual RoutingA rule text stored by v2rayA. Saving validates it with v2rayA's parser and does not restart the core; the rules take effect the next time v2rayA generates the core configuration (for example on reconnect or when another core setting is applied).",
        )
        self.routing_a_edit = self._area("", placeholder="default: proxy\n# rules, e.g. domain(domain:example.com)->direct", height=190, name="RoutingA rules")
        layout3.addWidget(self.routing_a_edit)
        self._add_footer(
            layout3,
            key="routing_a_save",
            error_key="routing_a",
            button_text="Save rules",
            busy_action="apply_routing",
            note="No core restart here. The rules apply on the next configuration generation.",
        )
        self._update_routing_controls()

    def _update_routing_controls(self) -> None:
        self.gfw_interval.setEnabled(self.gfw_update_mode.value() == "auto_update_at_intervals")
        self.gfw_interval.setToolTip("" if self.gfw_interval.isEnabled() else "Only used when automatic GFWList updates are set to At intervals.")

    # -------------------------------------------------------------- ports/network
    def _build_ports_network(self) -> None:
        card, layout = self._section_card(
            "ports",
            "Local proxy ports",
            "The real port values from v2rayA. 0 disables an inbound. Changing a port while connected restarts the core and changes the local endpoints.",
        )
        self.port_edits: dict[str, QLineEdit] = {}
        hints = {
            "socks5": "SOCKS5 proxy port. Default 20170.",
            "http": "HTTP proxy port. Default 20171.",
            "socks5WithPac": "SOCKS5 + PAC inbound. Default 0 (disabled).",
            "httpWithPac": "Rule/HTTP + PAC port used by the rule-split mode. Default 20172.",
            "vmess": "VLESS/VMess gRPC inbound. Default 0 (disabled); enabling can prompt v2rayA to generate a VMess link.",
        }
        for index, key in enumerate(PORT_KEYS):
            if index:
                layout.addWidget(_divider(card))
            edit = self._int_edit("0", 0, 65535, width=110, name=f"{PORT_LABELS[key]} port")
            self.port_edits[key] = edit
            layout.addWidget(_setting_row(f"{PORT_LABELS[key]} port", hints[key], edit, card))
        self.local_ports_note = label(
            "v2rayA 2.4.20 does not expose a separate bind-address option for these inbounds; they are served locally. "
            "Use “Share local proxies with the LAN” below to expose them beyond loopback. The web service address is changed separately under General → v2rayA backend.",
            "Hint",
            wrap=True,
        )
        layout.addWidget(self.local_ports_note)
        self._add_footer(
            layout,
            key="ports_save",
            error_key="ports",
            button_text="Save ports",
            busy_action="apply_ports",
            note="Each enabled port must be unique and must not be the v2rayA web service port. Saving while connected asks for confirmation.",
        )

        card2, layout2 = self._section_card("ports", "LAN sharing", "Network exposure for the local proxy ports.")
        self.port_sharing_toggle = ToggleSwitch(False, card2)
        self.port_sharing_toggle.setAccessibleName("Share local proxies with the LAN")
        layout2.addWidget(_setting_row("Share local proxies with the LAN", "Allows other devices on your local network to use this machine's proxy ports. Leave off unless you intend to share the proxy.", self.port_sharing_toggle, card2))
        self._add_footer(layout2, key="network_save", error_key="network", note="Saving while connected asks for confirmation; v2rayA restarts the core.")

    # ------------------------------------------------------------------ advanced
    def _build_advanced(self) -> None:
        card, layout = self._section_card(
            "advanced",
            "TUN (TinyTun)",
            "Options for VPN mode when the implementation is set to tun. They are stored by v2rayA but only take effect in TUN mode.",
        )
        self.tun_note = label("", "Small", wrap=True)
        layout.addWidget(self.tun_note)
        self.tun_auto_route_toggle = ToggleSwitch(True, card)
        self.tun_auto_route_toggle.setAccessibleName("TUN automatic routing")
        layout.addWidget(_setting_row("Auto route", "Let TinyTun configure system routes itself. If off, v2rayA requires custom setup/teardown scripts to route traffic.", self.tun_auto_route_toggle, card))
        layout.addWidget(_divider(card))
        self.tun_bypass = self._line("", placeholder="docker*, vmnet*", width=250, name="TUN bypass interfaces")
        layout.addWidget(_setting_row("Bypass interfaces", "Comma-separated interface names or glob patterns excluded from TUN. Leave empty for none.", self.tun_bypass, card))
        layout.addWidget(_divider(card))
        self.tun_process_backend = self._select([("", "TUN (default, /proc lookup)"), ("ebpf", "eBPF (cgroupv2)")], "", width=250, name="TUN process exclusion backend")
        layout.addWidget(_setting_row("Process exclusion backend", "Linux only: how TinyTun looks up processes to exclude. eBPF needs tinytun-ebpf.o at /usr/lib/tinytun/.", self.tun_process_backend, card))
        layout.addWidget(_divider(card))
        self.tun_exclude = self._line("", placeholder="firefox, chrome", width=250, name="TUN excluded processes")
        layout.addWidget(_setting_row("Excluded processes", "Extra process names to bypass TUN, separated by commas or newlines.", self.tun_exclude, card))
        layout.addWidget(_divider(card))
        self.tun_shell_type = self._line("", placeholder="sh / bash", width=160, name="TUN route shell type")
        layout.addWidget(_setting_row("Route shell type", "Optional interpreter for the custom route scripts (for example sh or bash).", self.tun_shell_type, card))
        layout.addWidget(_divider(card))
        self.tun_shell_path = self._line("", placeholder="/bin/sh", width=250, name="TUN route shell path")
        layout.addWidget(_setting_row("Route shell path", "Optional full path to the interpreter used for the custom route scripts.", self.tun_shell_path, card))
        layout.addWidget(_divider(card))
        self.tun_setup = self._area("", placeholder="# optional setup script", height=64, name="TUN setup script")
        layout.addWidget(label("Setup script", "SettingTitle"))
        layout.addWidget(label("Optional custom command run when TinyTun starts. Only used when Auto route is off or when you need custom routing.", "Small", wrap=True))
        layout.addWidget(self.tun_setup)
        layout.addWidget(_divider(card))
        self.tun_teardown = self._area("", placeholder="# optional teardown script", height=64, name="TUN teardown script")
        layout.addWidget(label("Teardown script", "SettingTitle"))
        layout.addWidget(label("Optional custom command run when TinyTun stops.", "Small", wrap=True))
        layout.addWidget(self.tun_teardown)
        self.tun_controls = [
            self.tun_auto_route_toggle,
            self.tun_bypass,
            self.tun_process_backend,
            self.tun_exclude,
            self.tun_shell_type,
            self.tun_shell_path,
            self.tun_setup,
            self.tun_teardown,
        ]
        self._add_footer(
            layout,
            key="tun_save",
            error_key="tun",
            note="Saving while connected asks for confirmation; v2rayA restarts the core.",
            tun_requires=True,
        )

        card2, layout2 = self._section_card(
            "advanced",
            "v2rayA core API",
            "The internal v2ray API used by v2rayA's observatory. It is separate from the v2rayA web service port. Leave 0/empty unless you know you need it.",
        )
        self.api_port_input = self._int_edit("0", 0, 65535, width=110, name="v2ray API port")
        layout2.addWidget(_setting_row("API port", "Port for the core's internal API. 0 keeps it disabled. Changing this while connected restarts the core.", self.api_port_input, card2))
        layout2.addWidget(_divider(card2))
        self.api_service_checks: dict[str, CheckBox] = {}
        layout2.addWidget(label("API services", "SettingTitle"))
        layout2.addWidget(label("HandlerService serves the API, LoggerService forwards core logs, StatsService exposes statistics. LoggerService is added by v2rayA when the API port changes.", "Small", wrap=True))
        services_row = QHBoxLayout()
        services_row.setContentsMargins(0, 4, 0, 0)
        services_row.setSpacing(12)
        for service in API_SERVICES:
            check = CheckBox(service, False, card2)
            check.setAccessibleName(f"{service} API service")
            self.api_service_checks[service] = check
            services_row.addWidget(check)
        services_row.addStretch(1)
        layout2.addLayout(services_row)
        self._add_footer(
            layout2,
            key="api_save",
            error_key="api",
            button_text="Save API settings",
            busy_action="apply_ports",
            note="Saving while connected asks for confirmation; v2rayA restarts the core.",
        )

    # ------------------------------------------------------------ sync controls
    def _backend_forms_sig(self):
        c = self.controller
        version = c.version
        settings = dict(c.backend_setting) if isinstance(c.backend_setting, dict) else None
        return (
            settings,
            repr(c.ports),
            c.routing_a,
            c.domains_excluded,
            c.local_gfwlist_version,
            c.remote_gfwlist_version,
            bool(version.tinytun_supported) if version else False,
            bool(version.lite) if version else False,
            bool(version.is_root) if version else False,
            version.os_name if version else "",
        )

    def _wire_form_dirty_signals(self) -> None:
        """Track user edits in backend form controls so refreshes never discard them."""
        for key, page in self._category_pages.items():
            if key == "general":
                continue
            for field in page.findChildren(SelectField):
                field.value_changed.connect(self._mark_forms_dirty)
            for edit in page.findChildren(QLineEdit):
                # The GFWList link is an action input, not a persisted form
                # field: it must not keep unsaved-edit protection alive or block
                # a post-update refresh.  All other line edits are form values.
                if edit is getattr(self, "gfw_link", None):
                    continue
                # Sync uses setText while _loading_forms is true, so textChanged
                # is safe here and also catches paste/programmatic test edits.
                edit.textChanged.connect(self._mark_forms_dirty)
            for area in page.findChildren(QPlainTextEdit):
                area.textChanged.connect(self._mark_forms_dirty)
            for toggle in page.findChildren(ToggleSwitch):
                toggle.toggled.connect(self._mark_forms_dirty)
            for check in page.findChildren(CheckBox):
                check.toggled.connect(self._mark_forms_dirty)

    def _mark_forms_dirty(self, *_args) -> None:
        if self._loading_forms:
            return
        self._forms_dirty = True

    def _sync_backend_forms_if_changed(self) -> None:
        sig = self._backend_forms_sig()
        if sig == self._forms_sig:
            self._sync_apply_controls()
            return
        if self._forms_dirty and self.controller.is_authenticated:
            # Keep the user's unsaved edits on screen.  A successful apply or a
            # terminal backend error clears this flag and triggers a fresh sync.
            self._sync_apply_controls()
            return
        self._forms_sig = sig
        self._sync_backend_forms()
        self._sync_apply_controls()

    @staticmethod
    def _set_toggle(toggle: ToggleSwitch, checked: bool) -> None:
        toggle.blockSignals(True)
        toggle.setChecked(bool(checked))
        toggle.blockSignals(False)
        toggle.update()

    def _sync_backend_forms(self) -> None:
        if not hasattr(self, "mode_select"):
            return
        self._loading_forms = True
        try:
            c = self.controller
            s = c.backend_setting if isinstance(c.backend_setting, dict) else {}
            version = c.version

            transparent = str(s.get("transparent") or "close")
            mode = "proxy" if transparent == "close" else "vpn"
            if transparent != "close":
                if transparent in TRANSPARENT_POLICIES:
                    self._last_policy = transparent
                self.policy_select.set_options(self._policy_options(transparent), transparent)
            else:
                self.policy_select.set_options(self._policy_options(), self._last_policy)
            self.mode_select.set_options([("proxy", "Proxy mode"), ("vpn", "VPN mode")], mode)
            current_type = str(s.get("transparentType") or "redirect")
            if version is not None and version.lite:
                # v2rayA's lite variant only supports system_proxy; mirror its web UI.
                current_type = "system_proxy"
            self.type_select.set_options(self._type_options(current_type), current_type)
            self._set_toggle(self.ipforward_toggle, bool(s.get("ipforward")))
            self.excluded_interfaces.setText(str(s.get("tproxyExcludedInterfaces") or ""))
            if transparent == "close":
                self.mode_pill.set("Active: Proxy mode", "accent", dot=True)
            else:
                type_label = dict(self.type_select.options()).get(current_type, current_type)
                self.mode_pill.set(f"Active: VPN mode · {type_label.split(' —')[0]}", "accent", dot=True)
            self._update_mode_controls()

            self.log_level_select.set_options([(x, x.capitalize()) for x in LOG_LEVELS], str(s.get("logLevel") or "info"))
            self.tfo_select.set_options(
                [("default", "Keep system default"), ("yes", "Enabled"), ("no", "Disabled")],
                str(s.get("tcpFastOpen") or "default"),
            )

            sniff = str(s.get("inboundSniffing") or "http,tls,quic")
            self.sniff_select.set_options(
                [("disable", "Off"), ("http,tls", "HTTP + TLS"), ("http,tls,quic", "HTTP + TLS + QUIC")],
                sniff,
            )
            self._set_toggle(self.route_only_toggle, bool(s.get("routeOnly")))
            self._update_sniff_controls()

            self._set_toggle(self.mux_toggle, str(s.get("muxOn") or "no") == "yes")
            self.mux_input.setText(str(s.get("mux") if s.get("mux") is not None else 8))
            self._update_mux_controls()

            self.sub_update_mode.set_options(self._auto_update_options(str(s.get("subscriptionAutoUpdateMode") or "none")), str(s.get("subscriptionAutoUpdateMode") or "none"))
            self.sub_interval.setText(str(s.get("subscriptionAutoUpdateIntervalHour") if s.get("subscriptionAutoUpdateIntervalHour") is not None else 0))
            direct_label = "Direct" if (transparent == "close" or (version is not None and version.lite)) else "Follow the VPN/transparent mode"
            self.proxy_update_mode.set_options(
                self._proxy_update_options(str(s.get("proxyModeWhenSubscribe") or "direct"), direct_label=direct_label),
                str(s.get("proxyModeWhenSubscribe") or "direct"),
            )
            self._update_subscription_controls()

            pac_options = [("whitelist", "Whitelist — proxy except CN sites"), ("gfwlist", "GFWList — proxy GFWList sites only"), ("routingA", "Custom RoutingA rules")]
            pac_current = str(s.get("pacMode") or "whitelist")
            if pac_current not in {v for v, _t in pac_options}:
                pac_options.append((pac_current, f"{pac_current} (current)"))
            self.pac_mode_select.set_options(pac_options, pac_current)
            self.gfw_update_mode.set_options(self._auto_update_options(str(s.get("pacAutoUpdateMode") or "none")), str(s.get("pacAutoUpdateMode") or "none"))
            self.gfw_interval.setText(str(s.get("pacAutoUpdateIntervalHour") if s.get("pacAutoUpdateIntervalHour") is not None else 0))
            self._update_routing_controls()
            self.gfw_local_label.setText(f"Local GFWList: {c.local_gfwlist_version or 'not present'}")
            self.gfw_remote_label.setText(f"Latest available from v2rayA: {c.remote_gfwlist_version or 'unknown'}")

            self.routing_a_edit.setPlainText(str(c.routing_a or ""))
            self.domains_edit.setPlainText(str(c.domains_excluded or ""))

            if c.ports_loaded or c.ports is not None:
                ports = c.ports
                for key, edit in self.port_edits.items():
                    value = {
                        "socks5": ports.socks5,
                        "http": ports.http,
                        "socks5WithPac": ports.socks5_with_pac,
                        "httpWithPac": ports.http_with_pac,
                        "vmess": ports.vmess,
                    }.get(key, 0)
                    edit.setText(str(value))
                self._set_toggle(self.port_sharing_toggle, bool(s.get("portSharing")))
                self.api_port_input.setText(str(ports.api_port))
                unknown = [svc for svc in ports.api_services if svc not in API_SERVICES]
                self._api_unknown_services = unknown
                for service, check in self.api_service_checks.items():
                    check.blockSignals(True)
                    check.setChecked(service in ports.api_services)
                    check.blockSignals(False)

            self._set_toggle(self.tun_auto_route_toggle, bool(s.get("tunAutoRoute", True)))
            self.tun_bypass.setText(str(s.get("tunBypassInterfaces") or ""))
            self.tun_process_backend.set_options([("", "TUN (default, /proc lookup)"), ("ebpf", "eBPF (cgroupv2)")], str(s.get("tunProcessBackend") or ""))
            self.tun_exclude.setText(str(s.get("tunExcludeProcesses") or ""))
            self.tun_shell_type.setText(str(s.get("tunRouteShellType") or ""))
            self.tun_shell_path.setText(str(s.get("tunRouteShellPath") or ""))
            self.tun_setup.setPlainText(str(s.get("tunSetupScript") or ""))
            self.tun_teardown.setPlainText(str(s.get("tunTeardownScript") or ""))
            tun_ok = os_name_ok = bool(version and version.tinytun_supported)
            for control in self.tun_controls:
                control.setEnabled(tun_ok)
            self.tun_note.setText(
                "TinyTun support is reported by v2rayA; these options are active in VPN mode with the tun implementation."
                if tun_ok
                else "TinyTun is not integrated in this v2rayA build (tinytunSupported is false). These options are unavailable and their current values are preserved."
            )
            if version is not None and version.lite:
                self.ipforward_toggle.setEnabled(False)
                self.ipforward_toggle.setToolTip("IP forwarding is not available in v2rayA's lite variant.")
            else:
                self.ipforward_toggle.setEnabled(True)
                self.ipforward_toggle.setToolTip("")
            _ = os_name_ok
        finally:
            self._loading_forms = False
            self._forms_dirty = False

    def _sync_apply_controls(self) -> None:
        c = self.controller
        online = c.is_authenticated and c.backend_state == "online"
        busy = c.busy_action
        tun_ok = self._tinytun_supported()
        for _key, button, default, busy_text, busy_action, _err, tun_requires in self._apply_specs:
            allowed = online and busy is None
            if tun_requires and not tun_ok:
                allowed = False
            button.setEnabled(allowed)
            if busy == busy_action and allowed is False and (not tun_requires or tun_ok):
                button.setText(busy_text)
            else:
                button.setText(default)
            if not online:
                button.setToolTip("Connect to v2rayA to change backend settings.")
            elif busy is not None:
                button.setToolTip("Wait for the current operation to finish.")
            elif tun_requires and not tun_ok:
                button.setToolTip("TinyTun is not supported by this v2rayA build.")
            else:
                button.setToolTip("")

    # --------------------------------------------------------- apply handlers
    def _apply_operating(self) -> None:
        key = "operating"
        self._clear_error(key)
        mode = self.mode_select.value()
        transparent = "close" if mode == "proxy" else self.policy_select.value()
        values = {
            "transparent": transparent,
            "transparentType": self.type_select.value(),
            "ipforward": self.ipforward_toggle.isChecked(),
            "tproxyExcludedInterfaces": self.excluded_interfaces.text().strip(),
        }
        self._apply_setting_values("operating", values)

    def _apply_core(self) -> None:
        self._apply_setting_values("core", {"logLevel": self.log_level_select.value(), "tcpFastOpen": self.tfo_select.value()})

    def _apply_sniffing(self) -> None:
        self._apply_setting_values("sniffing", {"inboundSniffing": self.sniff_select.value(), "routeOnly": self.route_only_toggle.isChecked()})

    def _apply_domains(self) -> None:
        key = "domains"
        self._clear_error(key)
        if not self._backend_ready(key):
            return
        if self.controller.domains_excluded is None:
            self._show_error(key, "The current excluded-domains value hasn't been loaded yet. Wait a moment and try again.")
            self.controller.refresh_backend_config()
            return
        text = self.domains_edit.toPlainText()
        if text == self.controller.domains_excluded:
            self.toast_requested.emit("No changes to apply.", "info")
            return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.toast_requested.emit(msg or "Excluded domains saved.", "success")
            else:
                self._show_error(key, msg or "The excluded domains couldn't be saved.")
                self.toast_requested.emit(msg or "The excluded domains couldn't be saved.", "error")

        self.controller.apply_domains_excluded(text, done)

    def _apply_mux(self) -> None:
        key = "mux"
        self._clear_error(key)
        mux_on = self.mux_toggle.isChecked()
        if not mux_on:
            values = {"muxOn": "no"}
        else:
            value = self._parse_int(self.mux_input, key, "Mux concurrency", 1, 1024)
            if value is None:
                return
            values = {"muxOn": "yes", "mux": value}
        # Preserve the stored concurrency value when mux is off.
        if not mux_on and self.controller.backend_setting is not None:
            values["mux"] = self.controller.backend_setting.get("mux", 8)
        self._apply_setting_values(key, values)

    def _apply_subscriptions(self) -> None:
        key = "subscriptions"
        self._clear_error(key)
        mode = self.sub_update_mode.value()
        interval = self._parse_int(self.sub_interval, key, "Subscription update interval (hours)", 0, 8760)
        if interval is None:
            return
        if mode == "auto_update_at_intervals" and interval < 1:
            self._show_error(key, "Subscription update interval must be at least 1 hour when automatic updates are on.")
            self.sub_interval.setFocus()
            return
        self._apply_setting_values(
            key,
            {
                "subscriptionAutoUpdateMode": mode,
                "subscriptionAutoUpdateIntervalHour": interval,
                "proxyModeWhenSubscribe": self.proxy_update_mode.value(),
            },
        )

    def _apply_routing(self) -> None:
        key = "routing"
        self._clear_error(key)
        mode = self.gfw_update_mode.value()
        interval = self._parse_int(self.gfw_interval, key, "GFWList update interval (hours)", 0, 8760)
        if interval is None:
            return
        if mode == "auto_update_at_intervals" and interval < 1:
            self._show_error(key, "GFWList update interval must be at least 1 hour when automatic updates are on.")
            self.gfw_interval.setFocus()
            return
        self._apply_setting_values(
            key,
            {
                "pacMode": self.pac_mode_select.value(),
                "pacAutoUpdateMode": mode,
                "pacAutoUpdateIntervalHour": interval,
            },
        )

    def _apply_routing_a(self) -> None:
        key = "routing_a"
        self._clear_error(key)
        if not self._backend_ready(key):
            return
        if self.controller.routing_a is None:
            self._show_error(key, "The current RoutingA rules haven't been loaded yet. Wait a moment and try again.")
            self.controller.refresh_backend_config()
            return
        text = self.routing_a_edit.toPlainText()
        if text == self.controller.routing_a:
            self.toast_requested.emit("No changes to apply.", "info")
            return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.toast_requested.emit(msg or "RoutingA rules saved.", "success")
            else:
                self._show_error(key, msg or "RoutingA rejected those rules.")
                self.toast_requested.emit(msg or "RoutingA rejected those rules.", "error")

        self.controller.apply_routing_a(text, done)

    def _apply_ports(self) -> None:
        key = "ports"
        self._clear_error(key)
        values: dict[str, int] = {}
        for field, edit in self.port_edits.items():
            value = self._parse_int(edit, key, f"{PORT_LABELS[field]} port", 0, 65535)
            if value is None:
                return
            values[field] = value
        self._apply_port_values(key, values)

    def _apply_network(self) -> None:
        self._apply_setting_values("network", {"portSharing": self.port_sharing_toggle.isChecked()})

    def _apply_tun(self) -> None:
        key = "tun"
        self._clear_error(key)
        if not self._tinytun_supported():
            self._show_error(key, "TinyTun is not supported by this v2rayA build.")
            return
        values = {
            "tunAutoRoute": self.tun_auto_route_toggle.isChecked(),
            "tunBypassInterfaces": self.tun_bypass.text().strip(),
            "tunProcessBackend": self.tun_process_backend.value(),
            "tunExcludeProcesses": self.tun_exclude.text().strip(),
            "tunRouteShellType": self.tun_shell_type.text().strip(),
            "tunRouteShellPath": self.tun_shell_path.text().strip(),
            "tunSetupScript": self.tun_setup.toPlainText(),
            "tunTeardownScript": self.tun_teardown.toPlainText(),
        }
        self._apply_setting_values("tun", values)

    def _apply_api(self) -> None:
        key = "api"
        self._clear_error(key)
        if not self._ports_loaded(key):
            return
        port = self._parse_int(self.api_port_input, key, "v2ray API port", 0, 65535)
        if port is None:
            return
        services = [svc for svc, check in self.api_service_checks.items() if check.isChecked()]
        services += self._api_unknown_services
        current = self.controller.ports
        values = {"api": {"port": port, "services": services}}
        if current.api_port == port and sorted(set(current.api_services)) == sorted(set(services)):
            self.toast_requested.emit("No changes to apply.", "info")
            return
        if self.controller.running and not self._confirm_restart(
            "Change the core API while connected?",
            "v2rayA restarts the core to change the internal API port/services. The current tunnel may drop briefly.",
        ):
            return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.toast_requested.emit(msg or "API settings saved and applied.", "success")
            else:
                self._show_error(key, msg or "The API settings couldn't be applied.")
                self.toast_requested.emit(msg or "The API settings couldn't be applied.", "error")

        self.controller.apply_backend_ports(values, done)

    def _update_gfwlist(self) -> None:
        key = "gfwlist"
        self._clear_error(key)
        if not self._backend_ready(key):
            return
        link = self.gfw_link.text().strip()
        if link and not (link.startswith("http://") or link.startswith("https://")):
            self._show_error(key, "Enter an http:// or https:// download link, or leave it empty for the default source.")
            self.gfw_link.setFocus()
            return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.gfw_link.clear()
                self.controller.refresh_backend_config()
                self.toast_requested.emit(msg or "GFWList updated.", "success")
            else:
                self._show_error(key, msg or "GFWList couldn't be updated.")
                self.toast_requested.emit(msg or "GFWList couldn't be updated.", "error")

        self.controller.update_gfwlist(link, done)

    def _delete_gfwlist(self) -> None:
        key = "gfwlist"
        self._clear_error(key)
        if not self._backend_ready(key):
            return
        dialog = ConfirmDialog(
            self.window(),
            "Remove local GFWList data?",
            "v2rayA will delete its local GFWList data. Routing modes that depend on GFWList (GFWList split mode, VPN policy “GFWList sites only”, or the GFWList auto-update) may fail or stop working until you update it again.",
            confirm_text="Remove local data",
            icon_name="trash",
            tone="danger",
            danger=True,
            width=500,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        def done(ok: bool, msg: str) -> None:
            self._forms_dirty = False
            if ok:
                self._clear_error(key)
                self.controller.refresh_backend_config()
                self.toast_requested.emit(msg or "Local GFWList data removed.", "success")
            else:
                self._show_error(key, msg or "The local GFWList data couldn't be removed.")
                self.toast_requested.emit(msg or "The local GFWList data couldn't be removed.", "error")

        self.controller.delete_gfwlist(done)

    # -------------------------------------------------------------------- backend
    def _build_backend(self) -> None:
        card = Card("Card", self.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 18)
        layout.setSpacing(10)
        layout.addWidget(label("v2rayA backend", "SectionTitle"))
        layout.addWidget(
            label(
                "This app is a client for the v2rayA service already running on this machine. It never installs, starts, stops, or restarts that system service. Backend settings in the other categories are changed only through v2rayA's own API when you apply them.",
                "Small",
                wrap=True,
            )
        )
        layout.addSpacing(2)

        status_row = QWidget(card)
        status_layout = QHBoxLayout(status_row)
        status_layout.setContentsMargins(0, 6, 0, 8)
        status_layout.setSpacing(10)
        self.backend_dot = Dot("accent", 8, status_row, ring=True)
        status_layout.addWidget(self.backend_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_text = QVBoxLayout()
        status_text.setContentsMargins(0, 0, 0, 0)
        status_text.setSpacing(2)
        self.backend_title = label("Checking v2rayA…", "SettingTitle")
        self.backend_sub = label("", "Small", wrap=True)
        status_text.addWidget(self.backend_title)
        status_text.addWidget(self.backend_sub)
        status_layout.addLayout(status_text, 1)
        self.change_backend_button = ActionButton("Change address", "SecondaryButton", height=34)
        self.change_backend_button.clicked.connect(self._change_backend)
        status_layout.addWidget(self.change_backend_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(status_row)
        layout.addWidget(_divider(card))

        account_row = QWidget(card)
        account_layout = QHBoxLayout(account_row)
        account_layout.setContentsMargins(0, 9, 0, 2)
        account_layout.setSpacing(10)
        account_layout.addWidget(IconBadge("user", "neutral", size=34, icon_size=17, parent=account_row), 0, Qt.AlignmentFlag.AlignVCenter)
        account_text = QVBoxLayout()
        account_text.setContentsMargins(0, 0, 0, 0)
        account_text.setSpacing(2)
        account_text.addWidget(label("Session", "SettingTitle"))
        self.session_label = label("Checking session…", "Small", wrap=True)
        account_text.addWidget(self.session_label)
        account_layout.addLayout(account_text, 1)
        self.sign_out_button = ActionButton("Sign out", "DangerGhostButton", icon_name="logout", height=34)
        self.sign_out_button.setToolTip("Forget this app's saved session. Your VPN connection keeps running.")
        self.sign_out_button.clicked.connect(self._sign_out)
        account_layout.addWidget(self.sign_out_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(account_row)
        self.body.addWidget(card)
        self.body.addSpacing(14)

    def _change_backend(self) -> None:
        if self.controller.mutation_in_flight:
            self.toast_requested.emit("Wait for the current action to finish.", "info")
            return
        dialog = BackendAddressDialog(self.window(), self.controller.backend_url)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.url:
            try:
                self.controller.set_backend_url(dialog.url)
            except ValueError as exc:
                self.toast_requested.emit(str(exc), "error")

    def _sign_out(self) -> None:
        if self.controller.mutation_in_flight:
            self.toast_requested.emit("Wait for the current action to finish.", "info")
            return
        dialog = ConfirmDialog(
            self.window(),
            "Sign out of V2RayA Desktop?",
            "This forgets the saved session in this app. It does not disconnect your VPN, stop the v2rayA service, or change any v2rayA settings.",
            confirm_text="Sign out",
            icon_name="logout",
            tone="warning",
            danger=False,
            width=470,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.logout()

    # ---------------------------------------------------------------------- proxies
    def _build_proxies(self) -> None:
        card = Card("Card", self.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 15)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(3)
        titles.addWidget(label("Local proxies", "SectionTitle"))
        titles.addWidget(label("v2rayA exposes these local inbounds. Copy an address to use it in other apps.", "Small", wrap=True))
        top.addLayout(titles, 1)
        self.proxy_check_button = ActionButton("Check availability", "SecondaryButton", icon_name="refresh", height=34)
        self.proxy_check_button.clicked.connect(self._check_proxy_ports)
        top.addWidget(self.proxy_check_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(top)
        layout.addSpacing(2)
        self._proxy_rows_layout = QVBoxLayout()
        self._proxy_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._proxy_rows_layout.setSpacing(0)
        layout.addLayout(self._proxy_rows_layout)
        self.proxy_footer = label("", "Hint", wrap=True)
        layout.addSpacing(4)
        layout.addWidget(self.proxy_footer)
        layout.addWidget(
            label("These endpoints are shown for convenience. Edit the ports under Ports & Network; availability means the local port accepts TCP connections.", "Hint", wrap=True)
        )
        self.body.addWidget(card)
        self.body.addSpacing(14)

    def _check_proxy_ports(self) -> None:
        self.proxy_health.check_now()

    def _on_health_changed(self) -> None:
        self._rebuild_proxy_rows()
        self._update_diagnostics()
        if self._diag_wait_ports and not self.proxy_health.checking:
            self._diag_wait_ports = False
            self._diag_done_one()

    def _rebuild_proxy_rows(self) -> None:
        health = self.proxy_health
        endpoints = health.endpoints
        statuses = tuple((ep.key, health.status_for(ep.key)) for ep in endpoints)
        sig = (health.checking, tuple((ep.key, ep.label, ep.address, ep.is_default, ep.description) for ep in endpoints), statuses, health.last_checked, self.controller.ports_loaded)
        if sig == self._proxy_sig:
            return
        self._proxy_sig = sig
        _clear_layout(self._proxy_rows_layout)
        if not endpoints:
            empty = label("No local proxy inbounds are enabled in v2rayA.", "Small", wrap=True)
            empty.setContentsMargins(0, 8, 0, 8)
            self._proxy_rows_layout.addWidget(empty)
        for index, ep in enumerate(endpoints):
            row = QWidget(self.content)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 8, 0, 8)
            row_layout.setSpacing(10)
            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(1)
            text_col.addWidget(label(ep.label, "SettingTitle"))
            desc = ep.description or ("Default v2rayA inbound" if ep.is_default else "Local inbound")
            if ep.is_default:
                desc += " (default)"
            text_col.addWidget(label(desc, "Hint"))
            row_layout.addLayout(text_col, 1)
            row_layout.addWidget(label(ep.address, "Mono"), 0, Qt.AlignmentFlag.AlignVCenter)
            if health.checking:
                pill = Pill("Checking", "accent", dot=True, height=22)
            elif health.status_for(ep.key) is True:
                pill = Pill("Available", "success", dot=True, height=22)
            elif health.status_for(ep.key) is False:
                pill = Pill("Unavailable", "error", dot=True, height=22)
            else:
                pill = Pill("Not checked", "neutral", dot=True, height=22)
            row_layout.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
            copy_btn = IconButton("copy", f"Copy {ep.label} address", size=30, icon_size=15, icon_role="secondary", parent=row)
            copy_btn.clicked.connect(lambda _checked=False, address=ep.address: self._copy(address))
            row_layout.addWidget(copy_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            self._proxy_rows_layout.addWidget(row)
            if index < len(endpoints) - 1:
                self._proxy_rows_layout.addWidget(_divider(row))
        if health.checking:
            footer = "Checking TCP reachability…"
        elif health.last_checked is not None:
            footer = f"Last checked at {health.last_checked.strftime('%H:%M')}. TCP reachability only — no traffic is sent through the proxy."
        else:
            footer = "Not checked yet. Run a check to see whether these local ports are accepting connections."
        if not self.controller.ports_loaded:
            footer += " Default v2rayA ports are shown until the backend reports its live ports."
        self.proxy_footer.setText(footer)
        self.proxy_check_button.setEnabled(not health.checking and bool(endpoints))
        self.proxy_check_button.setText("Checking…" if health.checking else "Check availability")

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.toast_requested.emit(f"Copied {text}", "info")

    # ----------------------------------------------------------------- diagnostics
    def _build_diagnostics(self) -> None:
        card = Card("Card", self.content)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 17, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(label("Diagnostics", "SectionTitle"))
        layout.addWidget(
            label(
                "A local health check. Copied reports omit tokens, passwords, server addresses, share links, subscription URLs, and keyring details.",
                "Small",
                wrap=True,
            )
        )
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 2)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(9)
        grid.setColumnMinimumWidth(0, 132)
        grid.setColumnStretch(1, 1)
        self.diag_values: dict[str, object] = {}
        rows = [
            ("backend", "Backend"),
            ("v2raya", "v2rayA version"),
            ("connection", "Connection"),
            ("routing", "Routing"),
            ("session", "Session"),
            ("application", "Application"),
        ]
        for index, (key, title) in enumerate(rows):
            title_label = label(title, "Small")
            title_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            value_label = label("—", "Small", wrap=True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(title_label, index, 0)
            grid.addWidget(value_label, index, 1)
            self.diag_values[key] = value_label
        layout.addLayout(grid)
        layout.addWidget(_divider(card))
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(8)
        self.run_diag_button = ActionButton("Run diagnostics", "PrimaryButton", icon_name="activity", height=36)
        self.run_diag_button.clicked.connect(self._run_diagnostics)
        buttons.addWidget(self.run_diag_button)
        self.copy_report_button = ActionButton("Copy report", "SecondaryButton", icon_name="copy", height=36)
        self.copy_report_button.clicked.connect(self._copy_report)
        buttons.addWidget(self.copy_report_button)
        buttons.addStretch(1)
        self.diag_last_label = label("Not run yet", "Hint")
        buttons.addWidget(self.diag_last_label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(buttons)
        self.body.addWidget(card)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_autostart_state()
        self._sync_startup_controls()
        c = self.controller
        # Re-read real backend values when Settings is opened, unless the user
        # has unsaved edits in a backend form (preserve drafts and avoid churn).
        if not self._forms_dirty and c.is_authenticated and c.backend_state == "online" and c.busy_action is None:
            c.refresh_backend_config()
        if self.proxy_health.endpoints and self.proxy_health.last_checked is None and not self.proxy_health.checking:
            self.proxy_health.check_now()

    def _on_controller_changed(self) -> None:
        if not self.controller.is_authenticated:
            self._forms_dirty = False
        self._update_backend_card()
        self._update_diagnostics()
        self.sign_out_button.setEnabled(self.controller.is_authenticated and not self.controller.busy_action)
        self.change_backend_button.setEnabled(not self.controller.mutation_in_flight)
        self._sync_startup_controls()
        self._sync_backend_forms_if_changed()

    def _update_backend_card(self) -> None:
        c = self.controller
        state = c.backend_state
        if state == "online":
            self.backend_dot.set_role("success")
            self.backend_title.setText("Connected to v2rayA")
            version = f"v2rayA {c.version.version}" if c.version and c.version.version else "v2rayA"
            self.backend_sub.setText(f"{c.backend_url}  ·  {version}")
        elif state == "offline":
            self.backend_dot.set_role("warning")
            self.backend_title.setText("v2rayA is unreachable")
            self.backend_sub.setText(f"{c.backend_url}  ·  Retrying automatically")
        elif state == "incompatible":
            self.backend_dot.set_role("error")
            self.backend_title.setText("That address isn't v2rayA")
            self.backend_sub.setText(f"{c.backend_url}  ·  {c.backend_error or 'Check the address'}")
        else:
            self.backend_dot.set_role("accent")
            self.backend_title.setText("Checking v2rayA…")
            self.backend_sub.setText(c.backend_url)
        if c.is_authenticated:
            storage = c.credentials.backend_description if c.session_persisted else (
                "System keyring unavailable — this session lives in memory only" if not c.credentials.available else "Session not remembered — it lives in memory until you close the app"
            )
            self.session_label.setText(f"Signed in to this app. {storage}.")
        else:
            self.session_label.setText("Not signed in.")

    def _update_diagnostics(self) -> None:
        if not hasattr(self, "diag_values"):
            return
        c = self.controller
        state_labels = {
            "connected": "Connected",
            "connecting": "Connecting",
            "reconnecting": "Reconnecting",
            "disconnecting": "Disconnecting",
            "error": "Error",
            "disconnected": "Disconnected",
        }
        version = c.version.version if c.version and c.version.version else ""
        if c.backend_state == "online":
            backend_val = f"Online  ·  {c.backend_url}"
        elif c.backend_state == "checking":
            backend_val = f"Checking  ·  {c.backend_url}"
        elif c.backend_state == "incompatible":
            backend_val = f"Not v2rayA  ·  {c.backend_url}"
        else:
            backend_val = f"Unreachable  ·  {c.backend_url}"
        if c.backend_state == "online" and c.running:
            core = "waiting for network" if c.network_paused else "running"
        elif c.backend_state == "online":
            core = "stopped"
        else:
            core = "unknown"
        v2raya_val = f"{('v2rayA ' + version) if version else 'v2rayA (version unknown)'}  ·  core {core}"
        if c.version and not c.version.core_version_valid:
            v2raya_val += "  ·  core version check failed"
        if c.is_authenticated and c.backend_state == "online":
            conn = state_labels.get(c.connection_state, c.connection_state.title())
            selected = c.proxy_selected
            if selected:
                names = ", ".join(s.display_name for s in selected[:2])
                extra = f" +{len(selected) - 2} more" if len(selected) > 2 else ""
                conn += f"  ·  {len(selected)} selected  ·  {names}{extra}"
            else:
                conn += "  ·  no server selected"
        else:
            conn = "Unavailable while signed out or offline"
        if c.routing_setting:
            profile, transparent = routing_summary(c.routing_setting)
            routing_val = f"Profile: {profile}  ·  Transparent proxy: {transparent}"
        elif c.backend_state == "online":
            routing_val = "Not loaded yet — run diagnostics"
        else:
            routing_val = "Unknown while the backend is offline"
        if c.is_authenticated:
            session_val = "Signed in  ·  " + (
                c.session_storage_label if c.session_persisted else ("memory only" if not c.credentials.available else "not remembered")
            )
        else:
            session_val = "Not signed in"
        app_val = f"{APP_NAME} {APP_VERSION}  ·  Qt {QT_VERSION_STR}  ·  PyQt {PYQT_VERSION_STR}  ·  tray {'available' if self.tray_available else 'unavailable'}"
        values = {
            "backend": backend_val,
            "v2raya": v2raya_val,
            "connection": conn,
            "routing": routing_val,
            "session": session_val,
            "application": app_val,
        }
        for key, value in values.items():
            widget = self.diag_values.get(key)
            if widget is not None:
                widget.setText(value)
        if self._diag_last_run is not None:
            self.diag_last_label.setText(f"Last run {self._diag_last_run.strftime('%H:%M:%S')}")
        self.run_diag_button.setEnabled(not self._diag_running)
        self.run_diag_button.setText("Running…" if self._diag_running else "Run diagnostics")

    def _run_diagnostics(self) -> None:
        if self._diag_running:
            return
        self._diag_running = True
        self._diag_pending = 0
        self._diag_wait_ports = False
        self._update_diagnostics()
        c = self.controller
        online = c.is_authenticated and c.backend_state == "online"
        if online:
            self._diag_pending += 2
            c.refresh_now(manual=True, on_done=lambda _ok, _msg: self._diag_done_one())
            c.refresh_routing_info(on_done=lambda _ok, _msg: self._diag_done_one())
        if self.proxy_health.endpoints:
            self._diag_pending += 1
            self._diag_wait_ports = True
            if not self.proxy_health.checking:
                self.proxy_health.check_now()
            # If check_now() emitted its final signal synchronously, _on_health_changed
            # already consumed the pending port check.
        if self._diag_pending <= 0:
            self._finish_diagnostics()

    def _diag_done_one(self) -> None:
        if not self._diag_running:
            return
        self._diag_pending = max(0, self._diag_pending - 1)
        if self._diag_pending == 0:
            self._finish_diagnostics()

    def _finish_diagnostics(self) -> None:
        self._diag_running = False
        self._diag_last_run = datetime.now()
        self._update_diagnostics()

    def _copy_report(self) -> None:
        report = self._build_report()
        self._last_report = report
        QApplication.clipboard().setText(report)
        self.toast_requested.emit("Diagnostic report copied — no credentials included.", "info")

    def _build_report(self) -> str:
        c = self.controller
        state_labels = {
            "connected": "connected",
            "connecting": "connecting",
            "reconnecting": "reconnecting",
            "disconnecting": "disconnecting",
            "error": "error",
            "disconnected": "disconnected",
        }
        lines = [f"{APP_NAME} diagnostics", f"Generated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}", ""]
        lines.append(f"App: {APP_NAME} {APP_VERSION}; Qt {QT_VERSION_STR}; PyQt {PYQT_VERSION_STR}")
        lines.append(f"System: {_os_label()}; {platform.system()} {platform.release()}; {platform.machine()}; Python {platform.python_version()}")
        lines.append(f"Desktop: {__import__('os').environ.get('XDG_CURRENT_DESKTOP', 'unknown')}; tray: {'available' if self.tray_available else 'unavailable'}")
        lines.append("")
        lines.append(f"Backend address: {c.backend_url}")
        lines.append(f"Backend status: {c.backend_state}")
        lines.append(f"v2rayA version: {c.version.version if c.version and c.version.version else 'unknown'}; core version check: {'ok' if c.version and c.version.core_version_valid else 'not ok'}")
        lines.append(f"Core status: {'running' if c.running else 'stopped'}; network paused: {c.network_paused}")
        if c.is_authenticated and c.backend_state == "online":
            conn = state_labels.get(c.connection_state, c.connection_state)
            selected = c.proxy_selected
            protocols = sorted({s.protocol_label for s in selected})
            lines.append(f"Connection: {conn}; selected nodes: {len(selected)}; protocols: {', '.join(protocols) if protocols else 'none'}")
        else:
            lines.append("Connection: unavailable (signed out or backend offline)")
        if c.routing_setting:
            profile, transparent = routing_summary(c.routing_setting)
            lines.append(f"Routing profile: {profile}; transparent proxy: {transparent}")
        else:
            lines.append("Routing profile: not loaded")
        lines.append(f"Session: {'signed in' if c.is_authenticated else 'signed out'}; token storage: {'system keyring' if c.session_persisted else ('not persisted' if c.credentials.available else 'keyring unavailable')}")
        lines.append("")
        lines.append("Local proxies (TCP reachability):")
        endpoints = self.proxy_health.endpoints
        if endpoints:
            for ep in endpoints:
                if self.proxy_health.checking:
                    state = "checking"
                elif self.proxy_health.status_for(ep.key) is True:
                    state = "reachable"
                elif self.proxy_health.status_for(ep.key) is False:
                    state = "not reachable"
                else:
                    state = "not checked"
                lines.append(f"  {ep.label}: {ep.address} — {state}")
        else:
            lines.append("  none reported")
        lines.append("")
        lines.append("Sensitive details omitted: passwords, session tokens, keyring identifiers, server addresses,")
        lines.append("share links, subscription URLs and provider quota identities.")
        return "\n".join(lines) + "\n"
