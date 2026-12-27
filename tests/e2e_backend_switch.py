#!/usr/bin/env python3
"""Controller-level test: changing the v2rayA backend address.

Verifies that switching the client's backend:
  * persists the new address and probes it,
  * never sends connect/disconnect/stop to either backend,
  * leaves an already-running tunnel on the old backend untouched,
  * restores the saved session when switching back.

Uses two mock backends and a fake in-memory credential store.  The mock
backends are separate state machines, so "still running" is real state.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_backend_switch.py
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
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication  # noqa: E402

from tests.mock_backend import MockV2RayA  # noqa: E402
from v2raya_desktop.services.controller import BackendController  # noqa: E402
from v2raya_desktop.services.settings import SettingsStore  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication(["e2e-backend-switch"])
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


class MemoryCredentials:
    def __init__(self) -> None:
        self.available = True
        self.tokens: dict[str, str] = {}

    @property
    def backend_description(self) -> str:
        return "Test memory store"

    def load(self, base_url: str) -> str | None:
        return self.tokens.get(base_url.rstrip("/"))

    def save(self, base_url: str, token: str) -> bool:
        self.tokens[base_url.rstrip("/")] = token
        return True

    def delete(self, base_url: str) -> None:
        self.tokens.pop(base_url.rstrip("/"), None)

    def has_token(self, base_url: str) -> bool:
        return base_url.rstrip("/") in self.tokens


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="v2raya-switch-"))
    mock_a = MockV2RayA(port=0).start()
    mock_b = MockV2RayA(port=0).start()
    mock_b.reset()  # own state; same seed shape, separate object
    settings = SettingsStore(tmp / "config")
    settings.update(backend_url=mock_a.url)
    creds = MemoryCredentials()
    controller = BackendController(settings, creds)  # saved URL, no override
    controller.start()

    wait(lambda: controller.backend_state == "online" and controller.auth_state == "unauthenticated", 8, "backend A login")
    result: dict[str, object] = {}
    controller.login("admin", "v2raya-demo", True, lambda ok, msg: result.update(ok=ok, msg=msg))
    wait(lambda: controller.auth_state == "authenticated", 8, "login A")
    check("signed in to backend A", controller.auth_state == "authenticated" and result.get("ok") is True)
    controller.connect()
    wait(lambda: controller.running and controller.busy_action is None and controller.connection_state == "connected", 8, "connect A")
    check("tunnel running on backend A", mock_a.snapshot()["running"] is True)
    check("backend A has stored token", creds.has_token(mock_a.url))

    before_a = len(mock_a.state.request_log)
    # Invalid addresses must be rejected before changing anything.
    try:
        controller.set_backend_url("ftp://not-http")
        invalid_rejected = False
    except ValueError:
        invalid_rejected = True
    check("invalid backend address rejected without switching", invalid_rejected and controller.backend_url == mock_a.url)

    # --- switch to backend B while A is running --------------------------------
    controller.set_backend_url(mock_b.url)
    wait(lambda: controller.backend_state == "online" and controller.auth_state == "unauthenticated", 8, "backend B login page")
    pump(0.4)
    check("switch probes new backend and asks to sign in", controller.backend_url == mock_b.url and controller.auth_state == "unauthenticated", (controller.backend_url, controller.backend_state, controller.auth_state))
    check("new backend URL is persisted", settings.settings.backend_url == mock_b.url, settings.settings.backend_url)
    check("switching does not stop tunnel A", mock_a.snapshot()["running"] is True)
    check("no disconnect/stop request was sent to A", not any(r["path"] == "/api/v2ray" and r["method"] == "DELETE" for r in mock_a.state.request_log[before_a:]), mock_a.state.request_log[before_a:])
    check("backend B is still disconnected", mock_b.snapshot()["running"] is False)

    result_b: dict[str, object] = {}
    controller.login("admin", "v2raya-demo", True, lambda ok, msg: result_b.update(ok=ok, msg=msg))
    wait(lambda: controller.auth_state == "authenticated", 8, "login B")
    check("can sign in to backend B", controller.auth_state == "authenticated" and result_b.get("ok") is True)
    controller.connect()
    wait(lambda: controller.running and controller.busy_action is None and controller.connection_state == "connected", 8, "connect B")
    check("tunnel running on backend B", mock_b.snapshot()["running"] is True and mock_a.snapshot()["running"] is True)
    check("both mock backends have independent running state", mock_a.snapshot()["running"] and mock_b.snapshot()["running"])
    before_b = len(mock_b.state.request_log)

    # --- switch back to A: saved session should restore; B stays running --------
    controller.set_backend_url(mock_a.url)
    restored = wait(lambda: controller.backend_state == "online" and controller.auth_state == "authenticated" and controller.running, 10, "restore A")
    pump(0.4)
    check("switching back auto-restores saved session on A", restored, (controller.backend_state, controller.auth_state, controller.running))
    check("backend A state (running/selected) was left intact", mock_a.snapshot()["running"] is True and controller.selected_name == "Amsterdam-01", (mock_a.snapshot(), controller.selected_name))
    check("switching back does not stop tunnel B", mock_b.snapshot()["running"] is True)
    check("no disconnect/stop request was sent to B", not any(r["path"] == "/api/v2ray" and r["method"] == "DELETE" for r in mock_b.state.request_log[before_b:]), mock_b.state.request_log[before_b:])
    check("no disconnect/stop request was sent to A", not any(r["path"] == "/api/v2ray" and r["method"] == "DELETE" for r in mock_a.state.request_log), mock_a.state.request_log)

    controller.shutdown()
    pump(0.2)
    mock_a.stop()
    mock_b.stop()
    print(f"RESULT: {sum(1 for _, ok_, _ in checks if ok_)}/{len(checks)} passed")
    return 0 if all(ok_ for _, ok_, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
