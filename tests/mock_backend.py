#!/usr/bin/env python3
"""A faithful, test-only mock of the v2rayA 2.4.20 HTTP API.

It mirrors the endpoints and payload shapes the real backend uses so the GUI
can be exercised end-to-end without touching the live v2rayA service or the
user's real connection.  It is never imported by the application itself.

Run standalone:
    python3 tests/mock_backend.py --port 20197
Test-only control endpoints live under /__mock/.
"""
from __future__ import annotations

import argparse
import copy
import json
import secrets
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

DEFAULT_PORTS = {
    "socks5": 20170,
    "http": 20171,
    "socks5WithPac": 0,
    "httpWithPac": 20172,
    "vmess": 0,
    "api": {"port": 0, "services": []},
}

DEFAULT_SETTING = {
    "logLevel": "info",
    "pacMode": "whitelist",
    "proxyModeWhenSubscribe": "direct",
    "pacAutoUpdateMode": "none",
    "pacAutoUpdateIntervalHour": 0,
    "subscriptionAutoUpdateMode": "none",
    "subscriptionAutoUpdateIntervalHour": 0,
    "tcpFastOpen": "default",
    "muxOn": "no",
    "mux": 8,
    "inboundSniffing": "http,tls,quic",
    "transparent": "close",
    "transparentType": "redirect",
    "ipforward": False,
    "routeOnly": False,
    "portSharing": False,
    "tproxyExcludedInterfaces": "docker*,veth*,wg*,ppp*,br-*",
    "tunBypassInterfaces": "",
    "tunAutoRoute": True,
    "tunRouteShellType": "",
    "tunRouteShellPath": "",
    "tunSetupScript": "",
    "tunTeardownScript": "",
    "tunProcessBackend": "",
    "tunExcludeProcesses": "",
    # Not editable in the desktop Settings UI, but present in v2rayA's Setting;
    # the mock keeps them so a partial PUT can be detected.
    "dnsListenAddr": "0.0.0.0:52353",
    "dnsCacheEnabled": True,
    "dnsCacheSize": 4096,
    "dnsCacheMinTTL": 60,
    "dnsCacheMaxTTL": 86400,
    "dnsPrefetch": True,
    "dnsNegativeCache": True,
}

ROUTING_A_DEFAULT = """default: proxy
# write your own rules below
domain(domain:mail.qq.com)->direct

domain(geosite:google-scholar)->proxy
domain(geosite:category-scholar-!cn, geosite:category-scholar-cn)->direct
domain(geosite:geolocation-!cn, geosite:google)->proxy
domain(geosite:cn)->direct
ip(geoip:hk,geoip:mo)->proxy
"""


def seed_state() -> dict[str, Any]:
    return {
        "has_accounts": True,
        "username": "admin",
        "password": "v2raya-demo",
        "tokens": set(),
        "running": False,
        "network_paused": False,
        "ports": copy.deepcopy(DEFAULT_PORTS),
        "setting": copy.deepcopy(DEFAULT_SETTING),
        "servers": [
            {"id": 1, "name": "Reykjavik Edge", "address": "reykjavik.example.net:443", "net": "vless", "pingLatency": "42ms"},
            {"id": 2, "name": "Oslo Relay", "address": "oslo.example.net:8443", "net": "vmess", "pingLatency": ""},
            {"id": 3, "name": "Tokyo Core", "address": "tokyo.example.net:443", "net": "trojan", "pingLatency": "118ms"},
        ],
        "subscriptions": [
            {
                "id": 1,
                "remarks": "Aurora Network",
                "host": "sub.aurora.example",
                "address": "https://sub.aurora.example/feed/secret-token-value",
                "status": "2026-12-26 04:10:00",
                "info": "download: 8.42 GB; upload: 1.37 GB; total: 100 GB; expire: 2027-01-15 00:00 UTC",
                "servers": [
                    {"id": 1, "name": "Amsterdam-01", "address": "ams-01.aurora.example:443", "net": "vless", "pingLatency": "31ms"},
                    {"id": 2, "name": "Frankfurt-02", "address": "fra-02.aurora.example:443", "net": "vmess", "pingLatency": "54ms"},
                    {"id": 3, "name": "London-03", "address": "lon-03.aurora.example:443", "net": "trojan", "pingLatency": "61ms"},
                ],
            },
            {
                "id": 2,
                "remarks": "Field Notes",
                "host": "nodes.fieldnotes.example",
                "address": "https://nodes.fieldnotes.example/sub",
                "status": "2026-12-25 18:22:00",
                "info": "",
                "servers": [
                    {"id": 1, "name": "Montréal", "address": "mtl.fieldnotes.example:443", "net": "vless", "pingLatency": "88ms"},
                    {"id": 2, "name": "New York", "address": "nyc.fieldnotes.example:8443", "net": "vmess", "pingLatency": ""},
                ],
            },
        ],
        "connected": [
            {"id": 1, "_type": "subscriptionServer", "sub": 0, "outbound": "proxy", "pingLatency": "31ms"}
        ],
        "fail_next": None,
        # Persistent per-endpoint failures, e.g. {"PUT /api/setting": "permission denied"}.
        # Unlike fail_next these do not affect unrelated poll/refresh requests.
        "fail_routes": {},
        "routing_a": ROUTING_A_DEFAULT,
        "domains_excluded": "",
        "local_gfwlist_version": "2026-12-20",
        "last_gfw_download_link": "",
        "remote_gfwlist_version": "2026-12-26",
        # Test knob: metadata string attached to the next subscription import.
        # Empty means "no provider metadata", which the UI must show honestly.
        "import_subscription_info": "",
        # Test knob: metadata string applied by PUT /api/subscription when
        # refreshing an existing group. None keeps the existing info.
        "refresh_subscription_info": None,
        # Test knobs for /api/pingLatency and /api/httpLatency.
        # Keys: "server:<id>" or "sub:<sub_index>:<node_id>".
        "latency": {"ping": {}, "http": {}},
        "latency_delay": 0.0,
        # Version capabilities (tests can flip these to exercise unsupported paths).
        "tinytun_supported": True,
        "lite": 0,
        "is_root": True,
    }


class MockState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.state = seed_state()
        self.request_log: list[dict[str, Any]] = []

    def reset(self, *, tokens: bool = False) -> None:
        with self.lock:
            old_tokens = set(self.state["tokens"]) if tokens else set()
            self.state = seed_state()
            self.state["tokens"] = old_tokens
            self.request_log = []

    def touch_payload(self) -> dict[str, Any]:
        s = self.state
        servers = [dict(srv, _type="server") for srv in s["servers"]]
        subs = []
        for i, sub in enumerate(s["subscriptions"]):
            servers_out = [dict(srv, _type="subscriptionServer") for srv in sub["servers"]]
            subs.append(
                {
                    "id": i + 1,
                    "remarks": sub.get("remarks", ""),
                    "host": sub.get("host", ""),
                    "address": sub.get("address", ""),
                    "status": sub.get("status", ""),
                    "info": sub.get("info", ""),
                    "autoSelect": False,
                    "_type": "subscription",
                    "servers": servers_out,
                }
            )
        return {
            "running": s["running"],
            "networkPaused": s["network_paused"],
            "touch": {
                "servers": servers,
                "subscriptions": subs,
                "connectedServer": copy.deepcopy(s["connected"]),
            },
        }

    def auth_ok(self, header: str | None) -> bool:
        if not header:
            return False
        token = header.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        return token in self.state["tokens"]

    def login(self, username: str, password: str) -> tuple[int, dict[str, Any]]:
        s = self.state
        if not s["has_accounts"]:
            return 401, {"code": "FAIL", "message": None, "data": {"first": True}}
        if not s["has_accounts"] or username.strip() != s["username"] or password != s["password"]:
            time.sleep(0.15)
            return 200, {"code": "FAIL", "message": "wrong username or password", "data": None}
        token = "mock-jwt-" + secrets.token_urlsafe(18)
        s["tokens"].add(token)
        return 200, {"code": "SUCCESS", "message": None, "data": {"token": token}}

    def sync_ids(self) -> None:
        s = self.state
        for i, srv in enumerate(s["servers"]):
            srv["id"] = i + 1
        for i, sub in enumerate(s["subscriptions"]):
            sub["id"] = i + 1
            for j, srv in enumerate(sub["servers"]):
                srv["id"] = j + 1

    def selected_proxy(self) -> list[dict[str, Any]]:
        return [w for w in self.state["connected"] if (w.get("outbound") or "proxy") == "proxy"]

    def find_which_server(self, which: dict[str, Any]) -> dict[str, Any] | None:
        """Resolve a latency `which` (server or subscriptionServer)."""
        typ = str(which.get("_type") or which.get("type") or "server")
        try:
            ident = int(which.get("id") or 0)
        except (TypeError, ValueError):
            return None
        if typ == "subscriptionServer":
            try:
                sub_i = int(which.get("sub") if which.get("sub") is not None else 0)
            except (TypeError, ValueError):
                return None
            if 0 <= sub_i < len(self.state["subscriptions"]):
                nodes = self.state["subscriptions"][sub_i]["servers"]
                if 1 <= ident <= len(nodes):
                    return nodes[ident - 1]
            return None
        if typ == "server":
            if 1 <= ident <= len(self.state["servers"]):
                return self.state["servers"][ident - 1]
        return None

    @staticmethod
    def which_key(which: dict[str, Any]) -> str:
        typ = str(which.get("_type") or which.get("type") or "server")
        ident = int(which.get("id") or 0)
        if typ == "subscriptionServer":
            return f"sub:{int(which.get('sub') or 0)}:{ident}"
        return f"server:{ident}"

    def latency_value(self, method: str, which: dict[str, Any]) -> str:
        s = self.state
        key = self.which_key(which)
        table = s.get("latency", {}).get(method, {})
        if key in table:
            return str(table[key])
        srv = self.find_which_server(which)
        if method == "ping":
            if srv and srv.get("pingLatency"):
                return str(srv["pingLatency"])
            return "TIMEOUT"
        # Deterministic default HTTP latency; tests override per key when needed.
        ident = int(which.get("id") or 1)
        return f"{90 + 15 * ident}ms"

    def validate_ports_object(self, body: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if not isinstance(body, dict):
            return None, "bad request"
        api_raw = body.get("api") if isinstance(body.get("api"), dict) else {}
        services = api_raw.get("services") if isinstance(api_raw.get("services"), list) else []
        try:
            new = {
                "socks5": int(body.get("socks5") or 0),
                "http": int(body.get("http") or 0),
                "socks5WithPac": int(body.get("socks5WithPac") or 0),
                "httpWithPac": int(body.get("httpWithPac") or 0),
                "vmess": int(body.get("vmess") or 0),
                "api": {"port": int(api_raw.get("port") or 0), "services": [str(x) for x in services]},
            }
        except (TypeError, ValueError):
            return None, "bad request: invalid port"
        values = [new[k] for k in ("socks5", "http", "socks5WithPac", "httpWithPac", "vmess")] + [new["api"]["port"]]
        if any((not isinstance(v, int)) or v < 0 or v > 65535 for v in values):
            return None, "bad request: invalid port"
        enabled = [v for v in values if v]
        if len(enabled) != len(set(enabled)):
            return None, "ports duplicate. check it"
        if 2017 in enabled:
            return None, "listen tcp :2017: bind: address already in use"
        return new, ""

    def find_server(self, which: dict[str, Any]) -> dict[str, Any] | None:
        try:
            ident = int(which.get("id", 0))
        except (TypeError, ValueError):
            return None
        if which.get("_type") == "subscriptionServer":
            sub_i = int(which.get("sub", 0))
            if 0 <= sub_i < len(self.state["subscriptions"]):
                srv = self.state["subscriptions"][sub_i]["servers"]
                if 1 <= ident <= len(srv):
                    return srv[ident - 1]
            return None
        if which.get("_type") == "server":
            if 1 <= ident <= len(self.state["servers"]):
                return self.state["servers"][ident - 1]
        return None


class MockHandler(BaseHTTPRequestHandler):
    server_version = "MockV2RayA/2.4.20"
    # HTTP/1.0 closes each connection after a response, which makes stopping
    # the mock a reliable simulation of the backend going offline even when
    # the Qt client has keep-alive pooling enabled.
    protocol_version = "HTTP/1.0"
    state: MockState

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if getattr(self.server, "verbose", False):  # type: ignore[attr-defined]
            super().log_message(fmt, *args)

    # ------------------------------------------------------------- utilities
    def _send(self, status: int, body: Any, content_type: str = "application/json; charset=utf-8") -> None:
        if isinstance(body, (dict, list)):
            raw = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            raw = body.encode("utf-8")
        else:
            raw = body or b""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _success(self, data: Any = None) -> None:
        self._send(200, {"code": "SUCCESS", "message": None, "data": data})

    def _fail(self, message: str, status: int = 200) -> None:
        self._send(status, {"code": "FAIL", "message": message, "data": None})

    def _read_json(self) -> Any:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return None

    def _authorized(self) -> bool:
        return self.state.auth_ok(self.headers.get("Authorization"))

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        if not self.state.state["has_accounts"]:
            self._send(401, {"code": "FAIL", "message": None, "data": {"first": True}})
        else:
            header = self.headers.get("Authorization")
            self._send(401, {"code": "FAIL", "message": "no token present in request" if not header else "expired token", "data": None})
        return False

    def _log(self, method: str, path: str) -> None:
        with self.state.lock:
            self.state.request_log.append({"method": method, "path": path, "time": time.time()})
            if len(self.state.request_log) > 500:
                self.state.request_log = self.state.request_log[-500:]

    # ------------------------------------------------------------- dispatch
    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def _dispatch(self, method: str) -> None:
        path = urlsplit(self.path).path
        self._log(method, path)
        try:
            self._route(method, path)
        except Exception as exc:  # pragma: no cover - defensive
            self._send(500, {"code": "FAIL", "message": f"mock error: {type(exc).__name__}", "data": None})

    def _route(self, method: str, path: str) -> None:
        st = self.state
        with st.lock:
            s = st.state

            # ---- test controls (not part of v2rayA) ----
            if path.startswith("/__mock/"):
                self._control(method, path)
                return

            if path == "/api/version" and method == "GET":
                self._success(
                    {
                        "version": "2.4.20",
                        "remoteVersion": "2.2.7.1",
                        "foundNew": False,
                        "coreVersionValid": True,
                        "coreVersionErr": "",
                        "hasAccounts": bool(s["has_accounts"]),
                        "isRoot": bool(s.get("is_root", True)),
                        "lastKernelExit": "running" if s["running"] else "stopped",
                        "os": "linux",
                        "serviceValid": True,
                        "tinytunSupported": bool(s.get("tinytun_supported", True)),
                        "v5": True,
                        "variant": "V2rayaCore",
                        "lite": int(s.get("lite", 0)),
                    }
                )
                return
            if path == "/api/account" and method == "GET":
                self._success({"hasAnyAccounts": bool(s["has_accounts"])})
                return
            if path == "/api/account" and method == "POST":
                body = self._read_json()
                if body is None:
                    self._fail("bad request")
                    return
                if s["has_accounts"]:
                    self._fail("register closed")
                    return
                username = str(body.get("username", "")).strip()
                password = str(body.get("password", ""))
                if not username or not (6 <= len(password) <= 32):
                    self._fail("length of password should be between 6 and 32")
                    return
                s["username"], s["password"], s["has_accounts"] = username, password, True
                token = "mock-jwt-" + secrets.token_urlsafe(18)
                s["tokens"].add(token)
                self._success({"token": token})
                return
            if path == "/api/login" and method == "POST":
                body = self._read_json()
                if body is None:
                    self._fail("bad request")
                    return
                status, payload = st.login(str(body.get("username", "")), str(body.get("password", "")))
                self._send(status, payload)
                return

            failure = s.get("fail_next")
            if failure:
                s["fail_next"] = None
                self._fail(str(failure))
                return

            # ---- everything below requires auth ----
            if not self._require_auth():
                return

            route_failure = (s.get("fail_routes") or {}).get(f"{method} {path}")
            if route_failure:
                self._fail(str(route_failure))
                return

            if path == "/api/touch" and method == "GET":
                self._success(st.touch_payload())
                return
            if path == "/api/touch" and method == "DELETE":
                body = self._read_json() or {}
                touches = body.get("touches") or []
                if not touches:
                    self._fail("bad request")
                    return
                self._delete_touches(touches)
                self._success(st.touch_payload())
                return
            if path == "/api/ports" and method == "GET":
                self._success(copy.deepcopy(s["ports"]))
                return
            if path == "/api/ports" and method == "PUT":
                body = self._read_json()
                if not isinstance(body, dict):
                    self._fail("bad request")
                    return
                new_ports, err = st.validate_ports_object(body)
                if err:
                    self._fail(err)
                    return
                s["ports"] = new_ports
                if s["running"]:
                    time.sleep(0.05)
                self._success({"vmessLink": "vmess://mock-link"} if new_ports["vmess"] > 0 else None)
                return
            if path == "/api/setting" and method == "GET":
                self._success({"setting": copy.deepcopy(s["setting"]), "localGFWListVersion": s.get("local_gfwlist_version", "")})
                return
            if path == "/api/setting" and method == "PUT":
                body = self._read_json()
                if not isinstance(body, dict):
                    self._fail("bad request")
                    return
                # v2rayA binds the payload into a full Setting struct: missing
                # fields fall back to defaults, so a partial PUT is detectable.
                new_setting = copy.deepcopy(DEFAULT_SETTING)
                for key, value in body.items():
                    if key in new_setting:
                        new_setting[key] = value
                if new_setting.get("muxOn") == "yes":
                    try:
                        mux = int(new_setting.get("mux"))
                    except (TypeError, ValueError):
                        mux = 0
                    if not (1 <= mux <= 1024):
                        self._fail("mux should be between 1 and 1024")
                        return
                if new_setting.get("transparent") not in ("close", "proxy", "whitelist", "gfwlist", "pac"):
                    self._fail("bad request: invalid transparent mode")
                    return
                if new_setting.get("transparentType") not in ("tproxy", "redirect", "tun", "system_proxy"):
                    self._fail("bad request: invalid transparent type")
                    return
                if new_setting.get("inboundSniffing") not in ("disable", "http,tls", "http,tls,quic"):
                    self._fail("bad request: invalid inbound sniffing")
                    return
                s["setting"] = new_setting
                if s["running"]:
                    time.sleep(0.05)
                self._success(None)
                return
            if path == "/api/routingA" and method == "GET":
                self._success({"routingA": s.get("routing_a", "")})
                return
            if path == "/api/routingA" and method == "PUT":
                body = self._read_json()
                if not isinstance(body, dict) or not isinstance(body.get("routingA"), str):
                    self._fail("bad request")
                    return
                text = body["routingA"]
                if "invalid" in text.lower() or text.count("(") != text.count(")"):
                    self._fail("RoutingA parse error: invalid rule syntax")
                    return
                s["routing_a"] = text
                self._success(None)
                return
            if path == "/api/domainsExcluded" and method == "GET":
                self._success({"domains": s.get("domains_excluded", "")})
                return
            if path == "/api/domainsExcluded" and method == "PUT":
                body = self._read_json()
                if not isinstance(body, dict) or not isinstance(body.get("domains"), str):
                    self._fail("bad request")
                    return
                s["domains_excluded"] = body["domains"]
                self._success(None)
                return
            if path == "/api/remoteGFWListVersion" and method == "GET":
                self._success({"remoteGFWListVersion": s.get("remote_gfwlist_version", "")})
                return
            if path == "/api/gfwList" and method == "PUT":
                body = self._read_json()
                link = str((body or {}).get("downloadLink") or "")
                s["last_gfw_download_link"] = link
                if "invalid" in link.lower():
                    self._fail("failed to download GFWList: invalid link")
                    return
                time.sleep(0.05)
                s["local_gfwlist_version"] = "2026-12-26"
                self._success({"localGFWListVersion": s["local_gfwlist_version"]})
                return
            if path == "/api/gfwList" and method == "DELETE":
                s["local_gfwlist_version"] = ""
                self._success({})
                return
            if path in ("/api/pingLatency", "/api/httpLatency") and method == "GET":
                method_name = "ping" if path.endswith("pingLatency") else "http"
                query = parse_qs(urlsplit(self.path).query)
                raw_whiches = (query.get("whiches") or [""])[0]
                try:
                    whiches = json.loads(raw_whiches) if raw_whiches else None
                except ValueError:
                    whiches = None
                if not isinstance(whiches, list) or not whiches:
                    self._fail("bad request")
                    return
                delay = float(s.get("latency_delay") or 0)
                if delay > 0:
                    time.sleep(min(delay, 30.0))
                results: list[dict[str, Any]] = []
                for which in whiches:
                    if not isinstance(which, dict):
                        self._fail("bad request")
                        return
                    typ = str(which.get("_type") or which.get("type") or "server")
                    if typ not in ("server", "subscriptionServer"):
                        self._fail("bad request: invalid touch type")
                        return
                    if st.find_which_server(which) is None:
                        self._fail("bad request: invalid index")
                        return
                    item = {
                        "id": int(which.get("id") or 0),
                        "_type": typ,
                        "outbound": "proxy",
                        "pingLatency": st.latency_value(method_name, which),
                    }
                    if typ == "subscriptionServer":
                        item["sub"] = int(which.get("sub") or 0)
                    results.append(item)
                self._success({"whiches": results})
                return
            if path == "/api/outbounds" and method == "GET":
                self._success({"outbounds": ["proxy"]})
                return
            if path == "/api/v2ray" and method == "POST":
                if not st.selected_proxy():
                    self._fail("failed: no server is selected. please select at least one server")
                    return
                s["running"] = True
                s["network_paused"] = False
                time.sleep(0.08)
                self._success(st.touch_payload())
                return
            if path == "/api/v2ray" and method == "DELETE":
                s["running"] = False
                s["network_paused"] = False
                time.sleep(0.05)
                self._success(st.touch_payload())
                return
            if path == "/api/outboundConnections" and method == "PUT":
                body = self._read_json()
                if not isinstance(body, dict):
                    self._fail("bad request")
                    return
                outbound = str(body.get("outbound") or "proxy")
                touches = body.get("touches") or []
                new_conns: list[dict[str, Any]] = []
                for raw in touches:
                    if not isinstance(raw, dict):
                        self._fail("bad request")
                        return
                    typ = raw.get("_type") or raw.get("type")
                    if typ not in ("server", "subscriptionServer"):
                        self._fail("bad request: invalid touch type")
                        return
                    item = {"id": int(raw.get("id") or 0), "_type": typ, "outbound": outbound}
                    if typ == "subscriptionServer":
                        item["sub"] = int(raw.get("sub") or 0)
                    if st.find_server(item) is None:
                        self._fail("bad request: invalid index")
                        return
                    # Duplicate protection, also keep the stored PingLatency.
                    if any(w.get("_type") == item["_type"] and w.get("id") == item["id"] and w.get("sub", 0) == item.get("sub", 0) and (w.get("outbound") or "proxy") == outbound for w in new_conns):
                        continue
                    item["pingLatency"] = st.find_server(item).get("pingLatency", "")
                    new_conns.append(item)
                s["connected"] = [w for w in s["connected"] if (w.get("outbound") or "proxy") != outbound] + new_conns
                if s["running"] and not st.selected_proxy():
                    s["running"] = False
                time.sleep(0.05)
                self._success(st.touch_payload())
                return
            if path == "/api/connection" and method == "POST":
                body = self._read_json() or {}
                typ = body.get("_type") or "server"
                item = {"id": int(body.get("id") or 0), "_type": typ, "outbound": body.get("outbound") or "proxy"}
                if typ == "subscriptionServer":
                    item["sub"] = int(body.get("sub") or 0)
                if st.find_server(item) is None:
                    self._fail("bad request: invalid index")
                    return
                key = (item["_type"], item["id"], item.get("sub", 0), item["outbound"])
                if not any((w.get("_type"), w.get("id"), w.get("sub", 0), w.get("outbound") or "proxy") == key for w in s["connected"]):
                    s["connected"].append(item)
                s["running"] = True
                s["network_paused"] = False
                self._success(st.touch_payload())
                return
            if path == "/api/connection" and method == "DELETE":
                body = self._read_json() or {}
                typ = body.get("_type") or "server"
                ident = int(body.get("id") or 0)
                sub = int(body.get("sub") or 0)
                outbound = body.get("outbound") or "proxy"
                s["connected"] = [
                    w
                    for w in s["connected"]
                    if not (w.get("_type") == typ and w.get("id") == ident and w.get("sub", 0) == sub and (w.get("outbound") or "proxy") == outbound)
                ]
                if s["running"] and not st.selected_proxy():
                    s["running"] = False
                self._success(st.touch_payload())
                return
            if path == "/api/import" and method == "POST":
                body = self._read_json()
                if not isinstance(body, dict) or not str(body.get("url") or "").strip():
                    self._fail("bad request")
                    return
                url = str(body["url"]).strip()
                if "invalid" in url.lower():
                    self._fail("failed to resolve subscription address: invalid link")
                    return
                time.sleep(0.06)
                lines = [line.strip() for line in url.splitlines() if line.strip()]
                if len(lines) > 1 or lines[0].startswith(("vmess://", "vless://", "ss://", "trojan://")):
                    for i, line in enumerate(lines):
                        scheme = line.split("://", 1)[0] if "://" in line else "vmess"
                        s["servers"].append(
                            {
                                "id": 0,
                                "name": f"Imported {scheme.upper()} {len(s['servers']) + 1}",
                                "address": f"imported-{len(s['servers']) + 1}.example.net:443",
                                "net": scheme,
                                "pingLatency": "",
                            }
                        )
                    st.sync_ids()
                    self._success(st.touch_payload())
                    return
                host = urlsplit(url).hostname or "import.example"
                new_servers = [
                    {"id": 1, "name": "Imported A", "address": f"a.{host}:443", "net": "vless", "pingLatency": ""},
                    {"id": 2, "name": "Imported B", "address": f"b.{host}:443", "net": "vmess", "pingLatency": ""},
                ]
                s["subscriptions"].append(
                    {
                        "id": 0,
                        "remarks": f"Imported · {host}",
                        "host": host,
                        "address": url,
                        "status": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "info": str(s.get("import_subscription_info") or ""),
                        "servers": new_servers,
                    }
                )
                st.sync_ids()
                self._success(st.touch_payload())
                return
            if path == "/api/subscription" and method == "PATCH":
                body = self._read_json() or {}
                sub_obj = body.get("subscription") if isinstance(body, dict) else None
                if not isinstance(sub_obj, dict):
                    self._fail("bad request")
                    return
                try:
                    idx = int(sub_obj.get("id", 0)) - 1
                except (TypeError, ValueError):
                    idx = -1
                if sub_obj.get("_type") != "subscription" or idx < 0 or idx >= len(s["subscriptions"]):
                    self._fail("bad request")
                    return
                sub = s["subscriptions"][idx]
                if "remarks" in sub_obj:
                    sub["remarks"] = str(sub_obj.get("remarks") or "")
                if "address" in sub_obj:
                    sub["address"] = str(sub_obj.get("address") or "")
                if "autoSelect" in sub_obj:
                    sub["autoSelect"] = bool(sub_obj.get("autoSelect"))
                time.sleep(0.04)
                self._success(st.touch_payload())
                return
            if path == "/api/subscription" and method == "PUT":
                body = self._read_json() or {}
                try:
                    idx = int(body.get("id", 0)) - 1
                except (TypeError, ValueError):
                    idx = -1
                if idx < 0 or idx >= len(s["subscriptions"]):
                    self._fail("bad request: ID exceed range")
                    return
                sub = s["subscriptions"][idx]
                sub["status"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                if s.get("refresh_subscription_info") is not None:
                    sub["info"] = str(s["refresh_subscription_info"])
                # Simulate provider refreshing: bump a node name so the UI shows a real change.
                if sub["servers"]:
                    sub["servers"][0]["name"] = sub["servers"][0]["name"].split(" (")[0] + " (refreshed)"
                time.sleep(0.06)
                self._success(st.touch_payload())
                return
            if path == "/api/account" and method == "PUT":
                self._fail("bad request")
                return

            self._send(404, "404 page not found", content_type="text/plain; charset=utf-8")

    def _delete_touches(self, touches: list[dict[str, Any]]) -> None:
        st = self.state
        s = st.state
        # Delete subscriptions first from the end, then standalone servers.
        sub_deletes: list[int] = []
        srv_deletes: list[int] = []
        for raw in touches:
            typ = raw.get("_type")
            try:
                ident = int(raw.get("id", 0))
            except (TypeError, ValueError):
                continue
            if typ == "subscription":
                sub_deletes.append(ident - 1)
            elif typ == "server":
                srv_deletes.append(ident - 1)
        for sub_idx in sorted(set(sub_deletes), reverse=True):
            if not (0 <= sub_idx < len(s["subscriptions"])):
                continue
            s["subscriptions"].pop(sub_idx)
            new_connected = []
            for w in s["connected"]:
                if w.get("_type") == "subscriptionServer":
                    if w.get("sub") == sub_idx:
                        continue
                    if w.get("sub", 0) > sub_idx:
                        w = dict(w, sub=w.get("sub", 0) - 1)
                new_connected.append(w)
            s["connected"] = new_connected
        for srv_idx in sorted(set(srv_deletes), reverse=True):
            if not (0 <= srv_idx < len(s["servers"])):
                continue
            s["servers"].pop(srv_idx)
            s["connected"] = [w for w in s["connected"] if not (w.get("_type") == "server" and w.get("id") == srv_idx + 1)]
            for w in s["connected"]:
                if w.get("_type") == "server" and w.get("id", 0) > srv_idx + 1:
                    w["id"] = w["id"] - 1
        st.sync_ids()
        if s["running"] and not st.selected_proxy():
            s["running"] = False

    def _control(self, method: str, path: str) -> None:
        st = self.state
        s = st.state
        if path == "/__mock/state" and method == "GET":
            out = {
                "running": s["running"],
                "network_paused": s["network_paused"],
                "connected": copy.deepcopy(s["connected"]),
                "server_count": len(s["servers"]),
                "subscription_count": len(s["subscriptions"]),
                "has_accounts": s["has_accounts"],
                "server_names": [x["name"] for x in s["servers"]],
                "sub_names": [x["remarks"] for x in s["subscriptions"]],
                "setting": copy.deepcopy(s.get("setting")),
                "ports": copy.deepcopy(s.get("ports")),
                "routing_a": s.get("routing_a"),
                "domains_excluded": s.get("domains_excluded"),
                "local_gfwlist_version": s.get("local_gfwlist_version"),
                "requests": copy.deepcopy(st.request_log[-30:]),
            }
            self._send(200, out)
            return
        if path == "/__mock/reset" and method == "POST":
            body = self._read_json() or {}
            st.reset(tokens=bool(body.get("keep_tokens")))
            if "has_accounts" in body:
                s["has_accounts"] = bool(body["has_accounts"])
            if "empty" in body and body["empty"]:
                s["servers"] = []
                s["subscriptions"] = []
                s["connected"] = []
            self._success({"ok": True})
            return
        if path == "/__mock/expire" and method == "POST":
            s["tokens"].clear()
            self._success({"ok": True})
            return
        if path == "/__mock/config" and method == "POST":
            body = self._read_json() or {}
            if "running" in body:
                s["running"] = bool(body["running"])
            if "network_paused" in body:
                s["network_paused"] = bool(body["network_paused"])
            if "ports" in body and isinstance(body["ports"], dict):
                s["ports"].update(body["ports"])
            if "fail_next" in body:
                s["fail_next"] = body["fail_next"]
            if "has_accounts" in body:
                s["has_accounts"] = bool(body["has_accounts"])
            if "setting" in body and isinstance(body["setting"], dict):
                s["setting"].update(body["setting"])
            if "selected" in body and isinstance(body["selected"], list):
                s["connected"] = copy.deepcopy(body["selected"])
            if "routing_a" in body:
                s["routing_a"] = str(body["routing_a"])
            if "domains_excluded" in body:
                s["domains_excluded"] = str(body["domains_excluded"])
            if "local_gfwlist_version" in body:
                s["local_gfwlist_version"] = str(body["local_gfwlist_version"])
            if "remote_gfwlist_version" in body:
                s["remote_gfwlist_version"] = str(body["remote_gfwlist_version"])
            if "latency" in body and isinstance(body["latency"], dict):
                for method in ("ping", "http"):
                    if isinstance(body["latency"].get(method), dict):
                        s.setdefault("latency", {}).setdefault(method, {}).update(body["latency"][method])
            if "latency_delay" in body:
                s["latency_delay"] = float(body["latency_delay"] or 0)
            if "tinytun_supported" in body:
                s["tinytun_supported"] = bool(body["tinytun_supported"])
            if "fail_routes" in body and isinstance(body["fail_routes"], dict):
                s["fail_routes"] = {str(k): str(v) for k, v in body["fail_routes"].items() if v}
            if "lite" in body:
                s["lite"] = int(body["lite"] or 0)
            if "is_root" in body:
                s["is_root"] = bool(body["is_root"])
            self._success({"ok": True})
            return
        if path == "/__mock/rename" and method == "POST":
            body = self._read_json() or {}
            # Test helper: rename a standalone server to check live refresh.
            try:
                idx = int(body.get("index", 0))
                if 0 <= idx < len(s["servers"]):
                    s["servers"][idx]["name"] = str(body.get("name", "Renamed"))
            except (TypeError, ValueError):
                pass
            self._success({"ok": True})
            return
        self._send(404, {"code": "FAIL", "message": "unknown test control", "data": None})


class MockV2RayA:
    def __init__(self, port: int = 0, host: str = "127.0.0.1", verbose: bool = False) -> None:
        self.state = MockState()
        self.host = host
        self.port = int(port)
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.verbose = verbose

    @property
    def url(self) -> str:
        if self.httpd is not None:
            return f"http://{self.host}:{self.httpd.server_address[1]}"
        return f"http://{self.host}:{self.port}"

    def start(self) -> "MockV2RayA":
        handler = type("BoundMockHandler", (MockHandler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self.httpd.verbose = self.verbose  # type: ignore[attr-defined]
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True, name="mock-v2raya")
        self.thread.start()
        return self

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        if self.thread is not None:
            self.thread.join(timeout=2.0)
            self.thread = None

    # In-process convenience helpers
    def reset(self, **kwargs: Any) -> None:
        with self.state.lock:
            self.state.reset(tokens=bool(kwargs.get("keep_tokens")))
            s = self.state.state
            if "has_accounts" in kwargs:
                s["has_accounts"] = bool(kwargs["has_accounts"])
            if kwargs.get("empty"):
                s["servers"] = []
                s["subscriptions"] = []
                s["connected"] = []
            if "running" in kwargs:
                s["running"] = bool(kwargs["running"])
            if "selected" in kwargs:
                s["connected"] = copy.deepcopy(kwargs["selected"])

    def snapshot(self) -> dict[str, Any]:
        with self.state.lock:
            s = self.state.state
            return {
                "running": s["running"],
                "network_paused": s["network_paused"],
                "connected": copy.deepcopy(s["connected"]),
                "server_count": len(s["servers"]),
                "subscription_count": len(s["subscriptions"]),
                "has_accounts": s["has_accounts"],
                "tokens": len(s["tokens"]),
            }

    def expire_tokens(self) -> None:
        with self.state.lock:
            self.state.state["tokens"].clear()

    def __enter__(self) -> "MockV2RayA":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the test-only mock v2rayA backend")
    parser.add_argument("--port", type=int, default=20197)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--empty", action="store_true", help="start with no configurations")
    parser.add_argument("--no-accounts", action="store_true", help="start without an admin account")
    args = parser.parse_args()
    mock = MockV2RayA(port=args.port, verbose=args.verbose)
    mock.start()
    if args.empty:
        mock.reset(empty=True, keep_tokens=True)
    if args.no_accounts:
        mock.reset(has_accounts=False, keep_tokens=True)
    print(f"Mock v2rayA listening on {mock.url}", flush=True)
    print("Account: admin / v2raya-demo", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        mock.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
