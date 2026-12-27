#!/usr/bin/env python3
"""End-to-end controller test: saved sessions are stored only in the credential
store (never settings), restored on the next launch, and cleared on expiry.

Uses a fake in-memory credential store and the mock backend, so no system
keyring entry and no real v2rayA request is involved.

Run: QT_QPA_PLATFORM=offscreen python3 tests/e2e_remember.py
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
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication  # noqa: E402

from tests.mock_backend import MockV2RayA  # noqa: E402
from v2raya_desktop.services.controller import BackendController  # noqa: E402
from v2raya_desktop.services.settings import SettingsStore  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication(["e2e-remember"])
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


class MemoryCredentials:
    """Same small surface as CredentialStore, backed by a dict."""

    def __init__(self) -> None:
        self.available = True
        self.tokens: dict[str, str] = {}

    @property
    def backend_description(self) -> str:
        return "Test memory store"

    @staticmethod
    def _key(base_url: str) -> str:
        return base_url.rstrip("/")

    def load(self, base_url: str) -> str | None:
        return self.tokens.get(self._key(base_url))

    def save(self, base_url: str, token: str) -> bool:
        self.tokens[self._key(base_url)] = token
        return True

    def delete(self, base_url: str) -> None:
        self.tokens.pop(self._key(base_url), None)

    def has_token(self, base_url: str) -> bool:
        return self._key(base_url) in self.tokens


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="v2raya-remember-"))
    mock = MockV2RayA(port=0).start()
    settings = SettingsStore(tmp / "config")
    settings.update(backend_url=mock.url)  # exercise the no-override, saved-settings path
    creds = MemoryCredentials()

    # --- first launch: sign in with "remember" --------------------------------
    c1 = BackendController(settings, creds)  # no backend_url_override on purpose
    c1.start()
    ok = wait(lambda: c1.backend_state == "online" and c1.auth_state == "unauthenticated", 8, "first launch login")
    check("first launch reaches login using the saved backend URL", ok, (c1.backend_state, c1.auth_state))
    check("no session exists before sign-in", not creds.has_token(mock.url))
    login_result: dict[str, object] = {}
    c1.login("admin", "v2raya-demo", True, lambda ok_, msg: login_result.update(ok=ok_, msg=msg))
    ok = wait(lambda: c1.auth_state == "authenticated", 8, "first login")
    check("remembered sign-in succeeds", ok and login_result.get("ok") is True, login_result)
    check("token is persisted in the credential store", creds.has_token(mock.url), creds.tokens)
    check("session_persisted is reported", c1.session_persisted is True)
    # No token may leak into the preferences file.
    raw_settings = (tmp / "config" / "settings.json").read_text(encoding="utf-8")
    data = json.loads(raw_settings)
    token1 = creds.load(mock.url)
    check("settings file has no session token or password", bool(token1) and token1 not in raw_settings and "password" not in data and "token" not in data)
    c1.shutdown()
    wait(lambda: not c1.login_busy, 2, "c1 shutdown")
    time.sleep(0.25)
    app.processEvents()

    # --- second launch: auto-restore -------------------------------------------
    c2 = BackendController(settings, creds)
    c2.start()
    ok = wait(lambda: c2.backend_state == "online" and c2.auth_state == "authenticated", 8, "restored session")
    check("saved session restores automatically after restart", ok, (c2.backend_state, c2.auth_state))
    check("restored session is marked persisted", c2.session_persisted is True)
    check("restored session loaded the selected server", c2.selected_name == "Amsterdam-01", c2.selected_name)
    login_requests = [r for r in mock.state.request_log if r["path"] == "/api/login"]
    check("no second password login was needed", len(login_requests) == 1, len(login_requests))

    # --- expiry: token must be removed and the user prompted -------------------
    mock.expire_tokens()
    c2.refresh_now(manual=True)
    ok = wait(lambda: c2.auth_state == "unauthenticated", 8, "expired to login")
    time.sleep(0.2)
    app.processEvents()
    check("expired session returns to unauthenticated", ok, c2.auth_state)
    check("expired login notice is set", "expired" in c2.login_notice.lower(), c2.login_notice)
    check("expired token is removed from the credential store", not creds.has_token(mock.url), creds.tokens)
    check("session_persisted cleared after expiry", c2.session_persisted is False)
    c2.shutdown()
    time.sleep(0.2)
    app.processEvents()
    mock.stop()
    print(f"RESULT: {sum(1 for _, ok_, _ in checks if ok_)}/{len(checks)} passed")
    return 0 if all(ok_ for _, ok_, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
