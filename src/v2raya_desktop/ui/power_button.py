"""The signature connection control: a large, custom-painted power button."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QLinearGradient, QMouseEvent, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from . import icons
from .theme import FONT_FAMILY, current_theme, qcolor, theme_manager


class PowerButton(QWidget):
    """A circular action button whose visual state mirrors the backend state."""

    clicked = pyqtSignal()

    WIDGET_SIZE = 236
    RADIUS = 84.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(self.WIDGET_SIZE, self.WIDGET_SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._state = "disconnected"
        self._label = "Connect"
        self._enabled = True
        self._hover = 0.0
        self._hovered = False
        self._pressed = False
        self._spin = 0
        self._spinning = False
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(60)
        self._spin_timer.timeout.connect(self._tick_spin)
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(150)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_anim)
        theme_manager().changed.connect(self.update)
        self.setAccessibleName("Connect")
        self.setAccessibleDescription("VPN connection control")

    # ------------------------------------------------------------------ public
    def set_state(self, state: str, label: str, enabled: bool = True) -> None:
        changed = (state, label, enabled) != (self._state, self._label, self._enabled)
        self._state = state
        self._label = label
        self._enabled = bool(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._enabled else Qt.CursorShape.ArrowCursor)
        self.setAccessibleName(label or state.title())
        if not self._enabled:
            self._hovered = False
            self._set_hover(0.0)
            self._pressed = False
        self._sync_spinner()
        if changed:
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.WIDGET_SIZE, self.WIDGET_SIZE)

    # ----------------------------------------------------------------- events
    def _sync_spinner(self) -> None:
        should = self._state in {"connecting", "reconnecting"} and self.isVisible()
        if should and not self._spinning:
            self._spinning = True
            self._spin_timer.start()
        elif not should and self._spinning:
            self._spinning = False
            self._spin_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_spinner()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._spin_timer.stop()
        self._spinning = False
        super().hideEvent(event)

    def _tick_spin(self) -> None:
        if not self.isVisible():
            self._spin_timer.stop()
            self._spinning = False
            return
        self._spin = (self._spin + 6) % 360
        self.update()

    def _set_hover(self, value: float) -> None:
        self._hover = max(0.0, min(1.0, float(value)))
        self.update()

    def _on_hover_anim(self, value) -> None:
        self._hover = float(value)
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if self._enabled:
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover)
            self._hover_anim.setEndValue(1.0)
            self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._pressed = False
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._enabled:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        was_pressed = self._pressed
        self._pressed = False
        self.update()
        if was_pressed and event.button() == Qt.MouseButton.LeftButton and self._enabled:
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self._enabled:
            if not event.isAutoRepeat():
                self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ paint
    def _palette(self):
        t = current_theme()
        state = self._state
        enabled = self._enabled
        if not enabled and state in {"disconnected", "connected"}:
            state = "offline"
        if state == "connected":
            start = QColor(t.success).lighter(114)
            end = QColor(t.success).darker(108)
            fg = QColor("#04200F")
            tone = QColor(t.success)
            icon_name = "power"
            text_color = fg
        elif state == "connecting":
            start = QColor(t.card_elevated)
            end = QColor(t.card_elevated)
            fg = QColor(t.accent)
            tone = QColor(t.accent)
            icon_name = "power"
            text_color = QColor(t.text)
        elif state == "reconnecting":
            start = QColor(t.card_elevated)
            end = QColor(t.card_elevated)
            fg = QColor(t.warning_text)
            tone = QColor(t.warning)
            icon_name = "power"
            text_color = QColor(t.text)
        elif state == "error":
            start = QColor(t.card_elevated)
            end = QColor(t.card_elevated)
            fg = QColor(t.error_text)
            tone = QColor(t.error)
            icon_name = "alert"
            text_color = QColor(t.error_text)
        elif state == "offline":
            start = QColor(t.disabled_bg)
            end = QColor(t.disabled_bg)
            fg = QColor(t.disabled_text)
            tone = QColor(t.border_strong)
            icon_name = "power"
            text_color = QColor(t.disabled_text)
        else:  # disconnected
            start = QColor(t.accent).lighter(114)
            end = QColor(t.accent)
            fg = QColor(t.on_accent)
            tone = QColor(t.accent)
            icon_name = "power"
            text_color = fg
        return t, state, start, end, fg, tone, icon_name, text_color

    def paintEvent(self, event) -> None:  # noqa: N802
        t, state, start, end, fg, tone, icon_name, text_color = self._palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self.RADIUS
        hover = self._hover if self._enabled else 0.0
        press = 1.0 if self._pressed else 0.0

        # Soft aura behind the button.
        aura_r = 118.0
        aura = QRadialGradient(cx, cy, aura_r)
        aura.setColorAt(0.0, qcolor(tone.name(), 0.20 + 0.10 * hover))
        aura.setColorAt(0.62, qcolor(tone.name(), 0.07 + 0.05 * hover))
        aura.setColorAt(1.0, qcolor(tone.name(), 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(aura)
        p.drawEllipse(QPointF(cx, cy), aura_r, aura_r)

        # Decorative orbit ring (and spinner when the backend is working).
        ring_r = r + 14.0
        ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcolor(tone.name(), 0.16 + 0.08 * hover), 1.4))
        p.drawEllipse(ring_rect)
        p.setPen(QPen(qcolor(tone.name(), 0.08), 1.0))
        p.drawEllipse(QRectF(cx - ring_r - 7, cy - ring_r - 7, (ring_r + 7) * 2, (ring_r + 7) * 2))
        if state in {"connecting", "reconnecting"}:
            pen = QPen(tone, 2.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(ring_rect, int((-self._spin) * 16), int(-78 * 16))

        # Filled circle.
        radius = r - press * 1.2
        circle = QRectF(cx - radius, cy - radius + press * 1.0, radius * 2, radius * 2)
        gradient = QLinearGradient(circle.topLeft(), circle.bottomRight())
        gradient.setColorAt(0.0, start.lighter(104) if state in {"disconnected", "connected"} else start)
        gradient.setColorAt(1.0, end)
        if state in {"connecting", "reconnecting", "error", "offline"}:
            p.setPen(QPen(qcolor(tone.name(), 0.42 if state != "offline" else 0.55), 1.4))
        else:
            p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient)
        p.drawEllipse(circle)
        if state in {"disconnected", "connected"}:
            # A restrained top-edge highlight.
            p.setPen(QPen(QColor(255, 255, 255, 46), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(cx - radius + 10, cy - radius + 9, (radius - 10) * 2, (radius - 10) * 2), 58 * 16, 64 * 16)

        # Icon and label.
        icon_pm = icons.pixmap(icon_name, fg.name(), None, 36 if state != "error" else 34)
        icon_rect = QRectF(cx - 18, cy - 37, 36, 36)
        p.drawPixmap(icon_rect.toRect(), icon_pm)

        font = QFont(FONT_FAMILY)
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(text_color)
        label_text = self._label
        metrics = QFontMetrics(font)
        max_width = int(radius * 2 - 22)
        if metrics.horizontalAdvance(label_text) > max_width:
            label_text = metrics.elidedText(label_text, Qt.TextElideMode.ElideRight, max_width)
        p.drawText(QRectF(cx - radius, cy + 10, radius * 2, 30), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), label_text)

        # Focus indicator for keyboard users.
        if self.hasFocus():
            pen = QPen(qcolor(t.accent, 0.85), 1.6)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            focus_r = ring_r + 5.0
            p.drawEllipse(QRectF(cx - focus_r, cy - focus_r, focus_r * 2, focus_r * 2))
        p.end()
