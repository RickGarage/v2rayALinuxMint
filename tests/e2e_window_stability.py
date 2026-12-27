#!/usr/bin/env python3
"""Window-stability regression tests (offscreen Qt + mock v2rayA).

Verifies that the single main window stays mapped, keeps its geometry/page/page
objects, and creates no extra top-level window while:
  * navigating all pages repeatedly,
  * re-raising the existing window (tray/second launch path),
  * running individual and batch Ping/HTTP latency tests,
  * navigating during background latency requests,
  * opening and closing the settings confirmation dialog,
  * applying settings, switching themes, minimizing/restoring,
  * losing and regaining the backend.

It also exercises request timeouts, inline (no-dialog) connected latency tests,
closing the GUI while a test is in flight, and opt-in diagnostic logging.
No real v2rayA or keyring entry is touched.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_window_stability.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-stability-"))
(tmp / "home" / "Desktop").mkdir(parents=True)
log_path = tmp / "diagnostics.log"
os.environ["HOME"] = str(tmp / "home")
os.environ["XDG_CONFIG_HOME"] = str(tmp / "config")
os.environ["XDG_DATA_HOME"] = str(tmp / "data")
os.environ["V2RAYA_DESKTOP_CONFIG_DIR"] = str(tmp / "config" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_DATA_DIR"] = str(tmp / "data" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_ALLOW_MULTI"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["V2RAYA_DESKTOP_LOG"] = str(log_path)

from tests.mock_backend import MockV2RayA

mock = MockV2RayA(port=0).start()
st = mock.state
with st.lock:
    s = st.state
    s["latency"]["ping"].update({"server:1": "45ms", "server:2": "TIMEOUT", "sub:0:1": "38ms", "sub:0:2": "88ms"})
    s["latency"]["http"].update({"server:1": "120ms", "server:2": "BAD RESPONSE", "sub:0:1": "95ms", "sub:0:2": "TIMEOUT"})

from PyQt6.QtCore import QEvent, QObject, QTimer, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QLabel

from v2raya_desktop.app import DesktopRuntime, RuntimeOptions, build_application
from v2raya_desktop.ui.pages.servers import ServerRow

app = build_application(["e2e-stability", "--allow-multiple"])
rt = DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
w = rt.window
w.resize(1200, 720)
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


class WindowEvents(QObject):
    """Counts main-window mapping/visibility events (strict stability checks)."""

    def __init__(self) -> None:
        super().__init__()
        self.counts = {"show": 0, "hide": 0, "close": 0, "state": 0, "activate": 0, "deactivate": 0}

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is w:
            if event.type() == QEvent.Type.Show:
                self.counts["show"] += 1
            elif event.type() == QEvent.Type.Hide:
                self.counts["hide"] += 1
            elif event.type() == QEvent.Type.Close:
                self.counts["close"] += 1
            elif event.type() == QEvent.Type.WindowStateChange:
                self.counts["state"] += 1
            elif event.type() == QEvent.Type.WindowActivate:
                self.counts["activate"] += 1
            elif event.type() == QEvent.Type.WindowDeactivate:
                self.counts["deactivate"] += 1
        return False

    def snap(self) -> dict[str, int]:
        return dict(self.counts)

    def reset(self) -> None:
        for key in self.counts:
            self.counts[key] = 0


events = WindowEvents()
w.installEventFilter(events)


def extra_top_levels() -> list:
    return [t for t in QApplication.topLevelWidgets() if t is not w and t.isVisible()]


def snapshot() -> tuple:
    return (
        id(w),
        w.isVisible(),
        w.isMinimized(),
        w.geometry().getRect(),
        w._current_page,
        w.stack.currentWidget() is w.shell,
        QApplication.activeModalWidget() is None,
        len(extra_top_levels()),
    )


def no_window_events(label: str, baseline: dict[str, int]) -> None:
    cur = events.snap()
    check(
        f"no main-window show/hide/close/state events during {label}",
        all(cur[k] == baseline[k] for k in ("show", "hide", "close", "state")),
        (baseline, cur),
    )
    check(f"no extra visible top-level window during {label}", not extra_top_levels(), extra_top_levels())
    check(f"no modal dialog left open during {label}", QApplication.activeModalWidget() is None, QApplication.activeModalWidget())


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
        except Exception as exc:  # pragma: no cover
            print("modal action error:", type(exc).__name__, exc)
            try:
                if isinstance(dlg, QDialog):
                    dlg.reject()
            except Exception:
                pass

    QTimer.singleShot(delay, poll)


# ================================================================== login/setup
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
    "loads backend configuration",
    wait(lambda: w.controller.backend_setting is not None and w.controller.ports_loaded and w.controller.routing_a is not None, 10, "config"),
)
pump(0.8)
check("one visible main window after login", not extra_top_levels() and w.isVisible() and not w.isMinimized(), (extra_top_levels(), w.isVisible()))
check("diagnostic log was created when opted in", log_path.exists())
page_objects = dict(w.pages)
baseline_page = w._current_page
geometry0 = w.geometry().getRect()
events.reset()

# ============================================================= page navigation
check("all pages are persistent objects", all(w.pages[name] is page_objects[name] for name in page_objects))
for round_index in range(2):
    for page_name in ["dashboard", "servers", "traffic", "settings", "about"]:
        before = events.snap()
        w._navigate(page_name)
        pump(0.18)
        check(
            f"navigation round {round_index + 1} to {page_name}: same window, page, geometry",
            snapshot() == (id(w), True, False, geometry0, page_name, True, True, 0) and w.pages[page_name] is page_objects[page_name],
            (snapshot(), geometry0, page_name),
        )
        no_window_events(f"navigation to {page_name}", before)

# Re-raising the already-visible window (second launch / tray Open path).
for page_name in ["dashboard", "servers", "settings"]:
    w._navigate(page_name)
    pump(0.15)
    before = events.snap()
    before_snap = snapshot()
    rt.show_window()
    pump(0.15)
    check(f"re-raise keeps the same window and page ({page_name})", snapshot() == before_snap, (before_snap, snapshot()))
    no_window_events(f"re-raise on {page_name}", before)

# ================================================================ settings state
w._navigate("settings")
pump(0.5)
sp = w.settings_page
wait(lambda: sp._forms_sig is not None and sp.log_level_select.value() == "info", 8, "settings forms loaded")
pump(0.3)
check("Settings category switch starts from General", sp._stack.currentWidget() is sp._category_pages["general"])
check("settings forms are clean after loading", sp._forms_dirty is False)

# Category switches must only change the visible persistent page: no config
# re-read, no form sync, no row/field rebuild, no window event.
before_get = len(requests("GET", "/api/setting"))
before = events.snap()
for key in ["operating", "core", "sniffing", "multiplexing", "subscriptions", "routing", "ports", "advanced", "general"]:
    sp._category_buttons[key].click()
    pump(0.12)
    check(f"settings category {key} switch keeps window/page objects", snapshot() == (id(w), True, False, geometry0, "settings", True, True, 0) and sp._stack.currentWidget() is sp._category_pages[key], (snapshot(), key))
check("category switches do not re-read /api/setting", len(requests("GET", "/api/setting")) == before_get, (before_get, len(requests("GET", "/api/setting"))))
no_window_events("settings category switches", before)

# Clean navigation away and back re-reads real values (only a GET, no new window).
before_get = len(requests("GET", "/api/setting"))
before = events.snap()
w._navigate("dashboard")
pump(0.15)
w._navigate("settings")
pump(0.5)
check("returning to clean Settings re-reads configuration", wait(lambda: len(requests("GET", "/api/setting")) > before_get, 5, "settings refresh") and sp._forms_dirty is False, (before_get, len(requests("GET", "/api/setting"))))
no_window_events("clean navigate away/back to Settings", before)

# Draft preservation: user edit survives category switches and leaving/re-entering
# Settings; a dirty form is not auto-refreshed or overwritten.
sp._category_buttons["core"].click()
pump(0.15)
sp.log_level_select.select_value("warn")
pump(0.15)
check("user edit marks backend forms dirty", sp._forms_dirty is True)
before_get = len(requests("GET", "/api/setting"))
before = events.snap()
for key in ["operating", "core"]:
    sp._category_buttons[key].click()
    pump(0.12)
w._navigate("dashboard")
pump(0.15)
w._navigate("settings")
pump(0.45)
check("unsaved selection survives category switches and re-entering Settings", sp.log_level_select.value() == "warn", sp.log_level_select.value())
check("dirty Settings does not auto-refresh /api/setting", len(requests("GET", "/api/setting")) == before_get, (before_get, len(requests("GET", "/api/setting"))))
no_window_events("draft-preservation navigation", before)

# Applying a setting while disconnected: inline toast only, same window/page.
sp._category_buttons["core"].click()
pump(0.1)
sp.apply_buttons["core_save"].click()
check("settings apply completes", wait(lambda: st.state["setting"]["logLevel"] == "warn", 8, "core apply"))
pump(0.45)
check("settings apply clears dirty and syncs values", sp._forms_dirty is False and sp.log_level_select.value() == "warn")
check("settings apply keeps the same window/page/geometry", snapshot() == (id(w), True, False, geometry0, "settings", True, True, 0), (snapshot(), geometry0))
no_window_events("settings apply", before)

# Theme switching on the same page.
before = events.snap()
sp.theme_choices["light"].click()
pump(0.35)
check("Light theme switches without changing window or page", snapshot() == (id(w), True, False, geometry0, "settings", True, True, 0), (snapshot(), geometry0))
sp.theme_choices["dark"].click()
pump(0.35)
check("Dark theme switches back without changing window or page", snapshot() == (id(w), True, False, geometry0, "settings", True, True, 0), (snapshot(), geometry0))
no_window_events("theme switching", before)

# ============================================================== minimize/restore
w.showMinimized()
pump(0.3)
minimized = w.isMinimized()
w.show_window()
pump(0.35)
check("minimize/restore uses the same window and page", w is rt.window and w.isVisible() and not w.isMinimized() and w._current_page == "settings" and not extra_top_levels(), (w.isVisible(), w.isMinimized(), w._current_page, extra_top_levels()))
check("minimize/restore preserves page widgets and geometry", w.pages["settings"] is page_objects["settings"] and w.geometry().getRect() == geometry0, (w.geometry().getRect(), geometry0))
_ = minimized  # offscreen QPA may not report the intermediate minimized state; the path is still exercised
events.reset()
geometry0 = w.geometry().getRect()

# ================================================== backend temporarily offline
mock.stop()
w._navigate("dashboard")
pump(0.1)
before = events.snap()
w.controller.refresh_now(manual=True)
check("backend outage is detected", wait(lambda: w.controller.backend_state == "offline", 8, "offline"))
pump(0.45)
check("offline main window stays visible on the same page", snapshot() == (id(w), True, False, geometry0, "dashboard", True, True, 0), (snapshot(), geometry0))
for page_name in ["servers", "traffic", "settings", "about", "dashboard"]:
    w._navigate(page_name)
    pump(0.18)
    check(f"offline navigation to {page_name} keeps the window", w.isVisible() and not w.isMinimized() and not extra_top_levels() and w._current_page == page_name, (w.isVisible(), w._current_page))
no_window_events("backend outage navigation", before)
mock.start()
before = events.snap()
w.controller.refresh_now(manual=True)
check("backend recovers without a new window", wait(lambda: w.controller.backend_state == "online" and w.controller.is_authenticated, 12, "online recovery"))
pump(0.4)
check("recovered window/page/geometry unchanged", snapshot() == (id(w), True, False, geometry0, "dashboard", True, True, 0), (snapshot(), geometry0))
no_window_events("backend recovery", before)

# ========================================================== latency in the row
w._navigate("servers")
pump(0.35)
spage = w.servers_page
row_before = find_row(spage, "Reykjavik Edge")
check("server row exists before tests", row_before is not None)
row_id = id(row_before)
row_ping_button = row_before.ping_button
row_http_button = row_before.http_button
list_identity = id(spage._list_layout)
check("server page uses persistent row/button widgets", len(spage.findChildren(ServerRow)) == 8)
event_before = events.snap()
geometry_before = w.geometry().getRect()

# Delayed single Ping: inspect while in flight.
st.state["latency_delay"] = 0.35
row_before.ping_button.click()
pump(0.1)
row_mid = find_row(spage, "Reykjavik Edge")
check("in-flight Ping: same row and same button object (no rebuild)", id(row_mid) == row_id and row_mid.ping_button is row_ping_button and row_mid.http_button is row_http_button, (id(row_mid), row_id, row_mid.ping_button is row_ping_button))
check("in-flight Ping: inline loading state and disabled button", row_mid.ping_pill.text() == "Ping: Testing…" and not row_mid.ping_button.isEnabled(), (row_mid.ping_pill.text(), row_mid.ping_button.isEnabled()))
check("in-flight Ping: window visible, same page/geometry, no dialog/top-level", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
check("in-flight Ping: list layout and row count unchanged", id(spage._list_layout) == list_identity and len(spage.findChildren(ServerRow)) == 8, len(spage.findChildren(ServerRow)))
no_window_events("in-flight Ping", event_before)
check("Ping finishes inline", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 10, "ping done"))
pump(0.25)
row_after = find_row(spage, "Reykjavik Edge")
check("completed Ping: same row/button objects and result", id(row_after) == row_id and row_after.ping_button is row_ping_button and row_after.ping_pill.text() == "Ping: 45 ms", (id(row_after), row_id, row_after.ping_pill.text()))
check("completed Ping: window unchanged", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
no_window_events("completed Ping", event_before)
st.state["latency_delay"] = 0

# Delayed single HTTP.
st.state["latency_delay"] = 0.35
row_http_button.click()
pump(0.1)
row_mid = find_row(spage, "Reykjavik Edge")
check("in-flight HTTP: same row/button and loading state", id(row_mid) == row_id and row_mid.http_button is row_http_button and row_mid.http_pill.text() == "HTTP: Testing…" and not row_mid.http_button.isEnabled(), (id(row_mid), row_mid.http_pill.text(), row_mid.http_button.isEnabled()))
check("in-flight HTTP: window unchanged, no dialog/top-level", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
no_window_events("in-flight HTTP", event_before)
check("HTTP finishes inline", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 10, "http done"))
pump(0.25)
row_after = find_row(spage, "Reykjavik Edge")
check("completed HTTP: same row/button and HTTP result independent of Ping", id(row_after) == row_id and row_after.http_button is row_http_button and row_after.http_pill.text() == "HTTP: 120 ms" and row_after.ping_pill.text() == "Ping: 45 ms", (id(row_after), row_after.http_pill.text(), row_after.ping_pill.text()))
no_window_events("completed HTTP", event_before)

# Batch tests in place.
st.state["latency_delay"] = 0.25
rows_before = {row.server.display_name: (id(row), row.ping_button, row.http_button) for row in spage.findChildren(ServerRow)}
spage.ping_all_button.click()
pump(0.1)
rows_mid = {row.server.display_name: (id(row), row.ping_button, row.http_button) for row in spage.findChildren(ServerRow)}
check("batch Ping: all row/button objects stay identical", rows_mid == rows_before, (rows_mid, rows_before))
check("batch Ping: window unchanged, no dialog/top-level", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
no_window_events("in-flight batch Ping", event_before)
check("batch Ping finishes inline", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 15, "batch ping"))
pump(0.25)
rows_after = {row.server.display_name: (id(row), row.ping_button, row.http_button) for row in spage.findChildren(ServerRow)}
check("batch Ping: same rows after completion", rows_after == rows_before)
no_window_events("batch Ping completion", event_before)
spage.http_all_button.click()
pump(0.1)
rows_mid = {row.server.display_name: (id(row), row.ping_button, row.http_button) for row in spage.findChildren(ServerRow)}
check("batch HTTP: all row/button objects stay identical", rows_mid == rows_before)
no_window_events("in-flight batch HTTP", event_before)
check("batch HTTP finishes inline", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 15, "batch http"))
pump(0.25)
no_window_events("batch HTTP completion", event_before)
st.state["latency_delay"] = 0

# Repeated navigation while a background Ping is in flight.
st.state["latency_delay"] = 0.45
row_after = find_row(spage, "Reykjavik Edge")
row_after.ping_button.click()
pump(0.06)
check("background test started before navigating", w.controller.busy_action == "latency" and w.controller.latency_tester.busy)
before_nav = events.snap()
for page_name in ["dashboard", "traffic", "about", "settings", "dashboard", "servers"]:
    w._navigate(page_name)
    pump(0.06)
    check(f"navigation during background test keeps window ({page_name})", snapshot()[0:4] == (id(w), True, False, geometry0) and snapshot()[6:] == (True, 0), (snapshot(), page_name))
no_window_events("navigation during background latency test", before_nav)
check("background Ping finishes after navigating back", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 10, "background ping"))
pump(0.3)
row_final = find_row(spage, "Reykjavik Edge")
check("background result is present and row identity survived navigation", id(row_final) == row_id and row_final.ping_pill.text() == "Ping: 45 ms" and row_final.ping_button is row_ping_button, (id(row_final), row_id, row_final.ping_pill.text()))
check("window unchanged after background test + navigation", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
st.state["latency_delay"] = 0

# ============================================================== request timeout
# Shorten only this client instance's Ping timeout to exercise the timeout path.
old_timeout = w.controller.client.T_LATENCY_PING
w.controller.client.T_LATENCY_PING = 250
st.state["latency_delay"] = 0.6
before = events.snap()
row_timeout = find_row(spage, "Oslo Relay")
row_timeout.ping_button.click()
pump(0.08)
check("timeout test: window remains stable while waiting", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
check("timeout test: no dialog while waiting", QApplication.activeModalWidget() is None and not extra_top_levels())
check("timeout test completes with an error state", wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 6, "timeout completion"))
pump(0.6)
row_timeout = find_row(spage, "Oslo Relay")
check("client timeout is shown as a red Timeout pill", row_timeout.ping_pill.text() == "Ping: Timeout" and getattr(row_timeout.ping_pill, "_tone", "") == "error", (row_timeout.ping_pill.text(), getattr(row_timeout.ping_pill, "_tone", "")))
check("timeout test keeps window stable and no new window", snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0), (snapshot(), geometry_before))
no_window_events("request timeout", before)
w.controller.client.T_LATENCY_PING = old_timeout
st.state["latency_delay"] = 0
pump(0.7)  # let the mock's delayed handler return and release its lock

# ======================================== connected inline tests + dialog stability
check("connect tunnel for connected-path checks", w.controller.connect() and wait(lambda: w.controller.running, 8, "connected"))
pump(0.4)
check("connected inline safety notice is present", "Connected:" in spage.latency_live_note.text() and "inline" in spage.latency_live_note.text(), spage.latency_live_note.text())
before = events.snap()
delete_mark = len(st.request_log)
row_conn = find_row(spage, "Reykjavik Edge")
row_conn.ping_button.click()
pump(0.08)
check("connected Ping opens no dialog and keeps the window/tunnel", QApplication.activeModalWidget() is None and snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0) and w.controller.running, (QApplication.activeModalWidget(), snapshot()))
wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 8, "connected ping")
pump(0.25)
no_window_events("connected Ping", before)
row_conn = find_row(spage, "Reykjavik Edge")
row_conn.http_button.click()
pump(0.08)
check("connected HTTP opens no dialog and keeps the window/tunnel", QApplication.activeModalWidget() is None and snapshot() == (id(w), True, False, geometry_before, "servers", True, True, 0) and w.controller.running, (QApplication.activeModalWidget(), snapshot()))
wait(lambda: not w.controller.latency_tester.busy and w.controller.busy_action is None, 8, "connected http")
pump(0.25)
no_window_events("connected HTTP", before)
check("connected tests did not disconnect or create windows", w.controller.running and len(requests("DELETE", "/api/v2ray", delete_mark)) == 0, requests("DELETE", "/api/v2ray", delete_mark))

# Settings confirmation dialog: explicit, parented modal; closing it leaves the
# main window mapped and on the same page.  (Latency tests no longer use any dialog.)
w._navigate("settings")
pump(0.35)
sp._category_buttons["core"].click()
pump(0.15)
before_dialog_events = events.snap()
sp.log_level_select.select_value("debug")
modal_state: dict[str, object] = {}


def inspect_then_reject(dlg):
    # The dialog is open here; record evidence before closing it.
    modal_state["text"] = labels_text(dlg)
    modal_state["active"] = QApplication.activeModalWidget() is dlg
    modal_state["extra"] = len(extra_top_levels())
    modal_state["w_visible"] = w.isVisible()
    modal_state["page"] = w._current_page
    modal_state["w_snapshot"] = snapshot()
    QTimer.singleShot(200, dlg.reject)


modal_action(inspect_then_reject)
sp.apply_buttons["core_save"].click()
pump(0.35)
check("settings confirmation dialog was open with the main window still mapped", bool(modal_state.get("active")) and bool(modal_state.get("w_visible")) and modal_state.get("page") == "settings", modal_state)
check("settings confirmation is the only top-level window while open", modal_state.get("extra") == 1 and modal_state.get("w_snapshot", (None,) * 8)[6] is False, (modal_state.get("extra"), modal_state.get("w_snapshot")))
check("settings confirmation explains the restart", "restart the running tunnel" in str(modal_state.get("text", "")), modal_state.get("text"))
pump(0.35)
check("closing the dialog leaves the main window visible and on its page", snapshot() == (id(w), True, False, geometry_before, "settings", True, True, 0), (snapshot(), geometry_before))
check("no dialog or extra window remains after closing it", QApplication.activeModalWidget() is None and not extra_top_levels(), (QApplication.activeModalWidget(), extra_top_levels()))
no_window_events("settings confirmation open/close", before_dialog_events)
w.controller.disconnect()
wait(lambda: not w.controller.running, 8, "disconnect before close")
pump(0.3)

# =================================================== close while a test is running
check("reconnect for close-during-test check", w.controller.connect() and wait(lambda: w.controller.running, 8, "reconnect"))
pump(0.4)
w._navigate("servers")
pump(0.25)
st.state["latency_delay"] = 0.6
delete_before = len(st.request_log)
row_close = find_row(spage, "Reykjavik Edge")
row_close.ping_button.click()
pump(0.08)
check("test is in flight before closing the GUI", w.controller.busy_action == "latency" and w.controller.latency_tester.busy)
events_before_close = events.snap()
close_to_tray = bool(w._tray_available and w._tray is not None and w.settings_store.settings.minimize_to_tray)
w.close()
pump(0.3)
if close_to_tray:
    # On a real tray desktop the window close button hides the persistent window
    # to the tray instead of quitting; the in-flight test continues safely.
    check("closing to tray while a test runs hides only the window (app stays alive)", not w.isVisible() and w._quitting is False, (w.isVisible(), w._quitting))
    pump(0.9)
    check("in-flight test completes while hidden without reopening/creating a window", not w.isVisible() and not w.controller.latency_tester.busy and not extra_top_levels(), (w.isVisible(), w.controller.latency_tester.busy, extra_top_levels()))
    check("hiding to tray never disconnects the backend tunnel", w.controller.running and mock.state.state["running"] is True and len(requests("DELETE", "/api/v2ray", delete_before)) == 0, (w.controller.running, requests("DELETE", "/api/v2ray", delete_before)))
    w.quit_application()
    pump(0.3)
    check("explicit Quit shuts down the GUI cleanly while no window is mapped", w._quitting is True and not w.isVisible(), (w._quitting, w.isVisible()))
else:
    check("closing the GUI while a test runs starts shutdown without a traceback", w._quitting is True and not w.isVisible(), (w._quitting, w.isVisible()))
    pump(0.9)
    check("in-flight latency callback after close does not reopen the window", not w.isVisible() and not w.controller.latency_tester.busy and not extra_top_levels(), (w.isVisible(), w.controller.latency_tester.busy, extra_top_levels()))
    check("closing the GUI never disconnects or stops the backend tunnel", w.controller.running and mock.state.state["running"] is True and len(requests("DELETE", "/api/v2ray", delete_before)) == 0, (w.controller.running, mock.state.state["running"], requests("DELETE", "/api/v2ray", delete_before)))
check("no separate window is visible after shutdown", not [t for t in QApplication.topLevelWidgets() if t.isVisible()], [t for t in QApplication.topLevelWidgets() if t.isVisible()])

# ================================================================ log assertions
pump(0.15)
# The synchronous shutdown marker is written by quit_application; Qt's
# aboutToQuit/app.shutdown follows once the real event loop exits.
wait(lambda: log_path.exists() and "app.shutdown_complete" in log_path.read_text(encoding="utf-8"), 3, "shutdown log")
log_text = log_path.read_text(encoding="utf-8") if log_path.exists() else ""
check("diagnostic log records startup/creation once", log_text.count("window.created") == 1 and "app.runtime_created" in log_text, log_text[:1200])
check("diagnostic log records page navigation", log_text.count("window.navigate") >= 10)
check("diagnostic log records window show/raise and close/quit", "window.show_requested" in log_text and "window.close_requested" in log_text and "window.quit" in log_text and "app.shutdown_complete" in log_text and ("window.close_to_tray" in log_text or not close_to_tray), log_text[-1500:])
check("diagnostic log records latency queue and backend requests", "latency.enqueue" in log_text and "latency.start" in log_text and "latency.result" in log_text and "backend.request" in log_text and "backend.response" in log_text)
check("diagnostic log has no credentials, tokens, query payloads, or node addresses", all(secret not in log_text for secret in ["v2raya-demo", "whiches=", "Reykjavik", "reykjavik.example", "Authorization", "token"]), [secret for secret in ["v2raya-demo", "whiches=", "Reykjavik", "reykjavik.example", "Authorization", "token"] if secret in log_text])
check("diagnostic log shows no extra window creation", log_text.count("window.created") == 1)

failed = [r for r in results if not r[1]]
print(f"\nRESULT: {len(results) - len(failed)}/{len(results)} passed")
print("FAILURES:", [name for name, ok, _e in results if not ok])
print("Diagnostic log:", log_path)
try:
    rt.shutdown()
except Exception:
    pass
mock.stop()
sys.exit(1 if failed else 0)
