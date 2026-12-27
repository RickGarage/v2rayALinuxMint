#!/usr/bin/env python3
"""Process-level single-instance and repeated-launch regression test.

Starts one real app process (offscreen, mock backend), launches the real app
two more times against the same config/socket, and verifies:

  * the first window is created exactly once;
  * secondary launches exit 0 quickly and never create a window;
  * the existing process is asked to raise its persistent window;
  * only one process owns the instance socket;
  * terminating the GUI never disconnects/stops the backend;
  * opt-in diagnostics record the lifecycle without credentials.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/e2e_single_instance.py
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

tmp = Path(tempfile.mkdtemp(prefix="v2raya-e2e-single-"))
(tmp / "home" / "Desktop").mkdir(parents=True)
results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, extra: object = "") -> None:
    results.append((name, bool(cond), "" if cond else str(extra)))
    print(("PASS" if cond else "FAIL"), "-", name, (f":: {extra}" if extra and not cond else ""))


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def wait_for(pred, timeout: float = 8.0, label: str = "") -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    print("TIMEOUT:", label)
    return False


def processes_with_socket(socket_name: str) -> list[int]:
    """Find live processes whose environment carries our test socket name."""
    needle = f"V2RAYA_DESKTOP_SOCKET={socket_name}".encode()
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            env = (entry / "environ").read_bytes()
        except OSError:
            continue
        if needle in env:
            found.append(int(entry.name))
    return found


def base_env(extra: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("V2RAYA_DESKTOP_ALLOW_MULTI", None)
    env.update(
        {
            "HOME": str(tmp / "home"),
            "XDG_CONFIG_HOME": str(tmp / "config"),
            "XDG_DATA_HOME": str(tmp / "data"),
            "V2RAYA_DESKTOP_CONFIG_DIR": str(tmp / "config" / "v2raya-desktop"),
            "V2RAYA_DESKTOP_DATA_DIR": str(tmp / "data" / "v2raya-desktop"),
            "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen") or "offscreen",
        }
    )
    env.update(extra)
    return env


def launch(log_path: Path, out_path: Path, *, socket_name: str, backend_url: str) -> subprocess.Popen:
    env = base_env(
        {
            "V2RAYA_DESKTOP_SOCKET": socket_name,
            "V2RAYA_DESKTOP_LOG": str(log_path),
        }
    )
    out = out_path.open("wb")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "src" / "main.py"), "--backend-url", backend_url],
        env=env,
        stdout=out,
        stderr=subprocess.STDOUT,
        cwd=str(ROOT),
    )
    proc._test_out = out  # type: ignore[attr-defined]
    return proc


from tests.mock_backend import MockV2RayA

mock = MockV2RayA(port=0).start()
socket_name = f"v2raya-desktop-e2e-{os.getpid()}-{int(time.time() * 1000)}"
first_log = tmp / "first.log"
first_out = tmp / "first.out"
log_pid = tmp / "pid.log"
second_log = tmp / "second.log"
third_log = tmp / "third.log"
first: subprocess.Popen | None = None
second: subprocess.Popen | None = None

try:
    first = launch(first_log, first_out, socket_name=socket_name, backend_url=mock.url)
    ready = wait_for(
        lambda: "window.created" in read(first_log) and "instance.server_listening" in read(first_log),
        10,
        "first instance ready",
    )
    check("first instance starts and owns the instance socket", ready and first.poll() is None, (ready, first.poll(), read(first_log)[-500:]))
    check("first instance logs exactly one window creation", read(first_log).count("window.created") == 1, read(first_log).count("window.created"))
    time.sleep(0.4)
    check("only one process is running after cold start", processes_with_socket(socket_name) == [first.pid], processes_with_socket(socket_name))

    # Secondary launches: both must raise the existing window and exit 0 without
    # constructing a runtime/window in the second process.
    for index, log_path in enumerate((second_log, third_log), start=1):
        second = launch(log_path, tmp / f"second{index}.out", socket_name=socket_name, backend_url=mock.url)
        try:
            code = second.wait(timeout=8)
        except subprocess.TimeoutExpired:
            second.kill()
            code = 999
        out = read(tmp / f"second{index}.out")
        log = read(log_path)
        check(f"repeated launch {index}: secondary process exits 0 quickly", code == 0, (code, out[-600:]))
        check(f"repeated launch {index}: secondary never creates a window or runtime", "window.created" not in log and "app.runtime_created" not in log and "window.shown" not in log, log)
        check(f"repeated launch {index}: secondary found and raised the existing instance", "instance.existing_found" in log and "instance.secondary_exit" in log, log)
        check(f"repeated launch {index}: secondary output has no traceback", "Traceback" not in out and "unexpected error" not in out, out[-600:])
        check(f"repeated launch {index}: first process is still alive", first.poll() is None, first.poll())
        time.sleep(0.25)

    check("only one process remains after repeated launches", processes_with_socket(socket_name) == [first.pid], processes_with_socket(socket_name))
    first_log_text = read(first_log)
    check("first instance created its window only once after repeated launches", first_log_text.count("window.created") == 1, first_log_text.count("window.created"))
    check("first instance received both raise requests", first_log_text.count("instance.raise_requested") >= 2, first_log_text.count("instance.raise_requested"))
    check("existing window was re-raised, not recreated", first_log_text.count("window.show_requested") >= 3 and first_log_text.count("window.shown") == 1, (first_log_text.count("window.show_requested"), first_log_text.count("window.shown")))
    check("raise path does not hide the window", "window.hidden" not in first_log_text, first_log_text[-800:])

    # Terminate the GUI process (like closing it / system session end); the mock
    # backend must stay untouched and no disconnect may be sent.
    delete_before = len([r for r in mock.state.request_log if r["method"] == "DELETE" and r["path"] == "/api/v2ray"])
    first.send_signal(signal.SIGTERM)
    try:
        exit_code = first.wait(timeout=8)
    except subprocess.TimeoutExpired:
        first.kill()
        exit_code = 999
    wait_for(lambda: "app.shutdown" in read(first_log), 1.5, "shutdown log")
    out = read(first_out)
    shutdown_log = read(first_log)
    check("GUI process exits cleanly on SIGTERM", exit_code == 0, (exit_code, out[-800:], shutdown_log[-800:]))
    check("shutdown is logged without any second window creation", "app.shutdown" in shutdown_log and shutdown_log.count("window.created") == 1, shutdown_log[-1200:])
    check("no traceback on shutdown", "Traceback" not in out and "unexpected error" not in out, out[-800:])
    check("closing the GUI sends no disconnect to the backend", len([r for r in mock.state.request_log if r["method"] == "DELETE" and r["path"] == "/api/v2ray"]) == delete_before)
    check("backend running state is unchanged by GUI shutdown", mock.state.state["running"] is False)
    check("no process remains after shutdown", processes_with_socket(socket_name) == [], processes_with_socket(socket_name))

    # Diagnostics must not leak the demo credentials, query payloads, or node data.
    log_text = read(first_log)
    secrets = ["v2raya-demo", "whiches=", "Reykjavik", "reykjavik.example", "Authorization", "admin"]
    check("single-instance logs contain no credentials or node data", all(secret not in log_text for secret in secrets), [secret for secret in secrets if secret in log_text])
finally:
    for proc in (second, first):
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
    mock.stop()

failed = [r for r in results if not r[1]]
print(f"\nRESULT: {len(results) - len(failed)}/{len(results)} passed")
print("FAILURES:", [name for name, ok, _e in results if not ok])
sys.exit(1 if failed else 0)
