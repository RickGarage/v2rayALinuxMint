"""About: identity, behavior, limitations, shortcuts, and credits."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ... import APP_DESCRIPTION, APP_NAME, APP_VERSION
from ...services.controller import BackendController
from .. import icons
from ..components import ActionButton, Card, IconBadge, IconWidget, Pill, ThemedShadow, label
from ..theme import FONT_FAMILY
from .common import PageHeader, ScrollPage

try:
    from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
except Exception:  # pragma: no cover
    PYQT_VERSION_STR = "6"
    QT_VERSION_STR = "6"


def _info_row(icon_name: str, tone: str, title: str, body: str, parent: QWidget | None = None) -> QWidget:
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(11)
    layout.addWidget(IconBadge(icon_name, tone, size=34, icon_size=17, parent=row), 0, Qt.AlignmentFlag.AlignTop)
    text_col = QVBoxLayout()
    text_col.setContentsMargins(0, 1, 0, 0)
    text_col.setSpacing(2)
    text_col.addWidget(label(title, "SettingTitle", wrap=True))
    text_col.addWidget(label(body, "Small", wrap=True))
    layout.addLayout(text_col, 1)
    return row


def _shortcut_row(keys: list[str], description: str, parent: QWidget | None = None) -> QWidget:
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 3, 0, 3)
    layout.setSpacing(5)
    for key in keys:
        layout.addWidget(label(key, "KeyCap"))
    layout.addSpacing(5)
    layout.addWidget(label(description, "Small"), 1)
    return row


class AboutPage(ScrollPage):
    toast_requested = pyqtSignal(str, str)
    navigate_requested = pyqtSignal(str)

    def __init__(self, controller: BackendController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        header = PageHeader("About", "A local-first desktop for your existing v2rayA service.")
        self.body.addWidget(header)
        self.body.addSpacing(18)

        # Hero card
        hero = Card("Card", self.content, shadow=True)
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(24, 22, 24, 22)
        hero_layout.setSpacing(20)
        hero_layout.addWidget(icons.AppLogo(88, hero), 0, Qt.AlignmentFlag.AlignTop)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(6)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title_label = label("V2RayA Desktop", "PageTitle")
        self.version_pill = Pill(f"v{APP_VERSION}", "accent", height=24)
        title_row.addWidget(title_label)
        title_row.addWidget(self.version_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        text_col.addLayout(title_row)
        text_col.addWidget(
            label(
                "A calm, native Linux client for the v2rayA service you already trust. It reads real backend state, manages your servers, and stays out of the way of your connection.",
                "Secondary",
                wrap=True,
            )
        )
        text_col.addSpacing(4)
        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 0, 0, 0)
        button_row.setSpacing(8)
        self.open_panel_button = ActionButton("Open v2rayA panel", "SecondaryButton", icon_name="external", height=36)
        self.open_panel_button.setToolTip("Open the existing v2rayA web interface in your default browser.")
        self.open_panel_button.clicked.connect(self._open_panel)
        button_row.addWidget(self.open_panel_button)
        self.copy_version_button = ActionButton("Copy version info", "SecondaryButton", icon_name="copy", height=36)
        self.copy_version_button.clicked.connect(self._copy_version)
        button_row.addWidget(self.copy_version_button)
        diagnostics_button = ActionButton("Diagnostics", "GhostButton", icon_name="arrow-right", height=36)
        diagnostics_button.clicked.connect(lambda: self.navigate_requested.emit("settings"))
        button_row.addWidget(diagnostics_button)
        button_row.addStretch(1)
        text_col.addLayout(button_row)
        hero_layout.addLayout(text_col, 1)
        self.hero = hero
        self.body.addWidget(hero)
        self.body.addSpacing(14)

        # Two-column cards
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(14)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(14)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(14)

        how_card = Card("Card", self.content)
        how_layout = QVBoxLayout(how_card)
        how_layout.setContentsMargins(20, 17, 20, 17)
        how_layout.setSpacing(13)
        how_layout.addWidget(label("How it works", "SectionTitle"))
        how_layout.addWidget(
            _info_row(
                "link",
                "accent",
                "Talks to your existing backend",
                "Uses v2rayA's local REST API. This app never installs, starts, stops, or replaces the v2rayA service; settings change only when you explicitly save them.",
                how_card,
            )
        )
        how_layout.addWidget(
            _info_row(
                "shield-check",
                "success",
                "Your VPN outlives this window",
                "Closing V2RayA Desktop or choosing Quit only ends this client. The tunnel and the v2rayA service keep running.",
                how_card,
            )
        )
        how_layout.addWidget(
            _info_row(
                "lock",
                "accent",
                "Credentials stay local",
                "Your password goes only to v2rayA. Only the session token is remembered, in your system keyring — never in a file or a log.",
                how_card,
            )
        )
        how_layout.addWidget(
            _info_row(
                "activity",
                "warning",
                "Honest numbers only",
                "Traffic shows real system I/O and provider-reported quota. Per-tunnel throughput isn't exposed by v2rayA 2.4.20, so it isn't shown.",
                how_card,
            )
        )
        left.addWidget(how_card)

        shortcuts_card = Card("Card", self.content)
        shortcuts_layout = QVBoxLayout(shortcuts_card)
        shortcuts_layout.setContentsMargins(20, 17, 20, 15)
        shortcuts_layout.setSpacing(6)
        shortcuts_layout.addWidget(label("Keyboard shortcuts", "SectionTitle"))
        shortcuts_layout.addWidget(label("Small, focused, and reachable without the mouse.", "Small", wrap=True))
        shortcuts_layout.addSpacing(5)
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "1"], "Dashboard", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "2"], "Servers", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "3"], "Traffic", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "4"], "Settings", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "5"], "About", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Ctrl", "R"], "Refresh backend state", shortcuts_card))
        shortcuts_layout.addWidget(_shortcut_row(["Esc"], "Close a dialog", shortcuts_card))
        left.addWidget(shortcuts_card)
        left.addStretch(1)

        good_card = Card("Card", self.content)
        good_layout = QVBoxLayout(good_card)
        good_layout.setContentsMargins(20, 17, 20, 17)
        good_layout.setSpacing(13)
        good_layout.addWidget(label("Good to know", "SectionTitle"))
        good_layout.addWidget(
            _info_row(
                "servers",
                "accent",
                "Default proxy group",
                "Choosing a server sets v2rayA's default “proxy” group to that node. Routing rules and other proxy groups are untouched.",
                good_card,
            )
        )
        good_layout.addWidget(
            _info_row(
                "globe",
                "neutral",
                "Ports change only when you ask",
                "Local ports are read from v2rayA and edited under Settings → Ports & Network. Saving validates conflicts and never silently overwrites an existing port.",
                good_card,
            )
        )
        good_layout.addWidget(
            _info_row(
                "settings",
                "accent",
                "Real backend settings, not mock-ups",
                "Settings reads and writes v2rayA's own endpoints for operating mode, logging, sniffing, Mux, subscriptions, GFWList, RoutingA, ports, TinyTun, and the core API. Unsupported options stay disabled instead of pretending.",
                good_card,
            )
        )
        good_layout.addWidget(
            _info_row(
                "wifi",
                "warning",
                "Built for this backend",
                "Verified against v2rayA 2.4.20. Older or newer versions may lack some endpoints; the app reports that instead of guessing.",
                good_card,
            )
        )
        good_layout.addWidget(
            _info_row(
                "info",
                "accent",
                "Nothing leaves this machine",
                "No cloud, no analytics, no update pings. Opening the v2rayA panel uses your default browser; subscriptions are fetched by v2rayA.",
                good_card,
            )
        )
        right.addWidget(good_card)

        credits_card = Card("Card", self.content)
        credits_layout = QVBoxLayout(credits_card)
        credits_layout.setContentsMargins(20, 17, 20, 17)
        credits_layout.setSpacing(8)
        credits_layout.addWidget(label("Credits & craft", "SectionTitle"))
        credits_layout.addWidget(
            label(
                "Made with Qt 6 and PyQt6. The “Converging Route” application mark and all interface icons are original SVG artwork created for this project — no stock VPN imagery.",
                "Small",
                wrap=True,
            )
        )
        credits_layout.addSpacing(2)
        tech_row = QHBoxLayout()
        tech_row.setContentsMargins(0, 0, 0, 0)
        tech_row.setSpacing(6)
        for text in (f"Qt {QT_VERSION_STR}", f"PyQt {PYQT_VERSION_STR}"):
            pill = Pill(text, "neutral", height=22)
            tech_row.addWidget(pill)
        tech_row.addStretch(1)
        credits_layout.addLayout(tech_row)
        credits_layout.addWidget(
            label(
                "v2rayA is a separate open-source project. This client is an independent interface and is not affiliated with or bundled by v2rayA.",
                "Hint",
                wrap=True,
            )
        )
        right.addWidget(credits_card)
        right.addStretch(1)

        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        self.body.addLayout(columns)
        self.body.addStretch(1)

        self.controller.state_changed.connect(self._update_ui)
        self._update_ui()

    def _update_ui(self) -> None:
        c = self.controller
        can_open = c.backend_state == "online"
        self.open_panel_button.setEnabled(can_open)
        self.open_panel_button.setToolTip(
            "Open the existing v2rayA web interface in your default browser."
            if can_open
            else "v2rayA is currently unreachable."
        )

    def _open_panel(self) -> None:
        if self.controller.backend_state != "online":
            self.toast_requested.emit("v2rayA is currently unreachable.", "error")
            return
        opened = QDesktopServices.openUrl(QUrl(self.controller.backend_url + "/"))
        if not opened:
            self.toast_requested.emit("Couldn't open a browser for the v2rayA panel.", "error")

    def _copy_version(self) -> None:
        c = self.controller
        backend = f"v2rayA {c.version.version}" if c.version and c.version.version else "v2rayA (unknown version)"
        text = f"{APP_NAME} {APP_VERSION} · Qt {QT_VERSION_STR} · PyQt {PYQT_VERSION_STR} · {backend}"
        QApplication.clipboard().setText(text)
        self.toast_requested.emit("Version info copied.", "info")
