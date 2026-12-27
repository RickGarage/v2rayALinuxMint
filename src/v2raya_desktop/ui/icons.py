"""Theme-aware, original line iconography rendered from our SVG set."""
from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QByteArray, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication, QWidget

from ..paths import ui_icon_path
from .theme import Theme, current_theme, qcolor, theme_manager

ROLE_MAP = {
    "text": "text",
    "primary": "text",
    "secondary": "text_secondary",
    "muted": "text_muted",
    "accent": "accent",
    "accent_strong": "accent_strong",
    "on_accent": "on_accent",
    "success": "success",
    "warning": "warning",
    "error": "error",
    "error_text": "error_text",
    "white": None,
}


def resolve_color(color: str | None = None, role: str | None = None, theme: Theme | None = None) -> QColor:
    if color:
        return QColor(color)
    t = theme or current_theme()
    attr = ROLE_MAP.get(role or "text", "text")
    if attr is None:
        return QColor("#FFFFFF")
    return QColor(getattr(t, attr))


def _read_svg(name: str) -> str:
    path = ui_icon_path(name)
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        fallback = ui_icon_path("about")
        try:
            return fallback.read_text(encoding="utf-8")
        except OSError:
            return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2"/></svg>'


def _screen_dpr() -> float:
    app = QApplication.instance()
    if app is None:
        return 1.0
    screen = app.primaryScreen()
    if screen is None:
        return 1.0
    try:
        return max(1.0, float(screen.devicePixelRatio()))
    except Exception:
        return 1.0


@lru_cache(maxsize=512)
def _render_pixmap(name: str, color_hex: str, size: int, dpr: int) -> QPixmap:
    svg = _read_svg(name).replace("currentColor", color_hex)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    physical = max(1, int(round(size * dpr)))
    image = QImage(physical, physical, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    if renderer.isValid():
        renderer.render(painter, QRectF(0.0, 0.0, float(physical), float(physical)))
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(float(dpr))
    return pixmap


def pixmap(name: str, color: str | None = None, role: str | None = None, size: int = 18, dpr: int | None = None) -> QPixmap:
    resolved = resolve_color(color, role)
    if dpr is None:
        dpr = int(round(_screen_dpr()))
    dpr = max(1, min(4, int(dpr)))
    return _render_pixmap(name, resolved.name(), max(8, int(size)), dpr)


def icon(name: str, color: str | None = None, role: str | None = None, size: int = 18) -> QIcon:
    """Build a QIcon with normal, active and disabled pixmaps for the current theme."""
    t = current_theme()
    normal = resolve_color(color, role, t)
    disabled = QColor(t.disabled_text)
    result = QIcon()
    for dpr in (1, 2):
        result.addPixmap(pixmap(name, normal.name(), None, size, dpr), QIcon.Mode.Normal, QIcon.State.Off)
        result.addPixmap(pixmap(name, normal.name(), None, size, dpr), QIcon.Mode.Active, QIcon.State.Off)
        result.addPixmap(pixmap(name, disabled.name(), None, size, dpr), QIcon.Mode.Disabled, QIcon.State.Off)
    return result


def themed_icon(name: str, role: str = "text", size: int = 18) -> QIcon:
    return icon(name, role=role, size=size)


class IconWidget(QWidget):
    """A crisp, theme-reactive line icon centered in a widget."""

    def __init__(
        self,
        name: str,
        role: str = "secondary",
        size: int = 18,
        parent: QWidget | None = None,
        color: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._name = name
        self._role = role
        self._color = color
        self._icon_size = int(size)
        self.setFixedSize(self._icon_size, self._icon_size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        theme_manager().changed.connect(self._on_theme_changed)

    def set_icon(self, name: str, role: str | None = None) -> None:
        self._name = name
        if role is not None:
            self._role = role
        self.update()

    def set_role(self, role: str) -> None:
        self._role = role
        self.update()

    def _on_theme_changed(self) -> None:
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pm = pixmap(self._name, self._color, self._role, self._icon_size)
        logical = QSize(self._icon_size, self._icon_size)
        x = (self.width() - logical.width()) // 2
        y = (self.height() - logical.height()) // 2
        painter.drawPixmap(QRect(x, y, logical.width(), logical.height()), pm)
        painter.end()


@lru_cache(maxsize=32)
def app_icon_pixmap(size: int = 64, dpr: int = 1) -> QPixmap:
    """Render the original application icon from assets/icon.svg at any size."""
    from ..paths import icon_path

    physical = max(1, int(round(size * max(1, dpr))))
    image = QImage(physical, physical, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(str(icon_path()))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    if renderer.isValid():
        renderer.render(painter, QRectF(0.0, 0.0, float(physical), float(physical)))
    painter.end()
    pm = QPixmap.fromImage(image)
    pm.setDevicePixelRatio(float(max(1, dpr)))
    return pm


class AppLogo(QWidget):
    """The application mark (transparent outside the rounded tile)."""

    def __init__(self, size: int = 36, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = int(size)
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        pm = app_icon_pixmap(self._size)
        painter.drawPixmap(QRect(0, 0, self._size, self._size), pm)
        painter.end()
