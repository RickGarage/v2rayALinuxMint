"""Dark and light design tokens, typography, and the Qt stylesheet."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication

from ..services.settings import SettingsStore
from ..services.system_theme import SystemThemeWatcher, detect_system_theme

FONT_FAMILY = "Ubuntu Sans"
MONO_FAMILY = "Ubuntu Sans Mono"
ThemeName = Literal["dark", "light"]


@dataclass(frozen=True)
class Theme:
    name: ThemeName
    dark: bool
    bg: str
    sidebar: str
    sidebar_border: str
    card: str
    card_elevated: str
    card_hover: str
    input_bg: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_strong: str
    on_accent: str
    success: str
    success_text: str
    warning: str
    warning_text: str
    error: str
    error_text: str
    chart_down: str
    chart_up: str
    hero_from: str
    hero_to: str
    overlay: str
    shadow: str
    tooltip_bg: str
    tooltip_text: str
    disabled_bg: str
    disabled_text: str
    scrollbar: str
    selection: str
    close_hover: str


DARK = Theme(
    name="dark",
    dark=True,
    bg="#10141D",
    sidebar="#0B1018",
    sidebar_border="#1A2332",
    card="#171E2A",
    card_elevated="#1D2635",
    card_hover="#222D3F",
    input_bg="#0D131D",
    border="#263244",
    border_strong="#38485E",
    text="#F1F5F9",
    text_secondary="#9AA9BC",
    text_muted="#6F8198",
    accent="#38BDF8",
    accent_hover="#5BCBF9",
    accent_strong="#7DD3FC",
    on_accent="#06131F",
    success="#22C55E",
    success_text="#4ADE80",
    warning="#F59E0B",
    warning_text="#FBBF24",
    error="#EF4444",
    error_text="#FCA5A5",
    chart_down="#38BDF8",
    chart_up="#2DD4BF",
    hero_from="#1E2C40",
    hero_to="#141C2A",
    overlay="#03070E",
    shadow="#000000",
    tooltip_bg="#1D2635",
    tooltip_text="#F1F5F9",
    disabled_bg="#1B2432",
    disabled_text="#5E7088",
    scrollbar="#2A3649",
    selection="#0EA5E9",
    close_hover="#EF4444",
)

LIGHT = Theme(
    name="light",
    dark=False,
    bg="#F2F5FA",
    sidebar="#FFFFFF",
    sidebar_border="#E8EDF4",
    card="#FFFFFF",
    card_elevated="#F6F9FD",
    card_hover="#F1F7FD",
    input_bg="#F8FAFD",
    border="#E3E9F1",
    border_strong="#C9D5E3",
    text="#0F172A",
    text_secondary="#53647A",
    text_muted="#7B8BA1",
    accent="#0284C7",
    accent_hover="#0369A1",
    accent_strong="#075985",
    on_accent="#FFFFFF",
    success="#16A34A",
    success_text="#15803D",
    warning="#D97706",
    warning_text="#B45309",
    error="#DC2626",
    error_text="#B91C1C",
    chart_down="#0284C7",
    chart_up="#0D9488",
    hero_from="#FFFFFF",
    hero_to="#F4F9FF",
    overlay="#0F172A",
    shadow="#0F172A",
    tooltip_bg="#0F172A",
    tooltip_text="#F8FAFC",
    disabled_bg="#EEF2F7",
    disabled_text="#94A3B8",
    scrollbar="#C3CEDC",
    selection="#0284C7",
    close_hover="#DC2626",
)

THEMES: dict[str, Theme] = {"dark": DARK, "light": LIGHT}


def qcolor(hex_color: str, alpha: float = 1.0) -> QColor:
    color = QColor(hex_color)
    if alpha < 1.0:
        color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def qss_alpha(hex_color: str, alpha: float) -> str:
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {int(round(max(0.0, min(1.0, alpha)) * 255))})"


def build_stylesheet(t: Theme) -> str:
    a_soft = qss_alpha(t.accent, 0.13 if t.dark else 0.09)
    a_soft_strong = qss_alpha(t.accent, 0.20 if t.dark else 0.13)
    a_border = qss_alpha(t.accent, 0.36 if t.dark else 0.28)
    success_soft = qss_alpha(t.success, 0.15 if t.dark else 0.10)
    success_border = qss_alpha(t.success, 0.34 if t.dark else 0.26)
    warning_soft = qss_alpha(t.warning, 0.14 if t.dark else 0.10)
    warning_border = qss_alpha(t.warning, 0.34 if t.dark else 0.28)
    error_soft = qss_alpha(t.error, 0.15 if t.dark else 0.08)
    error_border = qss_alpha(t.error, 0.36 if t.dark else 0.26)
    hover_overlay = qss_alpha("#FFFFFF", 0.055) if t.dark else qss_alpha("#0F172A", 0.045)
    pressed_overlay = qss_alpha("#FFFFFF", 0.085) if t.dark else qss_alpha("#0F172A", 0.075)
    return f"""
/* Base */
QWidget {{
    color: {t.text};
    font-family: "{FONT_FAMILY}";
    font-size: 13px;
}}
QMainWindow, QWidget#AppRoot, QWidget#ContentArea, QWidget#PageRoot, QStackedWidget {{
    background-color: {t.bg};
}}
QWidget#LoginRoot, QWidget#LoginRightContent {{
    background-color: {t.bg};
}}
QToolTip {{
    background-color: {t.tooltip_bg};
    color: {t.tooltip_text};
    border: 1px solid {qss_alpha(t.border_strong, 0.8)};
    padding: 6px 9px;
    border-radius: 6px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget#ScrollContent {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px 2px 2px 0;
}}
QScrollBar::handle:vertical {{
    background: {t.scrollbar};
    border-radius: 4px;
    min-height: 36px;
    margin: 2px;
}}
QScrollBar::handle:vertical:hover {{ background: {t.border_strong}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; background: none; border: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0 2px 2px 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t.scrollbar};
    border-radius: 4px;
    min-width: 36px;
    margin: 2px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; background: none; border: none; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

/* Surfaces */
QWidget#Sidebar {{
    background-color: {t.sidebar};
    border-right: 1px solid {t.sidebar_border};
}}
QFrame#Card {{
    background-color: {t.card};
    border: 1px solid {t.border};
    border-radius: 18px;
}}
QFrame#CardElevated {{
    background-color: {t.card_elevated};
    border: 1px solid {t.border};
    border-radius: 16px;
}}
QFrame#CardTight {{
    background-color: {t.card};
    border: 1px solid {t.border};
    border-radius: 14px;
}}
QFrame#ServerRow {{
    background-color: {t.card};
    border: 1px solid {t.border};
    border-radius: 14px;
}}
QFrame#ServerRow:hover {{
    background-color: {t.card_hover};
    border-color: {t.border_strong};
}}
QFrame#ServerRow[active="true"] {{
    background-color: {a_soft};
    border-color: {a_border};
}}
QFrame#ServerRow[active="true"]:hover {{
    background-color: {a_soft_strong};
    border-color: {t.accent};
}}
QFrame#ServerRow[selected="true"] {{
    background-color: {a_soft};
    border: 1px solid {t.accent};
}}
QFrame#ServerRow[selected="true"]:hover {{
    background-color: {a_soft_strong};
    border-color: {t.accent};
}}
QFrame#BulkBar {{
    background-color: {t.card_elevated};
    border: 1px solid {t.border_strong};
    border-radius: 14px;
}}
QFrame#SubscriptionGroup {{
    background-color: {t.card};
    border: 1px solid {t.border};
    border-radius: 16px;
}}
QFrame#SubscriptionGroup:hover {{
    border-color: {t.border_strong};
}}
QFrame#OfflineBanner {{
    background-color: {warning_soft};
    border: 1px solid {warning_border};
    border-radius: 12px;
}}
QFrame#Notice {{
    background-color: {a_soft};
    border: 1px solid {a_border};
    border-radius: 14px;
}}
QFrame#NoticeNeutral {{
    background-color: {t.card_elevated};
    border: 1px solid {t.border};
    border-radius: 14px;
}}
QFrame#InputShell {{
    background-color: {t.input_bg};
    border: 1px solid {t.border};
    border-radius: 11px;
}}
QFrame#InputShell:hover {{
    border-color: {t.border_strong};
}}
QFrame#InputShell[focused="true"] {{
    border: 1px solid {t.accent};
}}
QFrame#InputShell[invalid="true"] {{
    border: 1px solid {t.error};
}}
QFrame#InputShell[disabled="true"] {{
    background-color: {t.disabled_bg};
    border-color: {t.border};
}}
QLineEdit#SettingInput {{
    padding: 7px 10px;
    min-height: 18px;
}}
QPlainTextEdit#CodeArea {{
    padding: 10px 12px;
    font-family: "{MONO_FAMILY}";
    font-size: 12px;
}}
QFrame#ModalCard {{
    background-color: {t.card};
    border: 1px solid {t.border_strong};
    border-radius: 18px;
}}
QFrame#LoginCard {{
    background-color: {t.card};
    border: 1px solid {t.border};
    border-radius: 22px;
}}
QFrame#SelectedBanner {{
    background-color: {a_soft};
    border: 1px solid {a_border};
    border-radius: 16px;
}}
QFrame#Divider {{
    background-color: {t.border};
    border: none;
    min-height: 1px;
    max-height: 1px;
}}
QFrame#VLine {{
    background-color: {t.border};
    border: none;
    min-width: 1px;
    max-width: 1px;
}}
QLabel#InlineError {{
    background-color: {error_soft};
    color: {t.error_text};
    border: 1px solid {error_border};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}}
QLabel#InlineNotice {{
    background-color: {warning_soft};
    color: {t.warning_text};
    border: 1px solid {warning_border};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}}
QLabel#InlineSuccess {{
    background-color: {success_soft};
    color: {t.success_text};
    border: 1px solid {success_border};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}}

/* Typography */
QLabel#PageTitle {{
    font-size: 26px;
    font-weight: 700;
    color: {t.text};
}}
QLabel#PageSubtitle {{
    font-size: 13px;
    color: {t.text_secondary};
}}
QLabel#DialogTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {t.text};
}}
QLabel#LoginTitle {{
    font-size: 25px;
    font-weight: 700;
    color: {t.text};
}}
QLabel#LoginSubtitle {{
    font-size: 13px;
    color: {t.text_secondary};
}}
QLabel#SectionTitle {{
    font-size: 15px;
    font-weight: 600;
    color: {t.text};
}}
QLabel#SettingTitle {{
    font-size: 13px;
    font-weight: 500;
    color: {t.text};
}}
QLabel#CardTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {t.text};
}}
QLabel#CardEyebrow {{
    font-size: 11px;
    font-weight: 600;
    color: {t.text_secondary};
}}
QLabel#Body {{
    font-size: 13px;
    color: {t.text};
}}
QLabel#Secondary {{
    font-size: 13px;
    color: {t.text_secondary};
}}
QLabel#Hint {{
    font-size: 12px;
    color: {t.text_muted};
}}
QLabel#Small {{
    font-size: 12px;
    color: {t.text_secondary};
}}
QLabel#FieldLabel {{
    font-size: 12px;
    font-weight: 500;
    color: {t.text_secondary};
}}
QLabel#KeyCap {{
    font-family: "{MONO_FAMILY}";
    font-size: 11px;
    color: {t.text};
    background-color: {t.card_elevated};
    border: 1px solid {t.border_strong};
    border-radius: 6px;
    padding: 2px 7px;
}}
QLabel#Mono {{
    font-family: "{MONO_FAMILY}";
    font-size: 12px;
    color: {t.text};
}}
QLabel#MonoSecondary {{
    font-family: "{MONO_FAMILY}";
    font-size: 12px;
    color: {t.text_secondary};
}}
QLabel#ValueXL {{
    font-size: 30px;
    font-weight: 700;
    color: {t.text};
}}
QLabel#ValueL {{
    font-size: 21px;
    font-weight: 600;
    color: {t.text};
}}
QLabel#ValueM {{
    font-size: 15px;
    font-weight: 600;
    color: {t.text};
}}
QLabel#BrandName {{
    font-size: 17px;
    font-weight: 700;
    color: {t.text};
}}
QLabel#BrandTag {{
    font-size: 10px;
    font-weight: 700;
    color: {t.accent};
    background-color: {a_soft};
    border: 1px solid {a_border};
    border-radius: 5px;
    padding: 1px 5px;
}}
QLabel#BrandSub {{
    font-size: 11px;
    color: {t.text_muted};
}}
QLabel#DangerText {{ color: {t.error_text}; }}
QLabel#SuccessText {{ color: {t.success_text}; }}
QLabel#WarningText {{ color: {t.warning_text}; }}
QLabel#AccentText {{ color: {t.accent}; }}
QLabel#MutedText {{ color: {t.text_muted}; }}

/* Inputs */
QLineEdit, QTextEdit, QPlainTextEdit {{
    background-color: {t.input_bg};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 10px;
    padding: 9px 11px;
    selection-background-color: {t.selection};
    selection-color: {t.on_accent};
}}
QLineEdit {{
    min-height: 22px;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {t.accent};
    background-color: {t.input_bg};
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover {{
    border-color: {t.border_strong};
}}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled {{
    color: {t.text_muted};
    background-color: {t.disabled_bg};
    border-color: {t.border};
}}
QLineEdit::placeholder {{ color: {t.text_muted}; }}
QTextEdit#TextArea, QPlainTextEdit#TextArea {{
    padding: 10px 12px;
    font-family: "{MONO_FAMILY}";
    font-size: 12px;
}}
QLineEdit#SearchInput {{
    padding-left: 34px;
    min-height: 20px;
}}
QLineEdit#FlatInput {{
    background: transparent;
    border: none;
    padding: 0;
    min-height: 20px;
}}
QLineEdit#FlatInput:focus {{ border: none; }}

/* Buttons */
QPushButton {{
    outline: none;
}}
QPushButton#PrimaryButton {{
    background-color: {t.accent};
    color: {t.on_accent};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0 15px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton#PrimaryButton:hover {{ background-color: {t.accent_hover}; }}
QPushButton#PrimaryButton:pressed {{ background-color: {t.accent_strong}; }}
QPushButton#PrimaryButton:focus {{ border: 1px solid {t.on_accent}; }}
QPushButton#PrimaryButton:disabled {{
    background-color: {t.disabled_bg};
    color: {t.disabled_text};
    border-color: {t.border};
}}
QPushButton#SecondaryButton {{
    background-color: {t.card_elevated};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 10px;
    padding: 0 13px;
    font-weight: 500;
    font-size: 13px;
}}
QPushButton#SecondaryButton:hover {{
    background-color: {t.card_hover};
    border-color: {t.accent};
}}
QPushButton#SecondaryButton:pressed {{ background-color: {t.card_elevated}; }}
QPushButton#SecondaryButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#SecondaryButton:disabled {{
    background-color: {t.disabled_bg};
    color: {t.disabled_text};
    border-color: {t.border};
}}
QPushButton#GhostButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 0 9px;
    font-weight: 500;
    font-size: 12px;
}}
QPushButton#GhostButton:hover {{
    background-color: {hover_overlay};
    color: {t.text};
}}
QPushButton#GhostButton:pressed {{ background-color: {pressed_overlay}; }}
QPushButton#GhostButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#GhostButton:disabled {{ color: {t.disabled_text}; background: transparent; }}
QPushButton#TextButton {{
    background: transparent;
    color: {t.accent};
    border: none;
    padding: 0 2px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#TextButton:hover {{ color: {t.accent_strong}; }}
QPushButton#TextButton:focus {{ border: 1px solid {t.accent}; border-radius: 5px; }}
QPushButton#TextButton:disabled {{ color: {t.disabled_text}; }}
QPushButton#DangerButton {{
    background-color: {t.error};
    color: #FFFFFF;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0 15px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton#DangerButton:hover {{ background-color: {qss_alpha(t.error, 0.86)}; }}
QPushButton#DangerButton:pressed {{ background-color: {t.error_text}; }}
QPushButton#DangerButton:focus {{ border: 1px solid #FFFFFF; }}
QPushButton#DangerButton:disabled {{
    background-color: {t.disabled_bg};
    color: {t.disabled_text};
    border-color: {t.border};
}}
QPushButton#DangerGhostButton {{
    background-color: transparent;
    color: {t.error_text};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 0 9px;
    font-weight: 500;
    font-size: 12px;
}}
QPushButton#DangerGhostButton:hover {{
    background-color: {error_soft};
    border-color: {error_border};
}}
QPushButton#DangerGhostButton:focus {{ border: 1px solid {t.error}; }}
QPushButton#DangerGhostButton:disabled {{ color: {t.disabled_text}; background: transparent; }}
QPushButton#ChipButton {{
    background-color: {t.card_elevated};
    color: {t.text_secondary};
    border: 1px solid {t.border};
    border-radius: 9px;
    padding: 0 10px;
    font-weight: 500;
    font-size: 12px;
}}
QPushButton#ChipButton:hover {{ color: {t.text}; border-color: {t.border_strong}; background: {t.card_hover}; }}
QPushButton#ChipButton:checked {{
    color: {t.accent};
    border-color: {a_border};
    background-color: {a_soft};
}}
QPushButton#TabButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0 14px;
    font-weight: 600;
    font-size: 13px;
}}
QPushButton#TabButton:hover {{
    color: {t.text};
    background-color: {hover_overlay};
}}
QPushButton#TabButton:checked {{
    color: {t.accent};
    background-color: {a_soft};
    border: 1px solid {a_border};
}}
QPushButton#TabButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#TabButton:disabled {{ color: {t.disabled_text}; }}
QPushButton#SegmentButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 0 10px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#SegmentButton:hover {{
    color: {t.text};
    background-color: {hover_overlay};
}}
QPushButton#SegmentButton:checked {{
    color: {t.accent};
    background-color: {a_soft};
    border: 1px solid {a_border};
}}
QPushButton#SegmentButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#SegmentButton:disabled {{ color: {t.disabled_text}; }}
QToolButton#IconButton, QToolButton#IconButtonDanger, QToolButton#IconButtonAccent {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 0;
}}
QToolButton#IconButton:hover, QToolButton#IconButtonDanger:hover, QToolButton#IconButtonAccent:hover {{
    background-color: {hover_overlay};
    border-color: {t.border};
}}
QToolButton#IconButton:pressed, QToolButton#IconButtonDanger:pressed, QToolButton#IconButtonAccent:pressed {{ background-color: {pressed_overlay}; }}
QToolButton#IconButton:focus, QToolButton#IconButtonDanger:focus, QToolButton#IconButtonAccent:focus {{ border: 1px solid {t.accent}; }}
QToolButton#IconButton:disabled, QToolButton#IconButtonDanger:disabled, QToolButton#IconButtonAccent:disabled {{ background: transparent; }}
QToolButton#IconButtonDanger:hover {{
    background-color: {error_soft};
    border-color: {error_border};
}}
QToolButton#IconButtonAccent:hover {{
    background-color: {a_soft};
    border-color: {a_border};
}}

/* Menus */
QMenu {{
    background-color: {t.card_elevated};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 24px 7px 12px;
    border-radius: 7px;
    color: {t.text};
    font-size: 13px;
}}
QMenu::item:selected {{
    background-color: {a_soft};
    color: {t.text};
}}
QMenu::item:disabled {{
    color: {t.text_muted};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t.border};
    margin: 6px 8px;
}}
QMenu::icon {{ padding-left: 8px; }}
"""


class ThemeManager(QObject):
    """Owns the effective theme and republishes the application stylesheet."""

    changed = pyqtSignal()
    mode_changed = pyqtSignal(str)

    def __init__(
        self,
        app: QApplication,
        settings: SettingsStore | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.app = app
        self.settings = settings
        self.mode: str = settings.settings.theme if settings is not None else "dark"
        if self.mode not in {"dark", "light", "system"}:
            self.mode = "dark"
        self._system_theme: str | None = detect_system_theme() if self.mode == "system" else None
        self._watcher = SystemThemeWatcher(self)
        self._watcher.changed.connect(self._on_system_theme_changed)
        self._theme = self._resolve()
        self._apply_styles()
        if self.mode == "system":
            self._watcher.set_enabled(True)

    @property
    def theme(self) -> Theme:
        return self._theme

    @property
    def effective_name(self) -> str:
        return self._theme.name

    def _resolve(self) -> Theme:
        if self.mode == "system":
            return LIGHT if self._system_theme == "light" else DARK
        return LIGHT if self.mode == "light" else DARK

    def _apply_styles(self) -> None:
        t = self._theme
        self.app.setStyleSheet(build_stylesheet(t))
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(t.bg))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(t.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(t.input_bg))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(t.card_elevated))
        palette.setColor(QPalette.ColorRole.Text, QColor(t.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(t.card_elevated))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(t.text))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(t.selection))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(t.on_accent))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(t.tooltip_bg))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(t.tooltip_text))
        self.app.setPalette(palette)
        font = QFont(FONT_FAMILY, 10)
        self.app.setFont(font)
        self.changed.emit()

    def _on_system_theme_changed(self, name: str) -> None:
        self._system_theme = name
        if self.mode != "system":
            return
        new_theme = self._resolve()
        if new_theme != self._theme:
            self._theme = new_theme
            self._apply_styles()

    def set_mode(self, mode: str) -> None:
        if mode not in {"dark", "light", "system"}:
            return
        if mode == self.mode:
            return
        self.mode = mode
        if self.settings is not None:
            self.settings.update(theme=mode)
        if mode == "system":
            self._system_theme = detect_system_theme()
            self._watcher.set_enabled(True)
        else:
            self._watcher.set_enabled(False)
            self._system_theme = None
        new_theme = self._resolve()
        if new_theme != self._theme:
            self._theme = new_theme
            self._apply_styles()
        self.mode_changed.emit(mode)

    def refresh_system_theme(self) -> None:
        if self.mode == "system":
            self._system_theme = detect_system_theme()
            new_theme = self._resolve()
            if new_theme != self._theme:
                self._theme = new_theme
                self._apply_styles()
        self._watcher.refresh_now()


_theme_manager: ThemeManager | None = None


def init_theme_manager(app: QApplication, settings: SettingsStore | None = None) -> ThemeManager:
    global _theme_manager
    _theme_manager = ThemeManager(app, settings)
    return _theme_manager


def theme_manager() -> ThemeManager:
    if _theme_manager is None:
        raise RuntimeError("ThemeManager has not been initialised")
    return _theme_manager


def current_theme() -> Theme:
    return theme_manager().theme


def reset_theme_manager_for_tests() -> None:  # pragma: no cover - test helper
    global _theme_manager
    _theme_manager = None
