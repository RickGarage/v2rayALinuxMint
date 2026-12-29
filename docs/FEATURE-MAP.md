# Feature → v2rayA backend mapping (v2rayA 2.4.20, API v5)

Investigation was done against v2rayA's router/controller/service source at tag `v2.4.20` and its bundled web UI, plus read-only checks of the installed service. All operations below are authenticated with the raw `Authorization` JWT, as before. Mutating operations were exercised only against `tests/mock_backend.py`; the live v2rayA was used read-only.

Legend: **Restart** = the backend rewrites/reloads the core config if v2rayA is currently running (`v2ray.UpdateV2RayConfig`), so a tunnel may blip; **No restart** = endpoint only stores data and takes effect later; **Perm** = requires the v2rayA process to have OS privileges (installed service runs as root).

## Server management and subscriptions

| User action | Endpoint | Payload | What v2rayA does | Permission / restart | Desktop behavior |
| --- | --- | --- | --- | --- | --- |
| Tabs, sources, search, List/Grid | `GET /api/touch` (poll/manual refresh) | — | Returns manual `servers`, `subscriptions[].servers`, counts, and `status`/`info` | Auth read | Client-side tabs (`All`/`Manual`/`Subscriptions`), source labels, List or responsive 1–3 column Grid; `servers_view_mode` and `servers_grid_columns` saved in local `settings.json`; no backend mutation |
| Add subscription | `POST /api/import` then `PATCH /api/subscription` | `{url}`; then `{subscription:{id,_type:"subscription",remarks,address,autoSelect}}` | Imports a new subscription group (nodes + metadata) and returns touch; PATCH stores the group name | Auth; backend network + import timeout (client 125 s); PATCH 35 s | `AddSubscriptionDialog`: validates http/https URL + name, refuses duplicate URL, imports, identifies the new group, names it; reports success only after import. Naming failure warns and leaves the group, never deletes it |
| Rename subscription | `PATCH /api/subscription` | Same shape with new `remarks`, unchanged address/autoSelect | Updates remarks only; identity/nodes/URL unchanged | Auth | `RenameSubscriptionDialog`; no request for an unchanged name |
| Refresh subscription | `PUT /api/subscription` | `{id,_type:"subscription"}` | Re-downloads feed; replaces the node list without duplicates; updates status/info (metadata); preserves group identity; may reload a running core if a connected node changed | Auth; up to 125 s | Confirmation dialog says provider contact + possible connection restart when in use; repeated refresh verified duplicate-free; auto-update remains backend Settings |
| Remove subscription | `DELETE /api/touch` | `{touches:[{id,_type:"subscription"}]}` | Removes group + imported nodes + URL record; disconnects if a node in it is selected; other groups/manual servers untouched | Auth | Confirmation spells out node + URL removal and manual-config safety; cancel sends nothing |
| Delete Selected (manual) | `DELETE /api/touch` | `{touches:[{id,_type:"server"}, …]}` | Removes the listed manual servers; disconnects if one is selected; subscriptions untouched | Auth | Selection mode only selects manual nodes; confirmation lists count/names; one request, duplicate-prevention, inline failure; success exits selection mode |
| Individual subscription node delete | — | — | **Unsupported:** `DELETE /api/touch` ignores `subscriptionServer` in 2.4.20 | — | Never attempted. Subscription checkboxes are disabled; hint directs user to group Remove. `controller.delete_configurations` rejects non-`server` touches |
| Subscription metadata | `GET /api/touch` → `subscriptions[].info`/`status` | — | `info` text from `Subscription-Userinfo` (`download/upload/total/expire`) or SIP008 (`Used/Remaining`); `status` = last update time | Auth read | Parsed locally; traffic/quota/remaining/expiry shown only when valid; UTC expiry converted to system local timezone; unavailable phrase otherwise; no local metadata cache |
| Group details | None | — | — | — | `SubscriptionDetailsDialog` is read-only and shows name/host/count/status/metadata/last update; full URL never shown |

## Server latency testing

| Control | Backend operation | Request | Returned | Restart / side effect | Perm |
| --- | --- | --- | --- | --- | --- |
| Ping one / batch Ping | `GET /api/pingLatency` | Query `whiches` = URL-encoded JSON array `[{"id":1,"_type":"server","sub":null}, …]` (subscription nodes use `_type:"subscriptionServer"`, `sub` = zero-based subscription index) | `data.whiches` = same entries with `pingLatency` set (e.g. `"42ms"`, `"TIMEOUT"`, DNS error text); `_type`/`id`/`sub` identify them | TCP connect to node host:port with 1 s timeout via the backend. Temporarily disables transparent proxy and restores it; does **not** save Ping results. | Backend's network access; temporary transparent-proxy change |
| HTTP one / batch HTTP | `GET /api/httpLatency` | Same `whiches` query; optional `testUrl` (defaults to `https://gstatic.com/generate_204`) | Same list; result is also in `pingLatency` (`"120ms"`, `"TIMEOUT"`, `"BAD RESPONSE"`, `"INVALID"`, `"NOT STABLE"`, `"UNSUPPORTED PROTOCOL"`, `"SYSTEM ERROR"`, or error text) | Starts a temporary test core and proxies through each node; if v2ray was already running it restarts the real config afterwards. Saves HTTP latencies to the node records. | Backend's network access; temporary core start/restart |
| Busy response | both | — | `FAIL` `"processing"` when another `updating` operation (import/delete/connection/version update/latency) is running | Backend serialises **all** latency/other `updating` operations | — |

Notes:
- The two endpoints are separate backend methods; HTTP results must never be derived from Ping results.
- Ping and HTTP results both use the legacy `pingLatency` JSON field in the returned `whiches`, so the desktop client stores them separately per node/method.
- The app's queue sends at most one latency request at a time and chunks batch requests to avoid overloading the backend.
- While a test runs, the app holds its mutation guard (`busy_action = "latency"`) so Connect/Disconnect/Add/Delete/Select and settings writes cannot collide with it. The app shows a persistent inline notice while the tunnel is connected and never opens a dialog or new window for a latency test; individual and batch tests execute directly and update the existing row in place.

## Settings (single `Setting` object: `GET /api/setting` → `{setting: {...}, localGFWListVersion: "YYYY-MM-DD"}`)

`PUT /api/setting` takes the **whole** `Setting` object (unknown keys are dropped; omitted fields fall back to defaults), validates Mux, writes IP forwarding if changed, stores, sets log level, restarts the core if running, and resets the GFWList/subscription auto-update tickers. The client therefore always re-reads the current object, merges only the fields being changed, sends the full merged object, then re-reads and refreshes state.

| UI category | Control | Setting field | Values | Restart | Notes / permissions |
| --- | --- | --- | --- | --- | --- |
| Operating mode | Proxy mode / VPN mode | `transparent` | Proxy = `"close"`; VPN = one of `"proxy"` (all traffic), `"whitelist"`, `"gfwlist"`, `"pac"` (follow rule port) | Restart | Transparent proxy requires privileges; backend is root (`isRoot` true). Proxy mode is local SOCKS/HTTP ports. |
| Operating mode | VPN implementation | `transparentType` | `"tproxy"` (UDP, no Docker), `"redirect"` (Docker-friendly, no UDP), `"tun"` (TinyTun, if `tinytunSupported`), preserve `"system_proxy"` if currently set | Restart | Web UI hides `system_proxy` for root Linux. Tun disabled if `tinytunSupported` false. |
| Operating mode | IP forwarding | `ipforward` | bool | Restart + system write | Backend writes kernel `ip_forward`; failure is logged but the setting is saved. Needed when sharing with LAN/gateway. |
| Operating mode | Excluded interface prefixes | `tproxyExcludedInterfaces` | comma-separated globs, e.g. `docker*,veth*,wg*,ppp*,br-*` | Restart | Used for tproxy/redirect. |
| Core | Log level | `logLevel` | `"trace"`, `"debug"`, `"info"`, `"warn"`, `"error"` | Restart | Also updates v2rayA log threshold immediately. |
| Core | TCP Fast Open | `tcpFastOpen` | `"default"`, `"yes"`, `"no"` | Restart | May not work on all kernels. |
| Sniffing | Sniffing | `inboundSniffing` | `"disable"`, `"http,tls"`, `"http,tls,quic"` (current backend default `"http,tls,quic"`; older/unknown values preserved) | Restart | Disabling may break some domain routing. |
| Sniffing | RouteOnly | `routeOnly` | bool | Restart | Only meaningful with sniffing enabled. |
| Sniffing | Excluded domains | `GET/PUT /api/domainsExcluded` `{domains: "..."}` | free text | No restart | Separate endpoint; applies on the next config generation. Web UI exposes via "Excluded domains" dialog when sniffing is on. |
| Multiplexing | Mux / concurrency | `muxOn` (`"no"`/`"yes"`), `mux` (1–1024) | — | Restart | Backend rejects Mux outside 1–1024. |
| Subscriptions | Auto-update mode | `subscriptionAutoUpdateMode` | `"none"`, `"auto_update"` (on service start), `"auto_update_at_intervals"` | Restart if running | `PUT /api/setting` restarts a running core even for a ticker-only change; backend also resets the update ticker. Interval in hours. |
| Subscriptions | Auto-update interval | `subscriptionAutoUpdateIntervalHour` | integer ≥ 1 when intervals mode (0 allowed otherwise) | Restart if running | Same whole-Setting PUT; interval is preserved when auto-update is off. |
| Subscriptions | Preferred mode on update | `proxyModeWhenSubscribe` | `"direct"`, `"proxy"`, `"pac"` | Restart | Web label: "Mode when updating subscriptions and GFWList". |
| Routing | Rule-port split mode | `pacMode` | `"whitelist"`, `"gfwlist"`, `"routingA"` (legacy `"custom"` preserved if currently set; not offered for new selection) | Restart | Rule port (default 20172) behaviour. |
| Routing | GFWList auto-update mode | `pacAutoUpdateMode` | `"none"`, `"auto_update"`, `"auto_update_at_intervals"` | Restart if running | Whole-Setting PUT; backend resets the GFWList ticker. |
| Routing | GFWList auto-update interval | `pacAutoUpdateIntervalHour` | integer ≥ 1 when intervals mode (0 allowed otherwise) | Restart if running | Whole-Setting PUT. |
| Routing | GFWList versions + update | `GET /api/setting` (`localGFWListVersion`), `GET /api/remoteGFWListVersion`, `PUT /api/gfwList` `{downloadLink}`, `DELETE /api/gfwList` | link string / empty | No explicit restart | `PUT` can download; use long timeout. `PUT` with a GFWList rule mode requires assets; backend errors otherwise. |
| Routing | Custom RoutingA rules | `GET/PUT /api/routingA` `{routingA: "..."}` | RoutingA text | No restart | Backend validates with RoutingA parser; applies on next core config generation (reconnect or a restarting setting change). Warning returned if deprecated `inbound()` rules are present. |
| Ports & Network | SOCKS5 / HTTP / SOCKS5+PAC / HTTP+PAC / VMess ports | `GET/PUT /api/ports` fields `socks5`, `http`, `socks5WithPac`, `httpWithPac`, `vmess` | 0 disables, 1–65535 | Restart if running | Backend validates duplicates among enabled ports and local port occupancy. PUT takes the whole `Ports` object. |
| Ports & Network | Share in LAN | `portSharing` | bool | Restart | Web label "Port Sharing" / "Share in LAN"; exposes local inbounds beyond loopback. |
| Advanced | TUN options | `tunAutoRoute` (bool), `tunBypassInterfaces` (comma list), `tunProcessBackend` (`""` default or `"ebpf"`), `tunExcludeProcesses` (text), `tunRouteShellType`, `tunRouteShellPath`, `tunSetupScript`, `tunTeardownScript` | — | Restart | Only relevant when `transparentType == "tun"` and `tinytunSupported`; shown under Advanced TUN (TinyTun). |
| Advanced | Core API port/services | `GET/PUT /api/ports` `api: {port, services}` | port 0–65535; services from `HandlerService`, `LoggerService`, `StatsService` | Restart if running | Internal v2ray API used by v2rayA's observatory; `LoggerService` is added by the backend when the API port changes. Kept unchanged unless explicitly edited. |

### Not in the primary Settings modal / not exposed here

- `ssBackend` / `trojanBackend` are read in the web app's separate outbound backend UI; they are not fields sent by the web settings modal. Not exposed in this client.
- DNS cache/listen fields exist in the server `Setting` struct but are not present in the bundled web settings modal. The client preserves their values because it sends the full fresh setting; they are not editable here.
- Custom inbounds (`/api/customInbound`), outbound groups (`/api/outbound(s)`), DNS rules (`/api/dnsRules`), tproxy white-IP groups (`/api/tproxyWhiteIpGroups`), and domains-excluded styles beyond the simple list are separate management surfaces in v2rayA, not fields of the settings modal. They are not recreated in this update; only the real supported settings listed above are exposed.
- `GET/PUT /api/setting` for the new DNS fields, `ssBackend`/`trojanBackend`, and TUN scripts are preserved because the client sends the full fresh object; it does not reset them.

## Existing operations retained

All earlier operations remain: `/api/version`, `/api/account`, `/api/login`, `/api/touch`, `/api/v2ray`, `/api/outboundConnections`, `/api/import`, `PUT` and `PATCH /api/subscription`, `DELETE /api/touch` (manual servers and whole subscriptions only), `/api/ports` read, `/api/setting` read. Selection still manages only the default `proxy` group.

## Safety rules implemented

- Always read fresh backend values before editing and immediately before applying a change.
- Send full objects (`setting`, `ports`) built from the fresh backend object + only the user's changed fields.
- Client-side validation for Mux 1–1024, intervals ≥ 1, log levels, port 0–65535, duplicate ports, and port equal to the v2rayA web port; backend remains the final authority.
- Any backend setting/port change while the tunnel is running asks for confirmation and explains that v2rayA will restart the tunnel/core — including ticker-only changes, because the whole Setting PUT restarts a running core. A save with no changed values is not sent at all.
- On success and on failure, re-read backend setting/port/touch state so the UI never shows a stale value; failures show the backend's error inline. The Settings form also re-reads on open, and diagnostics/manual Refresh have their own live reads.
- No direct backend config-file edits, no service restarts, no packaging, no new installer.
