"""Real v2rayA backend settings: options, validation and merge helpers.

Everything here mirrors v2rayA 2.4.20's ``configure.Setting`` / ``Ports`` JSON
and its web UI options.  Values are never invented: a setting is only sent
after re-reading the current backend object and merging the user's changes
into it.  The backend remains the final authority on what it accepts.
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------- option values
LOG_LEVELS = ("trace", "debug", "info", "warn", "error")
TCP_FAST_OPEN = ("default", "yes", "no")
SNIFFING_OPTIONS = ("disable", "http,tls", "http,tls,quic")
AUTO_UPDATE_MODES = ("none", "auto_update", "auto_update_at_intervals")
PROXY_UPDATE_MODES = ("direct", "proxy", "pac")
TRANSPARENT_TYPES = ("tproxy", "redirect", "tun", "system_proxy")
# Values accepted by the Setting's transparent field:
#   close     = no transparent proxy (local SOCKS/HTTP "Proxy mode")
#   proxy     = all traffic through the proxy
#   whitelist = proxy everything except CN sites
#   gfwlist   = proxy only GFWList sites
#   pac       = follow the rule port's split mode
TRANSPARENT_POLICIES = ("proxy", "whitelist", "gfwlist", "pac")
PAC_MODES = ("whitelist", "gfwlist", "routingA", "custom")
TUN_PROCESS_BACKENDS = ("", "ebpf")
API_SERVICES = ("HandlerService", "LoggerService", "StatsService")

# Keys the desktop client may change through PUT /api/setting.
SETTING_KEYS = (
    "logLevel",
    "pacMode",
    "proxyModeWhenSubscribe",
    "pacAutoUpdateMode",
    "pacAutoUpdateIntervalHour",
    "subscriptionAutoUpdateMode",
    "subscriptionAutoUpdateIntervalHour",
    "tcpFastOpen",
    "muxOn",
    "mux",
    "inboundSniffing",
    "transparent",
    "ipforward",
    "routeOnly",
    "portSharing",
    "transparentType",
    "tproxyExcludedInterfaces",
    "tunBypassInterfaces",
    "tunAutoRoute",
    "tunRouteShellType",
    "tunRouteShellPath",
    "tunSetupScript",
    "tunTeardownScript",
    "tunProcessBackend",
    "tunExcludeProcesses",
)

PORT_KEYS = ("socks5", "http", "socks5WithPac", "httpWithPac", "vmess")
PORT_LABELS = {
    "socks5": "SOCKS5",
    "http": "HTTP",
    "socks5WithPac": "SOCKS5 + PAC",
    "httpWithPac": "HTTP + PAC",
    "vmess": "VMess / VLESS (gRPC)",
}
# TUN keys are only editable when the backend reports TinyTun support; they are
# still part of the full Setting and preserved by merge_setting().


def _int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a whole number.")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number.") from None
    if number < low or number > high:
        raise ValueError(f"{field} must be between {low} and {high}.")
    return number


def validate_setting_patch(patch: dict[str, Any]) -> str | None:
    """Return a human-readable error, or None when the patch is valid."""
    if not isinstance(patch, dict) or not patch:
        return "No settings were changed."
    unknown = [key for key in patch if key not in SETTING_KEYS]
    if unknown:
        return f"Unsupported setting: {unknown[0]}"
    try:
        if "logLevel" in patch and patch["logLevel"] not in LOG_LEVELS:
            return "Choose a supported log level."
        if "tcpFastOpen" in patch and patch["tcpFastOpen"] not in TCP_FAST_OPEN:
            return "TCP Fast Open must be default, on, or off."
        if "inboundSniffing" in patch and patch["inboundSniffing"] not in SNIFFING_OPTIONS:
            return "Choose a supported sniffing mode."
        if "transparent" in patch and patch["transparent"] not in ("close", *TRANSPARENT_POLICIES):
            return "Choose a supported operating mode."
        if "transparentType" in patch and patch["transparentType"] not in TRANSPARENT_TYPES:
            return "Choose a supported VPN implementation."
        if "pacMode" in patch and patch["pacMode"] not in PAC_MODES:
            return "Choose a supported rule-port mode."
        if "proxyModeWhenSubscribe" in patch and patch["proxyModeWhenSubscribe"] not in PROXY_UPDATE_MODES:
            return "Choose a supported update mode."
        for key in ("subscriptionAutoUpdateMode", "pacAutoUpdateMode"):
            if key in patch and patch[key] not in AUTO_UPDATE_MODES:
                return "Choose a supported automatic update mode."
        if "muxOn" in patch and patch["muxOn"] not in ("no", "yes"):
            return "Mux must be on or off."
        if "mux" in patch:
            patch["mux"] = _int(patch["mux"], "Mux concurrency", 1, 1024)
        if patch.get("muxOn") == "yes":
            mux = patch.get("mux")
            if mux is not None and not (1 <= int(mux) <= 1024):
                return "Mux concurrency must be between 1 and 1024."
        for key in ("subscriptionAutoUpdateIntervalHour", "pacAutoUpdateIntervalHour"):
            if key in patch:
                mode_key = "subscriptionAutoUpdateMode" if key.startswith("subscription") else "pacAutoUpdateMode"
                mode = patch.get(mode_key)
                is_intervals = mode == "auto_update_at_intervals"
                patch[key] = _int(patch[key], "Update interval", 1 if is_intervals else 0, 8760)
                if is_intervals and patch[key] < 1:
                    return "Update interval must be at least 1 hour."
        for key in ("ipforward", "routeOnly", "portSharing", "tunAutoRoute"):
            if key in patch:
                if not isinstance(patch[key], bool):
                    return "That switch has an invalid value."
        for key in (
            "tproxyExcludedInterfaces",
            "tunBypassInterfaces",
            "tunExcludeProcesses",
            "tunRouteShellType",
            "tunRouteShellPath",
            "tunSetupScript",
            "tunTeardownScript",
        ):
            if key in patch and not isinstance(patch[key], str):
                return "That text field has an invalid value."
        if "tunProcessBackend" in patch and patch["tunProcessBackend"] not in TUN_PROCESS_BACKENDS:
            return "Choose a supported TUN process backend."
    except ValueError as exc:
        return str(exc)
    return None


def merge_setting(fresh: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the fresh backend Setting with only `patch` keys changed."""
    merged = dict(fresh or {})
    for key in SETTING_KEYS:
        if key in patch:
            merged[key] = patch[key]
    return merged


def validate_ports_patch(patch: dict[str, Any], *, service_port: int | None = None) -> str | None:
    """Validate port values, uniqueness and conflict with the v2rayA web port."""
    if not isinstance(patch, dict) or not patch:
        return "No ports were changed."
    allowed = set(PORT_KEYS) | {"api"}
    unknown = [k for k in patch if k not in allowed]
    if unknown:
        return f"Unsupported port setting: {unknown[0]}"
    values: dict[str, int] = {}
    for key in PORT_KEYS:
        if key in patch:
            try:
                number = _int(patch[key], PORT_LABELS[key], 0, 65535)
            except ValueError as exc:
                return str(exc)
            patch[key] = number
            values[key] = number
    api = patch.get("api")
    if api is not None:
        if not isinstance(api, dict):
            return "The API port settings are invalid."
        if "port" in api:
            try:
                api["port"] = _int(api["port"], "v2ray API port", 0, 65535)
            except ValueError as exc:
                return str(exc)
            values["api port"] = api["port"]
        services = api.get("services")
        if services is not None:
            if not isinstance(services, list) or any(not isinstance(item, str) for item in services):
                return "The API services list is invalid."
            # Unknown-but-real services reported by the backend are preserved;
            # only known services are offered as checkboxes in the UI.
    enabled = [(label, value) for label, value in values.items() if value]
    seen: dict[int, str] = {}
    for label, value in enabled:
        if value in seen:
            return f"{seen[value]} and {label} both use port {value}. Give each enabled port a unique number."
        seen[value] = label
    if service_port and service_port in seen:
        return f"{seen[service_port]} uses port {service_port}, which is the v2rayA web service port. Choose another port."
    return None


def merge_ports(fresh: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the fresh backend Ports with only `patch` keys changed."""
    merged: dict[str, Any] = {}
    source = fresh if isinstance(fresh, dict) else {}
    for key in PORT_KEYS:
        merged[key] = int(source.get(key) or 0)
    api_source = source.get("api") if isinstance(source.get("api"), dict) else {}
    merged["api"] = {
        "port": int(api_source.get("port") or 0),
        "services": list(api_source.get("services") or []) if isinstance(api_source.get("services"), list) else [],
    }
    for key in PORT_KEYS:
        if key in patch:
            merged[key] = int(patch[key])
    if "api" in patch and isinstance(patch["api"], dict):
        if "port" in patch["api"]:
            merged["api"]["port"] = int(patch["api"]["port"])
        if "services" in patch["api"]:
            merged["api"]["services"] = list(patch["api"]["services"])
    return merged
