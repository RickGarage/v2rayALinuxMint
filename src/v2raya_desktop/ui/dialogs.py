"""Focused modal dialogs for confirmations, imports, and backend setup."""
from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

from ..backend.client import normalize_backend_url
from ..backend.models import PROXY_OUTBOUND, SUBSCRIPTION, SUBSCRIPTION_SERVER, Which
from ..services.controller import BackendController
from .components import ActionButton, IconBadge, IconLineEdit, OverlayDialog, label
from .theme import current_theme


def _header(icon_name: str, tone: str, title: str, subtitle: str = "") -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(14)
    layout.addWidget(IconBadge(icon_name, tone, size=44, icon_size=22), 0, Qt.AlignmentFlag.AlignTop)
    text_col = QVBoxLayout()
    text_col.setContentsMargins(0, 0, 0, 0)
    text_col.setSpacing(4)
    title_label = label(title, "DialogTitle", wrap=True)
    text_col.addWidget(title_label)
    if subtitle:
        text_col.addWidget(label(subtitle, "Secondary", wrap=True))
    layout.addLayout(text_col, 1)
    return row


def _footer(dialog: OverlayDialog, cancel: ActionButton, confirm: ActionButton) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 6, 0, 0)
    row.setSpacing(8)
    row.addStretch(1)
    row.addWidget(cancel)
    row.addWidget(confirm)
    return row


class ConfirmDialog(OverlayDialog):
    def __init__(
        self,
        parent: QWidget,
        title: str,
        message: str,
        *,
        confirm_text: str = "Confirm",
        cancel_text: str = "Cancel",
        icon_name: str = "alert",
        tone: str = "warning",
        danger: bool = False,
        width: int = 450,
    ) -> None:
        super().__init__(parent, width=width)
        self.card_layout.addWidget(_header(icon_name, tone, title))
        if message:
            body = label(message, "Secondary", wrap=True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.card_layout.addWidget(body)
        cancel = ActionButton(cancel_text, "GhostButton", height=38)
        confirm = ActionButton(confirm_text, "DangerButton" if danger else "PrimaryButton", height=38)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)
        confirm.setDefault(True)
        confirm.setFocus()
        self.cancel_button = cancel
        self.confirm_button = confirm
        self.card_layout.addLayout(_footer(self, cancel, confirm))
        QTimer.singleShot(0, confirm.setFocus)


class AddConfigurationDialog(OverlayDialog):
    def __init__(self, parent: QWidget, controller: BackendController) -> None:
        super().__init__(parent, width=540)
        self.controller = controller
        self.result_message = ""
        self.card_layout.addWidget(
            _header(
                "plus",
                "accent",
                "Add configuration",
                "Import a share link, several links, or a subscription address.",
            )
        )
        self.editor = QTextEdit(self)
        self.editor.setObjectName("TextArea")
        self.editor.setAcceptRichText(False)
        self.editor.setTabChangesFocus(True)
        self.editor.setFixedHeight(126)
        self.editor.setPlaceholderText(
            "vmess://…   vless://…   ss://…   trojan://…\n\nOr a subscription URL:\nhttps://example.com/subscription"
        )
        self.editor.setAccessibleName("Configuration links or subscription URL")
        self.card_layout.addWidget(self.editor)
        self.card_layout.addWidget(
            label(
                "v2rayA accepts VMess, VLESS, Shadowsocks, Trojan, TUIC and more. Subscription URLs are downloaded by v2rayA. Links may contain credentials, so they are sent only to your local backend and never logged or displayed again.",
                "Hint",
                wrap=True,
            )
        )
        self.error_label = label("", "InlineError", wrap=True)
        self.error_label.hide()
        self.card_layout.addWidget(self.error_label)
        self.cancel_button = ActionButton("Cancel", "GhostButton", height=38)
        self.import_button = ActionButton("Import", "PrimaryButton", icon_name="plus", height=38)
        self.cancel_button.clicked.connect(self.reject)
        self.import_button.clicked.connect(self._submit)
        self.card_layout.addLayout(_footer(self, self.cancel_button, self.import_button))
        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(self._submit)
        QTimer.singleShot(0, self.editor.setFocus)

    def _set_busy(self, busy: bool) -> None:
        self.set_locked(busy)
        self.editor.setEnabled(not busy)
        self.cancel_button.setEnabled(not busy)
        self.import_button.setEnabled(not busy)
        self.import_button.setText("Importing…" if busy else "Import")
        if busy:
            self.error_label.hide()

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    def _submit(self) -> None:
        if self.import_button.isEnabled() is False:
            return
        text = self.editor.toPlainText().strip()
        if not text:
            self._set_busy(False)
            self._show_error("Paste a share link or subscription URL first.")
            self.editor.setFocus()
            return
        self._set_busy(True)

        def done(ok: bool, message: str) -> None:
            if not self.isVisible():
                return
            if ok:
                self.result_message = message or "Configuration imported."
                self.accept()
                return
            if self.controller.auth_state != "authenticated":
                self.set_locked(False)
                self.reject()
                return
            self._set_busy(False)
            self._show_error(message)
            self.editor.setFocus()

        self.controller.add_configuration(text, done)


class DeleteConfigurationDialog(OverlayDialog):
    def __init__(self, parent: QWidget, controller: BackendController, which: Which, display_name: str) -> None:
        super().__init__(parent, width=480)
        self.controller = controller
        self.which = which
        self.result_message = ""
        self.display_name = display_name
        if which.type == SUBSCRIPTION:
            sub = controller.touch.subscription_by_id(which.id)
            label_name = sub.label if sub else display_name
            count = sub.server_count if sub else 0
            in_use = any(
                (w.type == SUBSCRIPTION_SERVER and w.sub == (sub.index if sub else -1))
                or (w.type == SUBSCRIPTION and w.id == which.id)
                for w in controller.touch.connected
            )
            title = "Remove subscription?"
            node_text = f" and its {count} node{'s' if count != 1 else ''}" if count else ""
            message = (
                f"“{label_name}”{node_text} will be removed from v2rayA.\n\n"
                + (
                    "It is currently selected, so your VPN connection may be interrupted."
                    if in_use
                    else "This only removes the subscription from v2rayA. It doesn't stop the v2rayA service."
                )
            )
            icon_name, tone = "trash", "error"
        else:
            in_use = any(w.type == "server" and w.id == which.id for w in controller.touch.connected)
            title = "Remove server?"
            message = (
                f"“{display_name}” will be removed from v2rayA.\n\n"
                + (
                    "It is currently selected, so your VPN connection may be interrupted."
                    if in_use
                    else "This only removes the server from v2rayA. It doesn't stop the v2rayA service."
                )
            )
            icon_name, tone = "trash", "error"
        self.card_layout.addWidget(_header(icon_name, tone, title, f"“{display_name}”"))
        body = label(message, "Secondary", wrap=True)
        self.card_layout.addWidget(body)
        self.error_label = label("", "InlineError", wrap=True)
        self.error_label.hide()
        self.card_layout.addWidget(self.error_label)
        self.cancel_button = ActionButton("Keep it", "GhostButton", height=38)
        self.delete_button = ActionButton("Remove", "DangerButton", height=38)
        self.cancel_button.clicked.connect(self.reject)
        self.delete_button.clicked.connect(self._submit)
        self.card_layout.addLayout(_footer(self, self.cancel_button, self.delete_button))
        QTimer.singleShot(0, self.cancel_button.setFocus)

    def _submit(self) -> None:
        if not self.delete_button.isEnabled():
            return
        self.set_locked(True)
        self.delete_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.delete_button.setText("Removing…")
        self.error_label.hide()

        def done(ok: bool, message: str) -> None:
            if not self.isVisible():
                return
            if ok:
                self.result_message = message or "Configuration removed."
                self.accept()
                return
            if self.controller.auth_state != "authenticated":
                self.set_locked(False)
                self.reject()
                return
            self.set_locked(False)
            self.delete_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.delete_button.setText("Remove")
            self.error_label.setText(message)
            self.error_label.show()

        self.controller.delete_configuration(self.which, done)


class UpdateSubscriptionDialog(OverlayDialog):
    def __init__(self, parent: QWidget, controller: BackendController, sub_id: int, display_name: str) -> None:
        super().__init__(parent, width=480)
        self.controller = controller
        self.sub_id = sub_id
        self.result_message = ""
        sub = controller.touch.subscription_by_id(sub_id)
        is_selected = False
        if sub is not None:
            is_selected = any(
                (w.type == SUBSCRIPTION_SERVER and w.sub == sub.index) or (w.type == SUBSCRIPTION and w.id == sub.id)
                for w in controller.touch.connected
            )
        self.card_layout.addWidget(
            _header(
                "refresh",
                "accent",
                "Update subscription?",
                display_name,
            )
        )
        message = (
            "v2rayA will contact your subscription provider and replace the current node list for this subscription with the latest one. "
            "If a selected node changes, the connection may restart."
            + ("\n\nThis subscription currently contains selected nodes." if is_selected else "")
        )
        self.card_layout.addWidget(label(message, "Secondary", wrap=True))
        self.error_label = label("", "InlineError", wrap=True)
        self.error_label.hide()
        self.card_layout.addWidget(self.error_label)
        self.cancel_button = ActionButton("Cancel", "GhostButton", height=38)
        self.update_button = ActionButton("Update", "PrimaryButton", icon_name="refresh", height=38)
        self.cancel_button.clicked.connect(self.reject)
        self.update_button.clicked.connect(self._submit)
        self.card_layout.addLayout(_footer(self, self.cancel_button, self.update_button))
        QTimer.singleShot(0, self.update_button.setFocus)

    def _submit(self) -> None:
        if not self.update_button.isEnabled():
            return
        self.set_locked(True)
        self.update_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.update_button.setText("Updating…")
        self.error_label.hide()

        def done(ok: bool, message: str) -> None:
            if not self.isVisible():
                return
            if ok:
                self.result_message = message or "Subscription updated."
                self.accept()
                return
            if self.controller.auth_state != "authenticated":
                self.set_locked(False)
                self.reject()
                return
            self.set_locked(False)
            self.update_button.setEnabled(True)
            self.cancel_button.setEnabled(True)
            self.update_button.setText("Update")
            self.error_label.setText(message)
            self.error_label.show()

        self.controller.update_subscription(self.sub_id, done)


class BackendAddressDialog(OverlayDialog):
    def __init__(self, parent: QWidget, current_url: str) -> None:
        super().__init__(parent, width=500)
        self.url: str | None = None
        self.current_url = current_url
        self.card_layout.addWidget(
            _header(
                "link",
                "accent",
                "v2rayA backend",
                "The local v2rayA service this client connects to.",
            )
        )
        self.field = IconLineEdit("http://127.0.0.1:2017", icon_name="globe")
        self.field.setText(current_url)
        self.field.line_edit.setAccessibleName("v2rayA backend address")
        self.field.line_edit.returnPressed.connect(self._submit)
        self.card_layout.addWidget(self.field)
        self.card_layout.addWidget(
            label(
                "Use the address of the v2rayA web service, usually http://127.0.0.1:2017. This client never installs, stops, or restarts the backend.",
                "Hint",
                wrap=True,
            )
        )
        self.error_label = label("", "InlineError", wrap=True)
        self.error_label.hide()
        self.card_layout.addWidget(self.error_label)
        reset_button = ActionButton("Use default", "TextButton", height=28)
        reset_button.clicked.connect(self._reset)
        cancel = ActionButton("Cancel", "GhostButton", height=38)
        save = ActionButton("Save address", "PrimaryButton", height=38)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._submit)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 4, 0, 0)
        footer.setSpacing(8)
        footer.addWidget(reset_button)
        footer.addStretch(1)
        footer.addWidget(cancel)
        footer.addWidget(save)
        self.card_layout.addLayout(footer)
        QTimer.singleShot(0, self.field.setFocus)

    def _reset(self) -> None:
        self.field.setText("http://127.0.0.1:2017")
        self.field.set_invalid(False)
        self.error_label.hide()
        self.field.setFocus()

    def _submit(self) -> None:
        self.field.set_invalid(False)
        self.error_label.hide()
        try:
            normalized = normalize_backend_url(self.field.text())
        except ValueError as exc:
            self.field.set_invalid(True)
            self.error_label.setText(str(exc))
            self.error_label.show()
            self.field.setFocus()
            return
        self.url = normalized
        self.accept()
