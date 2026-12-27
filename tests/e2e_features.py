#!/usr/bin/env python3
"""End-to-end UI tests for latency tests and the v2rayA settings integration.

Offscreen Qt + the mock v2rayA backend in tests/mock_backend.py.  No real
v2rayA request, keyring entry, or settings file outside the test temp dir is
touched.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_features.py
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-features-"))
(tmp / "home" / "Desktop").mkdir(parents=True)
os.environ["HOME"] = str(tmp / "home")
os.environ["XDG_CONFIG_HOME"] = str(tmp / "config")
os.environ["XDG_DATA_HOME"] = str(tmp / "data")
os.environ["V2RAYA_DESKTOP_CONFIG_DIR"] = str(tmp / "config" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_DATA_DIR"] = str(tmp / "data" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_ALLOW_MULTI"] = "1"
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from tests.mock_backend import MockV2RayA

mock = MockV2RayA(port=0).start()
st = mock.state

# ---- Seed a richer, non-default backend state to prove the app reads reality ----
with st.lock:
    s = st.state
    s["servers"] += [
        {"id": 0, "name": "Sydney Edge", "address": "sydney.example.net:443", "net": "vless", "pingLatency": "120ms"},
        {"id": 0, "name": "Toronto Edge", "address": "toronto.example.net:443", "net": "vless", "pingLatency": "160ms"},
    ]
    s["subscriptions"][1]["servers"].append(
        {"id": 0, "name": "Lisbon", "address": "lisbon.fieldnotes.example:443", "net": "vless", "pingLatency": ""}
    )
    st.sync_ids()


def latency_for(name: str, ping: str, http: str) -> None:
    s = st.state
    for srv in s["servers"]:
        if srv["name"] == name:
            key = f"server:{srv['id']}"
            s["latency"]["ping"][key] = ping
            s["latency"]["http"][key] = http
            return
    for si, sub in enumerate(s["subscriptions"]):
        for srv in sub["servers"]:
            if srv["name"] == name:
                key = f"sub:{si}:{srv['id']}"
                s["latency"]["ping"][key] = ping
                s["latency"]["http"][key] = http
                return
    raise AssertionError(name)


latency_for("Reykjavik Edge", "45ms", "120ms")
latency_for("Oslo Relay", "TIMEOUT", "BAD RESPONSE")
latency_for("Tokyo Core", "420ms", "980ms")
latency_for("Sydney Edge", "95ms", "200ms")
latency_for("Toronto Edge", "UNSUPPORTED PROTOCOL", "SYSTEM ERROR")
latency_for("Amsterdam-01", "38ms", "95ms")
latency_for("Frankfurt-02", "950ms", "TIMEOUT")
latency_for("London-03", "110ms", "140ms")
latency_for("Montréal", "160ms", "180ms")
latency_for("New York", "70ms", "130ms")
latency_for("Lisbon", "250ms", "210ms")

with st.lock:
    s = st.state
    s["setting"].update(
        {
            "logLevel": "debug",
            "tcpFastOpen": "yes",
            "transparent": "whitelist",
            "transparentType": "redirect",
            "ipforward": True,
            "tproxyExcludedInterfaces": "docker*,veth*",
            "inboundSniffing": "http,tls",
            "routeOnly": True,
            "muxOn": "yes",
            "mux": 12,
            "subscriptionAutoUpdateMode": "auto_update",
            "subscriptionAutoUpdateIntervalHour": 0,
            "proxyModeWhenSubscribe": "pac",
            "pacMode": "routingA",
            "pacAutoUpdateMode": "auto_update",
            "pacAutoUpdateIntervalHour": 24,
            "portSharing": True,
            "tunAutoRoute": False,
            "tunBypassInterfaces": "docker*,vmnet*",
            "tunProcessBackend": "ebpf",
            "tunExcludeProcesses": "firefox, chrome",
            "tunRouteShellType": "sh",
            "tunRouteShellPath": "/bin/sh",
            "tunSetupScript": "echo setup",
            "tunTeardownScript": "echo teardown",
            "dnsCacheSize": 1234,
            "dnsPrefetch": False,
        }
    )
    s["routing_a"] = "default: proxy\ndomain(domain:initial.example)->direct\n"
    s["domains_excluded"] = "initial.example\n"
    s["local_gfwlist_version"] = "2026-12-20"
    s["remote_gfwlist_version"] = "2026-12-26"

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QLabel

from v2raya_desktop.app import DesktopRuntime, RuntimeOptions, build_application
from v2raya_desktop.ui.components import Pill
from v2raya_desktop.ui.pages.servers import ServerRow
from v2raya_desktop.services.latency import HTTP, PING, server_which

app = build_application(["e2e-features", "--allow-multiple"])
rt = DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
w = rt.window
w.resize(1200, 760)
rt.start()

results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, extra: object = "") -> None:
    results.append((name, bool(cond), "" if cond else str(extra)))
    print(("PASS" if cond else "FAIL"), "-", name, (f":: {extra}" if extra and not cond else ""))


def wait(cond, timeout: float = 10.0, label: str = "") -> bool:
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    print("TIMEOUT:", label)
    return False


def pump(sec: float = 0.12) -> None:
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def requests(method: str, path: str, since: int = 0) -> list[dict]:
    return [r for r in st.request_log[since:] if r["method"] == method and r["path"] == path]


def find_row(page, name: str):
    for row in page.findChildren(ServerRow):
        if row.server.display_name == name:
            return row
    return None


def labels_text(widget) -> str:
    return " ".join(lbl.text() for lbl in widget.findChildren(QLabel))


def modal_action(action, *, delay: int = 140, max_polls: int = 160) -> None:
    state = {"n": 0}

    def poll():
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            if state["n"] >= max_polls:
                print("MODAL NOT FOUND")
                return
            state["n"] += 1
            QTimer.singleShot(25, poll)
            return
        try:
            action(dlg)
        except Exception as exc:  # pragma: no cover - diagnostic path
            print("modal action error:", type(exc).__name__, exc)
            try:
                if isinstance(dlg, QDialog):
                    dlg.reject()
            except Exception:
                pass

    QTimer.singleShot(delay, poll)


def accept_with_log(seen: list[str]):
    def apply(dlg):
        seen.append(labels_text(dlg))
        dlg.accept()

    return apply


def reject_with_log(seen: list[str]):
    def apply(dlg):
        seen.append(labels_text(dlg))
        dlg.reject()

    return apply


def free_port(*, exclude: set[int] | None = None) -> int:
    exclude = exclude or set()
    for _ in range(25):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        if port not in exclude and port != mock.port:
            return port
    raise RuntimeError("could not allocate a free test port")


def tone(pill: Pill) -> str:
    return getattr(pill, "_tone", "")


# =============================================================== login and setup
wait(lambda: w.login_page.isVisible(), 8, "login visible")
wait(lambda: getattr(w.login_page, "username_field", None) is not None, 8, "login fields")
lp = w.login_page
lp.username_field.setText("admin")
lp.password_field.setText("v2raya-demo")
if lp.remember_checkbox is not None:
    lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
check("logs in against mock backend", wait(lambda: w.controller.is_authenticated, 10, "authenticated"))
check(
    "reads backend configuration after login",
    wait(
        lambda: w.controller.backend_setting is not None
        and w.controller.routing_a is not None
        and w.controller.domains_excluded is not None
        and w.controller.ports_loaded
        and w.controller.remote_gfwlist_version == "2026-12-26",
        10,
        "config load",
    ),
)
pump(0.9)

# ======================================================== 1. Server latency tests
w._navigate("servers")
pump(0.4)
spage = w.servers_page
rows = spage.findChildren(ServerRow)
check("all manual, subscription and extra nodes are listed", len(rows) == 11, len(rows))
r = find_row(spage, "Reykjavik Edge")
check("row starts with gray/neutral Ping and HTTP states", r is not None and r.ping_pill.text() == "Ping: Not tested" and r.http_pill.text() == "HTTP: Not tested" and tone(r.ping_pill) == "neutral" and tone(r.http_pill) == "neutral", (r.ping_pill.text(), r.http_pill.text(), tone(r.ping_pill)))
check("existing saved-ping information is preserved", r is not None and any(p.text() == "Saved ping 42ms" for p in r.findChildren(Pill)))
check("each row has separate Ping test / HTTP test buttons", r is not None and r.ping_button.text() == "Ping test" and r.http_button.text() == "HTTP test" and r.ping_button.isEnabled() and r.http_button.isEnabled(), (r.ping_button.text(), r.http_button.text()))
check("latency test buttons have accessible names", "Ping" in r.ping_button.accessibleName() and "HTTP" in r.http_button.accessibleName(), (r.ping_button.accessibleName(), r.http_button.accessibleName()))

# --- individual Ping (real /api/pingLatency)
before = len(st.request_log)
r.ping_button.click()
check("individual Ping runs to completion", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 10, "single ping"))
pump(0.25)
r = find_row(spage, "Reykjavik Edge")
check("Ping result shows exact backend milliseconds", r.ping_pill.text() == "Ping: 45 ms" and tone(r.ping_pill) == "success", (r.ping_pill.text(), tone(r.ping_pill)))
check("Ping did not populate the independent HTTP result", r.http_pill.text() == "HTTP: Not tested" and tone(r.http_pill) == "neutral", r.http_pill.text())
check("Ping used /api/pingLatency only (not httpLatency)", len(requests("GET", "/api/pingLatency", before)) == 1 and len(requests("GET", "/api/httpLatency", before)) == 0, st.request_log[before:])

# --- individual HTTP (real /api/httpLatency)
before = len(st.request_log)
r.http_button.click()
check("individual HTTP runs to completion", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 10, "single http"))
pump(0.25)
r = find_row(spage, "Reykjavik Edge")
check("HTTP result is distinct and comes from the HTTP endpoint", r.http_pill.text() == "HTTP: 120 ms" and tone(r.http_pill) == "success" and r.ping_pill.text() == "Ping: 45 ms", (r.http_pill.text(), r.ping_pill.text()))
check("HTTP used /api/httpLatency only", len(requests("GET", "/api/httpLatency", before)) == 1 and len(requests("GET", "/api/pingLatency", before)) == 0, st.request_log[before:])

# --- error and high-latency states
r = find_row(spage, "Oslo Relay")
r.ping_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "oslo ping")
pump(0.2)
r = find_row(spage, "Oslo Relay")
check("backend TIMEOUT is shown as a red error state", r.ping_pill.text() == "Ping: Timeout" and tone(r.ping_pill) == "error" and "TIMEOUT" in r.ping_pill.toolTip(), (r.ping_pill.text(), tone(r.ping_pill), r.ping_pill.toolTip()))
r.http_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "oslo http")
pump(0.2)
r = find_row(spage, "Oslo Relay")
check("backend BAD RESPONSE is shown as an error state", r.http_pill.text() == "HTTP: Bad response" and tone(r.http_pill) == "error", (r.http_pill.text(), tone(r.http_pill)))
r = find_row(spage, "Tokyo Core")
r.ping_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "tokyo ping")
pump(0.15)
r = find_row(spage, "Tokyo Core")
check("high Ping latency uses the amber warning state", r.ping_pill.text() == "Ping: 420 ms" and tone(r.ping_pill) == "warning", (r.ping_pill.text(), tone(r.ping_pill)))
r.http_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "tokyo http")
pump(0.15)
r = find_row(spage, "Tokyo Core")
check("high HTTP latency uses the amber warning state", r.http_pill.text() == "HTTP: 980 ms" and tone(r.http_pill) == "warning", (r.http_pill.text(), tone(r.http_pill)))
r = find_row(spage, "Toronto Edge")
r.ping_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "toronto ping")
pump(0.15)
r = find_row(spage, "Toronto Edge")
check("UNSUPPORTED PROTOCOL is mapped to an error state", r.ping_pill.text() == "Ping: Unsupported" and tone(r.ping_pill) == "error", (r.ping_pill.text(), tone(r.ping_pill)))
r.http_button.click()
wait(lambda: not w.controller.latency_tester.busy, 8, "toronto http")
pump(0.15)
r = find_row(spage, "Toronto Edge")
check("SYSTEM ERROR is mapped to an error state (not a fake latency)", r.http_pill.text() == "HTTP: System error" and tone(r.http_pill) == "error", (r.http_pill.text(), tone(r.http_pill)))

# --- queued / loading states and a responsive UI while a test is in flight
st.state["latency_delay"] = 0.35
r1 = find_row(spage, "Reykjavik Edge")
r2 = find_row(spage, "Amsterdam-01")
r1.ping_button.click()
pump(0.12)
r1 = find_row(spage, "Reykjavik Edge")
check("in-flight test shows a loading pill", r1.ping_pill.text() == "Ping: Testing…" and tone(r1.ping_pill) == "accent", (r1.ping_pill.text(), tone(r1.ping_pill)))
check("in-flight test disables that test button", r1.ping_button.text() == "Testing…" and not r1.ping_button.isEnabled(), (r1.ping_button.text(), r1.ping_button.isEnabled()))
check("latency work marks the controller busy and blocks conflicting actions", w.controller.busy_action == "latency" and not r1.use_button.isEnabled() and not spage.ping_all_button.isEnabled(), (w.controller.busy_action, r1.use_button.isEnabled(), spage.ping_all_button.isEnabled()))
r2 = find_row(spage, "Amsterdam-01")
r2.ping_button.click()
pump(0.12)
r2 = find_row(spage, "Amsterdam-01")
check("a second individual test enters the controlled queue", r2.ping_pill.text() == "Ping: Queued" and r2.ping_button.text() == "Queued…" and not r2.ping_button.isEnabled(), (r2.ping_pill.text(), r2.ping_button.text(), r2.ping_button.isEnabled()))
app.processEvents()
check("queue status is visible and UI stays responsive", "queued or running" in spage.latency_status.text(), spage.latency_status.text())
check("queued tests complete in order", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 12, "queued tests"))
pump(0.2)
r1 = find_row(spage, "Reykjavik Edge")
r2 = find_row(spage, "Amsterdam-01")
check("queued results both arrive", r1.ping_pill.text() == "Ping: 45 ms" and r2.ping_pill.text() == "Ping: 38 ms", (r1.ping_pill.text(), r2.ping_pill.text()))
st.state["latency_delay"] = 0

# --- batch Ping and batch HTTP with controlled chunks (11 nodes -> 8 + 3)
st.state["latency_delay"] = 0.2
before = len(st.request_log)
spage.ping_all_button.click()
pump(0.08)
check("batch Ping shows progress and locks conflicting controls", spage.ping_all_button.text() == "Testing Ping…" and not spage.ping_all_button.isEnabled() and not spage.http_all_button.isEnabled() and "Testing all nodes with Ping" in spage.latency_status.text(), (spage.ping_all_button.text(), spage.latency_status.text()))
check("batch Ping finishes", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 20, "batch ping"))
pump(0.3)
ping_calls = requests("GET", "/api/pingLatency", before)
check("batch Ping is split into controlled chunks", len(ping_calls) == 2, len(ping_calls))
check("all 11 nodes got a Ping result", all(find_row(spage, n).ping_pill.text() != "Ping: Not tested" for n in ["Reykjavik Edge", "Oslo Relay", "Tokyo Core", "Sydney Edge", "Toronto Edge", "Amsterdam-01", "Frankfurt-02", "London-03", "Montréal", "New York", "Lisbon"]))
check("batch Ping keeps HTTP results independent", find_row(spage, "Reykjavik Edge").http_pill.text() != "HTTP: Not tested")
check("batch Ping buttons reset after completion", spage.ping_all_button.text() == "Ping all" and spage.ping_all_button.isEnabled() and spage.http_all_button.isEnabled() and spage.latency_status.text() == "", (spage.ping_all_button.text(), spage.ping_all_button.isEnabled(), spage.latency_status.text()))

before = len(st.request_log)
spage.http_all_button.click()
pump(0.08)
check("batch HTTP shows progress", spage.http_all_button.text() == "Testing HTTP…" and not spage.http_all_button.isEnabled() and "Testing all nodes with HTTP" in spage.latency_status.text(), (spage.http_all_button.text(), spage.latency_status.text()))
check("batch HTTP finishes", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 20, "batch http"))
pump(0.3)
http_calls = requests("GET", "/api/httpLatency", before)
check("batch HTTP is split into controlled chunks", len(http_calls) == 2, len(http_calls))
check("batch HTTP mapped success/warning/error correctly", find_row(spage, "Reykjavik Edge").http_pill.text() == "HTTP: 120 ms" and find_row(spage, "Tokyo Core").http_pill.text() == "HTTP: 980 ms" and tone(find_row(spage, "Tokyo Core").http_pill) == "warning" and find_row(spage, "Frankfurt-02").http_pill.text() == "HTTP: Timeout" and find_row(spage, "Toronto Edge").http_pill.text() == "HTTP: System error", (find_row(spage, "Frankfurt-02").http_pill.text(), find_row(spage, "Toronto Edge").http_pill.text()))
check("batch HTTP buttons reset", spage.http_all_button.text() == "HTTP all" and spage.http_all_button.isEnabled())
st.state["latency_delay"] = 0

# --- connected tests run inline: no dialog / top-level window, tunnel stays up
check("connects to the mock tunnel for inline latency tests", w.controller.connect() and wait(lambda: w.controller.running, 8, "connected"))
pump(0.4)
check("connected latency notice is shown inline", "Connected:" in spage.latency_live_note.text() and "inline" in spage.latency_live_note.text(), spage.latency_live_note.text())
delete_mark = len(st.request_log)
live = w.geometry()
before = len(st.request_log)
r = find_row(spage, "Reykjavik Edge")
r.ping_button.click()
pump(0.08)
check("Ping while connected opens no dialog or extra window", QApplication.activeModalWidget() is None and w.isVisible() and not w.isMinimized() and w._current_page == "servers" and w.geometry() == live, (QApplication.activeModalWidget(), w.isVisible(), w.isMinimized(), w._current_page, w.geometry()))
check("Ping while connected runs immediately", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 8, "connected ping"))
pump(0.3)
r = find_row(spage, "Reykjavik Edge")
check("connected Ping updates the card inline and keeps the tunnel", r.ping_pill.text() == "Ping: 45 ms" and w.controller.running and len(requests("GET", "/api/pingLatency", before)) == 1 and len(requests("DELETE", "/api/v2ray", delete_mark)) == 0, (r.ping_pill.text(), w.controller.running, st.request_log[before:]))

before = len(st.request_log)
r = find_row(spage, "Reykjavik Edge")
r.http_button.click()
pump(0.08)
check("HTTP while connected opens no dialog or extra window", QApplication.activeModalWidget() is None and w.isVisible() and not w.isMinimized() and w._current_page == "servers" and w.geometry() == live, (QApplication.activeModalWidget(), w.isVisible(), w.isMinimized(), w._current_page, w.geometry()))
check("HTTP while connected runs immediately", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 8, "connected http"))
pump(0.3)
r = find_row(spage, "Reykjavik Edge")
check("connected HTTP updates the card inline and keeps the tunnel", r.http_pill.text() == "HTTP: 120 ms" and w.controller.running and len(requests("GET", "/api/httpLatency", before)) == 1 and len(requests("DELETE", "/api/v2ray", delete_mark)) == 0, (r.http_pill.text(), w.controller.running, st.request_log[before:]))

before = len(st.request_log)
spage.ping_all_button.click()
pump(0.08)
check("batch tests while connected open no dialog or extra window", QApplication.activeModalWidget() is None and w.isVisible() and not w.isMinimized() and w._current_page == "servers" and w.geometry() == live, (QApplication.activeModalWidget(), w.isVisible(), w.isMinimized(), w._current_page, w.geometry()))
check("batch tests while connected finish inline", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 20, "connected batch"))
pump(0.3)
check("connected batch sends the real request and keeps the tunnel", len(requests("GET", "/api/pingLatency", before)) == 2 and w.controller.running and len(requests("DELETE", "/api/v2ray", delete_mark)) == 0, (len(requests("GET", "/api/pingLatency", before)), w.controller.running))
w.controller.disconnect()
wait(lambda: not w.controller.running, 8, "disconnect")
pump(0.3)

# ============================================================ 2. Settings UI
w._navigate("settings")
pump(0.5)
sp = w.settings_page
check("Settings exposes all nine categories", [k for k, _t, _i, _d in sp.SECTIONS] == ["general", "operating", "core", "sniffing", "multiplexing", "subscriptions", "routing", "ports", "advanced"], [k for k, _t, _i, _d in sp.SECTIONS])
wait(lambda: sp._forms_sig is not None and sp.mode_select.value() == "vpn" and sp.log_level_select.value() == "debug", 8, "settings forms loaded")
pump(0.3)

# category navigation
sp._category_buttons["routing"].click()
pump(0.2)
check("category navigation switches the visible page", sp._stack.currentWidget() is sp._category_pages["routing"] and sp._category_buttons["routing"].isChecked() and sp._active_category == "routing", (sp._active_category, sp._stack.currentWidget()))
for key in ["general", "operating", "core", "sniffing", "multiplexing", "subscriptions", "routing", "ports", "advanced"]:
    sp.show_category(key)
    pump(0.12)
    page = sp._category_pages[key]
    check(f"settings/{key}: no horizontal overflow", page.scroll.horizontalScrollBar().maximum() == 0 and page.content.width() <= page.scroll.viewport().width() + 1, (page.content.width(), page.scroll.viewport().width()))
    check(f"settings/{key}: active category highlighted", sp._category_buttons[key].isChecked() and sp._stack.currentWidget() is page)

# --- initial real values are read into every control
sp.show_category("operating")
pump(0.2)
check("active mode pill reflects the real backend (VPN mode)", sp.mode_pill.text() == "Active: VPN mode · redirect", sp.mode_pill.text())
check("operating mode controls show real values", sp.mode_select.value() == "vpn" and sp.policy_select.value() == "whitelist" and sp.type_select.value() == "redirect" and sp.ipforward_toggle.isChecked() and sp.excluded_interfaces.text() == "docker*,veth*", (sp.mode_select.value(), sp.policy_select.value(), sp.type_select.value(), sp.ipforward_toggle.isChecked(), sp.excluded_interfaces.text()))
sp.show_category("core")
pump(0.2)
check("core controls show real values", sp.log_level_select.value() == "debug" and sp.tfo_select.value() == "yes", (sp.log_level_select.value(), sp.tfo_select.value()))
sp.show_category("sniffing")
pump(0.2)
check("sniffing controls show real values", sp.sniff_select.value() == "http,tls" and sp.route_only_toggle.isChecked() and sp.domains_edit.toPlainText() == "initial.example\n", (sp.sniff_select.value(), sp.route_only_toggle.isChecked(), repr(sp.domains_edit.toPlainText())))
sp.show_category("multiplexing")
pump(0.2)
check("mux controls show real values", sp.mux_toggle.isChecked() and sp.mux_input.text() == "12" and sp.mux_input.isEnabled(), (sp.mux_toggle.isChecked(), sp.mux_input.text(), sp.mux_input.isEnabled()))
sp.show_category("subscriptions")
pump(0.2)
check("subscription controls show real values", sp.sub_update_mode.value() == "auto_update" and sp.sub_interval.text() == "0" and not sp.sub_interval.isEnabled() and sp.proxy_update_mode.value() == "pac" and sp.proxy_update_mode.text() == "Follow rule-port split mode", (sp.sub_update_mode.value(), sp.sub_interval.text(), sp.proxy_update_mode.value(), sp.proxy_update_mode.text()))
sp.show_category("routing")
pump(0.2)
check("routing controls show real values", sp.pac_mode_select.value() == "routingA" and sp.gfw_update_mode.value() == "auto_update" and sp.gfw_interval.text() == "24" and not sp.gfw_interval.isEnabled() and "Local GFWList: 2026-12-20" == sp.gfw_local_label.text() and "2026-12-26" in sp.gfw_remote_label.text(), (sp.pac_mode_select.value(), sp.gfw_update_mode.value(), sp.gfw_interval.text(), sp.gfw_local_label.text(), sp.gfw_remote_label.text()))
check("RoutingA textarea shows the real backend rules", sp.routing_a_edit.toPlainText() == "default: proxy\ndomain(domain:initial.example)->direct\n", repr(sp.routing_a_edit.toPlainText()))
sp.show_category("ports")
pump(0.2)
check("port fields show current backend values", {k: v.text() for k, v in sp.port_edits.items()} == {"socks5": "20170", "http": "20171", "socks5WithPac": "0", "httpWithPac": "20172", "vmess": "0"}, {k: v.text() for k, v in sp.port_edits.items()})
check("LAN sharing toggle shows the real setting", sp.port_sharing_toggle.isChecked())
sp.show_category("advanced")
pump(0.2)
check("TUN controls show real values when supported", sp.tun_auto_route_toggle.isChecked() is False and sp.tun_bypass.text() == "docker*,vmnet*" and sp.tun_process_backend.value() == "ebpf" and sp.tun_exclude.text() == "firefox, chrome" and sp.tun_shell_type.text() == "sh" and sp.tun_shell_path.text() == "/bin/sh" and sp.tun_setup.toPlainText() == "echo setup" and sp.tun_teardown.toPlainText() == "echo teardown", (sp.tun_auto_route_toggle.isChecked(), sp.tun_bypass.text(), sp.tun_process_backend.value(), sp.tun_setup.toPlainText()))
check("TUN is enabled because the backend reports TinyTun support", sp.apply_buttons["tun_save"].isEnabled() and sp.tun_note.text().startswith("TinyTun support is reported"))
check("API controls show real values", sp.api_port_input.text() == "0" and not any(c.isChecked() for c in sp.api_service_checks.values()), (sp.api_port_input.text(), [k for k, v in sp.api_service_checks.items() if v.isChecked()]))

# --- no-op save must not call the backend (and therefore must not restart a core)
sp.show_category("core")
before = len(st.request_log)
sp.apply_buttons["core_save"].click()
pump(0.3)
check("unchanged settings are not sent (no unnecessary restart)", len(requests("PUT", "/api/setting", before)) == 0 and not sp._errors["core"].isVisible(), (requests("PUT", "/api/setting", before), sp._errors["core"].text()))

# --- Operating mode: Proxy mode then VPN mode with a policy/type change
sp.show_category("operating")
sp.mode_select.select_value("proxy")
pump(0.1)
check("Proxy mode disables the VPN-only controls without changing the backend", not sp.policy_select.isEnabled() and not sp.type_select.isEnabled() and st.state["setting"]["transparent"] == "whitelist", (sp.policy_select.isEnabled(), st.state["setting"]["transparent"]))
sp.apply_buttons["operating_save"].click()
wait(lambda: st.state["setting"]["transparent"] == "close", 8, "proxy mode apply")
wait(lambda: sp.mode_pill.text() == "Active: Proxy mode", 6, "proxy pill")
pump(0.3)
check("Proxy mode is applied through /api/setting and shown as active", st.state["setting"]["transparent"] == "close" and sp.mode_pill.text() == "Active: Proxy mode", (st.state["setting"]["transparent"], sp.mode_pill.text()))
check("mode change preserves unrelated settings", st.state["setting"]["logLevel"] == "debug" and st.state["setting"]["dnsCacheSize"] == 1234 and st.state["setting"]["mux"] == 12 and st.state["setting"]["tunBypassInterfaces"] == "docker*,vmnet*", {k: st.state["setting"][k] for k in ("logLevel", "dnsCacheSize", "mux", "tunBypassInterfaces")})
sp.mode_select.select_value("vpn")
sp.policy_select.select_value("gfwlist")
sp.type_select.select_value("tproxy")
sp.ipforward_toggle.setChecked(False)
sp.excluded_interfaces.setText("docker*,veth*,wg*")
pump(0.1)
sp.apply_buttons["operating_save"].click()
wait(lambda: st.state["setting"]["transparent"] == "gfwlist" and st.state["setting"]["transparentType"] == "tproxy", 8, "vpn mode apply")
wait(lambda: "Active: VPN mode · tproxy" == sp.mode_pill.text(), 6, "vpn pill")
pump(0.3)
check("VPN mode/policy/implementation are applied and shown as active", st.state["setting"]["transparent"] == "gfwlist" and st.state["setting"]["transparentType"] == "tproxy" and sp.mode_pill.text() == "Active: VPN mode · tproxy", (st.state["setting"]["transparent"], st.state["setting"]["transparentType"], sp.mode_pill.text()))
check("IP forwarding and exclusions are applied", st.state["setting"]["ipforward"] is False and st.state["setting"]["tproxyExcludedInterfaces"] == "docker*,veth*,wg*" and st.state["setting"]["dnsCacheSize"] == 1234, (st.state["setting"]["ipforward"], st.state["setting"]["tproxyExcludedInterfaces"]))

# --- Core settings
sp.show_category("core")
sp.log_level_select.select_value("trace")
sp.tfo_select.select_value("no")
sp.apply_buttons["core_save"].click()
wait(lambda: st.state["setting"]["logLevel"] == "trace" and st.state["setting"]["tcpFastOpen"] == "no", 8, "core apply")
pump(0.35)
check("log level and TCP Fast Open are applied", st.state["setting"]["logLevel"] == "trace" and st.state["setting"]["tcpFastOpen"] == "no")
check("Core save does not clobber unrelated or unknown backend fields", st.state["setting"]["dnsCacheSize"] == 1234 and st.state["setting"]["dnsPrefetch"] is False and st.state["setting"]["portSharing"] is True and st.state["setting"]["inboundSniffing"] == "http,tls", {k: st.state["setting"][k] for k in ("dnsCacheSize", "dnsPrefetch", "portSharing", "inboundSniffing")})

# --- Sniffing and excluded domains (two separate endpoints)
sp.show_category("sniffing")
sp.sniff_select.select_value("http,tls,quic")
sp.route_only_toggle.setChecked(False)
sp.apply_buttons["sniff_save"].click()
wait(lambda: st.state["setting"]["inboundSniffing"] == "http,tls,quic" and st.state["setting"]["routeOnly"] is False, 8, "sniff apply")
pump(0.35)
check("sniffing mode and RouteOnly are applied", st.state["setting"]["inboundSniffing"] == "http,tls,quic" and st.state["setting"]["routeOnly"] is False)
check("RouteOnly stays enabled while sniffing is on", sp.route_only_toggle.isEnabled())
sp.sniff_select.select_value("disable")
pump(0.15)
check("RouteOnly is disabled when sniffing is off", not sp.route_only_toggle.isEnabled())
sp.sniff_select.select_value("http,tls,quic")
sp.domains_edit.setPlainText("example.com\n*.example.net\n")
before = len(st.request_log)
sp.apply_buttons["domains_save"].click()
wait(lambda: st.state["domains_excluded"] == "example.com\n*.example.net\n", 8, "domains apply")
wait(lambda: w.controller.domains_excluded == "example.com\n*.example.net\n", 6, "domains reloaded")
pump(0.3)
check("excluded domains are saved through /api/domainsExcluded", st.state["domains_excluded"] == "example.com\n*.example.net\n" and len(requests("PUT", "/api/domainsExcluded", before)) == 1 and len(requests("PUT", "/api/setting", before)) == 0, (repr(st.state["domains_excluded"]), st.request_log[before:]))
check("domains save did not restart the core", len(requests("POST", "/api/v2ray", before)) == 0 and len(requests("DELETE", "/api/v2ray", before)) == 0)

# --- Multiplexing validation and persistence
sp.show_category("multiplexing")
sp.mux_input.setText("0")
sp.apply_buttons["mux_save"].click()
pump(0.3)
check("invalid mux concurrency is rejected before touching the backend", sp._errors["mux"].isVisible() and "between 1 and 1024" in sp._errors["mux"].text() and st.state["setting"]["mux"] == 12, (sp._errors["mux"].text(), st.state["setting"]["mux"]))
sp.mux_input.setText("24")
sp.apply_buttons["mux_save"].click()
wait(lambda: st.state["setting"]["mux"] == 24, 8, "mux 24")
pump(0.3)
check("mux concurrency change is applied", st.state["setting"]["mux"] == 24 and st.state["setting"]["muxOn"] == "yes")
sp.mux_toggle.setChecked(False)
pump(0.15)
check("concurrency is disabled while Mux is off", not sp.mux_input.isEnabled())
sp.apply_buttons["mux_save"].click()
wait(lambda: st.state["setting"]["muxOn"] == "no", 8, "mux off")
pump(0.3)
check("turning Mux off preserves stored concurrency", st.state["setting"]["muxOn"] == "no" and st.state["setting"]["mux"] == 24, (st.state["setting"]["muxOn"], st.state["setting"]["mux"]))

# --- Subscription update settings and policy
sp.show_category("subscriptions")
sp.sub_update_mode.select_value("auto_update_at_intervals")
pump(0.1)
check("interval field enables for interval mode", sp.sub_interval.isEnabled())
sp.sub_interval.setText("6")
sp.proxy_update_mode.select_value("proxy")
sp.apply_buttons["sub_save"].click()
wait(lambda: st.state["setting"]["subscriptionAutoUpdateMode"] == "auto_update_at_intervals" and st.state["setting"]["subscriptionAutoUpdateIntervalHour"] == 6, 8, "subscriptions apply")
pump(0.35)
check("subscription auto-update and interval are applied", st.state["setting"]["subscriptionAutoUpdateMode"] == "auto_update_at_intervals" and st.state["setting"]["subscriptionAutoUpdateIntervalHour"] == 6 and st.state["setting"]["proxyModeWhenSubscribe"] == "proxy", {k: st.state["setting"][k] for k in ("subscriptionAutoUpdateMode", "subscriptionAutoUpdateIntervalHour", "proxyModeWhenSubscribe")})
sp.sub_update_mode.select_value("auto_update_at_intervals")
sp.sub_interval.setText("0")
sp.apply_buttons["sub_save"].click()
pump(0.3)
check("interval mode with zero hours is rejected", sp._errors["subscriptions"].isVisible() and "at least 1 hour" in sp._errors["subscriptions"].text() and st.state["setting"]["subscriptionAutoUpdateIntervalHour"] == 6, (sp._errors["subscriptions"].text(), st.state["setting"]["subscriptionAutoUpdateIntervalHour"]))
sp.sub_update_mode.select_value("none")
sp.sub_interval.setText("6")
sp.proxy_update_mode.select_value("direct")
sp.apply_buttons["sub_save"].click()
wait(lambda: st.state["setting"]["subscriptionAutoUpdateMode"] == "none", 8, "subscriptions off")
pump(0.35)
check("disabling auto-update preserves the stored interval", st.state["setting"]["subscriptionAutoUpdateMode"] == "none" and st.state["setting"]["subscriptionAutoUpdateIntervalHour"] == 6 and st.state["setting"]["proxyModeWhenSubscribe"] == "direct", {k: st.state["setting"][k] for k in ("subscriptionAutoUpdateMode", "subscriptionAutoUpdateIntervalHour", "proxyModeWhenSubscribe")})

# --- Routing: rule-port mode, GFWList auto-update, RoutingA rules
sp.show_category("routing")
sp.pac_mode_select.select_value("gfwlist")
sp.gfw_update_mode.select_value("auto_update_at_intervals")
sp.gfw_interval.setText("12")
sp.apply_buttons["routing_save"].click()
wait(lambda: st.state["setting"]["pacMode"] == "gfwlist" and st.state["setting"]["pacAutoUpdateIntervalHour"] == 12, 8, "routing apply")
pump(0.35)
check("rule-port split mode and GFWList auto-update are applied", st.state["setting"]["pacMode"] == "gfwlist" and st.state["setting"]["pacAutoUpdateMode"] == "auto_update_at_intervals" and st.state["setting"]["pacAutoUpdateIntervalHour"] == 12)
check("routing save preserves other sections", st.state["setting"]["logLevel"] == "trace" and st.state["setting"]["muxOn"] == "no" and st.state["setting"]["dnsCacheSize"] == 1234)

sp.routing_a_edit.setPlainText("default: direct\ndomain(domain:new.example)->proxy\n")
before = len(st.request_log)
sp.apply_buttons["routing_a_save"].click()
wait(lambda: st.state["routing_a"] == "default: direct\ndomain(domain:new.example)->proxy\n", 8, "routingA apply")
wait(lambda: w.controller.routing_a == "default: direct\ndomain(domain:new.example)->proxy\n", 6, "routingA reloaded")
pump(0.3)
check("RoutingA rules are saved via /api/routingA", st.state["routing_a"].startswith("default: direct") and len(requests("PUT", "/api/routingA", before)) == 1)
check("RoutingA save does not restart the core", len(requests("POST", "/api/v2ray", before)) == 0 and len(requests("DELETE", "/api/v2ray", before)) == 0)
sp.routing_a_edit.setPlainText("invalid(")
sp.apply_buttons["routing_a_save"].click()
wait(lambda: sp._errors["routing_a"].isVisible(), 8, "routingA error")
pump(0.3)
check("invalid RoutingA is rejected by v2rayA and shown", sp._errors["routing_a"].isVisible() and "rejected" in sp._errors["routing_a"].text().lower() and st.state["routing_a"].startswith("default: direct"), (sp._errors["routing_a"].text(), st.state["routing_a"]))
check("RoutingA validation error leaves the editor content for fixing", sp.routing_a_edit.toPlainText() == "invalid(")
sp.routing_a_edit.setPlainText("default: direct\ndomain(domain:new.example)->proxy\n")
pump(0.1)
before = len(st.request_log)
sp.apply_buttons["routing_a_save"].click()
pump(0.3)
check("unchanged RoutingA is not resent", len(requests("PUT", "/api/routingA", before)) == 0 and not sp._errors["routing_a"].isVisible())

# GFWList update and delete
sp.show_category("routing")
sp.gfw_link.setText("https://example.test/gfwlist.txt")
before = len(st.request_log)
sp.apply_buttons["gfw_update"].click()
wait(lambda: st.state["local_gfwlist_version"] == "2026-12-26" and st.state["last_gfw_download_link"] == "https://example.test/gfwlist.txt", 8, "gfw update")
wait(lambda: sp.gfw_local_label.text() == "Local GFWList: 2026-12-26", 6, "gfw label")
pump(0.4)
check("GFWList update sends the custom download link and refreshes the label", len(requests("PUT", "/api/gfwList", before)) == 1 and st.state["last_gfw_download_link"] == "https://example.test/gfwlist.txt" and "2026-12-26" in sp.gfw_local_label.text(), (st.state["last_gfw_download_link"], sp.gfw_local_label.text()))
check("GFWList update clears the link field after success", sp.gfw_link.text() == "")
sp.gfw_link.setText("ftp://not-allowed")
before = len(st.request_log)
sp.apply_buttons["gfw_update"].click()
pump(0.25)
check("non-http GFWList link is rejected locally", sp._errors["gfwlist"].isVisible() and "http://" in sp._errors["gfwlist"].text() and len(requests("PUT", "/api/gfwList", before)) == 0, (sp._errors["gfwlist"].text(), st.request_log[before:]))
st.state["fail_routes"] = {"PUT /api/gfwList": "failed to download GFWList: network unavailable"}
sp.gfw_link.setText("")
sp.apply_buttons["gfw_update"].click()
wait(lambda: sp._errors["gfwlist"].isVisible(), 8, "gfw fail")
pump(0.35)
check("GFWList download failure is shown without changing local data", "download GFWList" in sp._errors["gfwlist"].text() and st.state["local_gfwlist_version"] == "2026-12-26", sp._errors["gfwlist"].text())
st.state["fail_routes"] = {}
sp._clear_error("gfwlist")

modal_seen = []
modal_action(reject_with_log(modal_seen))
sp.apply_buttons["gfw_delete"].click()
wait(lambda: bool(modal_seen), 5, "gfw delete confirm")
pump(0.3)
check("removing local GFWList asks first", bool(modal_seen) and "Remove local GFWList data" in modal_seen[0] and st.state["local_gfwlist_version"] == "2026-12-26", modal_seen)
modal_seen = []
modal_action(accept_with_log(modal_seen))
sp.apply_buttons["gfw_delete"].click()
wait(lambda: st.state["local_gfwlist_version"] == "", 8, "gfw deleted")
wait(lambda: "not present" in sp.gfw_local_label.text(), 6, "gfw label cleared")
pump(0.35)
check("confirmed GFWList removal deletes local data and refreshes labels", st.state["local_gfwlist_version"] == "" and "not present" in sp.gfw_local_label.text(), (st.state["local_gfwlist_version"], sp.gfw_local_label.text()))

# --- Ports: validation, conflicts, real save and derived endpoints
sp.show_category("ports")
pump(0.2)
http_before = sp.port_edits["http"].text()
sp.port_edits["socks5"].setText(http_before)
before = len(st.request_log)
sp.apply_buttons["ports_save"].click()
pump(0.35)
check("duplicate port with an untouched existing port is rejected", sp._errors["ports"].isVisible() and "both use port" in sp._errors["ports"].text() and len(requests("PUT", "/api/ports", before)) == 0, (sp._errors["ports"].text(), st.request_log[before:]))
sp.port_edits["socks5"].setText(str(mock.port))
sp.apply_buttons["ports_save"].click()
pump(0.35)
check("port equal to the v2rayA web service port is rejected", sp._errors["ports"].isVisible() and "web service port" in sp._errors["ports"].text() and len(requests("PUT", "/api/ports", before)) == 0, (sp._errors["ports"].text(), st.request_log[before:]))
sp.port_edits["socks5"].setText("not-a-port")
sp.apply_buttons["ports_save"].click()
pump(0.25)
check("non-numeric port is rejected in the UI", sp._errors["ports"].isVisible() and "whole number" in sp._errors["ports"].text() and len(requests("PUT", "/api/ports", before)) == 0, sp._errors["ports"].text())
chosen: set[int] = set()
new_socks = free_port(exclude=chosen); chosen.add(new_socks)
new_http = free_port(exclude=chosen); chosen.add(new_http)
new_rule = free_port(exclude=chosen); chosen.add(new_rule)
sp.port_edits["socks5"].setText(str(new_socks))
sp.port_edits["http"].setText(str(new_http))
sp.port_edits["httpWithPac"].setText(str(new_rule))
sp.apply_buttons["ports_save"].click()
wait(lambda: st.state["ports"]["socks5"] == new_socks and st.state["ports"]["http"] == new_http, 8, "ports save")
wait(lambda: w.controller.ports.socks5 == new_socks and w.controller.ports.http == new_http, 6, "ports reload")
pump(0.5)
check("valid ports are saved and re-read", st.state["ports"]["socks5"] == new_socks and st.state["ports"]["http"] == new_http and st.state["ports"]["httpWithPac"] == new_rule and w.controller.ports.socks5 == new_socks and sp.port_edits["socks5"].text() == str(new_socks), (st.state["ports"], w.controller.ports))
check("untouched vmess/TUN/API fields stay intact", st.state["ports"]["vmess"] == 0 and st.state["ports"]["api"]["port"] == 0 and st.state["setting"]["dnsCacheSize"] == 1234)
wait(lambda: any(ep.address.endswith(f":{new_socks}") for ep in w.proxy_health.endpoints), 6, "endpoints update")
check("derived local endpoints update after a port change", any(ep.address.endswith(f":{new_socks}") for ep in w.proxy_health.endpoints) and any(ep.address.endswith(f":{new_http}") for ep in w.proxy_health.endpoints), [ep.address for ep in w.proxy_health.endpoints])

# LAN sharing
sp.port_sharing_toggle.setChecked(False)
sp.apply_buttons["network_save"].click()
wait(lambda: st.state["setting"]["portSharing"] is False, 8, "sharing off")
pump(0.35)
check("LAN sharing is applied through /api/setting", st.state["setting"]["portSharing"] is False and st.state["ports"]["socks5"] == new_socks)

# --- TUN options
sp.show_category("advanced")
pump(0.2)
sp.tun_auto_route_toggle.setChecked(True)
sp.tun_bypass.setText("docker*,veth*")
sp.tun_process_backend.select_value("")
sp.tun_exclude.setText("firefox")
sp.tun_shell_type.setText("bash")
sp.tun_shell_path.setText("/usr/bin/bash")
sp.tun_setup.setPlainText("ip route add default dev tun0")
sp.tun_teardown.setPlainText("ip route del default dev tun0")
sp.apply_buttons["tun_save"].click()
wait(lambda: st.state["setting"]["tunBypassInterfaces"] == "docker*,veth*" and st.state["setting"]["tunProcessBackend"] == "", 8, "tun apply")
pump(0.35)
check("TUN options are applied through /api/setting", st.state["setting"]["tunAutoRoute"] is True and st.state["setting"]["tunBypassInterfaces"] == "docker*,veth*" and st.state["setting"]["tunProcessBackend"] == "" and st.state["setting"]["tunExcludeProcesses"] == "firefox" and st.state["setting"]["tunSetupScript"] == "ip route add default dev tun0" and st.state["setting"]["tunTeardownScript"] == "ip route del default dev tun0", {k: st.state["setting"][k] for k in ("tunAutoRoute", "tunBypassInterfaces", "tunProcessBackend", "tunExcludeProcesses", "tunSetupScript", "tunTeardownScript")})
check("TUN save preserves unrelated values", st.state["setting"]["portSharing"] is False and st.state["setting"]["tunRouteShellType"] == "bash" and st.state["setting"]["dnsCacheSize"] == 1234)

# --- Core API port/services
api_port = free_port(exclude=chosen)
sp.api_port_input.setText(str(api_port))
sp.api_service_checks["HandlerService"].setChecked(True)
sp.api_service_checks["LoggerService"].setChecked(True)
sp.api_service_checks["StatsService"].setChecked(True)
sp.apply_buttons["api_save"].click()
wait(lambda: st.state["ports"]["api"]["port"] == api_port and "StatsService" in st.state["ports"]["api"]["services"], 8, "api apply")
wait(lambda: w.controller.ports.api_port == api_port, 6, "api reload")
pump(0.5)
check("core API port/services are applied and re-read", st.state["ports"]["api"]["port"] == api_port and set(st.state["ports"]["api"]["services"]) == {"HandlerService", "LoggerService", "StatsService"} and w.controller.ports.api_port == api_port, st.state["ports"]["api"])
check("API save preserves local proxy ports", st.state["ports"]["socks5"] == new_socks and st.state["ports"]["http"] == new_http)
sp.api_port_input.setText("70000")
sp.apply_buttons["api_save"].click()
pump(0.25)
check("out-of-range API port is rejected in the UI", sp._errors["api"].isVisible() and "between 0 and 65535" in sp._errors["api"].text(), sp._errors["api"].text())

# --- Real backend failures: permission on PUT /api/setting and occupied port on PUT /api/ports
sp.show_category("core")
pump(0.15)
before_log = st.state["setting"]["logLevel"]
st.state["fail_routes"] = {"PUT /api/setting": "permission denied: operation not permitted"}
sp.log_level_select.select_value("warn")
sp.apply_buttons["core_save"].click()
wait(lambda: sp._errors["core"].isVisible(), 8, "core failure")
pump(0.3)
check("a v2rayA permission error is shown on the settings card", sp._errors["core"].isVisible() and "permission" in sp._errors["core"].text().lower() and st.state["setting"]["logLevel"] == before_log, (sp._errors["core"].text(), st.state["setting"]["logLevel"]))
check("failed setting apply clears busy state and re-enables controls", w.controller.busy_action is None and sp.apply_buttons["core_save"].isEnabled(), (w.controller.busy_action, sp.apply_buttons["core_save"].isEnabled()))
st.state["fail_routes"] = {}
sp.show_category("ports")
pump(0.15)
st.state["fail_routes"] = {"PUT /api/ports": "listen tcp :9999: bind: address already in use"}
sp.port_edits["socks5"].setText(str(free_port()))
sp.apply_buttons["ports_save"].click()
wait(lambda: sp._errors["ports"].isVisible(), 8, "ports failure")
pump(0.4)
check("a backend port-bind failure is shown and the backend ports remain unchanged", sp._errors["ports"].isVisible() and "already in use" in sp._errors["ports"].text().lower() and st.state["ports"]["socks5"] == new_socks and w.controller.busy_action is None, (sp._errors["ports"].text(), st.state["ports"]["socks5"]))
st.state["fail_routes"] = {}

# --- Confirmations while connected for settings/ports, and no silent disconnects
check("reconnects for settings confirmation tests", w.controller.connect() and wait(lambda: w.controller.running, 8, "reconnect"))
pump(0.4)
delete_mark = len(st.request_log)
sp.show_category("core")
pump(0.15)
sp.log_level_select.select_value("debug")
put_before = len(st.request_log)
modal_seen = []
modal_action(reject_with_log(modal_seen))
sp.apply_buttons["core_save"].click()
wait(lambda: bool(modal_seen), 5, "setting confirm")
pump(0.3)
check("applying settings while connected asks for confirmation", bool(modal_seen) and "Apply these settings while connected" in modal_seen[0] and "restart the running tunnel" in modal_seen[0], modal_seen)
check("cancelled settings apply changes nothing and keeps the tunnel", st.state["setting"]["logLevel"] == before_log and len(requests("PUT", "/api/setting", put_before)) == 0 and w.controller.running, (st.state["setting"]["logLevel"], st.request_log[put_before:]))
modal_seen = []
before = len(st.request_log)
modal_action(accept_with_log(modal_seen))
sp.apply_buttons["core_save"].click()
wait(lambda: st.state["setting"]["logLevel"] == "debug", 8, "setting accepted")
pump(0.4)
check("confirmed settings apply succeeds while connected", bool(modal_seen) and st.state["setting"]["logLevel"] == "debug" and w.controller.running and len(requests("DELETE", "/api/v2ray", delete_mark)) == 0, (st.state["setting"]["logLevel"], w.controller.running, modal_seen, requests("DELETE", "/api/v2ray", delete_mark)))
sp.show_category("ports")
pump(0.15)
sp.port_edits["socks5"].setText(str(free_port()))
modal_seen = []
modal_action(reject_with_log(modal_seen))
sp.apply_buttons["ports_save"].click()
wait(lambda: bool(modal_seen), 5, "ports confirm")
pump(0.3)
check("changing ports while connected asks for confirmation", bool(modal_seen) and "Change ports while connected" in modal_seen[0] and "current tunnel" in modal_seen[0], modal_seen)
check("cancelled port change leaves the backend ports untouched", st.state["ports"]["socks5"] == new_socks and w.controller.running, (st.state["ports"]["socks5"], w.controller.running))
w.controller.disconnect()
wait(lambda: not w.controller.running, 8, "final disconnect")
pump(0.3)

# ============================================================ summary
failed = [r for r in results if not r[1]]
print(f"\nRESULT: {len(results) - len(failed)}/{len(results)} passed")
print("FAILURES:", [name for name, ok, _e in results if not ok])
try:
    rt.shutdown()
except Exception:
    pass
mock.stop()
sys.exit(1 if failed else 0)
