"""Non-blocking TCP reachability checks for v2rayA's local inbounds.

These checks open and immediately close a TCP connection to the configured local
port.  They do not send payloads, do not go through the proxy, and never change
v2rayA's configuration.  Results are labelled as TCP availability in the UI.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtNetwork import QAbstractSocket, QTcpSocket

from ..backend.models import ProxyPorts


@dataclass(frozen=True)
class ProxyEndpoint:
    key: str
    label: str
    host: str
    port: int
    is_default: bool = False
    description: str = ""

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


def endpoints_from_ports(ports: ProxyPorts | None) -> list[ProxyEndpoint]:
    p = ports or ProxyPorts(loaded=False)
    host = "127.0.0.1"
    if not p.loaded:
        return [
            ProxyEndpoint("socks5", "SOCKS5", host, 20170, True, "Default v2rayA SOCKS5 inbound"),
            ProxyEndpoint("http", "HTTP", host, 20171, True, "Default v2rayA HTTP inbound"),
        ]
    configured = [
        ("socks5", "SOCKS5", p.socks5, "SOCKS5 proxy"),
        ("http", "HTTP", p.http, "HTTP proxy"),
        ("socks5_with_pac", "SOCKS5 + PAC", p.socks5_with_pac, "SOCKS5 with PAC"),
        ("http_with_pac", "HTTP + PAC", p.http_with_pac, "HTTP with PAC"),
        ("vmess", "VMess inbound", p.vmess, "VMess inbound"),
    ]
    result: list[ProxyEndpoint] = []
    for key, label, port, desc in configured:
        if port and port > 0:
            result.append(ProxyEndpoint(key, label, host, int(port), False, desc))
    return result


class ProxyHealthService(QObject):
    changed = pyqtSignal()

    CHECK_TIMEOUT_MS = 700

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._endpoints: list[ProxyEndpoint] = []
        self._results: dict[str, bool] = {}
        self._checking = False
        self._last_checked: datetime | None = None
        self._generation = 0
        self._sockets: dict[str, QTcpSocket] = {}
        self._timers: dict[str, QTimer] = {}
        self._state: dict[str, dict[str, bool]] = {}

    @property
    def endpoints(self) -> list[ProxyEndpoint]:
        return list(self._endpoints)

    @property
    def checking(self) -> bool:
        return self._checking

    @property
    def last_checked(self) -> datetime | None:
        return self._last_checked

    def set_endpoints(self, endpoints: Iterable[ProxyEndpoint]) -> None:
        new_list = list(endpoints)
        if new_list == self._endpoints:
            return
        self._cancel_checks()
        self._endpoints = new_list
        valid_keys = {ep.key for ep in new_list}
        self._results = {k: v for k, v in self._results.items() if k in valid_keys}
        self.changed.emit()

    def endpoints_for(self, port_keys: Iterable[str]) -> list[ProxyEndpoint]:
        wanted = set(port_keys)
        return [ep for ep in self._endpoints if ep.key in wanted]

    def status_for(self, key: str) -> bool | None:
        return self._results.get(key)

    def check_now(self) -> None:
        if self._checking:
            return
        if not self._endpoints:
            self.changed.emit()
            return
        self._cancel_checks()
        self._generation += 1
        generation = self._generation
        self._checking = True
        self._results = {}
        self._state = {ep.key: {"done": False} for ep in self._endpoints}
        self._remaining = len(self._endpoints)
        self.changed.emit()

        for ep in self._endpoints:
            sock = QTcpSocket(self)
            timer = QTimer(self)
            timer.setSingleShot(True)
            self._sockets[ep.key] = sock
            self._timers[ep.key] = timer
            state = self._state[ep.key]

            def finish(key: str = ep.key, ok: bool = False, gen: int = generation) -> None:
                self._finish_one(gen, key, ok)

            sock.connected.connect(lambda key=ep.key, gen=generation: self._on_connected(gen, key))
            sock.errorOccurred.connect(lambda _err, key=ep.key, gen=generation: self._on_failed(gen, key))
            timer.timeout.connect(lambda key=ep.key, gen=generation: self._on_timed_out(gen, key))
            try:
                sock.connectToHost(ep.host, ep.port)
            except Exception:
                self._on_failed(generation, ep.key)
                continue
            timer.start(self.CHECK_TIMEOUT_MS)

    def _on_connected(self, generation: int, key: str) -> None:
        state = self._state.get(key)
        if generation != self._generation or not state or state["done"]:
            return
        state["done"] = True
        self._finish_socket(key, True)
        self._finish_one(generation, key, True)

    def _on_failed(self, generation: int, key: str) -> None:
        state = self._state.get(key)
        if generation != self._generation or not state or state["done"]:
            return
        state["done"] = True
        self._finish_socket(key, False)
        self._finish_one(generation, key, False)

    def _on_timed_out(self, generation: int, key: str) -> None:
        state = self._state.get(key)
        if generation != self._generation or not state or state["done"]:
            return
        state["done"] = True
        self._finish_socket(key, False)
        self._finish_one(generation, key, False)

    def _finish_socket(self, key: str, ok: bool) -> None:
        timer = self._timers.pop(key, None)
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass
        sock = self._sockets.pop(key, None)
        if sock is not None:
            try:
                if sock.state() != QAbstractSocket.SocketState.UnconnectedState:
                    sock.abort()
                sock.deleteLater()
            except RuntimeError:
                pass

    def _finish_one(self, generation: int, key: str, ok: bool) -> None:
        if generation != self._generation:
            return
        state = self._state.get(key)
        if not state or state.get("recorded"):
            return
        state["recorded"] = True
        self._results[key] = ok
        self._remaining -= 1
        if self._remaining <= 0:
            self._checking = False
            self._last_checked = datetime.now()
            self.changed.emit()

    def _cancel_checks(self) -> None:
        self._generation += 1
        for key in list(self._sockets.keys()):
            self._finish_socket(key, False)
        for timer in list(self._timers.values()):
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass
        self._timers.clear()
        self._checking = False
        self._state = {}
