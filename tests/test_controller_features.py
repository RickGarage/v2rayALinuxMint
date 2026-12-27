"""Controller/service integration tests for the added latency and config features.

These run against tests/mock_backend.py with a QCoreApplication (offscreen, no
window) and cover session expiry, queue serialization, busy guards and the
no-clobber port validation that the UI tests also rely on.

Run:  Qt_QPA_PLATFORM=offscreen pytest -q tests/test_controller_features.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / "src", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from PyQt6.QtCore import QCoreApplication

from tests.mock_backend import MockV2RayA
from v2raya_desktop.services.controller import BackendController
from v2raya_desktop.services.latency import HTTP, PING, server_which
from v2raya_desktop.services.settings import SettingsStore


class MemoryCredentials:
    available = True
    backend_description = "In-memory test credentials"

    def __init__(self) -> None:
        self.tokens: dict[str, str] = {}

    def load(self, url: str):
        return self.tokens.get(url.rstrip("/"))

    def save(self, url: str, token: str) -> bool:
        self.tokens[url.rstrip("/")] = token
        return True

    def delete(self, url: str) -> None:
        self.tokens.pop(url.rstrip("/"), None)

    def has_token(self, url: str) -> bool:
        return url.rstrip("/") in self.tokens


@pytest.fixture()
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture()
def env(app, tmp_path):
    mock = MockV2RayA(port=0).start()
    settings = SettingsStore(tmp_path / "config")
    settings.update(backend_url=mock.url)
    controller = BackendController(settings, MemoryCredentials())
    controller.start()

    def wait(cond, timeout=10.0, label=""):
        end = time.time() + timeout
        while time.time() < end:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        raise AssertionError(f"timed out waiting for {label or cond}")

    wait(lambda: controller.backend_state == "online" and controller.auth_state == "unauthenticated", label="backend online")
    result: dict = {}
    controller.login("admin", "v2raya-demo", False, lambda ok, msg: result.update(ok=ok, msg=msg))
    wait(lambda: controller.auth_state == "authenticated", label="authenticated")
    wait(
        lambda: controller.backend_setting is not None and controller.ports_loaded and controller.routing_a is not None and controller.domains_excluded is not None,
        label="backend config",
    )
    wait(lambda: controller.busy_action is None, label="idle")
    try:
        yield mock, controller, wait
    finally:
        try:
            controller.shutdown()
        except Exception:
            pass
        mock.stop()


def _nodes(controller):
    return list(controller.touch.all_servers())


def test_latency_queue_is_serial_and_results_are_method_specific(env, app):
    mock, controller, wait = env
    with mock.state.lock:
        s = mock.state.state
        s["latency"]["ping"]["server:1"] = "45ms"
        s["latency"]["http"]["server:1"] = "120ms"
        s["latency_delay"] = 0.12
    node = _nodes(controller)[0]
    which = server_which(node)
    tester = controller.latency_tester
    assert tester.enqueue_ping([which]) is True
    assert tester.enqueue_http([which]) is True
    assert tester.busy is True
    assert controller.busy_action == "latency"
    # The second request must wait in the queue; only one latency HTTP call is in flight.
    wait(lambda: not tester.busy and controller.busy_action is None, label="queue drained")
    ping = tester.result_for(PING, which)
    http = tester.result_for(HTTP, which)
    assert (ping.state, ping.ms) == ("success", 45)
    assert (http.state, http.ms) == ("success", 120)
    latency_calls = [r for r in mock.state.request_log if r["path"] in ("/api/pingLatency", "/api/httpLatency")]
    assert [r["path"] for r in latency_calls][-2:] == ["/api/pingLatency", "/api/httpLatency"]
    assert controller.busy_action is None


def test_expiry_during_queued_latency_resets_queue_and_ends_session(env, app):
    mock, controller, wait = env
    with mock.state.lock:
        mock.state.state["latency_delay"] = 0.25
    nodes = _nodes(controller)[:2]
    tester = controller.latency_tester
    assert tester.enqueue_ping([server_which(n) for n in nodes]) is True
    wait(lambda: controller.busy_action == "latency" and tester.busy, label="latency started")
    mock.expire_tokens()
    wait(lambda: controller.auth_state == "unauthenticated", label="session expired")
    wait(lambda: not tester.busy and controller.busy_action is None, label="latency queue cleared")
    assert controller.is_authenticated is False
    assert tester.queue_length == 0
    assert tester.batch_active == {PING: False, HTTP: False}
    assert controller.login_notice  # the user is told why they were signed out
    assert tester.enqueue_ping([server_which(nodes[0])]) is False
    wait(lambda: controller.busy_action is None, label="idle after expiry")


def test_busy_and_invalid_mutations_are_rejected_without_backend_changes(env, app):
    mock, controller, wait = env
    with mock.state.lock:
        mock.state.state["latency_delay"] = 0.2
    node = _nodes(controller)[0]
    tester = controller.latency_tester
    tester.enqueue_ping([server_which(node)])
    wait(lambda: controller.busy_action == "latency", label="busy latency")

    calls: list[tuple[bool, str]] = []
    assert controller.apply_backend_setting({"logLevel": "debug"}, lambda ok, msg: calls.append((ok, msg))) is False
    assert calls and calls[-1][0] is False and "wait for" in calls[-1][1].lower(), calls
    assert mock.state.state["setting"]["logLevel"] == "info"
    wait(lambda: controller.busy_action is None and not tester.busy, label="latency done")

    before = len(mock.state.request_log)
    calls.clear()
    assert controller.apply_backend_setting({"muxOn": "yes", "mux": 0}, lambda ok, msg: calls.append((ok, msg))) is False
    assert calls and "Mux concurrency" in calls[-1][1]
    calls.clear()
    assert controller.apply_backend_setting({"notARealKey": 1}, lambda ok, msg: calls.append((ok, msg))) is False
    assert calls and "Unsupported setting" in calls[-1][1]
    assert len([r for r in mock.state.request_log[before:] if r["method"] == "PUT"]) == 0
    assert mock.state.state["setting"]["muxOn"] == "no"


def test_ports_apply_rejects_conflict_with_untouched_existing_port(env, app):
    mock, controller, wait = env
    # Existing http is 20171.  Changing only socks5 to 20171 must be rejected
    # after merging with the fresh backend object (not just validated in isolation).
    calls: list[tuple[bool, str]] = []
    before = len(mock.state.request_log)
    assert controller.apply_backend_ports({"socks5": 20171}, lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="ports callback")
    assert calls[-1][0] is False
    assert "20171" in calls[-1][1] and "both use port" in calls[-1][1]
    assert len([r for r in mock.state.request_log[before:] if r["method"] == "PUT"]) == 0
    assert mock.state.state["ports"]["socks5"] == 20170
    assert controller.busy_action is None
    wait(lambda: controller.ports_loaded, label="ports still loaded")


def test_ports_apply_preserves_unknown_api_services_and_other_values(env, app):
    mock, controller, wait = env
    with mock.state.lock:
        mock.state.state["ports"]["api"] = {"port": 10085, "services": ["HandlerService", "FutureService"]}
    # Reload the backend ports through a fresh controller read.
    controller._fetch_ports(controller._epoch)
    wait(lambda: controller.ports.api_port == 10085, label="ports reloaded")
    calls: list[tuple[bool, str]] = []
    assert controller.apply_backend_ports({"socks5": 20201}, lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="ports apply")
    assert calls[-1][0] is True, calls
    wait(lambda: mock.state.state["ports"]["socks5"] == 20201, label="ports backend update")
    assert mock.state.state["ports"]["api"] == {"port": 10085, "services": ["HandlerService", "FutureService"]}
    assert mock.state.state["ports"]["http"] == 20171 and mock.state.state["ports"]["httpWithPac"] == 20172
    assert controller.busy_action is None


def test_routinga_and_domains_apply_without_touching_core_or_other_settings(env, app):
    mock, controller, wait = env
    calls: list[tuple[bool, str]] = []
    before = len(mock.state.request_log)
    assert controller.apply_routing_a("default: direct\n", lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="routingA apply")
    assert calls[-1][0] is True
    wait(lambda: mock.state.state["routing_a"] == "default: direct\n", label="routingA backend")
    calls.clear()
    assert controller.apply_domains_excluded("example.com\n", lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="domains apply")
    assert calls[-1][0] is True
    wait(lambda: mock.state.state["domains_excluded"] == "example.com\n", label="domains backend")
    new_requests = mock.state.request_log[before:]
    assert len([r for r in new_requests if r["path"] in ("/api/v2ray",)]) == 0
    assert mock.state.state["setting"]["logLevel"] == "info"
    assert mock.state.state["setting"]["dnsCacheSize"] == 4096
    # Invalid RoutingA is rejected by the backend and does not replace the stored rules.
    calls.clear()
    assert controller.apply_routing_a("invalid(", lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="routingA error")
    assert calls[-1][0] is False and mock.state.state["routing_a"] == "default: direct\n"
    assert controller.busy_action is None


def test_apply_setting_merges_and_preserves_unrelated_fields(env, app):
    mock, controller, wait = env
    with mock.state.lock:
        mock.state.state["setting"].update({"dnsCacheSize": 1234, "tunBypassInterfaces": "docker*", "inboundSniffing": "http,tls"})
    controller.refresh_backend_config()
    wait(lambda: controller.backend_setting and controller.backend_setting.get("dnsCacheSize") == 1234, label="refreshed config")
    calls: list[tuple[bool, str]] = []
    assert controller.apply_backend_setting({"logLevel": "debug"}, lambda ok, msg: calls.append((ok, msg))) is True
    wait(lambda: calls, label="setting apply")
    assert calls[-1][0] is True, calls
    wait(lambda: mock.state.state["setting"]["logLevel"] == "debug", label="setting backend")
    assert mock.state.state["setting"]["dnsCacheSize"] == 1234
    assert mock.state.state["setting"]["tunBypassInterfaces"] == "docker*"
    assert mock.state.state["setting"]["inboundSniffing"] == "http,tls"
