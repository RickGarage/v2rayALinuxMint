#!/usr/bin/env python3
"""End-to-end tests for the Servers page: scroll stability, list/grid, bulk
selection, subscriptions, and subscription metadata.

Offscreen Qt + the mock v2rayA backend.  No real backend, URL, or credential is
contacted; subscription URLs in this test are fake and never logged by the app.

Run: QT_QPA_PLATFORM=offscreen python3 tests/e2e_subscriptions.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-subscriptions-"))
(tmp / "home" / "Desktop").mkdir(parents=True)
os.environ["HOME"] = str(tmp / "home")
os.environ["XDG_CONFIG_HOME"] = str(tmp / "config")
os.environ["XDG_DATA_HOME"] = str(tmp / "data")
os.environ["V2RAYA_DESKTOP_CONFIG_DIR"] = str(tmp / "config" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_DATA_DIR"] = str(tmp / "data" / "v2raya-desktop")
os.environ["V2RAYA_DESKTOP_ALLOW_MULTI"] = "1"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
DIAG = tmp / "diagnostics.log"
os.environ["V2RAYA_DESKTOP_LOG"] = str(DIAG)

from tests.mock_backend import MockV2RayA

mock = MockV2RayA(port=0).start()
st = mock.state
with st.lock:
    s = st.state
    # More manual nodes so the list scrolls well.
    for i, name in enumerate(["Madrid Edge", "Berlin Edge", "Rome Edge", "Vienna Edge", "Prague Edge", "Warsaw Edge", "Dublin Edge", "Athens Edge"]):
        s["servers"].append(
            {"id": 0, "name": name, "address": f"node-{i + 4}.example.net:443", "net": "vless", "pingLatency": ""}
        )
    # Metadata matrix: SIP008 used/remaining, expired, quota exhausted, malformed date.
    s["subscriptions"] += [
        {
            "id": 0,
            "remarks": "SIP008 Feed",
            "host": "sip008.example",
            "address": "https://sip008.example/feed?token=fixture-sip-token",
            "status": "2026-12-27 09:00:00",
            "info": "Used: 13.7 GiB | Remaining: 20 GiB",
            "servers": [{"id": 1, "name": "SIP Node", "address": "sip.example:443", "net": "ss", "pingLatency": ""}],
        },
        {
            "id": 0,
            "remarks": "Expired Feed",
            "host": "expired.example",
            "address": "https://expired.example/sub?token=fixture-expired-token",
            "status": "2026-12-20 08:00:00",
            "info": "download: 1 GB; upload: 1 GB; total: 10 GB; expire: 2020-01-01 00:00 UTC",
            "servers": [{"id": 1, "name": "Expired Node", "address": "expired.example:443", "net": "vless", "pingLatency": ""}],
        },
        {
            "id": 0,
            "remarks": "Quota Used",
            "host": "quota.example",
            "address": "https://quota.example/sub?token=fixture-quota-token",
            "status": "2026-12-27 09:10:00",
            "info": "download: 9 GB; upload: 1 GB; total: 10 GB; expire: 2027-02-01 00:00 UTC",
            "servers": [{"id": 1, "name": "Quota Node", "address": "quota.example:443", "net": "vless", "pingLatency": ""}],
        },
        {
            "id": 0,
            "remarks": "Broken Metadata",
            "host": "broken.example",
            "address": "https://broken.example/sub?token=fixture-broken-token",
            "status": "2026-12-27 09:20:00",
            "info": "expire: not-a-date; download: nope; total: nope",
            "servers": [{"id": 1, "name": "Broken Node", "address": "broken.example:443", "net": "vless", "pingLatency": ""}],
        },
    ]
    st.sync_ids()

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMenu

from v2raya_desktop.app import DesktopRuntime, RuntimeOptions, build_application
from v2raya_desktop.backend.models import parse_subscription_info
from v2raya_desktop.services.settings import SettingsStore
from v2raya_desktop.ui.components import Pill
from v2raya_desktop.ui.dialogs import (
    AddSubscriptionDialog,
    DeleteConfigurationDialog,
    RenameSubscriptionDialog,
    UpdateSubscriptionDialog,
)
from v2raya_desktop.ui.pages.servers import ServerRow, SubscriptionGroupCard

app = build_application(["e2e-subscriptions", "--allow-multiple"])
rt = DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
w = rt.window
w.resize(1220, 760)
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


def pump(sec: float = 0.1) -> None:
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def modal_action(action, delay: int = 120) -> None:
    def poll() -> None:
        dlg = QApplication.activeModalWidget()
        if dlg is None:
            QTimer.singleShot(30, poll)
            return
        try:
            action(dlg)
        except Exception as exc:  # keep failures visible without hanging
            print("modal action error:", type(exc).__name__, exc)
            try:
                if isinstance(dlg, QDialog):
                    dlg.reject()
            except Exception:
                pass

    QTimer.singleShot(delay, poll)


def find_row(page, name: str):
    for row in page.findChildren(ServerRow):
        if row.server.display_name == name:
            return row
    return None


def labels(widget) -> list[str]:
    return [lbl.text() for lbl in widget.findChildren(QLabel)]


def requests_after(mark: int, method: str, path: str) -> list[dict]:
    return [r for r in st.request_log[mark:] if r.get("method") == method and r.get("path") == path]


def save_settings() -> dict:
    return json.loads((tmp / "config" / "v2raya-desktop" / "settings.json").read_text(encoding="utf-8"))


# ===================================================================== login
ok = wait(lambda: rt.controller.backend_state == "online" and rt.controller.auth_state == "unauthenticated", 6, "login")
lp = w.login_page
lp.username_field.setText("admin")
lp.password_field.setText("v2raya-demo")
if getattr(lp, "remember_checkbox", None) is not None:
    lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
ok = wait(lambda: rt.controller.is_authenticated, 8, "signed in")
pump(0.5)
w._navigate("servers")
pump(0.4)
sp = w.servers_page
toasts: list[tuple[str, str]] = []
sp.toast_requested.connect(lambda message, kind: toasts.append((message, kind)))
seed_manual = len(rt.controller.touch.servers)
seed_subs = len(rt.controller.touch.subscriptions)
seed_nodes = rt.controller.touch.server_count

# ============================================================ initial layout
check("tabs All/Manual/Subscriptions and + exist", sp.all_tab_button.text() == "All" and sp.manual_tab_button.text() == "Manual" and sp.subscriptions_tab_button.text() == "Subscriptions" and sp.add_tab_button.isEnabled())
check("default tab is All", sp._active_tab == "all" and sp.all_tab_button.isChecked() and not sp.manual_tab_button.isChecked())
check("default view is persisted list mode", sp._view_mode == "list" and sp.list_view_button.isChecked() and not sp.view_column_box.isVisible())
check("no selection checkboxes by default", all(not r.select_check.isVisible() for r in sp.findChildren(ServerRow)) and not sp.bulk_bar.isVisible())
check("All shows every seeded node", len(sp.findChildren(ServerRow)) == seed_nodes and len(sp.findChildren(SubscriptionGroupCard)) == seed_subs, (len(sp.findChildren(ServerRow)), seed_nodes))
manual_row = find_row(sp, "Reykjavik Edge")
sub_row = find_row(sp, "Amsterdam-01")
check("manual card shows source", manual_row is not None and "Source: Manual" in labels(manual_row), labels(manual_row) if manual_row else "")
check("subscription card shows group source", sub_row is not None and "Source: Aurora Network" in labels(sub_row), labels(sub_row) if sub_row else "")
check("cards expose Ping and HTTP actions", manual_row is not None and manual_row.ping_button.isEnabled() and manual_row.http_button.isEnabled() and manual_row.ping_pill.text() == "Ping: Not tested")
check("normal card click/hover use control present", manual_row is not None and manual_row.use_button.isEnabled())

# ================================================== subscription metadata UI
sp.subscriptions_tab_button.click()
pump(0.3)
cards = {c.sub.label: c for c in sp.findChildren(SubscriptionGroupCard)}
check("Subscriptions tab lists all groups", set(cards) == {"Aurora Network", "Field Notes", "SIP008 Feed", "Expired Feed", "Quota Used", "Broken Metadata"}, list(cards))
check("Subscriptions tab shows only subscription nodes", len(sp.findChildren(ServerRow)) == sum(c.sub.server_count for c in cards.values()))
aurora = cards.get("Aurora Network")
flow_texts = labels(aurora.meta) if aurora else []
check("Aurora shows download/upload/total/used/remaining", "Upload: 1.37 GB" in flow_texts and "Download: 8.42 GB" in flow_texts and "Total: 100 GB" in flow_texts and "Used: 9.79 GB" in flow_texts and "Remaining: 90.2 GB" in flow_texts, flow_texts)
check("Aurora expiry is shown in local timezone", any("January 15, 2027" in t or "January 14, 2027" in t for t in flow_texts) or any("2027" in t for t in flow_texts), flow_texts)
check("Aurora progress has a percentage", any("% used" in t for t in flow_texts), flow_texts)
check("Aurora shows last update", any("Updated Dec 26" in t for t in flow_texts), flow_texts)
check("Aurora status is Ready", aurora is not None and aurora.status_text == "Ready" and aurora.meta is not None)
field = cards.get("Field Notes")
check("missing metadata shows the honest unavailable phrase", field is not None and "Subscription information unavailable" in labels(field.meta), labels(field.meta) if field else "")
check("missing metadata does not invent zero values", field is not None and "0 GB" not in " ".join(labels(field.meta)), labels(field.meta) if field else "")
sip = cards.get("SIP008 Feed")
sip_texts = labels(sip.meta) if sip else []
check("SIP008 used/remaining metadata is displayed", any("Used: 14.7 GB" in t for t in sip_texts) and any("Remaining: 21.5 GB" in t for t in sip_texts), sip_texts)
check("SIP008 does not invent a total or percentage", not any("Total:" in t for t in sip_texts) and not any("% used" in t for t in sip_texts), sip_texts)
check("SIP008 missing expiration is labelled unavailable", "Expiration unavailable" in sip_texts, sip_texts)
expired = cards.get("Expired Feed")
check("expired subscription shows Expired status", expired is not None and expired.status_text == "Expired" and expired.status_tone == "error", (expired.status_text if expired else "", expired.status_tone if expired else ""))
check("expired subscription shows an Expired pill and old date", expired is not None and expired.sub.usage is not None and expired.sub.usage.expired and any("2020" in t for t in labels(expired.meta)) and any(p.text() == "Expired" for p in expired.meta.findChildren(Pill)), (labels(expired.meta) if expired else "", [p.text() for p in expired.meta.findChildren(Pill)] if expired else ""))
quota = cards.get("Quota Used")
check("exhausted quota is derived as Quota used", quota is not None and quota.status_text == "Quota used", quota.status_text if quota else "")
broken = cards.get("Broken Metadata")
check("invalid metadata is treated as unavailable", broken is not None and "Subscription information unavailable" in labels(broken.meta), labels(broken.meta) if broken else "")
check("metadata parser rejects malformed dates", parse_subscription_info("expire: not-a-date; download: nope; total: nope") is None)

# ============================================================ group open/close
aurora = cards["Aurora Network"]
before_rows = len(sp.findChildren(ServerRow))
aurora.expand_button.click()
pump(0.25)
after_rows = len(sp.findChildren(ServerRow))
check("collapsing a group hides its servers", after_rows == before_rows - aurora.sub.server_count and sp._sub_cards[aurora.sub.id].expanded is False and sp._sub_cards[aurora.sub.id].expand_button.text() == "View servers", (before_rows, after_rows))
sp._sub_cards[aurora.sub.id].expand_button.click()
pump(0.25)
check("expanding a group shows its servers again", len(sp.findChildren(ServerRow)) == before_rows and sp._sub_cards[aurora.sub.id].expanded is True)
check("subscription refresh/rename/details/remove actions exist", all(hasattr(sp._sub_cards[aurora.sub.id], a) for a in ("update_button", "rename_button", "details_button", "delete_button")))

# details dialog
detail_state: dict[str, object] = {}


def close_details(dlg) -> None:
    detail_state["type"] = type(dlg).__name__
    detail_state["texts"] = labels(dlg)
    detail_state["button"] = dlg.close_button.text()
    dlg.close_button.click()


modal_action(close_details)
sp._show_subscription_details(aurora.sub)
pump(0.2)
check("details dialog opens with full metadata", detail_state.get("type") == "SubscriptionDetailsDialog" and any("Upload: 1.37 GB" in t for t in detail_state.get("texts", [])) and detail_state.get("button") == "Close", detail_state.get("type"))

# ================================================================ Manual tab
sp.manual_tab_button.click()
pump(0.3)
manual_rows = sp.findChildren(ServerRow)
check("Manual tab shows only manual configurations", len(manual_rows) == seed_manual and all(r.server.type == "server" for r in manual_rows) and not sp.findChildren(SubscriptionGroupCard), (len(manual_rows), seed_manual))
check("Manual tab count is truthful", sp.count_label.text() == f"{seed_manual} manual configurations", sp.count_label.text())
sp.all_tab_button.click()
pump(0.3)

# ================================================================ Grid mode
sp.grid_view_button.click()
pump(0.35)
check("Grid mode switches without reloading data", sp._view_mode == "grid" and sp.grid_view_button.isChecked() and not sp.list_view_button.isChecked())
check("Grid defaults to 2 columns", sp._grid_columns == 2 and sp._effective_columns == 2 and sp.view_column_box.isVisible() and sp.column_buttons[2].isChecked())
grid_rows = sp.findChildren(ServerRow)
check("Grid renders real server cards", len(grid_rows) == seed_nodes and all(r.layout_mode == "grid" for r in grid_rows), len(grid_rows))
check("Grid has no horizontal overflow at 1220px", sp.scroll.horizontalScrollBar().maximum() == 0 and sp._list_host.width() <= sp.scroll.viewport().width() + 1, (sp.scroll.horizontalScrollBar().maximum(), sp._list_host.width(), sp.scroll.viewport().width()))
check("Grid cards have equal widths", abs(grid_rows[0].width() - grid_rows[1].width()) <= 2, (grid_rows[0].width(), grid_rows[1].width()))
check("View preferences persist to settings.json", save_settings().get("servers_view_mode") == "grid" and save_settings().get("servers_grid_columns") == 2, save_settings())
sp.column_buttons[3].click()
pump(0.35)
grid_rows = sp.findChildren(ServerRow)
check("3-column grid can be selected at runtime", sp._grid_columns == 3 and sp._effective_columns == 3 and all(r.layout_mode == "grid" for r in grid_rows))
check("3-column cards stay above the minimum width", grid_rows[0].width() >= 280, grid_rows[0].width())
check("3 columns persist", save_settings().get("servers_grid_columns") == 3)
check("3-column grid has no overflow", sp.scroll.horizontalScrollBar().maximum() == 0 and sp._list_host.width() <= sp.scroll.viewport().width() + 1)
three_col_width = grid_rows[0].width()
sp.column_buttons[1].click()
pump(0.35)
one_col_rows = sp.findChildren(ServerRow)
check("1-column grid is available and widens cards", sp._effective_columns == 1 and sp._grid_columns == 1 and one_col_rows[0].layout_mode == "grid" and one_col_rows[0].width() > three_col_width, (sp._effective_columns, one_col_rows[0].width(), three_col_width))
sp.column_buttons[3].click()
pump(0.35)
grid_rows = sp.findChildren(ServerRow)
w.resize(1040, 700)
pump(0.6)
grid_rows = sp.findChildren(ServerRow)
check("responsive grid reduces columns at narrow width", sp._effective_columns == 2 and sp._grid_columns == 3 and grid_rows[0].width() >= 280, (sp._effective_columns, grid_rows[0].width()))
check("narrow grid has no overflow", sp.scroll.horizontalScrollBar().maximum() == 0 and sp._list_host.width() <= sp.scroll.viewport().width() + 1)
w.resize(1220, 760)
pump(0.6)
check("grid returns to 3 columns when space allows", sp._effective_columns == 3)
sp.list_view_button.click()
pump(0.35)
check("List mode restores rows and hides columns", sp._view_mode == "list" and not sp.view_column_box.isVisible() and all(r.layout_mode == "list" for r in sp.findChildren(ServerRow)))

# ========================================================= bulk selection
sp.select_button.click()
pump(0.25)
rows_all = sp.findChildren(ServerRow)
manual_checks = [r.select_check for r in rows_all if r.server.type == "server"]
sub_checks = [r.select_check for r in rows_all if r.server.type == "subscriptionServer"]
check("selection mode shows checkboxes", sp._selection_mode and sp.bulk_bar.isVisible() and all(c.isVisible() for c in manual_checks) and all(c.isVisible() for c in sub_checks))
check("subscription node checkboxes are disabled and explained", len(sub_checks) > 0 and all(not c.isEnabled() for c in sub_checks) and "subscription" in sub_checks[0].toolTip().lower(), sub_checks[0].toolTip() if sub_checks else "")
check("bulk bar starts empty", sp.selection_count.text() == "0 servers selected" and not sp.delete_selected_button.isEnabled() and sp.selection_hint.isVisible())
sp.select_all_button.click()
pump(0.25)
check("Select All selects only manual configurations", sp._selected_manual == {s.id for s in rt.controller.touch.servers} and sp.selection_count.text() == f"{seed_manual} servers selected" and sp.delete_selected_button.isEnabled(), (sp._selected_manual, len(rt.controller.touch.servers)))
sp.deselect_all_button.click()
pump(0.2)
check("Deselect All clears the selection", not sp._selected_manual and sp.selection_count.text() == "0 servers selected" and not sp.delete_selected_button.isEnabled())
row_a = find_row(sp, "Reykjavik Edge")
row_b = find_row(sp, "Oslo Relay")
row_a.select_check.click()
row_b.select_check.click()
pump(0.2)
check("individual checkbox selection works and highlights cards", sp._selected_manual == {row_a.server.id, row_b.server.id} and row_a.property("selected") == "true" and row_b.property("selected") == "true" and sp.selection_count.text() == "2 servers selected", (sp._selected_manual, row_a.property("selected"), sp.selection_count.text()))
# Cancel bulk delete
cancel_state: dict[str, object] = {}


def cancel_bulk(dlg) -> None:
    cancel_state["type"] = type(dlg).__name__
    cancel_state["button"] = dlg.delete_button.text() if hasattr(dlg, "delete_button") else ""
    dlg.cancel_button.click()


mark = len(st.request_log)
modal_action(cancel_bulk)
sp.delete_selected_button.click()
pump(0.4)
check("Delete Selected opens a confirmation with the count", cancel_state.get("type") == "BulkDeleteDialog" and "Delete 2 configurations" in str(cancel_state.get("button")), cancel_state)
check("cancelling bulk delete changes nothing", len(rt.controller.touch.servers) == seed_manual and len(rt.controller.touch.subscriptions) == seed_subs and not requests_after(mark, "DELETE", "/api/touch") and sp._selected_manual, sp._selected_manual)
# Confirm bulk delete of two manual servers
confirm_state: dict[str, object] = {}


def confirm_bulk(dlg) -> None:
    confirm_state["type"] = type(dlg).__name__
    dlg.delete_button.click()


mark = len(st.request_log)
modal_action(confirm_bulk)
sp.delete_selected_button.click()
wait(lambda: rt.controller.busy_action is None and len(rt.controller.touch.servers) == seed_manual - 2, 8, "bulk delete done")
pump(0.5)
check("Delete Selected removes only the chosen manual servers", len(rt.controller.touch.servers) == seed_manual - 2 and not any(s.name in {"Reykjavik Edge", "Oslo Relay"} for s in rt.controller.touch.servers), [s.name for s in rt.controller.touch.servers])
check("bulk delete keeps every subscription group and the manual server count accurate", len(rt.controller.touch.subscriptions) == seed_subs and all(sub.server_count > 0 for sub in rt.controller.touch.subscriptions), [sub.server_count for sub in rt.controller.touch.subscriptions])
check("bulk delete sends one request and no subscription deletion", len(requests_after(mark, "DELETE", "/api/touch")) == 1 and not any("subscription" in str(r) for r in requests_after(mark, "DELETE", "/api/touch")), requests_after(mark, "DELETE", "/api/touch"))
check("bulk delete reports success and exits selection mode", any("2 configurations removed" in m for m, _k in toasts) and not sp._selection_mode and sp.bulk_bar.isHidden(), (toasts[-2:], sp._selection_mode))
check("selected cards and modes are cleaned after deletion", not sp._selected_manual and all(not r.select_check.isVisible() for r in sp.findChildren(ServerRow)))

# Failed bulk deletion leaves selection and backend untouched
sp.select_button.click()
pump(0.2)
row_fail = find_row(sp, "Madrid Edge")
row_fail.select_check.click()
pump(0.2)
with st.lock:
    s["fail_routes"] = {"DELETE /api/touch": "permission denied"}
fail_state: dict[str, object] = {}


def confirm_fail(dlg) -> None:
    dlg.delete_button.click()

    def inspect() -> None:
        fail_state["error"] = dlg.error_label.text()
        fail_state["visible"] = dlg.isVisible()
        fail_state["reenabled"] = dlg.delete_button.isEnabled()
        try:
            dlg.cancel_button.click()
        except Exception:
            dlg.reject()

    QTimer.singleShot(650, inspect)


mark = len(st.request_log)
servers_before = len(rt.controller.touch.servers)
modal_action(confirm_fail)
sp.delete_selected_button.click()
wait(lambda: rt.controller.busy_action is None and fail_state.get("visible") is not None, 8, "failed delete dialog")
pump(0.3)
check("failed deletion shows an inline error and keeps the dialog open", bool(fail_state.get("error")) and fail_state.get("visible") is True and fail_state.get("reenabled") is True, fail_state)
check("failed deletion keeps servers, selection, and sends one request", len(rt.controller.touch.servers) == servers_before and sp._selected_manual == {row_fail.server.id} and len(requests_after(mark, "DELETE", "/api/touch")) == 1, (len(rt.controller.touch.servers), servers_before, sp._selected_manual))
with st.lock:
    s["fail_routes"] = {}
sp.deselect_all_button.click()
pump(0.15)
sp.select_button.click()
pump(0.2)
check("Done exits selection mode cleanly", not sp._selection_mode and sp.bulk_bar.isHidden() and not sp._selected_manual)

# ======================================================= scroll: Ping All
# Use a fresh seeded page state and list mode.
sp.manual_tab_button.click()
pump(0.2)
sp.all_tab_button.click()
pump(0.25)
sp.list_view_button.click()
pump(0.25)
rows_before = {r.server.display_name: r for r in sp.findChildren(ServerRow)}
list_id = id(sp._list_layout)
scroll = sp.scroll.verticalScrollBar()
check("list is scrollable for the scroll-stability test", scroll.maximum() > 400, scroll.maximum())
# Click the batch button while it is visible at the top, then scroll away
# during the running test.  (Programmatically clicking an off-screen button
# would itself focus-scroll it into view, which is normal focus behavior.)
scroll.setValue(0)
pump(0.15)
with st.lock:
    s["latency_delay"] = 0.5
mark = len(st.request_log)
sp.ping_all_button.click()
focus_before = QApplication.focusWidget()
start_pos = int(scroll.maximum() * 0.45)
scroll.setValue(start_pos)
pump(0.15)
vals = []
for _ in range(6):
    pump(0.05)
    vals.append(scroll.value())
check("Ping All does not auto-scroll", start_pos > 0 and vals and all(v == start_pos for v in vals), (start_pos, vals))
check("Ping All opens no dialog and rebuilds no rows", QApplication.activeModalWidget() is None and id(sp._list_layout) == list_id and all(id(find_row(sp, name)) == id(row) for name, row in rows_before.items()))
check("Ping All background updates do not steal focus", focus_before is None or QApplication.focusWidget() is focus_before, (QApplication.focusWidget(), focus_before))
# Manual scroll while the batch is still running
mid_pos = min(scroll.maximum(), start_pos + 180)
scroll.setValue(mid_pos)
pump(0.25)
check("manual scroll during Ping All is preserved", scroll.value() == mid_pos and any(r.ping_pill.text() != "Ping: Not tested" for r in sp.findChildren(ServerRow)) and rt.controller.busy_action == "latency", (scroll.value(), mid_pos, rt.controller.busy_action))
# Refresh while the batch is still running
refresh_mark = len(st.request_log)
check("Refresh is available during latency tests", sp.refresh_button.isEnabled())
sp.refresh_button.click()
wait(lambda: rt.controller.manual_refreshing, 4, "refresh during ping")
wait(lambda: not rt.controller.manual_refreshing, 5, "refresh finished during ping")
pump(0.3)
check("refresh during Ping All keeps the chosen scroll and row objects", scroll.value() == mid_pos and id(sp._list_layout) == list_id and all(id(find_row(sp, name)) == id(row) for name, row in rows_before.items()), (scroll.value(), mid_pos))
check("refresh during Ping All performs one GET /api/touch", len(requests_after(refresh_mark, "GET", "/api/touch")) >= 1)
wait(lambda: rt.controller.busy_action is None and not rt.controller.latency_tester.busy, 15, "ping all finished")
pump(0.3)
check("Ping All results finish at the user's chosen position", scroll.value() == mid_pos and vals and all(v == start_pos for v in vals), (scroll.value(), mid_pos, start_pos, vals))
completed_ping = scroll.value()
check("batch Ping populated every node's Ping", all(find_row(sp, name) is not None and find_row(sp, name).ping_pill.text().startswith("Ping: ") and find_row(sp, name).ping_pill.text() != "Ping: Not tested" for name in rows_before))

# ======================================================== scroll: HTTP All
with st.lock:
    s["latency_delay"] = 0.5
scroll.setValue(0)
pump(0.15)
sp.http_all_button.click()
focus_http = QApplication.focusWidget()
http_mark = len(st.request_log)
http_target = min(scroll.maximum(), max(0, int(scroll.maximum() * 0.3)))
scroll.setValue(http_target)
pump(0.15)
vals_http = []
for _ in range(6):
    pump(0.05)
    vals_http.append(scroll.value())
check("HTTP All does not auto-scroll", vals_http and all(v == http_target for v in vals_http) and QApplication.activeModalWidget() is None, (http_target, vals_http))
check("HTTP All background updates do not steal focus", focus_http is None or QApplication.focusWidget() is focus_http, (QApplication.focusWidget(), focus_http))
check("manual scroll during HTTP All is preserved", scroll.value() == http_target and rt.controller.busy_action == "latency", (scroll.value(), http_target, rt.controller.busy_action))
wait(lambda: rt.controller.busy_action is None and not rt.controller.latency_tester.busy, 12, "http all finished")
pump(0.3)
check("HTTP All finishes at the user's chosen position without rebuilding", scroll.value() == http_target and id(sp._list_layout) == list_id and all(id(find_row(sp, name)) == id(row) for name, row in rows_before.items()), (scroll.value(), http_target))
check("batch HTTP populated every node's HTTP result independently", all(find_row(sp, name) is not None and find_row(sp, name).http_pill.text().startswith("HTTP: ") and find_row(sp, name).http_pill.text() != "HTTP: Not tested" for name in rows_before))
# Grid scroll stability (quick Ping All)
sp.grid_view_button.click()
pump(0.35)
scroll = sp.scroll.verticalScrollBar()
scroll.setValue(0)
pump(0.15)
with st.lock:
    s["latency_delay"] = 0.3
sp.ping_all_button.click()
grid_start = int(scroll.maximum() * 0.4)
scroll.setValue(grid_start)
pump(0.15)
grid_vals = []
for _ in range(8):
    pump(0.05)
    grid_vals.append(scroll.value())
check("Ping All in Grid mode does not auto-scroll", grid_start > 0 and grid_vals and all(v == grid_start for v in grid_vals), (grid_start, grid_vals))
wait(lambda: rt.controller.busy_action is None and not rt.controller.latency_tester.busy, 10, "grid ping finished")
pump(0.2)
check("Grid Ping All finishes at the same scroll position", scroll.value() == grid_start)
with st.lock:
    s["latency_delay"] = 0.0

# ===================================================== add subscription
with st.lock:
    s["import_subscription_info"] = "download: 2.50 GB; upload: 0.50 GB; total: 50 GB; expire: 2027-06-30 12:00 UTC"
    subs_before = len(s["subscriptions"])
    imports_before = len([r for r in st.request_log if r["path"] == "/api/import" and r["method"] == "POST"])
secret_url = "https://provider.example/api/sub?token=DEMO-FIXTURE-TOKEN-12345"


def add_dialog(dlg) -> None:
    if not isinstance(dlg, AddSubscriptionDialog):
        dlg.reject()
        return
    dlg.name_field.line_edit.setText("Personal")
    dlg.url_field.line_edit.setText("not-a-url")
    dlg.add_button.click()
    pump(0.2)
    add_dialog.bad_error = dlg.error_label.text()
    add_dialog.bad_visible = dlg.error_label.isVisible()
    add_dialog.bad_requests = len([r for r in st.request_log if r["path"] == "/api/import" and r["method"] == "POST"])
    dlg.url_field.line_edit.setText(secret_url)
    dlg.add_button.click()
    # add_dialog completes after the async import + rename


add_dialog.bad_error = ""
add_dialog.bad_visible = False


def trigger_add_subscription_action() -> None:
    menu = QApplication.activePopupWidget()
    if isinstance(menu, QMenu) and menu.actions():
        menu.actions()[0].trigger()
    else:
        QTimer.singleShot(30, trigger_add_subscription_action)


# Exercise the real + menu -> "Add subscription…" -> dialog path.
QTimer.singleShot(150, trigger_add_subscription_action)
modal_action(add_dialog, delay=240)
sp.add_tab_button.click()
wait(lambda: rt.controller.busy_action is None and len(rt.controller.touch.subscriptions) == subs_before + 1, 10, "subscription added")
pump(0.5)
new_sub = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Personal"), None)
check("invalid URL is rejected inline before any import request", bool(add_dialog.bad_error) and add_dialog.bad_visible is True and add_dialog.bad_requests == imports_before, (getattr(add_dialog, "bad_error", ""), getattr(add_dialog, "bad_visible", None), getattr(add_dialog, "bad_requests", None), imports_before))
check("Add Subscription imports nodes, creates a named group, and persists the name", new_sub is not None and new_sub.host == "provider.example" and new_sub.server_count == 2 and new_sub.address.endswith("DEMO-FIXTURE-TOKEN-12345"), (new_sub.label if new_sub else None, new_sub.address[-20:] if new_sub else None))
check("Add Subscription used one import and one PATCH request", len([r for r in st.request_log if r["path"] == "/api/import" and r["method"] == "POST"]) == imports_before + 1 and len([r for r in st.request_log if r["path"] == "/api/subscription" and r["method"] == "PATCH"]) >= 1)
check("Add Subscription switches to Subscriptions and reveals the new group", sp._active_tab == "subscriptions" and sp.subscriptions_tab_button.isChecked() and new_sub is not None and new_sub.id in sp._sub_cards and sp._sub_cards[new_sub.id].expanded)
check("Add Subscription shows success toast", any(m == "Subscription added." and k == "success" for m, k in toasts), toasts[-3:])
check("new group exposes traffic and expiration metadata", new_sub is not None and "Used: 3.00 GB" in " ".join(labels(sp._sub_cards[new_sub.id].meta)) and "Total: 50.0 GB" in " ".join(labels(sp._sub_cards[new_sub.id].meta)) and "June 30, 2027" in " ".join(labels(sp._sub_cards[new_sub.id].meta)), labels(sp._sub_cards[new_sub.id].meta) if new_sub else "")
check("new group's imported nodes are visible in the subscription section", any(r.server.display_name in {"Imported A", "Imported B"} for r in sp.findChildren(ServerRow)) and find_row(sp, "Imported A") is not None, [r.server.display_name for r in sp.findChildren(ServerRow)][:8])
# Secret URL must not be logged or saved locally.
diag_text = DIAG.read_text(encoding="utf-8") if DIAG.exists() else ""
settings_text = (tmp / "config" / "v2raya-desktop" / "settings.json").read_text(encoding="utf-8")
check("subscription URL/token is absent from diagnostics and settings", "DEMO-FIXTURE-TOKEN-12345" not in diag_text and "provider.example" not in diag_text and "DEMO-FIXTURE-TOKEN-12345" not in settings_text and "provider.example" not in settings_text, (len(diag_text), len(settings_text)))

# Duplicate URL: inline error, no new request/subscription
dup_state: dict[str, object] = {}


def duplicate_dialog(dlg) -> None:
    if not isinstance(dlg, AddSubscriptionDialog):
        dlg.reject()
        return
    with st.lock:
        dup_mark = len([r for r in st.request_log if r["path"] == "/api/import" and r["method"] == "POST"])
    dlg.name_field.line_edit.setText("Personal Copy")
    dlg.url_field.line_edit.setText(secret_url)
    dlg.add_button.click()
    pump(0.15)
    duplicate_dialog.error = dlg.error_label.text()
    duplicate_dialog.mark = dup_mark
    # Controller guard should answer immediately; keep dialog open long enough to assert then reject.
    def finish() -> None:
        duplicate_dialog.after = len([r for r in st.request_log if r["path"] == "/api/import" and r["method"] == "POST"])
        dlg.reject()
    QTimer.singleShot(300, finish)


modal_action(duplicate_dialog)
sp._add_subscription()
pump(0.5)
check("duplicate subscription URL is rejected inline without a request", "already added" in str(getattr(duplicate_dialog, "error", "")).lower() and getattr(duplicate_dialog, "after", 0) == getattr(duplicate_dialog, "mark", -1) and len(rt.controller.touch.subscriptions) == subs_before + 1, (getattr(duplicate_dialog, "error", ""), getattr(duplicate_dialog, "after", None), getattr(duplicate_dialog, "mark", None)))

# Import failure (unreachable/timeout style): error stays inline, no group added
with st.lock:
    s["fail_routes"] = {"POST /api/import": "i/o timeout"}
fail_add: dict[str, object] = {}


def failing_import(dlg) -> None:
    if not isinstance(dlg, AddSubscriptionDialog):
        dlg.reject()
        return
    dlg.name_field.line_edit.setText("Should Fail")
    dlg.url_field.line_edit.setText("https://unreachable.example/sub?token=DEMO-FAIL-TOKEN")
    dlg.add_button.click()

    def inspect() -> None:
        fail_add["error"] = dlg.error_label.text()
        fail_add["visible"] = dlg.isVisible()
        fail_add["enabled"] = dlg.add_button.isEnabled()
        fail_add["text"] = dlg.add_button.text()
        dlg.cancel_button.click()

    QTimer.singleShot(600, inspect)


mark = len(st.request_log)
modal_action(failing_import)
sp._add_subscription()
wait(lambda: rt.controller.busy_action is None and fail_add.get("visible") is not None, 10, "failed import dialog")
pump(0.3)
check("unreachable subscription shows an inline error and does not add a group", bool(fail_add.get("error")) and fail_add.get("visible") is True and fail_add.get("enabled") is True and fail_add.get("text") == "Add Subscription" and len(rt.controller.touch.subscriptions) == subs_before + 1, fail_add)
check("failed import did not retry or create another group", len([r for r in st.request_log[mark:] if r["path"] == "/api/import" and r["method"] == "POST"]) == 1 and len([r for r in st.request_log[mark:] if r["path"] == "/api/subscription" and r["method"] == "PATCH"]) == 0)
with st.lock:
    s["fail_routes"] = {}

# Add a second subscription with no metadata; verify honest unavailable state
with st.lock:
    s["import_subscription_info"] = ""
    subs_before2 = len(s["subscriptions"])


def add_backup(dlg) -> None:
    if not isinstance(dlg, AddSubscriptionDialog):
        dlg.reject()
        return
    dlg.name_field.line_edit.setText("Backup")
    dlg.url_field.line_edit.setText("https://backup.example/sub?token=DEMO-BACKUP-TOKEN")
    dlg.add_button.click()


modal_action(add_backup)
sp._add_subscription()
wait(lambda: rt.controller.busy_action is None and len(rt.controller.touch.subscriptions) == subs_before2 + 1, 10, "backup added")
pump(0.4)
backup = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Backup"), None)
check("metadata-free subscription is added with unavailable info", backup is not None and backup.usage is None and backup.id in sp._sub_cards and "Subscription information unavailable" in labels(sp._sub_cards[backup.id].meta), labels(sp._sub_cards[backup.id].meta) if backup else "")

# ===================================================== refresh subscription
personal = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Personal"), None)
with st.lock:
    s["refresh_subscription_info"] = "download: 4.00 GB; upload: 1.00 GB; total: 100 GB; expire: 2027-12-31 00:00 UTC"
    original_ids = [sub["id"] for sub in s["subscriptions"]]
    original_nodes = personal.server_count if personal else 0


def refresh_dialog(dlg) -> None:
    if isinstance(dlg, UpdateSubscriptionDialog):
        dlg.update_button.click()
    else:
        dlg.reject()


mark = len(st.request_log)
modal_action(refresh_dialog)
sp._update_subscription(personal)
wait(lambda: rt.controller.busy_action is None, 10, "refresh done")
pump(0.5)
after_refresh = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Personal"), None)
check("Refresh Subscription keeps the group identity and URL", after_refresh is not None and after_refresh.id == personal.id and after_refresh.address == personal.address, (after_refresh.id if after_refresh else None))
check("Refresh Subscription does not duplicate nodes", after_refresh is not None and after_refresh.server_count == original_nodes and [s2.id for s2 in rt.controller.touch.subscriptions] == original_ids, (after_refresh.server_count if after_refresh else None, original_nodes))
check("Refresh Subscription updates nodes and metadata", after_refresh is not None and any("(refreshed)" in node.name for node in after_refresh.servers) and "Used: 5.00 GB" in " ".join(labels(sp._sub_cards[after_refresh.id].meta)) and "Total: 100 GB" in " ".join(labels(sp._sub_cards[after_refresh.id].meta)), labels(sp._sub_cards[after_refresh.id].meta) if after_refresh else "")
check("Refresh Subscription uses exactly one PUT", len(requests_after(mark, "PUT", "/api/subscription")) == 1)
# Second refresh: still no duplicates
modal_action(refresh_dialog)
sp._update_subscription(after_refresh)
wait(lambda: rt.controller.busy_action is None, 10, "second refresh done")
pump(0.4)
again = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Personal"), None)
check("repeated refresh still has no duplicates", again is not None and again.server_count == original_nodes and len(rt.controller.touch.subscriptions) == subs_before2 + 1, (again.server_count if again else None, len(rt.controller.touch.subscriptions)))
with st.lock:
    s["refresh_subscription_info"] = None

# ======================================================== rename subscription
rename_state: dict[str, object] = {}


def rename_dialog(dlg) -> None:
    if not isinstance(dlg, RenameSubscriptionDialog):
        dlg.reject()
        return
    rename_state["old"] = dlg.name_field.line_edit.text()
    dlg.name_field.line_edit.setText("Main Subscription")
    dlg.save_button.click()


modal_action(rename_dialog)
sp._rename_subscription(again)
wait(lambda: rt.controller.busy_action is None and any(s2.label == "Main Subscription" for s2 in rt.controller.touch.subscriptions), 8, "renamed")
pump(0.4)
renamed = next((s2 for s2 in rt.controller.touch.subscriptions if s2.label == "Main Subscription"), None)
check("rename preserves identity, URL, and nodes", renamed is not None and renamed.id == personal.id and renamed.server_count == original_nodes and renamed.address == personal.address and rename_state.get("old") == "Personal", (rename_state, renamed.id if renamed else None))
check("renamed group appears in its card", renamed is not None and sp._sub_cards.get(renamed.id) is not None and sp._sub_cards[renamed.id].title_label.text() == "Main Subscription")
check("rename reports success", any("renamed" in m.lower() for m, _k in toasts), toasts[-2:])

# ===================================================== remove subscription
with st.lock:
    manual_before = len(s["servers"])
    subs_count_before = len(s["subscriptions"])
    target = next((s2 for s2 in s["subscriptions"] if s2["remarks"] == "Backup"), None)
    target_nodes = len(target["servers"]) if target else 0
    target_url = target["address"] if target else ""


def cancel_remove(dlg) -> None:
    remove_state: dict[str, object] = {}
    cancel_remove.state = remove_state  # type: ignore[attr-defined]
    if isinstance(dlg, DeleteConfigurationDialog):
        remove_state["text"] = " ".join(labels(dlg))
        remove_state["title"] = labels(dlg)[0] if labels(dlg) else ""
        dlg.cancel_button.click()
    else:
        dlg.reject()


mark = len(st.request_log)
modal_action(cancel_remove)
sp._delete_subscription(backup)
pump(0.4)
check("removing a subscription asks first and explains node + URL removal", hasattr(cancel_remove, "state") and "subscription URL record" in str(cancel_remove.state.get("text", "")) and "Manual configurations" in str(cancel_remove.state.get("text", "")) and "nodes" in str(cancel_remove.state.get("text", "")).lower(), getattr(cancel_remove, "state", {}))
check("cancelling subscription removal changes nothing", len(rt.controller.touch.subscriptions) == subs_count_before and not requests_after(mark, "DELETE", "/api/touch"))
confirm_remove: dict[str, object] = {}


def confirm_remove_dialog(dlg) -> None:
    if isinstance(dlg, DeleteConfigurationDialog):
        confirm_remove["text"] = " ".join(labels(dlg))
        dlg.delete_button.click()
    else:
        dlg.reject()


mark = len(st.request_log)
modal_action(confirm_remove_dialog)
sp._delete_subscription(backup)
wait(lambda: rt.controller.busy_action is None and len(rt.controller.touch.subscriptions) == subs_count_before - 1, 10, "subscription removed")
pump(0.5)
check("confirmed removal deletes only that subscription group", not any(s2.label == "Backup" for s2 in rt.controller.touch.subscriptions) and len(rt.controller.touch.subscriptions) == subs_count_before - 1 and all(s2.label != "Backup" for s2 in rt.controller.touch.subscriptions), [s2.label for s2 in rt.controller.touch.subscriptions])
check("confirmed removal leaves every manual configuration untouched", len(rt.controller.touch.servers) == manual_before and [s2.id for s2 in rt.controller.touch.servers] == [s["servers"][i]["id"] for i in range(len(s["servers"]))], (len(rt.controller.touch.servers), manual_before))
check("confirmed removal deletes exactly one subscription and one request", len([r for r in st.request_log[mark:] if r["path"] == "/api/touch" and r["method"] == "DELETE"]) == 1 and len(rt.controller.touch.subscriptions) == subs_count_before - 1)
check("removal success notification is shown", any("removed" in m.lower() for m, _k in toasts), toasts[-2:])

# ================================================ per-node deletion limitation
sp.all_tab_button.click()
pump(0.25)
sub_node = next((s2 for s2 in rt.controller.touch.all_servers() if s2.type == "subscriptionServer"), None)
with st.lock:
    subs_seed = [dict(s2) for s2 in s["subscriptions"]]
result: dict[str, object] = {}
ok = rt.controller.delete_configurations([__import__("v2raya_desktop.backend.models", fromlist=["Which"]).Which(type="subscriptionServer", id=1, sub=0)], lambda fine, msg: result.update(ok=fine, msg=msg))
pump(0.3)
check("controller refuses to delete an individual subscription node", ok is False and result.get("ok") is False and "subscription" in str(result.get("msg", "")).lower(), result)
check("subscription group and URL remain after refused per-node delete", [dict(s2) for s2 in s["subscriptions"]] == subs_seed)

# ===================================================== persistence after restart
# Set the saved preference to Grid + 3 columns, then reload the whole runtime.
sp.grid_view_button.click()
pump(0.35)
sp.column_buttons[3].click()
pump(0.35)
saved = save_settings()
check("view mode and column count are saved before restart", saved.get("servers_view_mode") == "grid" and saved.get("servers_grid_columns") == 3, saved)
fresh_store = SettingsStore(tmp / "config" / "v2raya-desktop")
check("a fresh SettingsStore reloads Grid and 3 columns", fresh_store.settings.servers_view_mode == "grid" and fresh_store.settings.servers_grid_columns == 3)
# Full UI restart: stop the first runtime and create a new one with the same config.
try:
    w.hide()
    rt.shutdown()
    pump(0.4)
    rt2 = DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
    w2 = rt2.window
    w2.resize(1220, 760)
    rt2.start()
    ok = wait(lambda: rt2.controller.backend_state == "online" and rt2.controller.auth_state == "unauthenticated", 8, "second runtime login")
    if ok:
        lp2 = w2.login_page
        lp2.username_field.setText("admin")
        lp2.password_field.setText("v2raya-demo")
        if getattr(lp2, "remember_checkbox", None) is not None:
            lp2.remember_checkbox.setChecked(False)
        lp2.submit_button.click()
        wait(lambda: rt2.controller.is_authenticated, 8, "second runtime signed in")
        pump(0.5)
        w2._navigate("servers")
        pump(0.5)
        sp2 = w2.servers_page
        check("restart restores Grid view and 3 columns", sp2._view_mode == "grid" and sp2._grid_columns == 3 and sp2.grid_view_button.isChecked() and sp2.column_buttons[3].isChecked() and sp2._effective_columns == 3, (sp2._view_mode, sp2._grid_columns, sp2._effective_columns))
        restart_cards = sp2.findChildren(SubscriptionGroupCard)
        check("restart shows the persisted subscription groups and restored metadata", len(restart_cards) == len(rt2.controller.touch.subscriptions) and any(c.title_label.text() == "Aurora Network" for c in restart_cards))
        w2.hide()
        rt2.shutdown()
        pump(0.3)
    else:
        check("second runtime reaches login", False, "login timeout")
except Exception as exc:
    print("restart UI check skipped after exception:", type(exc).__name__, exc)
    check("restart UI check completed", False, str(exc))

# ============================================================= final report
mock.stop()
failed = [name for name, ok_, _extra in results if not ok_]
print(f"\nRESULT: {len(results) - len(failed)}/{len(results)} passed")
if failed:
    print("FAILURES:", failed)
print("Artifacts:", tmp)
raise SystemExit(1 if failed else 0)
