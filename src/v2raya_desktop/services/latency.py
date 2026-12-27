"""Server latency testing via v2rayA's real Ping and HTTP-latency endpoints.

v2rayA 2.4.20 exposes two distinct operations:

* ``GET /api/pingLatency?whiches=[...]``  — TCP reachability (1 s timeout/node)
* ``GET /api/httpLatency?whiches=[...]``  — HTTP test through a temporary core

The app never measures latency itself.  This service only:

* queues requests so at most one backend latency request is in flight;
* splits "test all" batches into small chunks (controlled load);
* stores Ping and HTTP results separately per node (both come back in the
  backend's legacy ``pingLatency`` field);
* exposes loading / success / error / timeout states for the UI.

The backend serialises latency and other mutating operations, so while this
queue is non-empty the controller holds ``busy_action = "latency"``.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from typing import Any, Iterable

from PyQt6.QtCore import QObject, pyqtSignal

from ..backend.errors import UNAUTHORIZED, NO_ACCOUNTS, ApiError
from ..diagnostics import diag
from ..backend.models import SERVER, SUBSCRIPTION_SERVER, ServerInfo, TouchData, Which

PING = "ping"
HTTP = "http"
METHODS = (PING, HTTP)

#: Nodes per batch request.  The backend pings nodes concurrently and its HTTP
#: tester allows 32 parallel requests; sending 8 nodes per request keeps load
#: moderate while still finishing reasonably quickly.
BATCH_CHUNK = 8

#: Latency at or above these values is shown in the "high latency" (amber)
#: state rather than green.  These are display thresholds only; the backend
#: reports the real measured value in milliseconds.
PING_HIGH_MS = 300
HTTP_HIGH_MS = 800

_MS_RE = re.compile(r"^(\d+)\s*ms$", re.IGNORECASE)


@dataclass
class LatencyResult:
    state: str = "idle"  # idle | queued | testing | success | error
    ms: int | None = None
    error: str = ""  # timeout | unsupported | bad_response | invalid | not_stable | system_error | dns | no_result | busy | failed
    detail: str = ""

    @property
    def loading(self) -> bool:
        return self.state in {"queued", "testing"}

    @property
    def ok(self) -> bool:
        return self.state == "success"


def node_key(which: Which) -> tuple[str, int, int]:
    return (which.type, which.id, which.sub if which.type == SUBSCRIPTION_SERVER else 0)


def node_key_for_server(server: ServerInfo) -> tuple[str, int, int]:
    return (server.type, server.id, server.sub_index if server.type == SUBSCRIPTION_SERVER else 0)


def server_which(server: ServerInfo) -> Which:
    return Which(
        type=server.type,
        id=server.id,
        sub=server.sub_index if server.type == SUBSCRIPTION_SERVER else 0,
        outbound="proxy",
        ping_latency=server.ping_latency,
    )


def parse_latency(raw: Any) -> LatencyResult:
    """Classify a backend latency string (success in ms or an error code)."""
    text = str(raw or "").strip()
    match = _MS_RE.match(text)
    if match:
        return LatencyResult("success", int(match.group(1)), "", text)
    upper = text.upper()
    if not text:
        return LatencyResult("error", None, "no_result", "")
    if "TIMEOUT" in upper:
        return LatencyResult("error", None, "timeout", text)
    if "UNSUPPORTED" in upper:
        return LatencyResult("error", None, "unsupported", text)
    if "BAD RESPONSE" in upper:
        return LatencyResult("error", None, "bad_response", text)
    if upper == "INVALID":
        return LatencyResult("error", None, "invalid", text)
    if "NOT STABLE" in upper:
        return LatencyResult("error", None, "not_stable", text)
    if "SYSTEM ERROR" in upper:
        return LatencyResult("error", None, "system_error", text)
    if "DNS" in upper or "LOOKUP" in upper or "RESOLVE" in upper:
        return LatencyResult("error", None, "dns", text)
    return LatencyResult("error", None, "failed", text)


@dataclass
class _Job:
    method: str
    whiches: list[Which]
    batch: bool = False


class LatencyTester(QObject):
    """Controlled, serial latency-test queue owned by the controller."""

    changed = pyqtSignal()

    def __init__(self, controller: Any) -> None:
        super().__init__(controller)
        self.controller = controller
        self._results: dict[tuple[str, str, int, int], LatencyResult] = {}
        self._queue: deque[_Job] = deque()
        self._inflight: _Job | None = None
        self._generation = 0
        self._node_sig: tuple[Any, ...] | None = None
        self._batch_active = {PING: False, HTTP: False}

    # ------------------------------------------------------------------ state
    @property
    def busy(self) -> bool:
        return self._inflight is not None or bool(self._queue)

    @property
    def queue_length(self) -> int:
        return len(self._queue) + (1 if self._inflight is not None else 0)

    @property
    def batch_active(self) -> dict[str, bool]:
        return dict(self._batch_active)

    def result_for(self, method: str, which: Which) -> LatencyResult:
        return self._results.get((method, *node_key(which)), LatencyResult())

    def state_for(self, method: str, which: Which) -> str:
        return self.result_for(method, which).state

    def any_loading(self) -> bool:
        return any(r.loading for r in self._results.values())

    def is_node_loading(self, method: str, which: Which) -> bool:
        return self.result_for(method, which).loading

    # ------------------------------------------------------------------ hooks
    def reset(self, *, notify: bool = True) -> None:
        """Forget every queued test and result (logout, backend switch, quit)."""
        self._generation += 1
        self._queue.clear()
        self._inflight = None
        self._results.clear()
        self._batch_active = {PING: False, HTTP: False}
        self._node_sig = None
        if notify:
            self.changed.emit()

    def clear_results(self) -> None:
        if self.busy:
            return
        if self._results:
            self._results.clear()
            self.changed.emit()

    def note_nodes(self, touch: TouchData) -> None:
        """Clear stale results when the configuration list changes."""
        if self.busy:
            # Polling is paused while tests run, so this normally cannot happen;
            # keep in-flight results if an external poll slips through.
            return
        signature = tuple(
            (s.type, s.id, s.sub_index if s.type == SUBSCRIPTION_SERVER else 0, s.name, s.address)
            for s in touch.all_servers()
        )
        if self._node_sig is not None and signature != self._node_sig and self._results:
            self._results.clear()
            self.changed.emit()
        self._node_sig = signature

    # ---------------------------------------------------------------- enqueue
    def _guard(self) -> str | None:
        c = self.controller
        if c._shutting_down:
            return "The application is shutting down."
        if c.auth_state != "authenticated" or c.backend_state != "online":
            return "Connect to v2rayA before testing nodes."
        if c.busy_action not in (None, "latency"):
            return "Wait for the current action to finish before testing nodes."
        return None

    def enqueue_ping(self, whiches: Iterable[Which], *, batch: bool = False) -> bool:
        return self._enqueue(PING, list(whiches), batch=batch)

    def enqueue_http(self, whiches: Iterable[Which], *, batch: bool = False) -> bool:
        return self._enqueue(HTTP, list(whiches), batch=batch)

    def _enqueue(self, method: str, whiches: list[Which], *, batch: bool) -> bool:
        error = self._guard()
        if error:
            self.controller.toast.emit(error, "info")
            return False
        # Only real nodes can be latency-tested; subscriptions themselves cannot.
        nodes = [w for w in whiches if w.type in (SERVER, SUBSCRIPTION_SERVER)]
        if not nodes:
            self.controller.toast.emit("There are no nodes to test.", "info")
            return False

        if batch:
            if self.busy:
                self.controller.toast.emit("Latency tests are already running. Wait for them to finish.", "info")
                return False
            chunks = [nodes[i : i + BATCH_CHUNK] for i in range(0, len(nodes), BATCH_CHUNK)]
            for chunk in chunks:
                for which in chunk:
                    self._results[(method, *node_key(which))] = LatencyResult("queued")
                self._queue.append(_Job(method, chunk, batch=True))
            self._batch_active[method] = True
        else:
            for which in nodes:
                key = (method, *node_key(which))
                if self._results.get(key, LatencyResult()).loading:
                    continue  # already queued or running; never duplicate work
                self._results[key] = LatencyResult("queued")
                self._queue.append(_Job(method, [which], batch=False))
        if not self._queue:
            return False
        diag("latency.enqueue", method=method, nodes=len(nodes), batch=bool(batch), chunks=len(self._queue))
        self.controller.busy_action = "latency"
        self.controller.last_sync_ok = False
        self.controller.state_changed.emit()
        self.changed.emit()
        self._pump()
        return True

    # ------------------------------------------------------------------- pump
    def _pump(self) -> None:
        if self._inflight is not None:
            return
        while self._queue:
            job = self._queue.popleft()
            if job.method not in METHODS or not job.whiches:
                continue
            self._inflight = job
            for which in job.whiches:
                self._results[(job.method, *node_key(which))] = LatencyResult("testing")
            self.changed.emit()
            self.controller.state_changed.emit()
            generation = self._generation
            diag("latency.start", method=job.method, nodes=len(job.whiches), batch=bool(job.batch))
            payload = [which.latency_payload() for which in job.whiches]

            def on_success(data: Any, gen: int = generation, j: _Job = job) -> None:
                self._on_result(j, data, None, gen)

            def on_error(error: ApiError, gen: int = generation, j: _Job = job) -> None:
                self._on_result(j, None, error, gen)

            if job.method == PING:
                self.controller.client.ping_latency(payload, on_success, on_error)
            else:
                self.controller.client.http_latency(payload, on_success, on_error)
            return
        # Nothing left and nothing in flight: the controller releases the guard.
        self._finish_queue()

    def _finish_queue(self) -> None:
        self._inflight = None
        self._batch_active = {PING: False, HTTP: False}
        diag("latency.queue_finished")
        self.changed.emit()
        self.controller.end_latency_busy()

    def _on_result(self, job: _Job, data: Any, error: ApiError | None, generation: int) -> None:
        if generation != self._generation:
            return
        self._inflight = None
        if error is not None:
            if error.kind in {UNAUTHORIZED, NO_ACCOUNTS}:
                self.controller.expire_latency_session(error)
                return
            code = "busy" if error.kind == "busy" else "timeout" if error.kind == "timeout" else "failed"
            detail = error.message or ""
            for which in job.whiches:
                self._results[(job.method, *node_key(which))] = LatencyResult("error", None, code, detail)
        else:
            returned = data.get("whiches") if isinstance(data, dict) else None
            by_key: dict[tuple[str, str, int, int], Any] = {}
            if isinstance(returned, list):
                for raw in returned:
                    if not isinstance(raw, dict):
                        continue
                    typ = str(raw.get("_type") or raw.get("type") or SERVER)
                    try:
                        ident = int(raw.get("id") or 0)
                        sub = int(raw.get("sub") or 0)
                    except (TypeError, ValueError):
                        continue
                    if typ not in (SERVER, SUBSCRIPTION_SERVER) or ident <= 0:
                        continue
                    by_key[(job.method, typ, ident, sub if typ == SUBSCRIPTION_SERVER else 0)] = raw.get("pingLatency")
            for which in job.whiches:
                key = (job.method, *node_key(which))
                if key in by_key:
                    self._results[key] = parse_latency(by_key[key])
                else:
                    self._results[key] = LatencyResult("error", None, "no_result", "v2rayA returned no result for this node.")
        diag(
            "latency.result",
            method=job.method,
            nodes=len(job.whiches),
            outcome=("error:" + code) if error is not None else "parsed",
        )
        self.changed.emit()
        self.controller.state_changed.emit()
        self._pump()
