"""Reusable visual primitives for the V2RayA Desktop interface."""
from __future__ import annotations

from typing import Callable, Sequence

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .icons import IconWidget
from .theme import FONT_FAMILY, MONO_FAMILY, Theme, current_theme, qcolor, qss_alpha, theme_manager


# --------------------------------------------------------------------------- helpers
def label(text: str = "", name: str = "Body", wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    widget = QLabel(text, parent)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def hline(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line


def vline(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("VLine")
    line.setFixedWidth(1)
    line.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    return line


def tone_colors(t: Theme, tone: str) -> tuple[QColor, QColor, QColor]:
    """Return (background, border, foreground) for semantic tones."""
    if tone == "accent":
        return qcolor(t.accent, 0.13 if t.dark else 0.09), qcolor(t.accent, 0.38 if t.dark else 0.30), QColor(t.accent)
    if tone == "success":
        return qcolor(t.success, 0.16 if t.dark else 0.10), qcolor(t.success, 0.36 if t.dark else 0.28), QColor(t.success_text)
    if tone == "warning":
        return qcolor(t.warning, 0.15 if t.dark else 0.11), qcolor(t.warning, 0.38 if t.dark else 0.30), QColor(t.warning_text)
    if tone == "error":
        return qcolor(t.error, 0.16 if t.dark else 0.09), qcolor(t.error, 0.38 if t.dark else 0.28), QColor(t.error_text)
    if tone == "muted":
        return QColor(Qt.GlobalColor.transparent), qcolor(t.border, 0.8), QColor(t.text_muted)
    return QColor(t.card_elevated), QColor(t.border), QColor(t.text_secondary)


# --------------------------------------------------------------------------- effects
class ThemedShadow(QObject):
    """A lightweight drop shadow that follows the active theme."""

    def __init__(
        self,
        widget: QWidget,
        *,
        blur: float = 30.0,
        dy: float = 8.0,
        alpha_dark: int = 120,
        alpha_light: int = 34,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent or widget)
        self._widget = widget
        self._alpha_dark = alpha_dark
        self._alpha_light = alpha_light
        self.effect = QGraphicsDropShadowEffect(widget)
        self.effect.setBlurRadius(blur)
        self.effect.setOffset(0, dy)
        widget.setGraphicsEffect(self.effect)
        theme_manager().changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        t = current_theme()
        color = QColor(t.shadow)
        color.setAlpha(self._alpha_dark if t.dark else self._alpha_light)
        self.effect.setColor(color)


class Card(QFrame):
    def __init__(self, variant: str = "Card", parent: QWidget | None = None, *, shadow: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName(variant)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if shadow:
            self._shadow = ThemedShadow(self)


# --------------------------------------------------------------------------- badges
class IconBadge(QWidget):
    """A rounded tinted tile carrying a single line icon."""

    def __init__(
        self,
        icon_name: str,
        tone: str = "accent",
        *,
        size: int = 40,
        icon_size: int = 20,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._tone = tone
        self._size = int(size)
        self._icon_size = int(icon_size)
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        theme_manager().changed.connect(self.update)

    def set_icon(self, name: str, tone: str | None = None) -> None:
        self._icon_name = name
        if tone is not None:
            self._tone = tone
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        bg, border, fg = tone_colors(t, self._tone)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, self._size * 0.28, self._size * 0.28)
        pm = icons.pixmap(self._icon_name, fg.name(), None, self._icon_size)
        x = (self.width() - self._icon_size) // 2
        y = (self.height() - self._icon_size) // 2
        p.drawPixmap(QRect(x, y, self._icon_size, self._icon_size), pm)
        p.end()


# --------------------------------------------------------------------------- pills & dots
class Dot(QWidget):
    def __init__(self, role: str = "text_muted", size: int = 8, parent: QWidget | None = None, *, ring: bool = False) -> None:
        super().__init__(parent)
        self._role = role
        self._size = int(size)
        self._ring = ring
        self.setFixedSize(self._size + (4 if ring else 0), self._size + (4 if ring else 0))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        theme_manager().changed.connect(self.update)

    def set_role(self, role: str) -> None:
        self._role = role
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        color = icons.resolve_color(None, self._role, t)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._ring:
            p.setPen(QPen(qcolor(color.name(), 0.28), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(0.8, 0.8, self.width() - 1.6, self.height() - 1.6))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        offset = 2 if self._ring else 0
        p.drawEllipse(QRectF(offset, offset, self._size, self._size))
        p.end()


class Pill(QWidget):
    """Compact rounded status chip drawn with exact control over spacing."""

    def __init__(
        self,
        text: str = "",
        tone: str = "neutral",
        *,
        dot: bool = False,
        icon: str | None = None,
        height: int = 24,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._tone = tone
        self._dot = dot
        self._icon = icon
        self._height = int(height)
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._font = QFont(FONT_FAMILY)
        self._font.setPixelSize(11)
        self._font.setWeight(QFont.Weight.DemiBold)
        theme_manager().changed.connect(self._on_theme_changed)

    def _on_theme_changed(self) -> None:
        self.updateGeometry()
        self.update()

    def set(self, text: str, tone: str | None = None, *, dot: bool | None = None, icon: str | None = None) -> None:
        self._text = text
        if tone is not None:
            self._tone = tone
        if dot is not None:
            self._dot = dot
        if icon is not None:
            self._icon = icon
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._text

    def sizeHint(self) -> QSize:  # noqa: N802
        metrics = QFontMetrics(self._font)
        width = metrics.horizontalAdvance(self._text)
        pad = 9
        indicator = 0
        if self._dot:
            indicator = 6 + 6
        elif self._icon:
            indicator = 13 + 5
        return QSize(max(self._height, width + pad * 2 + indicator), self._height)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        bg, border, fg = tone_colors(t, self._tone)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(rect, self._height / 2.0, self._height / 2.0)
        x = 9.0
        cy = self.height() / 2.0
        if self._dot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fg)
            p.drawEllipse(QPointF(x + 3.0, cy), 3.0, 3.0)
            x += 12.0
        elif self._icon:
            pm = icons.pixmap(self._icon, fg.name(), None, 13)
            p.drawPixmap(QRect(int(x), int(cy - 6.5), 13, 13), pm)
            x += 18.0
        p.setFont(self._font)
        p.setPen(fg)
        metrics = QFontMetrics(self._font)
        text_rect = QRectF(x, 0, self.width() - x - 8, self.height())
        p.drawText(text_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), metrics.elidedText(self._text, Qt.TextElideMode.ElideRight, int(text_rect.width())))
        p.end()


# --------------------------------------------------------------------------- buttons
_ICON_BUTTON_DEFAULT_ROLE = {
    "PrimaryButton": "on_accent",
    "DangerButton": "white",
    "SecondaryButton": "text",
    "GhostButton": "secondary",
    "DangerGhostButton": "error_text",
    "TextButton": "accent",
    "ChipButton": "secondary",
}


class ActionButton(QPushButton):
    def __init__(
        self,
        text: str,
        variant: str = "SecondaryButton",
        *,
        icon_name: str | None = None,
        icon_role: str | None = None,
        height: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName(variant)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._icon_name = icon_name
        self._icon_role = icon_role or _ICON_BUTTON_DEFAULT_ROLE.get(variant, "text")
        self.setIconSize(QSize(16, 16))
        defaults = {
            "PrimaryButton": 38,
            "SecondaryButton": 36,
            "GhostButton": 32,
            "TextButton": 28,
            "DangerButton": 38,
            "DangerGhostButton": 32,
            "ChipButton": 30,
        }
        self.setFixedHeight(int(height or defaults.get(variant, 36)))
        self._refresh_icon()
        theme_manager().changed.connect(self._refresh_icon)

    def _refresh_icon(self) -> None:
        if self._icon_name:
            self.setIcon(icons.icon(self._icon_name, role=self._icon_role, size=16))

    def set_icon(self, name: str | None, role: str | None = None) -> None:
        self._icon_name = name
        if role is not None:
            self._icon_role = role
        self._refresh_icon()


class IconButton(QToolButton):
    def __init__(
        self,
        icon_name: str,
        tooltip: str = "",
        *,
        variant: str = "IconButton",
        size: int = 34,
        icon_size: int = 18,
        icon_role: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(variant)
        self._icon_name = icon_name
        self._icon_size = int(icon_size)
        self._role = icon_role or ("error_text" if variant == "IconButtonDanger" else "accent" if variant == "IconButtonAccent" else "secondary")
        self.setFixedSize(int(size), int(size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoRaise(True)
        if tooltip:
            self.setToolTip(tooltip)
            self.setAccessibleName(tooltip)
        self._refresh_icon()
        theme_manager().changed.connect(self._refresh_icon)

    def _refresh_icon(self) -> None:
        self.setIcon(icons.icon(self._icon_name, role=self._role, size=self._icon_size))

    def set_icon(self, name: str, role: str | None = None) -> None:
        self._icon_name = name
        if role is not None:
            self._role = role
        self._refresh_icon()


# --------------------------------------------------------------------------- toggles
class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(46, 26)
        self._pos = 1.0 if checked else 0.0
        self.setChecked(checked)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._animate)
        theme_manager().changed.connect(self.update)

    def _on_anim(self, value) -> None:
        self._pos = float(value)
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        track = QRectF(1.0, 4.0, 44.0, 18.0)
        checked = self.isChecked()
        if not enabled:
            bg = QColor(t.disabled_bg)
            border = QColor(t.border)
            knob = QColor(t.disabled_text)
        elif checked:
            bg = QColor(t.accent)
            border = qcolor(t.accent, 0.9)
            knob = QColor(t.on_accent if t.dark else "#FFFFFF")
        else:
            bg = QColor(t.card_elevated)
            border = QColor(t.border_strong)
            knob = QColor(t.text_secondary)
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(track, 9.0, 9.0)
        d = 14.0
        x = 4.0 + self._pos * (44.0 - d - 4.0)
        knob_rect = QRectF(x, 6.0 + 0.0, d, d)
        p.setPen(Qt.PenStyle.NoPen)
        if checked and enabled:
            p.setBrush(QColor("#FFFFFF") if not t.dark else QColor(t.on_accent))
        else:
            p.setBrush(knob)
        p.drawEllipse(knob_rect)
        if self.hasFocus():
            p.setPen(QPen(qcolor(t.accent, 0.8), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.2, 2.2, 45.6, 21.6), 11.0, 11.0)
        p.end()


class CheckBox(QAbstractButton):
    """A custom-drawn checkbox with a hit area that includes its label."""

    def __init__(self, text: str, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._hover = False
        self._font = QFont(FONT_FAMILY)
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.Normal)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(120)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover)
        self.toggled.connect(lambda _v: self.update())
        theme_manager().changed.connect(self.update)
        self.setAccessibleName(text)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self._hover_anim.stop()
        self._hover_anim.setStartValue(getattr(self, "_hover_value", 0.0))
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(getattr(self, "_hover_value", 1.0))
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def _on_hover(self, value) -> None:
        self._hover_value = float(value)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        metrics = QFontMetrics(self._font)
        return QSize(26 + metrics.horizontalAdvance(self.text()), 26)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = 18.0
        y = (self.height() - size) / 2.0
        box = QRectF(0.5, y + 0.5, size - 1.0, size - 1.0)
        hover = getattr(self, "_hover_value", 0.0)
        checked = self.isChecked()
        if checked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent))
            p.drawRoundedRect(box, 5.0, 5.0)
            pen = QPen(QColor(t.on_accent if t.dark else "#FFFFFF"), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath()
            path.moveTo(5.0, y + 9.2)
            path.lineTo(8.0, y + 12.2)
            path.lineTo(13.2, y + 6.6)
            p.drawPath(path)
        else:
            p.setPen(QPen(qcolor(t.border_strong).lighter(110 if hover > 0.5 else 100), 1.3))
            p.setBrush(qcolor(t.input_bg) if t.dark else QColor("#FFFFFF"))
            p.drawRoundedRect(box, 5.0, 5.0)
        if self.hasFocus():
            p.setPen(QPen(qcolor(t.accent, 0.8), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(0.0, y, size, size), 6.0, 6.0)
        p.setFont(self._font)
        p.setPen(QColor(t.text_secondary))
        p.drawText(QRectF(27.0, 0.0, self.width() - 27.0, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())
        p.end()


# --------------------------------------------------------------------------- inputs
class IconLineEdit(QFrame):
    """A 44px input with a leading icon and optional password reveal button."""

    def __init__(
        self,
        placeholder: str = "",
        *,
        icon_name: str | None = None,
        password: bool = False,
        height: int = 44,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("InputShell")
        self.setProperty("focused", False)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._password = password
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 6 if password else 10, 0)
        layout.setSpacing(8)
        self._icon: icons.IconWidget | None = None
        if icon_name:
            self._icon = icons.IconWidget(icon_name, "secondary", 18, self)
            layout.addWidget(self._icon)
        self.line_edit = QLineEdit(self)
        self.line_edit.setObjectName("FlatInput")
        self.line_edit.setFrame(False)
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setClearButtonEnabled(False)
        self.line_edit.setAccessibleName(placeholder)
        if password:
            self.line_edit.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.line_edit, 1)
        self._reveal: IconButton | None = None
        if password:
            self._reveal = IconButton("eye", "Show password", size=30, icon_size=16, icon_role="secondary", parent=self)
            self._reveal.setObjectName("IconButton")
            self._reveal.clicked.connect(self._toggle_echo)
            layout.addWidget(self._reveal, 0, Qt.AlignmentFlag.AlignVCenter)
        self.line_edit.installEventFilter(self)
        theme_manager().changed.connect(self._on_theme_changed)

    def _on_theme_changed(self) -> None:
        self._apply_focus_style()
        if self._icon is not None:
            self._icon.set_role("accent" if self.line_edit.hasFocus() else "secondary")

    def _toggle_echo(self) -> None:
        if self.line_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.line_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            if self._reveal is not None:
                self._reveal.set_icon("eye-off", "secondary")
                self._reveal.setToolTip("Hide password")
                self._reveal.setAccessibleName("Hide password")
        else:
            self.line_edit.setEchoMode(QLineEdit.EchoMode.Password)
            if self._reveal is not None:
                self._reveal.set_icon("eye", "secondary")
                self._reveal.setToolTip("Show password")
                self._reveal.setAccessibleName("Show password")
        self.line_edit.setFocus()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.line_edit:
            if event.type() == QEvent.Type.FocusIn:
                self.setProperty("focused", True)
                self._apply_focus_style()
                if self._icon is not None:
                    self._icon.set_role("accent")
            elif event.type() == QEvent.Type.FocusOut:
                self.setProperty("focused", False)
                self._apply_focus_style()
                if self._icon is not None:
                    self._icon.set_role("secondary")
        return super().eventFilter(watched, event)

    def _apply_focus_style(self) -> None:
        repolish(self)
        if self._icon is not None:
            self._icon.set_role("accent" if self.line_edit.hasFocus() else "secondary")

    def set_invalid(self, invalid: bool) -> None:
        self.setProperty("invalid", bool(invalid))
        repolish(self)

    def text(self) -> str:
        return self.line_edit.text()

    def setText(self, text: str) -> None:  # noqa: N802 - mirrors Qt naming
        self.line_edit.setText(text)

    def clear(self) -> None:
        self.line_edit.clear()

    def setFocus(self, reason=Qt.FocusReason.OtherFocusReason) -> None:  # noqa: N802
        self.line_edit.setFocus(reason)
        self.line_edit.selectAll()

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        self.line_edit.setEnabled(enabled)
        if self._reveal is not None:
            self._reveal.setEnabled(enabled)


# --------------------------------------------------------------------------- small gauges
class UsageBar(QWidget):
    def __init__(self, percent: float | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._percent = percent
        self.setFixedHeight(7)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        theme_manager().changed.connect(self.update)

    def set_percent(self, percent: float | None) -> None:
        self._percent = percent
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.card_elevated if not t.dark else t.border))
        p.drawRoundedRect(rect, 3.5, 3.5)
        pct = self._percent
        if pct is not None and pct > 0:
            pct = max(0.0, min(100.0, pct))
            w = max(7.0, rect.width() * pct / 100.0)
            color = QColor(t.accent)
            if pct >= 100:
                color = QColor(t.error)
            elif pct >= 90:
                color = QColor(t.warning)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(0, 0, w, self.height()), 3.5, 3.5)
        p.end()


class Spinner(QWidget):
    """A tiny indeterminate arc; runs only while visible."""

    def __init__(self, size: int = 28, role: str = "accent", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = int(size)
        self._role = role
        self._angle = 0
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)
        theme_manager().changed.connect(self.update)

    def _tick(self) -> None:
        self._angle = (self._angle + 9) % 360
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        color = icons.resolve_color(None, self._role, t)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        inset = 3.0
        rect = QRectF(inset, inset, self._size - inset * 2, self._size - inset * 2)
        pen = QPen(qcolor(color.name(), 0.18), 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawEllipse(rect)
        pen = QPen(color, 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, int((-self._angle) * 16), int(-96 * 16))
        p.end()


# --------------------------------------------------------------------------- toast
class ToastOverlay(QWidget):
    """Transient, click-through feedback anchored to the bottom of the window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._text = ""
        self._kind = "info"
        self._elided = ""
        self._font = QFont(FONT_FAMILY)
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.Medium)
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)
        self._fade = QPropertyAnimation(self._opacity, b"opacity", self)
        self._fade.setDuration(150)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._generation = 0
        self.hide()
        parent.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            if self.isVisible():
                self._reposition()
        return super().eventFilter(watched, event)

    def show_message(self, message: str, kind: str = "info") -> None:
        message = " ".join((message or "").split())
        if not message:
            return
        self._generation += 1
        generation = self._generation
        self._kind = kind if kind in {"success", "error", "info"} else "info"
        metrics = QFontMetrics(self._font)
        max_text_width = 520
        self._text = message
        self._elided = metrics.elidedText(message, Qt.TextElideMode.ElideRight, max_text_width)
        text_w = metrics.horizontalAdvance(self._elided)
        width = int(text_w + 18 + 8 + 30 + 18)
        width = min(max(width, 150), 620)
        self.setFixedSize(width, 42)
        self._reposition()
        self._fade.stop()
        self._opacity.setOpacity(0.0)
        self.show()
        self.raise_()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start(3000)

    def _fade_out(self) -> None:
        generation = self._generation
        self._fade.stop()
        self._fade.setStartValue(self._opacity.opacity())
        self._fade.setEndValue(0.0)
        try:
            self._fade.finished.disconnect()
        except TypeError:
            pass

        def done() -> None:
            if generation == self._generation:
                self.hide()

        self._fade.finished.connect(done)
        self._fade.start()

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = max(12, (parent.width() - self.width()) // 2)
        y = max(12, parent.height() - self.height() - 26)
        self.move(x, y)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg, border, fg = tone_colors(t, {"success": "success", "error": "error"}.get(self._kind, "accent"))
        card_bg = QColor(t.card_elevated)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QPen(border, 1.0))
        p.setBrush(card_bg)
        p.drawRoundedRect(rect, 12.0, 12.0)
        icon_name = {"success": "check-circle", "error": "alert", "info": "info"}.get(self._kind, "info")
        pm = icons.pixmap(icon_name, fg.name(), None, 18)
        p.drawPixmap(QRect(16, (self.height() - 18) // 2, 18, 18), pm)
        p.setFont(self._font)
        p.setPen(QColor(t.text))
        p.drawText(QRectF(42.0, 0.0, self.width() - 56.0, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._elided)
        p.end()


# --------------------------------------------------------------------------- overlay dialog
class OverlayDialog(QDialog):
    """Frameless, centered modal overlay with a dimmed window behind it."""

    def __init__(self, parent: QWidget, *, width: int = 460) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self._parent_window = parent.window()
        self._card_width = int(width)
        self._locked = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)
        outer.addStretch(1)
        self.card = QFrame(self)
        self.card.setObjectName("ModalCard")
        self.card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(24, 22, 24, 22)
        self.card_layout.setSpacing(14)
        outer.addWidget(self.card, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        self._shadow = ThemedShadow(self.card, blur=40.0, dy=12.0, alpha_dark=150, alpha_light=46)
        self._parent_window.installEventFilter(self)

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._parent_window and event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show) and self.isVisible():
            self._sync_geometry()
        return super().eventFilter(watched, event)

    def _sync_geometry(self) -> None:
        try:
            frame = self._parent_window.frameGeometry()
        except RuntimeError:
            return
        if frame.width() <= 0 or frame.height() <= 0:
            return
        self.setGeometry(frame)
        width = max(300, min(self._card_width, max(300, self.width() - 48)))
        self.card.setFixedWidth(width)
        self._reposition_card()

    def _reposition_card(self) -> None:
        # The outer layout centres the card; fixed width is enough.  Kept as a
        # hook for subclasses that need post-layout adjustments.
        self.card.updateGeometry()

    def showEvent(self, event) -> None:  # noqa: N802
        self._sync_geometry()
        super().showEvent(event)
        QTimer.singleShot(0, self._sync_geometry)

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        overlay = QColor(t.overlay)
        overlay.setAlpha(176 if t.dark else 96)
        p.fillRect(self.rect(), overlay)
        p.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and not self._locked:
            point = event.position().toPoint()
            if not self.card.geometry().contains(point):
                self.reject()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if not self._locked:
                self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def reject(self) -> None:
        if self._locked:
            return
        super().reject()


class SelectField(QFrame):
    """A themed single-choice select that opens a styled QMenu.

    It intentionally renders its current value itself (rather than relying on a
    platform QComboBox) so it matches the rest of the design system in both
    themes and can be fully driven from tests via `select_value()`.
    """

    value_changed = pyqtSignal(str)

    def __init__(
        self,
        options: Sequence[tuple[str, str]],
        value: str = "",
        *,
        height: int = 38,
        accessible_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("InputShell")
        self.setProperty("focused", False)
        self.setProperty("disabled", False)
        self.setFixedHeight(height)
        self.setMinimumWidth(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(accessible_name or "Select an option")
        self._options: list[tuple[str, str]] = []
        self._value = ""
        self._open_menu: QMenu | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 0, 8, 0)
        layout.setSpacing(6)
        self._label = label("", "Body")
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self._label, 1)
        self._chevron = icons.IconWidget("chevron-down", "secondary", 16, self)
        layout.addWidget(self._chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_options(options, value)

    # ------------------------------------------------------------------ value
    def options(self) -> list[tuple[str, str]]:
        return list(self._options)

    def value(self) -> str:
        return self._value

    def text(self) -> str:
        for val, text in self._options:
            if val == self._value:
                return text
        return self._value

    def set_options(self, options: Sequence[tuple[str, str]], value: str | None = None) -> None:
        self._options = [(str(v), str(t)) for v, t in options]
        target = self._value if value is None else str(value)
        if target and target not in {v for v, _t in self._options}:
            # Preserve an unknown/current backend value instead of hiding it.
            self._options.append((target, target))
        if not target and self._options:
            target = self._options[0][0]
        self._value = target
        self._refresh_label()

    def set_value(self, value: str, *, emit: bool = False) -> None:
        target = str(value)
        if target and target not in {v for v, _t in self._options}:
            self._options.append((target, target))
        changed = target != self._value
        self._value = target
        self._refresh_label()
        if emit and changed:
            self.value_changed.emit(self._value)

    def select_value(self, value: str) -> None:
        """Programmatic selection that behaves like a user choice (tests/automation)."""
        self.set_value(value, emit=True)

    def _refresh_label(self) -> None:
        self._label.setText(self.text())
        self.setAccessibleDescription(f"Current value: {self.text()}")

    # ----------------------------------------------------------------- events
    def _open(self) -> None:
        if not self.isEnabled():
            return
        menu = QMenu(self)
        for val, text in self._options:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(val == self._value)
            action.triggered.connect(lambda _checked=False, v=val: self._choose(v))
        self._open_menu = menu
        pos = self.mapToGlobal(QPoint(0, self.height() + 4))
        menu.exec(pos)
        self._open_menu = None

    def _choose(self, value: str) -> None:
        self.set_value(value, emit=True)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._open()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_F2):
            self._open()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.setProperty("focused", True)
        repolish(self)
        self._chevron.set_role("accent")
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.setProperty("focused", False)
        repolish(self)
        self._chevron.set_role("secondary")
        super().focusOutEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        if self.isEnabled():
            self._chevron.set_role("text")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._chevron.set_role("accent" if self.hasFocus() else "secondary")
        super().leaveEvent(event)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        self._label.setEnabled(enabled)
        self._chevron.setEnabled(enabled)
        self.setProperty("disabled", not enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        try:
            self._chevron.set_role("secondary" if enabled else "muted")
        except Exception:
            pass
        repolish(self)

    def setFocus(self, reason=Qt.FocusReason.OtherFocusReason) -> None:  # noqa: N802
        super().setFocus(reason)
