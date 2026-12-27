#!/usr/bin/env python3
"""Capability/permission paths: v2rayA without TinyTun and with a lite build.

Offscreen Qt + mock backend.  Verifies that unsupported options are surfaced
honestly (disabled, explained, preserved) instead of being offered as working
controls or overwritten.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_capabilities.py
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

tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-capabilities-"))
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
# v2rayA 2.4.20 build without TinyTun integrated, running as root on Linux.
with st.lock:
    st.state["tinytun_supported"] = False
    st.state["lite"] = 0
    st.state["is_root"] = True
    st.state["setting"].update(
        {
            "transparent": "close",
            "transparentType": "redirect",
            "tunBypassInterfaces": "docker*,vmnet*",
            "tunAutoRoute": False,
            "tunSetupScript": "echo setup",
            "logLevel": "info",
            "dnsCacheSize": 1234,
        }
    )

from PyQt6.QtWidgets import QApplication
from v2raya_desktop.app import DesktopRuntime, RuntimeOptions, build_application

app = build_application(["e2e-capabilities", "--allow-multiple"])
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


wait(lambda: w.login_page.isVisible(), 8, "login visible")
wait(lambda: getattr(w.login_page, "username_field", None) is not None, 8, "login fields")
lp = w.login_page
lp.username_field.setText("admin")
lp.password_field.setText("v2raya-demo")
if lp.remember_checkbox is not None:
    lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
check("logs in against feature-limited mock backend", wait(lambda: w.controller.is_authenticated, 10, "auth"))
check("version capabilities are read from /api/version", wait(lambda: w.controller.version is not None and w.controller.version.tinytun_supported is False and w.controller.version.lite is False and w.controller.version.is_root is True, 8, "version"))
pump(0.9)
check("settings loaded", wait(lambda: w.controller.backend_setting is not None and w.controller.ports_loaded, 8, "config"))
w._navigate("settings")
pump(0.5)
sp = w.settings_page
wait(lambda: sp._forms_sig is not None and sp.log_level_select.value() == "info", 8, "forms")
pump(0.3)

# --- TinyTun unsupported: disabled controls, explained, values preserved
sp.show_category("advanced")
pump(0.2)
check("TinyTun controls are disabled when tinytunSupported=false", all(not c.isEnabled() for c in sp.tun_controls), [c.isEnabled() for c in sp.tun_controls])
check("TUN save is disabled and explains why", not sp.apply_buttons["tun_save"].isEnabled() and "TinyTun" in sp.apply_buttons["tun_save"].toolTip(), (sp.apply_buttons["tun_save"].isEnabled(), sp.apply_buttons["tun_save"].toolTip()))
check("unsupported TUN is explained on the card", "not integrated" in sp.tun_note.text(), sp.tun_note.text())
check("existing TUN values are still shown (not hidden or zeroed)", sp.tun_bypass.text() == "docker*,vmnet*" and sp.tun_auto_route_toggle.isChecked() is False and sp.tun_setup.toPlainText() == "echo setup", (sp.tun_bypass.text(), sp.tun_auto_route_toggle.isChecked(), sp.tun_setup.toPlainText()))
sp.show_category("operating")
pump(0.2)
type_values = [v for v, _t in sp.type_select.options()]
check("tun is not offered as a VPN implementation without TinyTun", "tun" not in type_values, type_values)
check("system_proxy is hidden for root on Linux, as in v2rayA's web UI", "system_proxy" not in type_values, type_values)
check("supported implementations remain available", type_values == ["tproxy", "redirect"], type_values)

# Clicking the disabled TUN button does nothing and sends no request.
before = len(st.request_log)
sp.apply_buttons["tun_save"].click()
pump(0.25)
check("disabled TUN save sends no request", len([r for r in st.request_log[before:] if r["method"] == "PUT"]) == 0, st.request_log[before:])

# Applying an unrelated setting must preserve the stored TUN fields.
sp.show_category("core")
sp.log_level_select.select_value("debug")
sp.apply_buttons["core_save"].click()
wait(lambda: st.state["setting"]["logLevel"] == "debug", 8, "core apply")
pump(0.4)
check("unrelated save preserves all TUN fields", st.state["setting"]["tunBypassInterfaces"] == "docker*,vmnet*" and st.state["setting"]["tunSetupScript"] == "echo setup" and st.state["setting"]["tunAutoRoute"] is False and st.state["setting"]["dnsCacheSize"] == 1234, {k: st.state["setting"][k] for k in ("tunBypassInterfaces", "tunSetupScript", "tunAutoRoute", "dnsCacheSize")})

# Switching to VPN mode still works without TinyTun (tproxy/redirect only).
sp.show_category("operating")
sp.mode_select.select_value("vpn")
sp.policy_select.select_value("whitelist")
sp.type_select.select_value("tproxy")
sp.apply_buttons["operating_save"].click()
wait(lambda: st.state["setting"]["transparent"] == "whitelist" and st.state["setting"]["transparentType"] == "tproxy", 8, "vpn without tun")
pump(0.35)
check("VPN mode can still be enabled with tproxy when TinyTun is unavailable", st.state["setting"]["transparent"] == "whitelist" and st.state["setting"]["transparentType"] == "tproxy" and sp.mode_pill.text() == "Active: VPN mode · tproxy", (st.state["setting"]["transparent"], st.state["setting"]["transparentType"], sp.mode_pill.text()))

# --- v2rayA lite build: IP forwarding and TUN disabled, system proxy offered
with st.lock:
    st.state["lite"] = 1
# Simulate re-reading version from the backend like a backend reconnect would.
w.controller._check_backend(show_checking=False)
wait(lambda: w.controller.version is not None and w.controller.version.lite is True, 8, "lite version")
check("lite capability is picked up from the backend", w.controller.version.lite is True, w.controller.version)
w.controller.state_changed.emit()
pump(0.5)
sp.show_category("operating")
pump(0.2)
type_values = [v for v, _t in sp.type_select.options()]
check("lite build offers only system_proxy (no tproxy/tun)", type_values == ["system_proxy"], type_values)
check("lite build disables IP forwarding with an explanation", not sp.ipforward_toggle.isEnabled() and "lite" in sp.ipforward_toggle.toolTip().lower(), (sp.ipforward_toggle.isEnabled(), sp.ipforward_toggle.toolTip()))
sp.show_category("advanced")
pump(0.2)
check("lite build keeps TUN controls disabled", not sp.apply_buttons["tun_save"].isEnabled() and all(not c.isEnabled() for c in sp.tun_controls))

failed = [r for r in results if not r[1]]
print(f"\nRESULT: {len(results) - len(failed)}/{len(results)} passed")
print("FAILURES:", [name for name, ok, _e in results if not ok])
try:
    rt.shutdown()
except Exception:
    pass
mock.stop()
sys.exit(1 if failed else 0)
