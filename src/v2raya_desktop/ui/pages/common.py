"""Shared page scaffolding: scrollable surfaces, headers, and empty states."""
from __future__ import annotations

from typing import Iterable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..components import ActionButton, IconBadge, label


class ScrollPage(QWidget):
    """A page with a transparent scroll area and generous, consistent margins."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PageRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        outer.addWidget(self.scroll)
        self.content = QWidget()
        self.content.setObjectName("ScrollContent")
        self.scroll.setWidget(self.content)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(30, 24, 30, 28)
        self.body.setSpacing(0)

    def screenshot_scroll_to_top(self) -> None:
        self.scroll.verticalScrollBar().setValue(0)


class PageHeader(QWidget):
    """Title, subtitle, and optional right-aligned actions."""

    def __init__(self, title: str, subtitle: str = "", actions: Iterable[QWidget] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        self.title_label = label(title, "PageTitle")
        self.subtitle_label = label(subtitle, "PageSubtitle", wrap=True)
        self.subtitle_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        text_col.addWidget(self.title_label)
        if subtitle:
            text_col.addWidget(self.subtitle_label)
        layout.addLayout(text_col, 1)
        if actions:
            action_row = QHBoxLayout()
            action_row.setContentsMargins(0, 0, 0, 0)
            action_row.setSpacing(8)
            for action in actions:
                action_row.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(action_row, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        body: str,
        action_text: str = "",
        action_icon: str | None = None,
        *,
        tone: str = "accent",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 36, 24, 36)
        layout.setSpacing(0)
        badge_row = QHBoxLayout()
        badge_row.addStretch(1)
        badge_row.addWidget(IconBadge(icon_name, tone, size=56, icon_size=26, parent=self))
        badge_row.addStretch(1)
        layout.addLayout(badge_row)
        layout.addSpacing(16)
        title_label = label(title, "SectionTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        layout.addSpacing(6)
        body_label = label(body, "Secondary", wrap=True)
        body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body_label.setMaximumWidth(430)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(body_label)
        row.addStretch(1)
        layout.addLayout(row)
        if action_text:
            layout.addSpacing(18)
            button_row = QHBoxLayout()
            button_row.addStretch(1)
            button = ActionButton(action_text, "PrimaryButton", icon_name=action_icon, height=36)
            button_row.addWidget(button)
            button_row.addStretch(1)
            layout.addLayout(button_row)
            self.action_button = button
        else:
            self.action_button = None


class InlineBanner(QFrame):
    """A rounded notice with an icon and optional action button."""

    def __init__(
        self,
        icon_name: str,
        text: str,
        *,
        tone: str = "accent",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Notice")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 11)
        layout.setSpacing(10)
        self._icon = IconBadge(icon_name, tone, size=30, icon_size=16, parent=self)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        self.text_label = label(text, "Small", wrap=True)
        layout.addWidget(self.text_label, 1)
        self.action_row = QHBoxLayout()
        self.action_row.setContentsMargins(0, 0, 0, 0)
        self.action_row.setSpacing(6)
        layout.addLayout(self.action_row)
