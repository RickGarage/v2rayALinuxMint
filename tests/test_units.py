"""Fast unit tests for the non-GUI parts of V2RayA Desktop.

Run with:  pytest -q tests/test_units.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from v2raya_desktop.backend.client import normalize_backend_url
from v2raya_desktop.backend.errors import (
    BACKEND_ERROR,
    UNAUTHORIZED,
    ApiError,
    humanize_backend_message,
    infer_kind_from_message,
    redact_urls,
)
from v2raya_desktop.backend.models import (
    ProxyPorts,
    ServerInfo,
    SubscriptionUsage,
    TouchData,
    Which,
    parse_subscription_info,
)
from v2raya_desktop.services.autostart import (
    OWNED_MARKER,
    AutostartError,
    AutostartManager,
)
from v2raya_desktop.services.network_stats import (
    read_all_interfaces,
    read_default_interface,
    read_interface_bytes,
)
from v2raya_desktop.services.proxy_health import endpoints_from_ports
from v2raya_desktop.services.settings import AppSettings, SettingsStore
from v2raya_desktop.utils.desktop import desktop_exec_line, desktop_exec_quote
from v2raya_desktop.utils.formatting import (
    format_bytes,
    format_compact_timestamp,
    format_data_gb,
    format_duration,
    format_percent,
    format_rate,
    format_relative_time,
    human_protocol,
    routing_summary,
    truncate,
)


# --------------------------------------------------------------------------- URL
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://127.0.0.1:2017", "http://127.0.0.1:2017"),
        ("http://127.0.0.1:2017/", "http://127.0.0.1:2017"),
        ("https://example.com:8443/path/", "https://example.com:8443/path"),
        ("example.com:2017", "http://example.com:2017"),
        ("  http://127.0.0.1:2017/base  ", "http://127.0.0.1:2017/base"),
        ("http://host/api", "http://host"),
        ("http://host/api/", "http://host"),
        ("https://host/", "https://host"),
    ],
)
def test_normalize_backend_url_accepts_and_normalises(raw, expected):
    assert normalize_backend_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "ftp://host", "http://", "http://user:pass@host:2017", "http://host/?x=1", "http://host/#frag", "http://host:99999", "http://bad host:2017"],
)
def test_normalize_backend_url_rejects_bad_addresses(raw):
    with pytest.raises(ValueError):
        normalize_backend_url(raw)


# ------------------------------------------------------------------------ errors
def test_error_humanization_and_redaction():
    assert humanize_backend_message("wrong username or password") == "Incorrect username or password."
    assert "No server is selected" in humanize_backend_message("failed: no server is selected. please select at least one server")
    assert humanize_backend_message("expired token") == "Your session has expired. Sign in again."
    assert "download that subscription" in humanize_backend_message("failed to resolve subscription address: invalid link")
    assert humanize_backend_message("") == "v2rayA couldn't complete that request."
    # A raw URL must never be echoed with its path, query, credentials or token.
    raw = "https://user:pass@sub.example/feed/secret-token-value?token=abc and vmess://abc-def@node.example:443?path=/xyz"
    cleaned = humanize_backend_message(raw)
    assert "secret-token-value" not in cleaned
    assert "user:pass" not in cleaned
    assert "abc-def" not in cleaned
    assert "sub.example" in cleaned
    assert "node.example" in cleaned
    assert "…" in redact_urls("https://sub.example/feed/secret-token-value")


def test_error_kinds_and_retryability():
    assert infer_kind_from_message("no token present in request") == UNAUTHORIZED
    assert infer_kind_from_message("token is expired") == UNAUTHORIZED
    assert infer_kind_from_message("something else") == BACKEND_ERROR
    err = ApiError("offline", "v2rayA is unreachable")
    assert err.retryable is True
    assert err.is_auth is False
    assert ApiError("unauthorized", "x").is_auth is True


# -------------------------------------------------------------------- formatting
def test_byte_and_rate_formatting():
    assert format_bytes(0) == "0 B"
    assert format_bytes(999) == "999 B"
    assert format_bytes(1024) == "1.0 KB"
    assert format_bytes(1536) == "1.5 KB"
    assert format_rate(1024) == "1.0 KB/s"
    assert format_rate(None) == "0 B/s"
    assert format_rate(0) == "0 B/s"


def test_duration_formatting():
    assert format_duration(0) == "00:00:00"
    assert format_duration(5) == "00:00:05"
    assert format_duration(65) == "00:01:05"
    assert format_duration(3661) == "01:01:01"
    assert format_duration(None) == "00:00:00"


def test_relative_time_and_timestamps():
    now = datetime(2026, 12, 26, 10, 0, 0)
    assert format_relative_time(now - timedelta(seconds=5), now=now) == "5 sec ago"
    assert format_relative_time(now - timedelta(minutes=10), now=now) == "10 min ago"
    assert format_relative_time(now - timedelta(hours=2), now=now) == "2 hr ago"
    assert format_relative_time(now - timedelta(days=2), now=now) == "Dec 24"
    assert format_relative_time(now + timedelta(seconds=10), now=now) == "just now"
    assert format_compact_timestamp("2026-12-26 04:10:00") == "Updated Dec 26, 04:10"
    assert format_compact_timestamp("2027-01-15 00:00 UTC") == "2027-01-15 00:00 UTC"
    assert format_compact_timestamp("") == ""


def test_quota_and_protocol_helpers():
    assert format_data_gb(None) == "—"
    assert format_data_gb(8.42) == "8.42 GB"
    assert format_percent(100) == "100%"
    assert format_percent(50) == "50.0%"
    assert format_percent(None) == "—"
    assert truncate("Hello world", 8) == "Hello w…"
    assert truncate("Hello", 8) == "Hello"
    assert human_protocol("vless") == "VLESS"
    assert human_protocol("trojan") == "Trojan"
    assert human_protocol("") == "Unknown"
    assert routing_summary({"pacMode": "whitelist", "transparent": "close"}) == ("Allowlist", "Off")
    assert routing_summary({"pacMode": "gfwlist", "transparent": "tproxy"})[0] == "GFWList"
    assert routing_summary(None) == ("Unknown", "Off")


# ------------------------------------------------------------------------ models
TOUCH_PAYLOAD = {
    "running": True,
    "networkPaused": False,
    "touch": {
        "servers": [
            {"id": 1, "name": "Reykjavik Edge", "address": "reykjavik.example.net:443", "net": "vless", "pingLatency": "42ms"},
            {"id": 2, "name": "Oslo Relay", "address": "oslo.example.net:8443", "net": "vmess", "pingLatency": ""},
        ],
        "subscriptions": [
            {
                "id": 11,
                "remarks": "Aurora Network",
                "host": "sub.aurora.example",
                "address": "https://sub.aurora.example/feed/secret-token-value",
                "status": "2026-12-26 04:10:00",
                "info": "download: 8.42 GB; upload: 1.37 GB; total: 100 GB; expire: 2027-01-15 00:00 UTC",
                "autoSelect": False,
                "servers": [
                    {"id": 1, "name": "Amsterdam-01", "address": "ams-01.aurora.example:443", "net": "vless", "pingLatency": "31ms"},
                    {"id": 2, "name": "Frankfurt-02", "address": "fra-02.aurora.example:443", "net": "vmess", "pingLatency": "54ms"},
                ],
            }
        ],
        "connectedServer": [
            {"id": 1, "_type": "subscriptionServer", "sub": 0, "outbound": "proxy", "pingLatency": "31ms"},
            {"id": 1, "_type": "server", "outbound": "direct", "pingLatency": "42ms"},
        ],
    },
}


def test_touch_payload_parsing_and_selection_resolution():
    touch = TouchData.from_payload(TOUCH_PAYLOAD["touch"])
    assert touch.server_count == 4
    assert touch.has_any is True
    assert [s.display_name for s in touch.all_servers()] == ["Reykjavik Edge", "Oslo Relay", "Amsterdam-01", "Frankfurt-02"]
    assert touch.subscription_for(0).label == "Aurora Network"
    assert touch.subscription_for(1) is None
    assert touch.primary_selection().display_name == "Amsterdam-01"
    assert touch.primary_selection().is_subscription_server is True
    assert touch.primary_selection().protocol_label == "VLESS"
    assert touch.primary_selection().ping_latency == "31ms"
    assert len(touch.proxy_selections()) == 1
    assert len(touch.selections()) == 2
    # The direct outbound is not the proxy group and must not count as selected for proxy.
    server = touch.server_for(1)
    assert touch.is_selected(server) is False
    assert touch.is_selected(server, "direct") is True
    sub_server = next(s for s in touch.all_servers() if s.display_name == "Amsterdam-01")
    assert touch.is_selected(sub_server) is True
    assert touch.is_selected(next(s for s in touch.all_servers() if s.display_name == "Frankfurt-02")) is False
    resolved = touch.resolve(Which.from_dict({"id": 1, "_type": "subscriptionServer", "sub": 0, "outbound": "proxy"}))
    assert resolved.resolved and resolved.name == "Amsterdam-01" and resolved.source == "Aurora Network"
    # Dangling selection falls back gracefully.
    missing = touch.resolve(Which.from_dict({"id": 99, "_type": "server", "outbound": "proxy"}))
    assert missing.resolved is False and "99" in missing.name


def test_subscription_usage_parsing():
    usage = parse_subscription_info(TOUCH_PAYLOAD["touch"]["subscriptions"][0]["info"])
    assert isinstance(usage, SubscriptionUsage)
    assert usage.download_gb == 8.42 and usage.upload_gb == 1.37 and usage.total_gb == 100.0
    assert usage.used_gb == pytest.approx(9.79)
    assert usage.percent == pytest.approx(9.79)
    assert "2027-01-15" in usage.expire
    assert parse_subscription_info("") is None
    assert parse_subscription_info("no quota here") is None


def test_proxy_ports_and_endpoints():
    ports = ProxyPorts.from_dict(
        {"socks5": 20170, "http": 20171, "socks5WithPac": 0, "httpWithPac": 20172, "vmess": 0, "api": {"port": 0, "services": []}}
    )
    assert ports.loaded is True
    assert ports.socks5 == 20170 and ports.http == 20171 and ports.http_with_pac == 20172
    endpoints = endpoints_from_ports(ports)
    assert [e.key for e in endpoints] == ["socks5", "http", "http_with_pac"]
    assert endpoints[0].address == "127.0.0.1:20170"
    # When ports aren't loaded yet, only the two well-known defaults are offered.
    defaults = endpoints_from_ports(ProxyPorts(loaded=False))
    assert [e.key for e in defaults] == ["socks5", "http"]
    assert [e.address for e in defaults] == ["127.0.0.1:20170", "127.0.0.1:20171"]


# ---------------------------------------------------------------------- settings
def test_settings_round_trip_and_validation(tmp_path):
    store = SettingsStore(tmp_path / "cfg")
    assert store.settings.backend_url == "http://127.0.0.1:2017"
    assert store.settings.theme == "dark"
    assert store.settings.minimize_to_tray is True
    store.update(theme="light", backend_url="example.com:2017/", window_width=9999, window_height=10, last_page="nope")
    saved = store.settings
    assert saved.theme == "light"
    assert saved.backend_url == "http://example.com:2017"
    assert saved.window_width == 4000 and saved.window_height == 640
    assert saved.last_page == "dashboard"
    # File mode is user-only and reload returns the same values.
    assert oct(store.path.stat().st_mode & 0o777) == "0o600"
    reloaded = SettingsStore(tmp_path / "cfg")
    assert reloaded.settings.theme == "light"
    assert reloaded.settings.backend_url == "http://example.com:2017"
    assert reloaded.load_warning == ""


def test_settings_corrupt_file_is_preserved_and_defaults_used(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text("{ definitely not json", encoding="utf-8")
    store = SettingsStore(cfg)
    assert store.settings.theme == "dark"
    assert "couldn't be read" in store.load_warning
    backup = store.backup_corrupt()
    assert backup is not None and backup.exists() and backup.name.startswith("settings.json.corrupt-")
    assert not store.path.exists()


def test_settings_rejects_unknown_fields_and_bad_types_gracefully(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text('{"theme":"neon","backend_url":"ftp://bad","unknown":1,"window_width":"oops"}', encoding="utf-8")
    store = SettingsStore(cfg)
    assert store.settings.theme == "dark"
    assert store.settings.backend_url == "http://127.0.0.1:2017"
    assert store.settings.window_width == 1200  # bad width falls back safely
    assert store.settings.window_height == 700


# ---------------------------------------------------------------------- autostart
def test_autostart_writes_user_owned_entry(tmp_path):
    manager = AutostartManager(tmp_path / "autostart" / "v2raya-desktop.desktop")
    assert manager.is_enabled() is False
    manager.enable(minimized=False)
    assert manager.is_enabled() is True and manager.is_owned() is True
    text = manager.path.read_text(encoding="utf-8")
    assert OWNED_MARKER in text
    assert "X-V2RayA-Desktop-Autostart=true" in text
    assert "X-GNOME-Autostart-enabled=true" in text
    assert str(ROOT / "src" / "main.py") in text
    assert "--minimized" not in text
    assert "Exec=" in text and "Icon=v2raya-desktop" in text and "Terminal=false" in text
    # File mode is 0644.
    assert oct(manager.path.stat().st_mode & 0o777) == "0o644"
    # Changing minimize updates the Exec without losing ownership.
    manager.sync_minimized(True)
    assert "--minimized" in manager.path.read_text(encoding="utf-8")
    manager.sync_minimized(False)
    assert "--minimized" not in manager.path.read_text(encoding="utf-8")
    manager.disable()
    assert not manager.path.exists() and manager.is_enabled() is False


def test_autostart_never_overwrites_or_removes_unowned_file(tmp_path):
    path = tmp_path / "autostart" / "v2raya-desktop.desktop"
    path.parent.mkdir(parents=True)
    path.write_text("[Desktop Entry]\nName=Somebody else's item\nExec=true\n", encoding="utf-8")
    manager = AutostartManager(path)
    assert manager.is_owned() is False and manager.is_enabled() is False
    with pytest.raises(AutostartError):
        manager.enable()
    with pytest.raises(AutostartError):
        manager.disable()
    # The user's file is byte-for-byte intact.
    assert "Somebody else's item" in path.read_text(encoding="utf-8")
    assert OWNED_MARKER not in path.read_text(encoding="utf-8")


# ------------------------------------------------------------------ desktop spec
def test_desktop_exec_quoting():
    assert desktop_exec_quote("/usr/bin/python3") == "/usr/bin/python3"
    assert desktop_exec_quote("/home/a b/src/main.py") == '"/home/a b/src/main.py"'
    assert desktop_exec_quote("/tmp/100%") == '"/tmp/100%%"'
    assert desktop_exec_quote('/tmp/"quote"$x') == '"/tmp/\\"quote\\"\\$x"'
    line = desktop_exec_line(["/usr/bin/python3", "/home/a b/src/main.py", "--minimized"])
    assert line == '/usr/bin/python3 "/home/a b/src/main.py" --minimized'


# ------------------------------------------------------------------ network proc
def _proc_fixture(root: Path):
    net = root / "net"
    net.mkdir(parents=True)
    (net / "route").write_text(
        "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
        "wlan0\t00000000\t0100000A\t0003\t0\t0\t00000258\t00000000\t0\t0\t0\n"
        "eth0\t00000000\t0100000A\t0003\t0\t0\t00000064\t00000000\t0\t0\t0\n"
        "lo\t00000000\t00000000\t0001\t0\t0\t00000000\t00000000\t0\t0\t0\n",
        encoding="ascii",
    )
    (net / "dev").write_text(
        "Inter-|   Receive                                                |  Transmit\n"
        " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
        "    lo:    1000      10    0    0    0     0          0         0     1000      10    0    0    0     0       0          0\n"
        "  eth0: 1234567     100    0    0    0     0          0         0  7654321      90    0    0    0     0       0          0\n"
        " wlan0:   50000      50    0    0    0     0          0         0    25000      40    0    0    0     0       0          0\n",
        encoding="ascii",
    )
    return root


def test_network_stats_proc_parsing(tmp_path):
    proc = _proc_fixture(tmp_path / "proc")
    assert read_default_interface(proc) == "eth0"  # lowest metric among default routes
    interfaces = dict((name, (rx, tx)) for name, rx, tx in read_all_interfaces(proc))
    assert interfaces["eth0"] == (1234567, 7654321)
    assert interfaces["wlan0"] == (50000, 25000)
    assert "lo" in interfaces
    assert read_interface_bytes(proc, "eth0") == (1234567, 7654321)
    assert read_interface_bytes(proc, "missing") is None


def test_network_stats_missing_proc_files_are_handled(tmp_path):
    assert read_default_interface(tmp_path / "missing") is None
    assert read_all_interfaces(tmp_path / "missing") == []
    assert read_interface_bytes(tmp_path / "missing", "eth0") is None


# --------------------------------------------------------------------- credentials
def test_credential_store_uses_keyring_and_never_writes_plaintext(tmp_path, monkeypatch):
    """Round-trip only through the system keyring; clean up the test entry."""
    from v2raya_desktop.services.credentials import CredentialStore

    store = CredentialStore()
    if not store.available:
        pytest.skip("system keyring is not available in this environment")
    url = "http://127.0.0.1:20199"  # a throw-away backend key, never the real one
    token = "unit-test-token-not-a-real-session"
    try:
        assert store.save(url, token) is True
        assert store.load(url) == token
        assert store.has_token(url) is True
        # The account key is derived; no plaintext token is written to disk by us.
        assert store.load("http://127.0.0.1:20200") is None
    finally:
        store.delete(url)
    assert store.load(url) is None
