#!/usr/bin/env python3
"""Tray availability, tray actions and startup/minimize settings (offscreen).

The Qt platform plugin reports "no system tray" in offscreen mode, so this test
monkeypatches QSystemTrayIcon.isSystemTrayAvailable() to exercise the real
TrayController and SettingsPage code paths.  The real X11 tray behaviour was
verified separately on the live XFCE desktop (see README / test notes).

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_tray_logic.py
"""
from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-tray-"))
(tmp / "home" / "Desktop").mkdir(parents=True)
os.environ.update(
    {
        "HOME": str(tmp / "home"),
        "XDG_CONFIG_HOME": str(tmp / "config"),
        "XDG_DATA_HOME": str(tmp / "data"),
        "V2RAYA_DESKTOP_CONFIG_DIR": str(tmp / "config" / "v2raya-desktop"),
        "V2RAYA_DESKTOP_DATA_DIR": str(tmp / "data" / "v2raya-desktop"),
        "V2RAYA_DESKTOP_ALLOW_MULTI": "1",
        "QT_QPA_PLATFORM": "offscreen",
    }
)

from tests.mock_backend import MockV2RayA  # noqa: E402

mock = MockV2RayA(port=0).start()

# Fake tray availability *before* the runtime is constructed.  Everything else
# (TrayController, QSystemTrayIcon, menu actions, SettingsPage) is real code.
from PyQt6.QtWidgets import QSystemTrayIcon  # noqa: E402

QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)  # type: ignore[assignment]

from v2raya_desktop.app import DesktopRuntime, RuntimeOptions, build_application  # noqa: E402

app = build_application(["e2e-tray", "--allow-multiple"])
rt = DesktopRuntime(app, RuntimeOptions(backend_url=mock.url))
w = rt.window
w.resize(1200, 700)
rt.start()

checks: list[tuple[str, bool, object]] = []


def check(name: str, cond: bool, extra: object = "") -> None:
    checks.append((name, bool(cond), extra))
    print(("PASS" if cond else "FAIL") + " - " + name + (f" :: {extra}" if extra and not cond else ""))


def wait(cond, timeout: float = 8.0, label: str = "") -> bool:
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    print("TIMEOUT:", label)
    return False


def pump(sec: float = 0.25) -> None:
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


wait(lambda: rt.controller.backend_state == "online" and rt.controller.auth_state == "unauthenticated", 6, "login")
pump(0.3)
lp = w.login_page
lp.username_field.setText("admin")
lp.password_field.setText("v2raya-demo")
lp.remember_checkbox.setChecked(False)
lp.submit_button.click()
wait(lambda: rt.controller.auth_state == "authenticated", 8, "authenticated")
pump(0.5)

assert w._tray is not None
tray = w._tray
check("tray availability reaches the window and settings", w._tray_available is True and tray.available is True)
check("tray starts with a status and actions", tray.status_action.text() == "●  Disconnected", tray.status_action.text())
check("tray Open action text", tray.open_action.text() == "Open V2RayA Desktop", tray.open_action.text())
check("tray Quit action text", tray.quit_action.text() == "Quit V2RayA Desktop", tray.quit_action.text())
check("tray Connect action enabled with a selection", tray.connect_action.text() == "Connect" and tray.connect_action.isEnabled())
check("tray icon is set", not tray.tray.icon().isNull())
check("tray tooltip has app name", "V2RayA Desktop" in tray.tray.toolTip(), tray.tray.toolTip())

# --- actions before any closing ------------------------------------------------
tray.open_action.trigger()
pump(0.25)
check("tray Open action shows the window", w.isVisible())

tray.connect_action.trigger()
pump(0.35)
wait(lambda: rt.controller.running and rt.controller.busy_action is None and rt.controller.connection_state == "connected", 8, "tray connect")
pump(0.4)
check("tray Connect action connects", mock.snapshot()["running"] is True and tray.connect_action.text() == "Disconnect", (mock.snapshot()["running"], tray.connect_action.text()))
check("tray tooltip reflects Connected", "Connected" in tray.tray.toolTip(), tray.tray.toolTip())

tray.connect_action.trigger()
pump(0.35)
wait(lambda: not rt.controller.running and rt.controller.busy_action is None, 8, "tray disconnect")
pump(0.4)
check("tray Disconnect action disconnects", mock.snapshot()["running"] is False and tray.connect_action.text() == "Connect", (mock.snapshot()["running"], tray.connect_action.text()))

# --- startup / minimize settings ----------------------------------------------
w._navigate("settings")
pump(0.5)
sp = w.settings_page
check("tray makes minimize toggles available", sp.minimize_toggle.isEnabled() and sp.launch_toggle.isEnabled())
check("start-minimized waits for launch-at-startup", sp.start_minimized_toggle.isEnabled() is False)
auto = tmp / "config" / "autostart" / "v2raya-desktop.desktop"
sp.launch_toggle.click()
wait(lambda: auto.exists() and sp.start_minimized_toggle.isEnabled(), 4, "autostart created")
pump(0.2)
check("launch-at-startup writes an owned autostart entry", auto.exists() and "X-V2RayA-Desktop-Owned=true" in auto.read_text())
check("launch-at-startup enables start-minimized", sp.start_minimized_toggle.isEnabled())
check("normal autostart Exec has no --minimized", auto.exists() and "--minimized" not in auto.read_text())
sp.start_minimized_toggle.click()
wait(lambda: auto.exists() and "--minimized" in auto.read_text(), 3, "minimized autostart")
pump(0.2)
check("start-minimized updates the autostart Exec", auto.exists() and "src/main.py --minimized" in auto.read_text(), auto.read_text() if auto.exists() else "")
check("start-minimized is saved", rt.settings_store.settings.start_minimized is True)
sp.start_minimized_toggle.click()
wait(lambda: auto.exists() and "--minimized" not in auto.read_text(), 3, "autostart unminimized")
pump(0.2)
check("turning start-minimized off removes the flag", auto.exists() and "--minimized" not in auto.read_text())
sp.launch_toggle.click()
wait(lambda: not auto.exists(), 3, "autostart removed")
pump(0.2)
check("launch-at-startup off removes the autostart entry", not auto.exists() and rt.settings_store.settings.launch_at_startup is False)

# --- minimize-to-tray and tray Quit -------------------------------------------
check("minimize-to-tray is on by default", sp.minimize_toggle.isChecked() and rt.settings_store.settings.minimize_to_tray is True)
# Close-to-tray: closeEvent must ignore the close, hide the window, and not quit.
w.close()
pump(0.4)
check("close-to-tray hides the window", not w.isVisible())
check("close-to-tray does not start shutdown", w._quitting is False)
check("close-to-tray leaves the tunnel untouched", mock.snapshot()["running"] is False)
tray.open_action.trigger()
pump(0.4)
check("tray Open restores a hidden window", w.isVisible())
# Turn minimize-to-tray off, then let the tray Quit action end the app.
sp.minimize_toggle.click()
wait(lambda: rt.settings_store.settings.minimize_to_tray is False, 3, "minimize off")
pump(0.2)
check("minimize-to-tray toggle is saved", rt.settings_store.settings.minimize_to_tray is False)
request_count = len(mock.state.request_log)
tray.quit_action.trigger()
pump(0.5)
check("tray Quit action starts shutdown", w._quitting is True)
check("tray Quit sends no disconnect/stop request", not any(r["path"] == "/api/v2ray" and r["method"] == "DELETE" for r in mock.state.request_log[request_count:]))
check("tray Quit leaves backend state untouched", mock.snapshot()["running"] is False)

tray.hide()
pump(0.1)
mock.stop()
print(f"RESULT: {sum(1 for _, ok_, _ in checks if ok_)}/{len(checks)} passed")
sys.exit(0 if all(ok_ for _, ok_, _ in checks) else 1)
