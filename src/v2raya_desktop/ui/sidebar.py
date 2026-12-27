"""Collapsible navigation sidebar with live backend status."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QEvent, QParallelAnimationGroup, QPropertyAnimation, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .components import Dot, IconBadge, IconButton, label, tone_colors
from .theme import FONT_FAMILY, current_theme, qcolor, theme_manager

PAGES = [
    ("dashboard", "Dashboard", "dashboard", "Ctrl+1"),
    ("servers", "Servers", "servers", "Ctrl+2"),
    ("traffic", "Traffic", "traffic", "Ctrl+3"),
    ("settings", "Settings", "settings", "Ctrl+4"),
    ("about", "About", "about", "Ctrl+5"),
]
page_map = {key: (label, icon, shortcut) for key, label, icon, shortcut in PAGES}

EXPANDED_WIDTH = 228
COLLAPSED_WIDTH = 76


class NavButton(QAbstractButton):
    def __init__(self, page_key: str, label_text: str, icon_name: str, shortcut: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page_key = page_key
        self._label = label_text
        self._icon_name = icon_name
        self._shortcut = shortcut
        self._collapsed = False
        self._hover = 0.0
        self._hovered = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(130)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_anim)
        self.toggled.connect(lambda _checked: self.update())
        theme_manager().changed.connect(self.update)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        tip = self._label
        if self._shortcut:
            tip += f"  ·  {self._shortcut}"
        self.setToolTip(tip)
        self.setAccessibleName(self._label)
        self.setAccessibleDescription(f"Go to {self._label}")

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        self._update_tooltip()
        self.update()

    def _on_hover_anim(self, value) -> None:
        self._hover = float(value)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        active = self.isChecked()
        hover = self._hover
        rect = QRectF(0.0, 0.0, self.width(), self.height())
        if active:
            bg = qcolor(t.accent, 0.13 if t.dark else 0.10)
            p.setPen(QPen(qcolor(t.accent, 0.24 if t.dark else 0.18), 1.0))
            p.setBrush(bg)
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 11.0, 11.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(QRectF(0.0, 12.0, 3.0, 20.0), 1.5, 1.5)
        elif hover > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(t.text if not t.dark else "#FFFFFF", 0.052 * hover))
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 11.0, 11.0)
        if self.hasFocus():
            p.setPen(QPen(qcolor(t.accent, 0.65), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), 10.0, 10.0)

        icon_role = "accent" if active else ("text" if hover > 0.5 else "secondary")
        icon_size = 19
        if self._collapsed:
            ix = (self.width() - icon_size) / 2.0
        else:
            ix = 14.0
        iy = (self.height() - icon_size) / 2.0
        pm = icons.pixmap(self._icon_name, role=icon_role, size=icon_size)
        p.drawPixmap(QRectF(ix, iy, icon_size, icon_size).toRect(), pm)

        if not self._collapsed:
            font = QFont(FONT_FAMILY)
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.DemiBold if active else QFont.Weight.Medium)
            p.setFont(font)
            p.setPen(QColor(t.text if active else (t.text if hover > 0.5 else t.text_secondary)))
            p.drawText(QRectF(44.0, 0.0, self.width() - 52.0, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._label)
        p.end()


class SidebarToggle(QAbstractButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._collapsed = False
        self._hover = 0.0
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setToolTip("Collapse sidebar")
        self.setAccessibleName("Collapse sidebar")
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(120)
        self._hover_anim.valueChanged.connect(lambda v: self._set_hover(float(v)))
        theme_manager().changed.connect(self.update)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        tip = "Expand sidebar" if collapsed else "Collapse sidebar"
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def _set_hover(self, value: float) -> None:
        self._hover = value
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(t.text if not t.dark else "#FFFFFF", 0.052 * self._hover))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 9.0, 9.0)
        if self.hasFocus():
            p.setPen(QPen(qcolor(t.accent, 0.65), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 8.5, 8.5)
        icon_name = "chevron-right" if self._collapsed else "panel-left"
        icon_size = 17
        if self._collapsed:
            ix = (self.width() - icon_size) / 2.0
        else:
            ix = 10.0
        iy = (self.height() - icon_size) / 2.0
        p.drawPixmap(QRectF(ix, iy, icon_size, icon_size).toRect(), icons.pixmap(icon_name, role="secondary", size=icon_size))
        if not self._collapsed:
            font = QFont(FONT_FAMILY)
            font.setPixelSize(12)
            font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            p.setPen(QColor(t.text_secondary))
            p.drawText(QRectF(36.0, 0.0, self.width() - 42.0, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), "Collapse")
        p.end()


class Sidebar(QWidget):
    page_requested = pyqtSignal(str)
    collapsed_changed = pyqtSignal(bool, bool)  # collapsed, user_initiated
    logout_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None, *, collapsed: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self._collapsed = False
        self._animating = False
        self._anim_group: QParallelAnimationGroup | None = None
        self._build(collapsed)
        self._apply_collapsed(collapsed, animate=False, emit=False)

    # ------------------------------------------------------------------ build
    def _build(self, collapsed: bool) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 16)
        layout.setSpacing(0)

        # Brand
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 0, 4, 0)
        brand_row.setSpacing(10)
        self._logo = icons.AppLogo(38, self)
        brand_row.addWidget(self._logo, 0, Qt.AlignmentFlag.AlignVCenter)
        self._brand_text = QWidget(self)
        brand_text_layout = QVBoxLayout(self._brand_text)
        brand_text_layout.setContentsMargins(0, 0, 0, 0)
        brand_text_layout.setSpacing(1)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(6)
        name_row.addWidget(label("v2rayA", "BrandName"))
        name_row.addWidget(label("DESKTOP", "BrandTag"), 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        brand_text_layout.addLayout(name_row)
        brand_text_layout.addWidget(label("Your local connection", "BrandSub"))
        brand_row.addWidget(self._brand_text, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(22)

        # Navigation
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: dict[str, NavButton] = {}
        for key, label_text, icon_name, shortcut in PAGES:
            button = NavButton(key, label_text, icon_name, shortcut, self)
            button.clicked.connect(lambda _checked=False, k=key: self.page_requested.emit(k))
            self._nav_group.addButton(button)
            self._nav_buttons[key] = button
            layout.addWidget(button)
            layout.addSpacing(3)

        layout.addStretch(1)

        # Collapse control
        self.toggle_button = SidebarToggle(self)
        self.toggle_button.clicked.connect(self._on_toggle_clicked)
        layout.addWidget(self.toggle_button)
        layout.addSpacing(8)

        # Backend status card
        self._status_card = QFrame(self)
        self._status_card.setObjectName("CardTight")
        self._status_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        status_layout = QHBoxLayout(self._status_card)
        status_layout.setContentsMargins(10, 9, 10, 9)
        status_layout.setSpacing(8)
        status_layout.addStretch(1)
        self._status_dot = Dot("text_muted", 7, self, ring=True)
        status_layout.addWidget(self._status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self._status_text = QWidget(self)
        text_layout = QVBoxLayout(self._status_text)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(1)
        self._status_title = label("Checking backend…", "Body")
        self._status_title.setStyleSheet("font-size: 12px; font-weight: 500;")
        self._status_sub = label("v2rayA", "Hint")
        self._status_sub.setStyleSheet("font-size: 11px;")
        text_layout.addWidget(self._status_title)
        text_layout.addWidget(self._status_sub)
        status_layout.addWidget(self._status_text, 0)
        status_layout.addStretch(1)
        self._status_card.setToolTip("v2rayA backend status")
        layout.addWidget(self._status_card)
        layout.addSpacing(8)

        # Account row
        self._account_row = QWidget(self)
        account_layout = QHBoxLayout(self._account_row)
        account_layout.setContentsMargins(4, 0, 0, 0)
        account_layout.setSpacing(8)
        self._account_badge = IconBadge("user", "neutral", size=28, icon_size=14, parent=self)
        account_layout.addWidget(self._account_badge)
        account_text = QVBoxLayout()
        account_text.setContentsMargins(0, 0, 0, 0)
        account_text.setSpacing(0)
        self._account_title = label("Signed in", "Body")
        self._account_title.setStyleSheet("font-size: 12px; font-weight: 500;")
        self._account_sub = label("v2rayA account", "Hint")
        self._account_sub.setStyleSheet("font-size: 11px;")
        account_text.addWidget(self._account_title)
        account_text.addWidget(self._account_sub)
        account_layout.addLayout(account_text, 1)
        self._logout_button = IconButton("logout", "Sign out of this app", size=30, icon_size=16, icon_role="secondary", parent=self)
        self._logout_button.clicked.connect(self.logout_requested.emit)
        account_layout.addWidget(self._logout_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._account_row)
        self._account_row.hide()

        # Apply initial text visibility before width is set.
        self._set_text_visible(not collapsed)

    # --------------------------------------------------------------- collapse
    def _set_text_visible(self, visible: bool) -> None:
        self._brand_text.setVisible(visible)
        self._status_text.setVisible(visible)
        self._account_row.setVisible(visible and self._account_row.property("signedIn") is True)
        self._status_card.setToolTip("v2rayA backend status")
        if visible:
            self._account_row.setVisible(bool(self._account_row.property("signedIn")))

    def _on_toggle_clicked(self) -> None:
        self.set_collapsed(not self._collapsed, animate=True, emit=True, user_initiated=True)

    def set_collapsed(self, collapsed: bool, *, animate: bool = True, emit: bool = True, user_initiated: bool = False) -> None:
        if collapsed == self._collapsed:
            return
        self._apply_collapsed(collapsed, animate=animate, emit=emit, user_initiated=user_initiated)

    def _apply_collapsed(self, collapsed: bool, *, animate: bool, emit: bool, user_initiated: bool = False) -> None:
        self._collapsed = bool(collapsed)
        for button in self._nav_buttons.values():
            button.set_collapsed(self._collapsed)
        self.toggle_button.set_collapsed(self._collapsed)
        self._set_text_visible(not self._collapsed)
        target = COLLAPSED_WIDTH if self._collapsed else EXPANDED_WIDTH
        if animate and self.isVisible():
            self._animate_width(target)
        else:
            self.setFixedWidth(target)
        if emit:
            self.collapsed_changed.emit(self._collapsed, user_initiated)

    def _animate_width(self, target: int) -> None:
        if self._anim_group is not None:
            self._anim_group.stop()
        group = QParallelAnimationGroup(self)
        for prop in (b"minimumWidth", b"maximumWidth"):
            anim = QPropertyAnimation(self, prop, group)
            anim.setDuration(170)
            anim.setStartValue(self.width())
            anim.setEndValue(target)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            group.addAnimation(anim)
        group.finished.connect(lambda: self._finish_width_animation(target))
        self._anim_group = group
        group.start()

    def _finish_width_animation(self, target: int) -> None:
        try:
            self.setFixedWidth(target)
        except RuntimeError:
            pass

    def is_collapsed(self) -> bool:
        return self._collapsed

    # ---------------------------------------------------------------- content
    def set_active(self, page: str) -> None:
        button = self._nav_buttons.get(page)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def set_backend_status(self, state: str, version: str = "", detail: str = "") -> None:
        if state == "online":
            title = "Backend online"
            sub = f"v2rayA {version}".strip() if version else "v2rayA connected"
            role = "success"
        elif state == "checking":
            title = "Checking backend…"
            sub = "v2rayA"
            role = "accent"
        elif state == "incompatible":
            title = "Not v2rayA"
            sub = "Check backend address"
            role = "error"
        else:
            title = "Backend offline"
            sub = detail or "Retrying automatically"
            role = "warning"
        self._status_title.setText(title)
        self._status_sub.setText(sub)
        self._status_dot.set_role(role)
        self._status_card.setToolTip(f"{title}\n{sub}")
        self._status_card.setAccessibleName(f"{title}. {sub}")

    def set_signed_in(self, signed_in: bool) -> None:
        self._account_row.setProperty("signedIn", bool(signed_in))
        self._account_row.setVisible(bool(signed_in) and not self._collapsed)
        self._logout_button.setEnabled(bool(signed_in))

    def set_logout_enabled(self, enabled: bool) -> None:
        self._logout_button.setEnabled(bool(enabled))

    def set_busy(self, busy: bool) -> None:
        self._logout_button.setEnabled(bool(not busy and self._account_row.property("signedIn")))
