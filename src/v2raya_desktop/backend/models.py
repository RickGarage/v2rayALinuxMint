"""Typed, defensive views of v2rayA's API payloads.

The shapes are based on v2rayA 2.4.20's actual server code:
  * /api/touch returns {running, networkPaused, touch: {servers, subscriptions, connectedServer}}
  * connectedServer entries are `configure.Which` objects
  * /api/ports returns the local inbound ports
  * subscription.info may carry provider quota text (from Subscription-Userinfo)
Nothing in this module invents data that the backend did not return.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

SERVER = "server"
SUBSCRIPTION = "subscription"
SUBSCRIPTION_SERVER = "subscriptionServer"
PROXY_OUTBOUND = "proxy"

DISPLAY_PROTOCOLS = {
    "vmess": "VMess",
    "vless": "VLESS",
    "ss": "Shadowsocks",
    "shadowsocks": "Shadowsocks",
    "ssr": "ShadowsocksR",
    "shadowsocksr": "ShadowsocksR",
    "trojan": "Trojan",
    "trojan-go": "Trojan-Go",
    "tuic": "TUIC",
    "hysteria": "Hysteria",
    "hysteria2": "Hysteria2",
    "hy2": "Hysteria2",
    "anytls": "AnyTLS",
    "wireguard": "WireGuard",
    "socks": "SOCKS5",
    "socks5": "SOCKS5",
    "http": "HTTP",
    "http2": "HTTP/2",
}


def normalize_touch_type(raw: Any) -> str:
    text = str(raw or "").strip().lower().replace("_", "").replace("-", "")
    if text in {"server", "servertype"}:
        return SERVER
    if text in {"subscription", "subscriptiontype"}:
        return SUBSCRIPTION
    if text in {"subscriptionserver", "subscriptionservertype"}:
        return SUBSCRIPTION_SERVER
    return str(raw or SERVER)


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return default


def as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


@dataclass
class VersionInfo:
    version: str = ""
    core_version_valid: bool = True
    core_version_err: str = ""
    last_kernel_exit: str = ""
    has_accounts: bool = True
    v5: bool = False
    is_root: bool = False
    os_name: str = ""
    tinytun_supported: bool = False
    lite: bool = False
    load_balance_valid: bool = True
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "VersionInfo":
        d = data or {}
        return cls(
            version=as_str(d.get("version")),
            core_version_valid=as_bool(d.get("coreVersionValid"), True),
            core_version_err=as_str(d.get("coreVersionErr")),
            last_kernel_exit=as_str(d.get("lastKernelExit")),
            has_accounts=as_bool(d.get("hasAccounts"), True),
            v5=as_bool(d.get("v5")),
            is_root=as_bool(d.get("isRoot")),
            os_name=as_str(d.get("os")),
            tinytun_supported=as_bool(d.get("tinytunSupported")),
            lite=as_bool(d.get("lite")),
            load_balance_valid=as_bool(d.get("loadBalanceValid"), True),
            raw=d,
        )

    @property
    def label(self) -> str:
        return f"v2rayA {self.version}".strip() if self.version else "v2rayA"


@dataclass
class ServerInfo:
    id: int
    type: str = SERVER
    name: str = ""
    address: str = ""
    net: str = ""
    ping_latency: str = ""
    sub_index: int = 0
    sub_label: str = ""
    sub_remarks: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, sub_index: int = 0, sub: "SubscriptionInfo | None" = None) -> "ServerInfo":
        d = raw or {}
        name = as_str(d.get("name")).strip()
        address = as_str(d.get("address")).strip()
        return cls(
            id=as_int(d.get("id")),
            type=normalize_touch_type(d.get("_type") or (SUBSCRIPTION_SERVER if sub is not None else SERVER)),
            name=name or address or "Unnamed server",
            address=address,
            net=as_str(d.get("net")).strip(),
            ping_latency=as_str(d.get("pingLatency")).strip(),
            sub_index=sub_index,
            sub_label=(sub.label if sub else ""),
            sub_remarks=(sub.remarks if sub else ""),
        )

    @property
    def display_name(self) -> str:
        return self.name or self.address or "Unnamed server"

    @property
    def protocol_label(self) -> str:
        return protocol_display(self.net)

    @property
    def is_subscription_server(self) -> bool:
        return self.type == SUBSCRIPTION_SERVER

    def latency_ms(self) -> int | None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*ms", self.ping_latency, re.IGNORECASE)
        if not m:
            return None
        try:
            return int(float(m.group(1)))
        except ValueError:
            return None

    def to_which(self, outbound: str = PROXY_OUTBOUND) -> "Which":
        return Which(
            type=self.type,
            id=self.id,
            sub=self.sub_index if self.type == SUBSCRIPTION_SERVER else 0,
            outbound=outbound or PROXY_OUTBOUND,
            ping_latency=self.ping_latency,
        )


@dataclass
class SubscriptionUsage:
    download_gb: float | None = None
    upload_gb: float | None = None
    total_gb: float | None = None
    expire: str = ""
    raw: str = ""
    # SIP008 subscriptions report only a used/remaining pair in v2rayA's info
    # string.  Keep those reported values separate from header-derived upload +
    # download totals so we never mistake one for the other.
    reported_used_gb: float | None = None
    reported_remaining_gb: float | None = None

    @property
    def used_gb(self) -> float | None:
        if self.reported_used_gb is not None:
            return self.reported_used_gb
        parts = [v for v in (self.download_gb, self.upload_gb) if v is not None]
        return sum(parts) if parts else None

    @property
    def remaining_gb(self) -> float | None:
        if self.reported_remaining_gb is not None:
            return self.reported_remaining_gb
        used = self.used_gb
        total = self.total_gb
        if used is None or total is None or total <= 0:
            return None
        return max(0.0, total - used)

    @property
    def percent(self) -> float | None:
        total = self.total_gb
        if total is None or total <= 0:
            return None
        used = self.used_gb
        if used is None and self.reported_remaining_gb is not None:
            used = max(0.0, total - self.reported_remaining_gb)
        if used is None:
            return None
        return max(0.0, min(100.0, used / total * 100.0))

    @property
    def has_data(self) -> bool:
        return (
            any(v is not None for v in (self.download_gb, self.upload_gb, self.total_gb, self.reported_used_gb, self.reported_remaining_gb))
            or bool(self.expire)
        )

    @property
    def expire_dt(self):
        """Return the expiration as a timezone-aware datetime in local time.

        v2rayA prints the header timestamp as ``YYYY-MM-DD HH:MM UTC``.  The
        date is converted to the system timezone for display; parsing failures
        return ``None`` rather than a guessed date.
        """
        raw = (self.expire or "").strip()
        if not raw:
            return None
        candidates = [raw, raw.replace(" UTC", "+00:00"), raw.replace("Z", "+00:00")]
        for candidate in candidates:
            try:
                dt = datetime.fromisoformat(candidate)
            except ValueError:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone()
        return None

    @property
    def expired(self) -> bool:
        dt = self.expire_dt
        return bool(dt is not None and dt < datetime.now().astimezone())

    def expire_local_text(self, fmt: str = "%B %d, %Y") -> str:
        dt = self.expire_dt
        return dt.strftime(fmt) if dt is not None else ""


_UNIT_TO_GB = {
    "b": 1e-9,
    "bytes": 1e-9,
    "kb": 1e-6,
    "kib": 1024**1 / 1e9,
    "mb": 1e-3,
    "mib": 1024**2 / 1e9,
    "gb": 1.0,
    "gib": 1024**3 / 1e9,
    "tb": 1000.0,
    "tib": 1024**4 / 1e9,
}


def _number_to_gb(value: str) -> float | None:
    m = re.search(r"([-+]?\d+(?:\.\d+)?)\s*([a-zA-Z]*)", value.strip())
    if not m:
        return None
    try:
        number = float(m.group(1))
    except ValueError:
        return None
    unit = (m.group(2) or "gb").lower()
    factor = _UNIT_TO_GB.get(unit)
    if factor is None:
        return None
    return number * factor


def parse_subscription_info(info: str) -> SubscriptionUsage | None:
    """Parse the quota string v2rayA builds from subscription metadata.

    v2rayA exposes the provider's ``Subscription-Userinfo`` header as a text
    field such as ``download: 8.42 GB; upload: 1.37 GB; total: 100 GB;
    expire: 2027-01-15 00:00 UTC``.  SIP008 subscriptions instead produce
    ``Used: 13.7 GiB | Remaining: 20 GiB`` in the same field.  Only fields
    actually present (and parseable) are returned; missing data never becomes
    a zero value.
    """
    text = (info or "").strip()
    if not text:
        return None
    usage = SubscriptionUsage(raw=text)
    found = False
    for field in re.split(r"[;|]", text):
        if ":" not in field:
            continue
        key, value = field.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if not value or not key:
            continue
        if key == "download":
            parsed = _number_to_gb(value)
            if parsed is not None:
                usage.download_gb = parsed
                found = True
        elif key == "upload":
            parsed = _number_to_gb(value)
            if parsed is not None:
                usage.upload_gb = parsed
                found = True
        elif key == "total":
            parsed = _number_to_gb(value)
            if parsed is not None:
                usage.total_gb = parsed
                found = True
        elif key in {"used", "usage"}:
            parsed = _number_to_gb(value)
            if parsed is not None:
                usage.reported_used_gb = parsed
                found = True
        elif key == "remaining":
            parsed = _number_to_gb(value)
            if parsed is not None:
                usage.reported_remaining_gb = parsed
                found = True
        elif key == "expire":
            # Keep only a value that actually parses as a timestamp; a
            # malformed date must not masquerade as real account metadata.
            candidate = SubscriptionUsage(expire=value)
            if candidate.expire_dt is not None:
                usage.expire = value
                found = True
    if usage.expire and usage.expire_dt is None:
        usage.expire = ""
    return usage if (found and usage.has_data) else None


@dataclass
class SubscriptionInfo:
    id: int
    index: int
    remarks: str = ""
    host: str = ""
    address: str = ""
    status: str = ""
    info: str = ""
    servers: list[ServerInfo] = field(default_factory=list)
    auto_select: bool = False
    usage: SubscriptionUsage | None = None

    @property
    def label(self) -> str:
        return self.remarks.strip() or self.host.strip() or f"Subscription {self.id}"

    @property
    def subtitle(self) -> str:
        if self.remarks.strip() and self.host.strip():
            return self.host.strip()
        return ""

    @property
    def server_count(self) -> int:
        return len(self.servers)

    @property
    def which(self) -> "Which":
        return Which(type=SUBSCRIPTION, id=self.id, sub=0, outbound=PROXY_OUTBOUND)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], index: int) -> "SubscriptionInfo":
        d = raw or {}
        sub = cls(
            id=as_int(d.get("id"), index + 1),
            index=index,
            remarks=as_str(d.get("remarks")).strip(),
            host=as_str(d.get("host")).strip(),
            address=as_str(d.get("address")).strip(),
            status=as_str(d.get("status")).strip(),
            info=as_str(d.get("info")).strip(),
            auto_select=as_bool(d.get("autoSelect")),
        )
        sub.usage = parse_subscription_info(sub.info)
        servers_raw = d.get("servers") or []
        if isinstance(servers_raw, list):
            for sraw in servers_raw:
                if isinstance(sraw, dict):
                    server = ServerInfo.from_dict(sraw, sub_index=index, sub=sub)
                    if server.id <= 0:
                        server.id = len(sub.servers) + 1
                    sub.servers.append(server)
        return sub


@dataclass
class Which:
    type: str = SERVER
    id: int = 0
    sub: int = 0
    outbound: str = PROXY_OUTBOUND
    ping_latency: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "Which | None":
        if not isinstance(raw, dict):
            return None
        typ = normalize_touch_type(raw.get("_type") or raw.get("type") or SERVER)
        ident = as_int(raw.get("id"))
        if ident <= 0 and typ != SUBSCRIPTION:
            return None
        outbound = as_str(raw.get("outbound")).strip() or PROXY_OUTBOUND
        return cls(
            type=typ,
            id=ident,
            sub=as_int(raw.get("sub")),
            outbound=outbound,
            ping_latency=as_str(raw.get("pingLatency")).strip(),
        )

    def key(self) -> tuple[str, int, int, str]:
        return (self.type, self.id, self.sub if self.type == SUBSCRIPTION_SERVER else 0, self.outbound)

    def identity_key(self) -> tuple[str, int, int]:
        return (self.type, self.id, self.sub if self.type == SUBSCRIPTION_SERVER else 0)

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "_type": self.type,
            "outbound": self.outbound or PROXY_OUTBOUND,
        }
        if self.type == SUBSCRIPTION_SERVER:
            payload["sub"] = self.sub
        return payload

    def latency_payload(self) -> dict[str, Any]:
        """Minimal `whiches` entry used by /api/pingLatency and /api/httpLatency.

        v2rayA's own web UI sends id/_type/sub only; `sub` is null for manual
        servers and zero-based for subscription nodes.
        """
        return {
            "id": self.id,
            "_type": self.type,
            "sub": self.sub if self.type == SUBSCRIPTION_SERVER else None,
        }


@dataclass
class Selection:
    which: Which
    name: str
    address: str
    net: str = ""
    ping_latency: str = ""
    source: str = "Manual configuration"
    resolved: bool = True
    outbound: str = PROXY_OUTBOUND
    is_subscription_server: bool = False
    subscription_label: str = ""

    @property
    def protocol_label(self) -> str:
        return protocol_display(self.net)

    @property
    def display_name(self) -> str:
        return self.name or self.address or "Unavailable selection"


@dataclass
class TouchData:
    servers: list[ServerInfo] = field(default_factory=list)
    subscriptions: list[SubscriptionInfo] = field(default_factory=list)
    connected: list[Which] = field(default_factory=list)

    @property
    def server_count(self) -> int:
        return len(self.servers) + sum(s.server_count for s in self.subscriptions)

    @property
    def has_any(self) -> bool:
        return bool(self.servers or any(s.servers for s in self.subscriptions))

    def all_servers(self) -> Iterable[ServerInfo]:
        yield from self.servers
        for sub in self.subscriptions:
            yield from sub.servers

    def server_for(self, server_id: int) -> ServerInfo | None:
        for s in self.servers:
            if s.id == server_id:
                return s
        return None

    def subscription_for(self, sub_index: int) -> SubscriptionInfo | None:
        if 0 <= sub_index < len(self.subscriptions):
            return self.subscriptions[sub_index]
        return None

    def subscription_by_id(self, sub_id: int) -> SubscriptionInfo | None:
        for sub in self.subscriptions:
            if sub.id == sub_id:
                return sub
        if 0 <= sub_id - 1 < len(self.subscriptions):
            return self.subscriptions[sub_id - 1]
        return None

    def resolve(self, which: Which) -> Selection:
        if which.type == SERVER:
            server = self.server_for(which.id)
            if server:
                return Selection(
                    which=which,
                    name=server.display_name,
                    address=server.address,
                    net=server.net,
                    ping_latency=which.ping_latency or server.ping_latency,
                    source="Manual configuration",
                    resolved=True,
                    outbound=which.outbound,
                )
        elif which.type == SUBSCRIPTION_SERVER:
            sub = self.subscription_for(which.sub)
            if sub:
                srv = next((s for s in sub.servers if s.id == which.id), None)
                if srv:
                    return Selection(
                        which=which,
                        name=srv.display_name,
                        address=srv.address,
                        net=srv.net,
                        ping_latency=which.ping_latency or srv.ping_latency,
                        source=sub.label,
                        resolved=True,
                        outbound=which.outbound,
                        is_subscription_server=True,
                        subscription_label=sub.label,
                    )
        elif which.type == SUBSCRIPTION:
            sub = self.subscription_by_id(which.id)
            if sub:
                return Selection(
                    which=which,
                    name=sub.label,
                    address=sub.host or "Subscription",
                    net="subscription",
                    source="Subscription group",
                    resolved=True,
                    outbound=which.outbound,
                    subscription_label=sub.label,
                )
        fallback = f"Entry #{which.id}"
        if which.type == SUBSCRIPTION_SERVER:
            fallback = f"Subscription node #{which.id}"
        return Selection(
            which=which,
            name=fallback,
            address="Not found in the current configuration list",
            resolved=False,
            outbound=which.outbound,
        )

    def selections(self) -> list[Selection]:
        return [self.resolve(w) for w in self.connected]

    def proxy_selections(self) -> list[Selection]:
        result = []
        for w in self.connected:
            if (w.outbound or PROXY_OUTBOUND) == PROXY_OUTBOUND:
                result.append(self.resolve(w))
        return result

    def primary_selection(self) -> Selection | None:
        proxy = self.proxy_selections()
        if proxy:
            return proxy[0]
        selections = self.selections()
        return selections[0] if selections else None

    def selected_keys(self, outbound: str | None = None) -> set[tuple[str, int, int, str]]:
        keys = set()
        for w in self.connected:
            if outbound is None or (w.outbound or PROXY_OUTBOUND) == outbound:
                keys.add(w.key())
        return keys

    def is_selected(self, server: ServerInfo, outbound: str = PROXY_OUTBOUND) -> bool:
        which = server.to_which(outbound)
        return which.key() in self.selected_keys(outbound)

    @classmethod
    def from_payload(cls, raw: dict[str, Any] | None) -> "TouchData":
        d = raw or {}
        servers_raw = d.get("servers") or []
        servers: list[ServerInfo] = []
        if isinstance(servers_raw, list):
            for sraw in servers_raw:
                if isinstance(sraw, dict):
                    srv = ServerInfo.from_dict(sraw)
                    if srv.id <= 0:
                        srv.id = len(servers) + 1
                    servers.append(srv)
        subs_raw = d.get("subscriptions") or []
        subscriptions: list[SubscriptionInfo] = []
        if isinstance(subs_raw, list):
            for i, sraw in enumerate(subs_raw):
                if isinstance(sraw, dict):
                    subscriptions.append(SubscriptionInfo.from_dict(sraw, i))
        connected_raw = d.get("connectedServer") or []
        if isinstance(connected_raw, dict):
            connected_raw = [connected_raw]
        connected: list[Which] = []
        if isinstance(connected_raw, list):
            for wraw in connected_raw:
                w = Which.from_dict(wraw)
                if w is not None:
                    connected.append(w)
        return cls(servers=servers, subscriptions=subscriptions, connected=connected)


@dataclass
class ProxyPorts:
    socks5: int = 20170
    http: int = 20171
    socks5_with_pac: int = 20172
    http_with_pac: int = 0
    vmess: int = 0
    api_port: int = 0
    api_services: list[str] = field(default_factory=list)
    loaded: bool = False

    @property
    def defaults(self) -> "ProxyPorts":
        return ProxyPorts()

    def to_payload(self) -> dict[str, Any]:
        """Whole object expected by PUT /api/ports (mirrors the web UI's payload)."""
        return {
            "socks5": int(self.socks5),
            "http": int(self.http),
            "socks5WithPac": int(self.socks5_with_pac),
            "httpWithPac": int(self.http_with_pac),
            "vmess": int(self.vmess),
            "api": {"port": int(self.api_port), "services": list(self.api_services)},
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ProxyPorts":
        d = raw or {}
        api = d.get("api") if isinstance(d.get("api"), dict) else {}
        services = api.get("services") if isinstance(api.get("services"), list) else []
        return cls(
            socks5=as_int(d.get("socks5"), 0),
            http=as_int(d.get("http"), 0),
            socks5_with_pac=as_int(d.get("socks5WithPac"), 0),
            http_with_pac=as_int(d.get("httpWithPac"), 0),
            vmess=as_int(d.get("vmess"), 0),
            api_port=as_int(api.get("port"), 0),
            api_services=[str(x) for x in services],
            loaded=True,
        )


@dataclass
class BackendSnapshot:
    running: bool = False
    network_paused: bool = False
    touch: TouchData = field(default_factory=TouchData)
    ports: ProxyPorts = field(default_factory=ProxyPorts)
    setting: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_touch_payload(cls, raw: dict[str, Any] | None) -> "BackendSnapshot":
        d = raw or {}
        touch_raw = d.get("touch") if isinstance(d.get("touch"), dict) else {}
        return cls(
            running=as_bool(d.get("running")),
            network_paused=as_bool(d.get("networkPaused")),
            touch=TouchData.from_payload(touch_raw),
        )


def protocol_display(net: str) -> str:
    key = (net or "").strip().lower()
    if not key:
        return "Unknown"
    return DISPLAY_PROTOCOLS.get(key, net.strip())


def parse_whiches_from_touch(payload: dict[str, Any] | None) -> tuple[bool, bool, TouchData]:
    """Return (running, network_paused, touch) from a /api/touch style payload."""
    d = payload or {}
    snap = BackendSnapshot.from_touch_payload(d)
    return snap.running, snap.network_paused, snap.touch
