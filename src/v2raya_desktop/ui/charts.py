"""Lightweight, real-data charts painted with QPainter (no chart dependency)."""
from __future__ import annotations

import math
from typing import Sequence

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from ..utils.formatting import format_rate
from .theme import FONT_FAMILY, current_theme, qcolor, theme_manager


def _nice_ceiling(value: float) -> float:
    if value <= 0:
        return 1024.0
    exponent = math.floor(math.log2(value))
    base = 2.0 ** exponent
    for multiple in (1.0, 2.0, 4.0, 8.0):
        if value <= base * multiple:
            return base * multiple
    return base * 16.0


def _prepare_series(samples: Sequence[tuple[float, float]], width: float, left: float, top: float, height: float, y_max: float, slots: int) -> tuple[QPainterPath, QPainterPath, QPainterPath]:
    down = QPainterPath()
    up = QPainterPath()
    down_area = QPainterPath()
    n = len(samples)
    if n == 0:
        down.moveTo(left, top + height)
        up.moveTo(left, top + height)
        down_area.moveTo(left, top + height)
        down_area.lineTo(left + width, top + height)
        down_area.lineTo(left + width, top + height)
        down_area.closeSubpath()
        return down, up, down_area
    points_down: list[QPointF] = []
    points_up: list[QPointF] = []
    for i, (rx, tx) in enumerate(samples):
        slot = slots - n + i
        x = left + (slot / max(1, slots - 1)) * width
        yd = top + height - (max(0.0, rx) / y_max) * height
        yu = top + height - (max(0.0, tx) / y_max) * height
        points_down.append(QPointF(x, yd))
        points_up.append(QPointF(x, yu))
    down.moveTo(points_down[0])
    for point in points_down[1:]:
        down.lineTo(point)
    up.moveTo(points_up[0])
    for point in points_up[1:]:
        up.lineTo(point)
    down_area.moveTo(points_down[0].x(), top + height)
    for point in points_down:
        down_area.lineTo(point)
    down_area.lineTo(points_down[-1].x(), top + height)
    down_area.closeSubpath()
    return down, up, down_area


class Sparkline(QWidget):
    """Compact dual-series line chart for the dashboard network card."""

    def __init__(self, parent: QWidget | None = None, *, max_samples: int = 42, height: int = 38) -> None:
        super().__init__(parent)
        self._samples: list[tuple[float, float]] = []
        self._max_samples = max_samples
        self.setFixedHeight(height)
        self.setMinimumWidth(90)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        theme_manager().changed.connect(self.update)

    def set_samples(self, samples: Sequence[tuple[float, float]]) -> None:
        self._samples = list(samples)[-self._max_samples :]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if w < 8 or h < 8:
            p.end()
            return
        top = 4.0
        gap = 2.0
        plot_h = h - 8.0
        samples = self._samples
        max_rate = max((max(rx, tx) for rx, tx in samples), default=0.0)
        y_max = _nice_ceiling(max_rate * 1.15) if max_rate > 0 else 1024.0
        down, up, down_area = _prepare_series(samples, w, 0.0, top, plot_h, y_max, max(42, len(samples)))
        if samples:
            grad = QLinearGradient(0, top, 0, top + plot_h)
            grad.setColorAt(0.0, qcolor(t.chart_down, 0.20))
            grad.setColorAt(1.0, qcolor(t.chart_down, 0.0))
            p.fillPath(down_area, grad)
            pen = QPen(QColor(t.chart_up), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(up)
            pen = QPen(QColor(t.chart_down), 1.7)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(down)
        else:
            p.setPen(QPen(qcolor(t.border, 0.9), 1.0, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(0, top + plot_h), QPointF(w, top + plot_h))
        del gap
        p.end()


class TrafficChart(QWidget):
    """Last 60 seconds of real system throughput, with an auto-scaled axis."""

    SLOTS = 61

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples: list[tuple[float, float]] = []
        self.setMinimumHeight(214)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        theme_manager().changed.connect(self.update)

    def set_samples(self, samples: Sequence[tuple[float, float]]) -> None:
        new = list(samples)[-self.SLOTS :]
        if new != self._samples:
            self._samples = new
            if self.isVisible():
                self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        t = current_theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = float(self.width())
        height = float(self.height())
        left = 66.0
        right = 16.0
        top = 12.0
        bottom = 28.0
        plot_w = max(10.0, width - left - right)
        plot_h = max(10.0, height - top - bottom)

        samples = self._samples
        max_rate = max((max(rx, tx) for rx, tx in samples), default=0.0)
        y_max = _nice_ceiling(max_rate * 1.15) if max_rate > 0 else 1024.0

        font = QFont(FONT_FAMILY)
        font.setPixelSize(10)
        p.setFont(font)
        metrics = QFontMetrics(font)
        grid_pen = QPen(qcolor(t.border, 0.75 if t.dark else 0.9), 1.0)
        grid_pen.setStyle(Qt.PenStyle.DashLine)
        label_color = QColor(t.text_muted)

        # Horizontal grid + y labels.
        rows = 4
        for i in range(rows):
            frac = i / (rows - 1)
            y = top + plot_h * frac
            p.setPen(grid_pen)
            p.drawLine(QPointF(left, y), QPointF(left + plot_w, y))
            value = y_max * (1.0 - frac)
            label = format_rate(value) if i < rows - 1 else "0 B/s"
            p.setPen(label_color)
            p.drawText(QRectF(0, y - 8, left - 10, 16), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label)

        # X labels.
        p.setPen(label_color)
        p.drawText(QRectF(left - 12, top + plot_h + 7, 60, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "60s ago")
        p.drawText(QRectF(left + plot_w / 2 - 30, top + plot_h + 7, 60, 16), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), "30s")
        p.drawText(QRectF(left + plot_w - 48, top + plot_h + 7, 60, 16), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), "now")

        down, up, down_area = _prepare_series(samples, plot_w, left, top, plot_h, y_max, self.SLOTS)
        if max_rate > 0:
            p.save()
            p.setClipRect(QRectF(left, top, plot_w + 1, plot_h + 2))
            grad = QLinearGradient(0, top, 0, top + plot_h)
            grad.setColorAt(0.0, qcolor(t.chart_down, 0.22))
            grad.setColorAt(1.0, qcolor(t.chart_down, 0.0))
            p.fillPath(down_area, grad)
            pen = QPen(QColor(t.chart_up), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(up)
            pen = QPen(QColor(t.chart_down), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(down)
            p.restore()
        else:
            p.setPen(QPen(qcolor(t.border_strong, 0.7), 1.2, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(left, top + plot_h), QPointF(left + plot_w, top + plot_h))
            p.setPen(QColor(t.text_muted))
            p.drawText(QRectF(left, top + plot_h / 2 - 12, plot_w, 24), int(Qt.AlignmentFlag.AlignCenter), "Waiting for network activity…")
        p.end()
