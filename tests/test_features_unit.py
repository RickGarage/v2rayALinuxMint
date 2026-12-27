"""Unit tests for the added backend-settings and latency features.

Run with:  pytest -q tests/test_features_unit.py
No Qt event loop, backend or network is needed.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from v2raya_desktop.backend.models import ProxyPorts, Which
from v2raya_desktop.services.backend_settings import (
    API_SERVICES,
    PORT_KEYS,
    merge_ports,
    merge_setting,
    validate_ports_patch,
    validate_setting_patch,
)
from v2raya_desktop.services.latency import (
    HTTP_HIGH_MS,
    PING_HIGH_MS,
    HTTP,
    PING,
    LatencyResult,
    node_key,
    node_key_for_server,
    parse_latency,
    server_which,
)


# --------------------------------------------------------------------- settings
def test_valid_full_setting_patch_passes_and_coerces_ints():
    patch = {
        "logLevel": "debug",
        "tcpFastOpen": "no",
        "inboundSniffing": "http,tls",
        "transparent": "whitelist",
        "transparentType": "tproxy",
        "pacMode": "gfwlist",
        "muxOn": "yes",
        "mux": "16",
        "routeOnly": True,
        "subscriptionAutoUpdateMode": "auto_update_at_intervals",
        "subscriptionAutoUpdateIntervalHour": "6",
        "pacAutoUpdateMode": "auto_update",
        "pacAutoUpdateIntervalHour": "0",
        "tunAutoRoute": False,
        "tunProcessBackend": "ebpf",
        "tunBypassInterfaces": "docker*",
    }
    assert validate_setting_patch(patch) is None
    assert patch["mux"] == 16
    assert patch["subscriptionAutoUpdateIntervalHour"] == 6
    assert patch["pacAutoUpdateIntervalHour"] == 0


@pytest.mark.parametrize(
    "patch, fragment",
    [
        ({}, "No settings"),
        ({"notARealSetting": 1}, "Unsupported setting"),
        ({"logLevel": "verbose"}, "log level"),
        ({"tcpFastOpen": "maybe"}, "TCP Fast Open"),
        ({"inboundSniffing": "quic"}, "sniffing"),
        ({"transparent": "on"}, "operating mode"),
        ({"transparentType": "magic"}, "VPN implementation"),
        ({"pacMode": "bogus"}, "rule-port"),
        ({"proxyModeWhenSubscribe": "always"}, "update mode"),
        ({"subscriptionAutoUpdateMode": "daily"}, "automatic update"),
        ({"muxOn": "maybe"}, "Mux"),
        ({"mux": 0}, "Mux concurrency"),
        ({"muxOn": "yes", "mux": 1025}, "Mux concurrency"),
        ({"muxOn": "yes", "mux": "abc"}, "whole number"),
        ({"subscriptionAutoUpdateMode": "auto_update_at_intervals", "subscriptionAutoUpdateIntervalHour": 0}, "between 1 and 8760"),
        ({"subscriptionAutoUpdateMode": "auto_update_at_intervals", "subscriptionAutoUpdateIntervalHour": 9000}, "between 1 and 8760"),
        ({"pacAutoUpdateMode": "auto_update_at_intervals", "pacAutoUpdateIntervalHour": 0}, "between 1 and 8760"),
        ({"pacAutoUpdateMode": "none", "pacAutoUpdateIntervalHour": -1}, "between 0 and 8760"),
        ({"routeOnly": "yes"}, "switch"),
        ({"ipforward": 1}, "switch"),
        ({"tunProcessBackend": "nfqueue"}, "process backend"),
        ({"tunBypassInterfaces": 123}, "text field"),
    ],
)
def test_invalid_setting_patches_are_rejected(patch, fragment):
    error = validate_setting_patch(dict(patch))
    assert error is not None
    assert fragment.lower() in error.lower()


def test_mux_off_does_not_require_in_range_concurrency():
    # Turning Mux off is valid on its own; only an explicit mux value is range-checked.
    assert validate_setting_patch({"muxOn": "no"}) is None
    assert validate_setting_patch({"muxOn": "no", "mux": 0}) is not None


def test_merge_setting_preserves_unrelated_and_unknown_fields():
    fresh = {
        "logLevel": "info",
        "transparent": "close",
        "tunBypassInterfaces": "docker*",
        "dnsCacheSize": 1234,
        "someFutureField": {"nested": True},
    }
    patch = {"logLevel": "trace", "transparent": "proxy"}
    merged = merge_setting(fresh, patch)
    assert merged["logLevel"] == "trace"
    assert merged["transparent"] == "proxy"
    assert merged["tunBypassInterfaces"] == "docker*"
    assert merged["dnsCacheSize"] == 1234
    assert merged["someFutureField"] == {"nested": True}
    # fresh is untouched
    assert fresh["logLevel"] == "info"
    # keys outside the supported set are never injected by the desktop client
    assert merge_setting(fresh, {"invented": 1}) == fresh


def test_ports_validation_and_conflicts():
    assert validate_ports_patch({"socks5": 20179, "http": 20180}) is None
    assert validate_ports_patch({"socks5": 0, "http": 20171}) is None
    assert validate_ports_patch({"socks5": 20171, "http": 20171}) is not None
    assert validate_ports_patch({"socks5": 20171, "http": 20172, "socks5WithPac": 20171}) is not None
    assert validate_ports_patch({"socks5": 20170}, service_port=20170) is not None
    assert validate_ports_patch({"socks5": 20170, "api": {"port": 20170}}) is not None
    assert validate_ports_patch({"socks5": 65536}) is not None
    assert validate_ports_patch({"socks5": -1}) is not None
    assert validate_ports_patch({"socks5": "abc"}) is not None
    assert validate_ports_patch({"socks5": True}) is not None
    assert validate_ports_patch({"unknown": 1}) is not None
    assert validate_ports_patch({}) is not None
    assert validate_ports_patch({"api": "bad"}) is not None
    assert validate_ports_patch({"api": {"port": 10085, "services": "HandlerService"}}) is not None
    assert validate_ports_patch({"api": {"port": 10085, "services": ["HandlerService", "StatsService"]}}) is None
    # Unknown services reported by a newer backend are preserved, not rejected.
    assert validate_ports_patch({"api": {"port": 0, "services": ["HandlerService", "FutureService"]}}) is None


def test_ports_values_are_coerced_to_ints():
    patch = {"socks5": "20179", "http": 20180, "api": {"port": "10085"}}
    assert validate_ports_patch(patch) is None
    assert patch["socks5"] == 20179
    assert patch["api"]["port"] == 10085


def test_merge_ports_preserves_untouched_and_api_fields():
    fresh = {
        "socks5": 20170,
        "http": 20171,
        "socks5WithPac": 0,
        "httpWithPac": 20172,
        "vmess": 0,
        "api": {"port": 10085, "services": ["HandlerService", "LoggerService"]},
        "future": "kept-only-in-fresh",
    }
    merged = merge_ports(fresh, {"socks5": 20179, "api": {"services": ["HandlerService"]}})
    assert merged["socks5"] == 20179
    assert merged["http"] == 20171
    assert merged["httpWithPac"] == 20172
    assert merged["api"] == {"port": 10085, "services": ["HandlerService"]}
    assert fresh["socks5"] == 20170  # no mutation


def test_models_payloads_match_v2raya_api_shape():
    assert ProxyPorts().to_payload() == {
        "socks5": 20170,
        "http": 20171,
        "socks5WithPac": 20172,
        "httpWithPac": 0,
        "vmess": 0,
        "api": {"port": 0, "services": []},
    }
    ports = ProxyPorts.from_dict({"socks5": 1, "http": 2, "api": {"port": 10085, "services": ["LoggerService"]}})
    assert ports.loaded is True
    assert ports.api_port == 10085
    assert ports.api_services == ["LoggerService"]

    manual = Which(type="server", id=7, sub=0)
    assert manual.latency_payload() == {"id": 7, "_type": "server", "sub": None}
    sub_node = Which(type="subscriptionServer", id=3, sub=1)
    assert sub_node.latency_payload() == {"id": 3, "_type": "subscriptionServer", "sub": 1}


# ---------------------------------------------------------------------- latency
def test_node_keys_are_method_independent_and_subscription_aware():
    manual = Which(type="server", id=5, sub=3)  # sub is ignored for manual servers
    sub = Which(type="subscriptionServer", id=2, sub=1)
    assert node_key(manual) == ("server", 5, 0)
    assert node_key(sub) == ("subscriptionServer", 2, 1)
    assert node_key(manual) != node_key(sub)


def test_server_which_uses_zero_based_subscription_index():
    from v2raya_desktop.backend.models import ServerInfo

    manual = ServerInfo(id=4, type="server", name="M", address="m:443", net="vless", ping_latency="20ms")
    which = server_which(manual)
    assert (which.type, which.id, which.sub) == ("server", 4, 0)
    assert which.latency_payload()["sub"] is None
    sub_node = ServerInfo(id=4, type="subscriptionServer", name="S", address="s:443", net="vmess", sub_index=2)
    which2 = server_which(sub_node)
    assert (which2.type, which2.id, which2.sub) == ("subscriptionServer", 4, 2)
    assert which2.latency_payload()["sub"] == 2
    assert node_key_for_server(sub_node) == node_key(which2)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("45ms", ("success", 45, "")),
        (" 120 MS ", ("success", 120, "")),
        ("0ms", ("success", 0, "")),
        ("TIMEOUT", ("error", None, "timeout")),
        ("timeout: dial tcp: i/o timeout", ("error", None, "timeout")),
        ("UNSUPPORTED PROTOCOL", ("error", None, "unsupported")),
        ("BAD RESPONSE", ("error", None, "bad_response")),
        ("INVALID", ("error", None, "invalid")),
        ("NOT STABLE", ("error", None, "not_stable")),
        ("SYSTEM ERROR", ("error", None, "system_error")),
        ("dial tcp: lookup example.invalid: no such host", ("error", None, "dns")),
        ("", ("error", None, "no_result")),
        (None, ("error", None, "no_result")),
        ("something else went wrong", ("error", None, "failed")),
    ],
)
def test_parse_latency_classifies_real_backend_values(raw, expected):
    result = parse_latency(raw)
    assert (result.state, result.ms, result.error) == expected


def test_parse_latency_keeps_raw_detail_for_success_and_error():
    ok = parse_latency("120ms")
    assert ok.detail == "120ms"
    assert ok.ok and not ok.loading
    err = parse_latency("BAD RESPONSE")
    assert err.detail == "BAD RESPONSE"
    assert not err.ok and not err.loading


def test_latency_thresholds_are_positive_and_sane():
    assert 0 < PING_HIGH_MS < HTTP_HIGH_MS
    # Only display thresholds; ms remains the backend-reported integer.
    res = LatencyResult("success", PING_HIGH_MS, "", f"{PING_HIGH_MS}ms")
    assert res.ms == PING_HIGH_MS
    assert res.ok


def test_latency_result_loading_and_idle_defaults():
    idle = LatencyResult()
    assert idle.state == "idle" and not idle.loading and not idle.ok
    for state in ("queued", "testing"):
        assert LatencyResult(state).loading is True
        assert LatencyResult(state).ok is False


def test_port_keys_and_services_constants_match_api():
    assert set(PORT_KEYS) == {"socks5", "http", "socks5WithPac", "httpWithPac", "vmess"}
    assert API_SERVICES == ("HandlerService", "LoggerService", "StatsService")
