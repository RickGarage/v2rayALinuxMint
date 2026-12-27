"""Authentication / bootstrap screen shown before the main shell."""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import APP_VERSION
from ..backend.client import display_host
from ..services.controller import BackendController
from . import icons
from .components import (
    ActionButton,
    CheckBox,
    Dot,
    IconBadge,
    IconLineEdit,
    Spinner,
    ThemedShadow,
    label,
)
from .dialogs import BackendAddressDialog
from .theme import FONT_FAMILY, current_theme, theme_manager


def _brand_label(text: str, size: int, weight: int = 400, color: str = "#F1F5F9", *, wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    widget = QLabel(text, parent)
    widget.setWordWrap(wrap)
    widget.setStyleSheet(
        f'color: {color}; font-family: "{FONT_FAMILY}"; font-size: {size}px; font-weight: {weight}; background: transparent;'
    )
    return widget


class BrandPanel(QWidget):
    """Static, always-dark visual panel with original routing artwork."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(46, 42, 42, 34)
        layout.setSpacing(0)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(12)
        brand_row.addWidget(icons.AppLogo(46, self), 0, Qt.AlignmentFlag.AlignVCenter)
        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(8)
        name_row.addWidget(_brand_label("v2rayA", 23, 700, "#F8FAFC"))
        tag = QLabel("DESKTOP", self)
        tag.setStyleSheet(
            'color: #7DD3FC; font-family: "Ubuntu Sans"; font-size: 9px; font-weight: 700; '
            'background-color: rgba(56, 189, 248, 36); border: 1px solid rgba(56, 189, 248, 77); '
            'border-radius: 5px; padding: 2px 5px;'
        )
        name_row.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        brand_text.addLayout(name_row)
        brand_text.addWidget(_brand_label("A calmer way to stay connected", 11, 400, "#8FA3BA"))
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)

        layout.addStretch(3)

        eyebrow = _brand_label("PRIVATE BY DESIGN", 10, 700, "#7DD3FC")
        eyebrow.setStyleSheet(
            'color: #7DD3FC; font-family: "Ubuntu Sans"; font-size: 10px; font-weight: 700; letter-spacing: 1px; background: transparent;'
        )
        layout.addWidget(eyebrow)
        layout.addSpacing(12)
        headline = _brand_label("Your connection,\ncomposed.", 38, 700, "#F8FAFC")
        headline.setStyleSheet(
            'color: #F8FAFC; font-family: "Ubuntu Sans"; font-size: 38px; font-weight: 700; background: transparent;'
        )
        layout.addWidget(headline)
        layout.addSpacing(14)
        paragraph = _brand_label(
            "A focused desktop client for the v2rayA service already running on this machine. No accounts in the cloud, no noise — just your route.",
            14,
            400,
            "#AEBED2",
            wrap=True,
        )
        paragraph.setMaximumWidth(390)
        layout.addWidget(paragraph)
        layout.addSpacing(26)

        features = [
            "Connect and switch servers in one place",
            "Real backend state — never a guess",
            "Closing this window never stops your VPN",
        ]
        for feature in features:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)
            icon_label = QLabel(self)
            icon_label.setPixmap(icons.pixmap("check-circle", "#7DD3FC", size=16))
            icon_label.setFixedSize(18, 18)
            icon_label.setStyleSheet("background: transparent;")
            row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)
            text = _brand_label(feature, 13, 400, "#D6E1EE")
            row.addWidget(text, 1)
            layout.addLayout(row)
            layout.addSpacing(11)

        layout.addStretch(4)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(8)
        dot = QLabel("●", self)
        dot.setStyleSheet("color: #4ADE80; font-size: 9px; background: transparent;")
        footer.addWidget(dot)
        footer.addWidget(_brand_label("Local-first  ·  No telemetry  ·  v" + APP_VERSION, 11, 400, "#7E93AB"))
        footer.addStretch(1)
        layout.addLayout(footer)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor("#101F30"))
        gradient.setColorAt(0.45, QColor("#0C1725"))
        gradient.setColorAt(1.0, QColor("#070E17"))
        p.fillRect(rect, gradient)

        # Soft cyan light at the upper-left, like a distant signal.
        glow = QRadialGradient(QPointF(self.width() * 0.28, self.height() * 0.20), self.width() * 0.95)
        glow.setColorAt(0.0, QColor(56, 189, 248, 44))
        glow.setColorAt(0.55, QColor(56, 189, 248, 10))
        glow.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.fillRect(rect, glow)

        # Oversized, low-opacity mark anchored to the lower-right corner.
        icon_size = 470
        pm = icons.app_icon_pixmap(icon_size)
        p.setOpacity(0.17)
        ix = self.width() - icon_size + 95
        iy = self.height() - icon_size + 105
        p.drawPixmap(QRectF(ix, iy, icon_size, icon_size).toRect(), pm)
        p.setOpacity(1.0)

        # Orbital route lines.
        cx, cy = self.width() + 10.0, self.height() - 10.0
        for radius, alpha, width in ((300.0, 24, 1.2), (380.0, 16, 1.0), (470.0, 10, 1.0)):
            p.setPen(QPen(QColor(125, 211, 252, alpha), width))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), radius, radius)

        # A quiet field of routing points.
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(32):
            x = 28.0 + ((i * 137) % 420)
            y = 26.0 + ((i * 83) % 520)
            alpha = 12 + (i * 7) % 22
            p.setBrush(QColor(125, 211, 252, alpha))
            p.drawEllipse(QPointF(x, y), 1.3, 1.3)

        # Thin right edge.
        p.setPen(QPen(QColor(125, 211, 252, 26), 1.0))
        p.drawLine(int(self.width()) - 1, 0, int(self.width()) - 1, self.height())
        p.end()


class LoginPage(QWidget):
    """State-driven bootstrap: checking → offline / login / create-account."""

    def __init__(self, controller: BackendController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("LoginRoot")
        self._state_key: tuple | None = None
        self._local_error = ""
        self._notice_text = ""
        self.username_field: IconLineEdit | None = None
        self.password_field: IconLineEdit | None = None
        self.confirm_field: IconLineEdit | None = None
        self.remember_checkbox: CheckBox | None = None
        self.submit_button: ActionButton | None = None
        self.error_label: QLabel | None = None
        self.notice_label: QLabel | None = None
        self.retry_button: ActionButton | None = None
        self.change_backend_button: ActionButton | None = None
        self._busy_label: QLabel | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.brand = BrandPanel(self)
        root.addWidget(self.brand, 10)

        scroller = QScrollArea(self)
        scroller.setObjectName("LoginScroller")
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(scroller, 12)
        right = QWidget()
        right.setObjectName("LoginRightContent")
        scroller.setWidget(right)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(26, 24, 26, 22)
        right_layout.setSpacing(12)
        right_layout.addStretch(1)
        self.card = QFrame(right)
        self.card.setObjectName("LoginCard")
        self.card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.card.setFixedWidth(416)
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(34, 30, 34, 24)
        self.card_layout.setSpacing(0)
        right_layout.addWidget(self.card, 0, Qt.AlignmentFlag.AlignHCenter)
        self.reassurance = label(
            "Closing this app never stops v2rayA or your connection.",
            "Hint",
            wrap=False,
        )
        self.reassurance.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(self.reassurance)
        right_layout.addStretch(1)
        self._card_shadow = ThemedShadow(self.card, blur=36.0, dy=10.0, alpha_dark=110, alpha_light=30)

        self.controller.state_changed.connect(self._on_controller_changed)
        self._rebuild_if_needed()

    # --------------------------------------------------------------- controller
    def _current_key(self) -> tuple:
        c = self.controller
        if c.auth_state == "authenticated":
            return ("authenticated",)
        if c.auth_state == "checking":
            return ("checking",)
        if c.backend_state in {"offline", "incompatible"}:
            return ("offline", c.backend_state)
        if c.backend_state == "checking":
            return ("checking",)
        if c.backend_state == "online" and c.has_accounts is False:
            return ("setup",)
        if c.backend_state == "online":
            return ("login",)
        return ("checking",)

    def _on_controller_changed(self) -> None:
        self._rebuild_if_needed()

    def _rebuild_if_needed(self) -> None:
        key = self._current_key()
        if key != self._state_key:
            self._state_key = key
            self._local_error = self.controller.login_error if key[0] in {"login", "setup"} else ""
            self._notice_text = self.controller.login_notice if key[0] in {"login", "setup"} else ""
            self._build(key)
        else:
            self._sync_state()

    # -------------------------------------------------------------------- build
    def _clear_card(self) -> None:
        self.username_field = None
        self.password_field = None
        self.confirm_field = None
        self.remember_checkbox = None
        self.submit_button = None
        self.error_label = None
        self.notice_label = None
        self.retry_button = None
        self.change_backend_button = None
        self._busy_label = None
        while self.card_layout.count():
            item = self.card_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _host_text(self) -> str:
        return display_host(self.controller.backend_url)

    def _add_heading(self, eyebrow: str, title: str, subtitle: str, *, title_name: str = "LoginTitle", top_gap: int = 0) -> None:
        if top_gap:
            self.card_layout.addSpacing(top_gap)
        self.card_layout.addWidget(label(eyebrow.upper(), "CardEyebrow"))
        self.card_layout.addSpacing(8)
        self.card_layout.addWidget(label(title, title_name, wrap=True))
        self.card_layout.addSpacing(8)
        self.card_layout.addWidget(label(subtitle, "LoginSubtitle", wrap=True))

    def _add_field(self, caption: str, field: IconLineEdit, *, spacing_after: int = 14) -> None:
        self.card_layout.addSpacing(14)
        self.card_layout.addWidget(label(caption, "FieldLabel"))
        self.card_layout.addSpacing(6)
        self.card_layout.addWidget(field)
        if spacing_after:
            self.card_layout.addSpacing(spacing_after)

    def _add_notice(self, text: str) -> None:
        if not text:
            self.notice_label = None
            return
        self.notice_label = label(text, "InlineNotice", wrap=True)
        self.card_layout.addSpacing(16)
        self.card_layout.addWidget(self.notice_label)

    def _add_error(self) -> None:
        self.error_label = label("", "InlineError", wrap=True)
        self.error_label.hide()
        self.card_layout.addSpacing(12)
        self.card_layout.addWidget(self.error_label)
        if self._local_error:
            self.error_label.setText(self._local_error)
            self.error_label.show()

    def _add_footer(self) -> None:
        self.card_layout.addSpacing(20)
        line = QFrame(self.card)
        line.setObjectName("Divider")
        line.setFixedHeight(1)
        self.card_layout.addWidget(line)
        self.card_layout.addSpacing(14)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(7)
        c = self.controller
        if c.backend_state == "online":
            dot_role, text = "success", f"v2rayA {c.version.version}".strip() if c.version and c.version.version else "v2rayA service"
        elif c.backend_state == "checking":
            dot_role, text = "accent", "Checking v2rayA…"
        elif c.backend_state == "incompatible":
            dot_role, text = "error", "Not a v2rayA service"
        else:
            dot_role, text = "warning", "v2rayA unreachable"
        row.addWidget(Dot(dot_role, 7, self.card))
        row.addWidget(label(text, "Small"))
        row.addStretch(1)
        self.change_backend_button = ActionButton("Change address", "TextButton", height=28)
        self.change_backend_button.clicked.connect(self._change_backend)
        row.addWidget(self.change_backend_button)
        self.card_layout.addLayout(row)

    def _build(self, key: tuple) -> None:
        self._clear_card()
        kind = key[0]
        c = self.controller
        host = self._host_text()
        if kind == "checking":
            self.card_layout.addSpacing(26)
            spinner_row = QHBoxLayout()
            spinner_row.addStretch(1)
            spinner_row.addWidget(Spinner(30, "accent", self.card))
            spinner_row.addStretch(1)
            self.card_layout.addLayout(spinner_row)
            self.card_layout.addSpacing(18)
            title = label("Connecting to v2rayA", "LoginTitle")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.card_layout.addWidget(title)
            self.card_layout.addSpacing(8)
            subtitle = label(f"Checking your local service at {host}.", "LoginSubtitle", wrap=True)
            subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.card_layout.addWidget(subtitle)
            self.card_layout.addSpacing(24)
            self._add_footer()
            return

        if kind == "offline":
            incompatible = key[1] == "incompatible"
            self.card_layout.addSpacing(8)
            badge_row = QHBoxLayout()
            badge_row.addWidget(IconBadge("alert" if incompatible else "wifi", "error" if incompatible else "warning", size=48, icon_size=24, parent=self.card))
            badge_row.addStretch(1)
            self.card_layout.addLayout(badge_row)
            self.card_layout.addSpacing(16)
            self.card_layout.addWidget(label("BACKEND UNAVAILABLE", "CardEyebrow"))
            self.card_layout.addSpacing(8)
            self.card_layout.addWidget(label("That isn't v2rayA" if incompatible else "Can't reach v2rayA", "LoginTitle", wrap=True))
            self.card_layout.addSpacing(10)
            if incompatible:
                detail = f"The service at {host} answered, but it didn't return a v2rayA version. Check that you entered the right address."
            else:
                detail = f"This client couldn't reach the v2rayA service at {host}. Make sure the service is running, then try again."
            self.card_layout.addWidget(label(detail, "LoginSubtitle", wrap=True))
            address = label(c.backend_url, "Mono", wrap=True)
            address.setStyleSheet("background-color: rgba(148, 163, 184, 26); border-radius: 8px; padding: 8px 10px;")
            self.card_layout.addSpacing(14)
            self.card_layout.addWidget(address)
            if c.backend_error and not incompatible:
                self.card_layout.addSpacing(10)
                err = label(c.backend_error, "Hint", wrap=True)
                self.card_layout.addWidget(err)
            self.card_layout.addSpacing(18)
            self.retry_button = ActionButton("Try again", "PrimaryButton", icon_name="refresh", height=44)
            self.retry_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.retry_button.clicked.connect(self._retry)
            self.card_layout.addWidget(self.retry_button)
            self.card_layout.addSpacing(8)
            note = label(
                "This app never starts or stops the v2rayA service. It only talks to it.",
                "Hint",
                wrap=True,
            )
            self.card_layout.addWidget(note)
            self._add_footer()
            if self.change_backend_button is not None:
                self.change_backend_button.setText("Change backend address")
            return

        if kind == "setup":
            self._add_heading(
                "First run",
                "Set up v2rayA",
                f"No admin account exists on {host} yet. Create one to protect its web API. v2rayA stores this account, not this app.",
                top_gap=4,
            )
            self._add_notice(self._notice_text)
            self.username_field = IconLineEdit("Choose a username", icon_name="user", height=44)
            self.password_field = IconLineEdit("6–32 characters", icon_name="lock", password=True, height=44)
            self.confirm_field = IconLineEdit("Repeat your password", icon_name="lock", password=True, height=44)
            self._wire_field(self.username_field, self.password_field)
            self._wire_field(self.password_field, self.confirm_field)
            self.confirm_field.line_edit.returnPressed.connect(self._submit_setup)
            self._add_field("Username", self.username_field)
            self._add_field("Password", self.password_field)
            self._add_field("Confirm password", self.confirm_field, spacing_after=12)
            if self.controller.credentials.available:
                self.remember_checkbox = CheckBox("Remember this session", checked=True, parent=self.card)
                self.card_layout.addWidget(self.remember_checkbox)
                self.card_layout.addSpacing(7)
                self.card_layout.addWidget(label("Stored in your system keyring. Your password is never saved by this app.", "Hint", wrap=True))
            else:
                self.card_layout.addWidget(label("System keyring unavailable — this session will be kept in memory only.", "Hint", wrap=True))
            self._add_error()
            self.submit_button = ActionButton("Create account", "PrimaryButton", height=44)
            self.submit_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.submit_button.clicked.connect(self._submit_setup)
            self.card_layout.addSpacing(16)
            self.card_layout.addWidget(self.submit_button)
            self.card_layout.addSpacing(10)
            self.card_layout.addWidget(
                label(
                    "Use 6–32 characters. Your password is sent only to v2rayA and is never stored by this app.",
                    "Hint",
                    wrap=True,
                )
            )
            self._add_footer()
            if self.change_backend_button is not None:
                self.change_backend_button.setText("Change backend address")
            self._sync_state()
            QTimer.singleShot(0, lambda: self.username_field and self.username_field.setFocus())
            return

        # Default: login
        self._add_heading(
            "Secure access",
            "Welcome back",
            f"Sign in to your v2rayA service at {host}.",
            top_gap=4,
        )
        self._add_notice(self._notice_text)
        self.username_field = IconLineEdit("Enter your username", icon_name="user", height=44)
        self.password_field = IconLineEdit("Enter your password", icon_name="lock", password=True, height=44)
        self._wire_field(self.username_field, self.password_field)
        self.password_field.line_edit.returnPressed.connect(self._submit_login)
        self._add_field("Username", self.username_field)
        self._add_field("Password", self.password_field, spacing_after=12)
        if self.controller.credentials.available:
            self.remember_checkbox = CheckBox("Remember this session", checked=True, parent=self.card)
            self.card_layout.addWidget(self.remember_checkbox)
            hint_text = "Stored in your system keyring. Your password is never saved."
        else:
            hint_text = "System keyring unavailable — this session will be kept in memory only and won't be remembered after you close the app."
        self.card_layout.addSpacing(7)
        self.card_layout.addWidget(label(hint_text, "Hint", wrap=True))
        self._add_error()
        self.submit_button = ActionButton("Sign in", "PrimaryButton", height=44)
        self.submit_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.submit_button.clicked.connect(self._submit_login)
        self.card_layout.addSpacing(16)
        self.card_layout.addWidget(self.submit_button)
        self._add_footer()
        if self.change_backend_button is not None:
            self.change_backend_button.setText("Change backend address")
        self._sync_state()
        QTimer.singleShot(0, lambda: self.username_field and self.username_field.setFocus())

    def _wire_field(self, field: IconLineEdit, next_field: IconLineEdit) -> None:
        field.line_edit.returnPressed.connect(next_field.setFocus)
        field.line_edit.textEdited.connect(lambda _text, f=field: self._on_field_edited(f))

    def _on_field_edited(self, field: IconLineEdit) -> None:
        field.set_invalid(False)
        if self._local_error:
            self._local_error = ""
            self._apply_error("")
            if self.notice_label is not None and self._notice_text:
                self.notice_label.show()

    # --------------------------------------------------------------- sync state
    def _apply_error(self, text: str) -> None:
        if self.error_label is None:
            return
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))
        if self.notice_label is not None:
            self.notice_label.setVisible(bool(self._notice_text) and not bool(text))

    def _sync_state(self) -> None:
        c = self.controller
        if self._state_key is not None and self._state_key[0] in {"login", "setup"}:
            busy = c.login_busy
            for field in (self.username_field, self.password_field, self.confirm_field):
                if field is not None:
                    field.setEnabled(not busy)
            if self.remember_checkbox is not None:
                self.remember_checkbox.setEnabled(not busy)
            if self.submit_button is not None:
                self.submit_button.setEnabled(not busy)
                setup = self._state_key[0] == "setup"
                if busy:
                    self.submit_button.setText("Creating account…" if setup else "Signing in…")
                else:
                    self.submit_button.setText("Create account" if setup else "Sign in")
            if self.change_backend_button is not None:
                self.change_backend_button.setEnabled(not busy)
            self._apply_error(self._local_error)
            if busy and self.notice_label is not None:
                self.notice_label.show()
        elif self._state_key is not None and self._state_key[0] == "offline":
            if self.retry_button is not None:
                self.retry_button.setEnabled(True)
        if self.change_backend_button is not None and self._state_key is not None and self._state_key[0] not in {"login", "setup"}:
            self.change_backend_button.setEnabled(True)

    # ------------------------------------------------------------------ actions
    def _retry(self) -> None:
        self.controller.retry_backend()

    def _change_backend(self) -> None:
        dialog = BackendAddressDialog(self.window(), self.controller.backend_url)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.url:
            try:
                self.controller.set_backend_url(dialog.url)
            except ValueError as exc:
                self._local_error = str(exc)
                self._apply_error(self._local_error)

    def _apply_field_invalid(self, field: IconLineEdit | None, invalid: bool) -> None:
        if field is not None:
            field.set_invalid(invalid)

    def _set_local_error(self, message: str, focus: IconLineEdit | None = None) -> None:
        self._local_error = message
        self._apply_error(message)
        if focus is not None:
            focus.setFocus()

    def _submit_login(self) -> None:
        if self.submit_button is None or not self.submit_button.isEnabled():
            return
        username = (self.username_field.text() if self.username_field else "").strip()
        password = self.password_field.text() if self.password_field else ""
        self._apply_field_invalid(self.username_field, not username)
        self._apply_field_invalid(self.password_field, not password)
        if not username or not password:
            self._set_local_error("Enter your username and password.", self.username_field if not username else self.password_field)
            return
        self._set_local_error("")
        remember = bool(self.remember_checkbox is not None and self.remember_checkbox.isChecked())
        self.controller.login(username, password, remember, self._on_login_done)

    def _submit_setup(self) -> None:
        if self.submit_button is None or not self.submit_button.isEnabled():
            return
        username = (self.username_field.text() if self.username_field else "").strip()
        password = self.password_field.text() if self.password_field else ""
        confirm = self.confirm_field.text() if self.confirm_field else ""
        invalid = False
        for field, value in ((self.username_field, username), (self.password_field, password), (self.confirm_field, confirm)):
            self._apply_field_invalid(field, not value)
            invalid = invalid or not value
        if invalid:
            self._set_local_error("Fill in all three fields.", self.username_field if not username else self.password_field)
            return
        if not (6 <= len(password) <= 32):
            self._apply_field_invalid(self.password_field, True)
            self._set_local_error("Passwords must be 6–32 characters long.", self.password_field)
            return
        if password != confirm:
            self._apply_field_invalid(self.confirm_field, True)
            self._set_local_error("The passwords don't match.", self.confirm_field)
            return
        self._set_local_error("")
        remember = bool(self.remember_checkbox is not None and self.remember_checkbox.isChecked())
        self.controller.register(username, password, remember, self._on_login_done)

    def _on_login_done(self, ok: bool, message: str) -> None:
        if not self.isVisible():
            return
        if ok:
            return
        key = self._current_key()
        if key[0] in {"login", "setup"} and key == self._state_key:
            self._local_error = message or self.controller.login_error or "Sign-in failed."
            self._sync_state()
            self._apply_error(self._local_error)
            if self.password_field is not None and self._state_key[0] == "login":
                # Keep the username, let the user retype the password.
                self.password_field.clear()
                self.password_field.setFocus()
            elif self.password_field is not None:
                self.password_field.setFocus()
        else:
            # State rebuild (offline, checking, setup) presents its own view.
            self._sync_state()
