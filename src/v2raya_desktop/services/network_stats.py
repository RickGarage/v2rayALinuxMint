"""Real system network throughput obtained from Linux's /proc filesystem.

v2rayA 2.4.20 does not expose per-tunnel byte counters.  To stay honest, this
service measures the Linux network stack directly on the interface that carries
the default route.  Those numbers are real, system-wide traffic — they are
labelled as such in the UI and never presented as tunnel-only statistics.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Sequence

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

LINUX_PROC = Path("/proc")


@dataclass(frozen=True)
class NetworkSnapshot:
    available: bool = False
    error: str = ""
    interface: str = ""
    rx_rate: float = 0.0
    tx_rate: float = 0.0
    rx_total: int = 0
    tx_total: int = 0
    samples: tuple[tuple[float, float], ...] = field(default_factory=tuple)
    updated_at: datetime | None = None


def read_default_interface(proc_root: Path = LINUX_PROC) -> str | None:
    """Return the active default-route interface, or the busiest non-loopback one."""
    candidates: list[tuple[int, str]] = []
    try:
        lines = (proc_root / "net" / "route").read_text(encoding="ascii", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 8:
            continue
        iface, destination, _gateway, flags_hex, _ref, _use, metric_hex, _mask = fields[:8]
        if iface == "lo":
            continue
        try:
            destination_int = int(destination, 16)
            flags = int(flags_hex, 16)
            metric = int(metric_hex, 16)
        except ValueError:
            continue
        if destination_int == 0 and (flags & 0x1):
            candidates.append((metric, iface))
    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][1]

    # Fallback: the non-loopback interface with the largest byte counter.
    best_name = None
    best_total = -1
    for name, rx, tx in read_all_interfaces(proc_root):
        if name == "lo":
            continue
        total = rx + tx
        if total > best_total:
            best_name, best_total = name, total
    return best_name


def read_all_interfaces(proc_root: Path = LINUX_PROC) -> list[tuple[str, int, int]]:
    result: list[tuple[str, int, int]] = []
    try:
        lines = (proc_root / "net" / "dev").read_text(encoding="ascii", errors="replace").splitlines()
    except OSError:
        return result
    for line in lines[2:]:
        if ":" not in line:
            continue
        name, values = line.split(":", 1)
        parts = values.split()
        if len(parts) < 16:
            continue
        try:
            rx = int(parts[0])
            tx = int(parts[8])
        except ValueError:
            continue
        result.append((name.strip(), rx, tx))
    return result


def read_interface_bytes(proc_root: Path, interface: str) -> tuple[int, int] | None:
    for name, rx, tx in read_all_interfaces(proc_root):
        if name == interface:
            return rx, tx
    return None


class NetworkStatsService(QObject):
    """One lightweight 1 Hz timer reading kernel byte counters."""

    updated = pyqtSignal(object)

    MAX_SAMPLES = 61

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        interval_ms: int = 1000,
        proc_root: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._proc_root = Path(proc_root) if proc_root is not None else LINUX_PROC
        self._timer = QTimer(self)
        self._timer.setInterval(max(250, int(interval_ms)))
        self._timer.timeout.connect(self._sample)
        self._active = False
        self._snapshot = NetworkSnapshot()
        self._interface = ""
        self._prev_rx = 0
        self._prev_tx = 0
        self._prev_time = 0.0
        self._rx_total = 0
        self._tx_total = 0
        self._samples: list[tuple[float, float]] = []
        self._baseline = False

    @property
    def active(self) -> bool:
        return self._active

    @property
    def snapshot(self) -> NetworkSnapshot:
        return self._snapshot

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._reset_session()
        self._sample()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._active = False

    def _reset_session(self) -> None:
        self._interface = ""
        self._prev_rx = 0
        self._prev_tx = 0
        self._prev_time = 0.0
        self._rx_total = 0
        self._tx_total = 0
        self._samples = []
        self._baseline = False

    def _unavailable(self, message: str) -> None:
        self._snapshot = NetworkSnapshot(available=False, error=message, updated_at=datetime.now())
        self.updated.emit(self._snapshot)

    def _sample(self) -> None:
        interface = read_default_interface(self._proc_root)
        if not interface:
            self._unavailable("No active network interface was found.")
            return
        counters = read_interface_bytes(self._proc_root, interface)
        if counters is None:
            self._unavailable(f"Couldn't read counters for {interface}.")
            return
        rx, tx = counters
        now = time.monotonic()
        rate_rx = 0.0
        rate_tx = 0.0

        if self._baseline and interface == self._interface:
            dt = now - self._prev_time
            if dt > 0:
                if rx >= self._prev_rx:
                    delta_rx = rx - self._prev_rx
                    self._rx_total += delta_rx
                    rate_rx = delta_rx / dt
                if tx >= self._prev_tx:
                    delta_tx = tx - self._prev_tx
                    self._tx_total += delta_tx
                    rate_tx = delta_tx / dt
        else:
            # First sample, or the default route moved to another interface.
            self._interface = interface
            self._rx_total = 0
            self._tx_total = 0
            self._samples = []

        self._baseline = True
        self._prev_rx = rx
        self._prev_tx = tx
        self._prev_time = now
        self._samples.append((rate_rx, rate_tx))
        if len(self._samples) > self.MAX_SAMPLES:
            self._samples = self._samples[-self.MAX_SAMPLES :]
        self._snapshot = NetworkSnapshot(
            available=True,
            interface=interface,
            rx_rate=rate_rx,
            tx_rate=rate_tx,
            rx_total=self._rx_total,
            tx_total=self._tx_total,
            samples=tuple(self._samples),
            updated_at=datetime.now(),
        )
        self.updated.emit(self._snapshot)
