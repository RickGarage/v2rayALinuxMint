# v2rayA API notes

This client was built against an existing **v2rayA 2.4.20** service serving its web API v5 at `http://127.0.0.1:2017`. The routes, request shapes, authentication behavior, and payload fields below were checked against a read-only inspection of the live service and a checkout of the v2rayA source at tag `v2.4.20`. All mutating flows were then exercised against `tests/mock_backend.py`, which mirrors these shapes.

The app only needs a small, stable subset of the API. This document records that subset and the constraints that shaped the UI.

---

## Transport and authentication

- Base URL is normalised to `http://` or `https://`, a host and optional port, and an optional path prefix. A trailing `/api` is removed. Query strings, fragments, and embedded `user:pass` credentials are rejected by the address dialog.
- All endpoints are under `<base>/api/...`.
- JSON is used for requests and responses. Successful responses use:

```json
{ "code": "SUCCESS", "message": null, "data": { } }
```

- Failures use `"code": "FAIL"` with a human-readable `message` and `data: null`. A few errors (for example wrong credentials) come back as HTTP 200 with `code: "FAIL"`; missing/invalid auth comes back as HTTP 401 with no or minimal `data`.
- Authentication is a raw JWT in the `Authorization` header — **not** `Bearer <token>`:

```text
Authorization: <token>
```

  v2rayA's own web UI uses the same scheme (and also accepts a query parameter). The client always sends the header.
- `POST /api/login` and `POST /api/account` are public. Everything else used here requires a valid token.
- Login/registration return `data.token`. The token is a JWT valid for 30 days (source: `service.Login` uses `30 * 24 * time.Hour`). The client never decodes or displays it.
- Mutating requests include a random `X-V2raya-Request-Id` header. v2rayA uses request IDs to recognise duplicate mutation requests from its own UI; the client sends a fresh value per request.
- Unauthorised responses are treated as an expired session: local session data is cleared, the token is removed from the keyring, and the login page explains why. The tunnel is not touched.
- Client timeouts: 8 s for reads, 12 s for login, 35 s for normal mutations, 45 s for `PUT /api/setting` and Ping latency, 120 s for HTTP latency, and 125 s for imports and GFWList downloads. A timeout is surfaced as a retryable error; it does not imply the backend didn't apply a mutation, which is why the UI re-reads state after errors where appropriate.

---

## Endpoints used

### `GET /api/version` — public identity

Used before sign-in, on every backend probe, and in diagnostics. The useful fields:

```json
{
  "version": "2.4.20",
  "remoteVersion": "2.2.7.1",
  "foundNew": false,
  "coreVersionValid": true,
  "hasAccounts": true,
  "isRoot": true,
  "lastKernelExit": "stopped",
  "os": "linux",
  "serviceValid": true
}
```

A response that is not this shape (for example, a random web server on the port) is treated as “not a v2rayA backend” (`incompatible`), rather than silently showing an empty dashboard. `lastKernelExit` is shown as a human-readable core state in diagnostics.

### `GET /api/account` — public

```json
{ "hasAnyAccounts": true }
```

Used by the login page to decide between the normal sign-in form and v2rayA's first-run setup form. If the backend reports no accounts, the page calls **`POST /api/account`** with `{username, password}`. That endpoint is v2rayA's own registration endpoint, is available only while there are no accounts, enforces a 6–32 character password, and returns a session token just like login. The client never tries to modify or recover existing accounts.

### `POST /api/login`

Request: `{"username": "...", "password": "..."}`. Success: `data: {"token": "<jwt>"}`. Wrong credentials return `code: "FAIL"` with `"wrong username or password"`; the UI translates that to “Incorrect username or password.” and clears the password field. The live handler serialises login attempts and adds a short delay; the UI shows a busy state.

### `GET /api/touch` — the core state read

This is polled while the window is visible (about every 4 s; 12 s when hidden, with offline backoff). It returns the server list, subscriptions, what is selected, and whether the core is running.

Simplified shape (secrets removed):

```json
{
  "running": true,
  "networkPaused": false,
  "touch": {
    "servers": [
      { "id": 1, "_type": "server", "name": "Reykjavik Edge", "address": "…:443",
        "net": "vless", "pingLatency": "42ms" }
    ],
    "subscriptions": [
      { "id": 1, "remarks": "Aurora Network", "host": "sub.example",
        "address": "https://sub.example/feed/<secret>", "status": "2026-12-26 04:10:00",
        "info": "download: 8.42 GB; upload: 1.37 GB; total: 100 GB; expire: 2027-01-15 00:00 UTC",
        "autoSelect": false, "servers": [
          { "id": 1, "_type": "subscriptionServer", "name": "Amsterdam-01",
            "address": "…:443", "net": "vless", "pingLatency": "31ms" }
        ] }
    ],
    "connectedServer": [
      { "id": 1, "_type": "subscriptionServer", "sub": 0, "outbound": "proxy",
        "pingLatency": "31ms" }
    ]
  }
}
```

Important details:

- `servers` are manual configurations; `subscriptions` are provider feeds containing `servers` (nodes).
- `_type` values used: `server`, `subscriptionServer`, `subscription` (when a subscription itself is selected, not used for the proxy group here).
- `connectedServer` is a list of **all** selections across outbounds. Each entry has an `outbound` name (the proxy group is `"proxy"`). The client filters to the `proxy` outbound for connection state, primary server display, and selection marks.
- `sub` on a `subscriptionServer` selection is the **zero-based index** into the `subscriptions` array. Subscription IDs are typically 1-based but the selected node's `sub` is positional. The client resolves and rebuilds both forms carefully; the mock mirrors that.
- The `info` field of a subscription carries provider metadata. v2rayA 2.4.20 builds it from the response header `Subscription-Userinfo` (e.g. `download: 8.42 GB; upload: 1.37 GB; total: 100 GB; expire: 2027-01-15 00:00 UTC`) or, for SIP008 feeds, from `Used: … | Remaining: …`. The app parses both forms, computes `used`/`remaining` only when the required values exist, converts the UTC expiry to the system timezone, and shows "Subscription information unavailable"/"Expiration unavailable" rather than fake zeros when data is missing or invalid. The raw `info` string is never displayed verbatim. `status` is the last successful update timestamp.
- The `address` fields can contain secret-bearing subscription URLs or node addresses. The client never writes them to diagnostics, logs, or error text. They can appear in the server list UI where you need to recognise the node; the diagnostics report excludes them.
- Latency values are whatever v2rayA last reported (or empty). The client does **not** run its own ping/latency probes — see “Deliberately not used”.

### `POST /api/v2ray` and `DELETE /api/v2ray`

Start/stop the tunnel using the currently selected proxy group. Both return the same touch payload as `GET /api/touch`.

- `POST /api/v2ray` fails if no proxy server is selected. The client only enables Connect when a selection exists, but still handles the backend error (“No server is selected yet. Choose a server first.”).
- Both mutate real backend state. The app calls them **only** from the user's Connect/Disconnect action (power button, tray Connect/Disconnect). Closing the window, minimizing to tray, signing out, changing the backend address, or quitting the app never calls `DELETE /api/v2ray` or otherwise stops the tunnel. This is tested in the E2E, tray-logic, and backend-switch suites.

### `PUT /api/outboundConnections`

Request:

```json
{
  "outbound": "proxy",
  "touches": [
    { "id": 1, "_type": "subscriptionServer", "sub": 0, "outbound": "proxy" }
  ]
}
```

Replaces the members of the `proxy` outbound group. If the core is running, v2rayA restarts it to apply the new selection; the UI warns and asks for confirmation before switching a running server. The client always sends exactly one touch for `proxy` when you choose a server (single-choice). It does not send other outbound names, so other groups and routing rules are untouched. The response is the touch payload. Invalid indices, duplicates, and malformed touches are rejected by the backend; the mock mirrors these checks.

### `POST /api/import`

Request: `{"url": "<share link or subscription URL>"}`. v2rayA decides whether the input is one or more share links or a provider URL, and returns the touch payload. A subscription import appends a new group and returns it in `touch.subscriptions`; the backend does not accept a display name here, so the desktop app follows it with `PATCH /api/subscription` for the user-entered name. Errors such as an unresolvable subscription are returned as `FAIL` messages; the client maps the common ones (“failed to resolve subscription…”, “failed to resolve…”, “invalid server”, …) to friendly inline text and keeps the user's input so it can be corrected. Import URLs and share-link identifiers are secret-bearing and are not logged or copied into diagnostics. Timeout: 125 s.

### `PATCH /api/subscription` — rename / manual metadata

Request: `{"subscription": {"id": <1-based subscription id>, "_type": "subscription", "remarks": "<display name>", "address": "<unchanged subscription URL>", "autoSelect": false}}`. Implemented by v2rayA 2.4.20's `PatchSubscription` → `ModifySubscriptionRemark`; it updates only remarks/address/autoSelect and returns the touch payload. Nodes, node list, and subscription identity are unchanged. The desktop app uses this for Add Subscription naming and Rename, always echoing the current address and autoSelect so other fields are not altered. Timeout: 35 s.

### `PUT /api/subscription` — refresh

Request: `{"id": <1-based subscription id>, "_type": "subscription"}`. Asks v2rayA to refresh that subscription from its provider. The backend downloads the feed, replaces the group's node list (deduplicated by node link), updates `status` and `info` metadata, preserves the group index/identity, and may reload the core if a connected node's configuration changed; it returns the touch payload. Repeated refreshes do not append duplicate nodes. Used by the Refresh action with confirmation. Automatic updates remain v2rayA's own scheduler (`subscriptionAutoUpdate*` settings); the app runs no timer. Metadata fields come only from this backend operation.

### `DELETE /api/touch`

Request: `{"touches": [{"id": 1, "_type": "server"}]}` or `{"id": ..., "_type": "subscription"}` items. Deletes manual servers or whole subscriptions (the latter also removes the group's imported nodes and subscription URL record). Deleting the selected server/subscription is allowed by the backend; the UI warns if the item is selected. **In v2rayA 2.4.20 `subscriptionServer` items are skipped by `DeleteWhich`**, so an individual imported subscription node cannot be removed through this endpoint. The desktop client accordingly sends only `server` touches for Delete Selected, never subscriptionServer or subscription touches, and removes subscription nodes only via the explicit group Remove action (one `subscription` touch). The response is the touch payload.

### `GET /api/ports`

Returns the local proxy ports, for example:

```json
{ "socks5": 20170, "http": 20171, "socks5WithPac": 0,
  "httpWithPac": 20172, "vmess": 0, "api": { "port": 0, "services": [] } }
```

Zero/absent ports are omitted. Until this endpoint has loaded, the UI shows only the conventional SOCKS5 (`20170`) and HTTP (`20171`) defaults and labels them as defaults. The proxy card and Settings run passive TCP `connect()` checks against the reported localhost ports (700 ms timeout, non-blocking); these checks are not internet reachability tests. They do not send anything through the proxy.

### `GET /api/setting` and `PUT /api/setting` — the full Setting

`GET` returns `{"setting": {...}, "localGFWListVersion": "YYYY-MM-DD"}`. The desktop client reads this object (plus `/api/routingA`, `/api/domainsExcluded`, `/api/remoteGFWListVersion`, `/api/ports`) whenever Settings opens, after login, and after an apply or error.

`PUT` binds the request object into v2rayA's complete `Setting` struct, so **missing fields fall back to zero/default values**. To avoid clobbering anything, the client always:

1. validates the changed keys locally;
2. re-reads `GET /api/setting` immediately before writing;
3. merges only the user's changed keys into that fresh object (`merge_setting`);
4. sends the complete object;
5. re-reads state afterwards.

The client only sends keys from the known Setting set (`SETTING_KEYS` in `src/v2raya_desktop/services/backend_settings.py`). Backend fields it does not show are preserved because they came from the fresh object. The production API does not validate most fields before saving (only Mux/range checks and asset checks in places), so the client validates enum values and numeric ranges itself as well. v2rayA applies `PUT /api/setting` by rewriting its config, saving it, setting the log level, restarting the core if it is running, and resetting its auto-update tickers. The UI therefore asks for confirmation when the tunnel is running. `PUT` has no useful success payload; `FAIL` messages are surfaced. If the backend reports an invalid config it can stop the core, so the client re-reads touch state after failures too.

Fields the Settings UI reads and writes:

| Group | Setting keys | UI notes |
| --- | --- | --- |
| Operating mode | `transparent`, `transparentType`, `ipforward`, `tproxyExcludedInterfaces` | `transparent` values: `close` (Proxy mode), `proxy`, `whitelist`, `gfwlist`, `pac` (VPN policies). Implementations: `tproxy`, `redirect`, `tun`, `system_proxy`. The client shows only combinations v2rayA offers for this version/permissions: `system_proxy` is hidden for root on Linux/macOS; `tun` is offered only when `/api/version` reports `tinytunSupported`, and lite builds are forced to `system_proxy`. |
| Core | `logLevel` (`trace`, `debug`, `info`, `warn`, `error`), `tcpFastOpen` (`default`, `yes`, `no`) | |
| Sniffing | `inboundSniffing` (`disable`, `http,tls`, `http,tls,quic`), `routeOnly` | RouteOnly is disabled in the UI while sniffing is off. |
| Multiplexing | `muxOn` (`no`, `yes`), `mux` (1–1024) | Concurrency is editable only while Mux is on. Turning Mux off preserves the stored concurrency. |
| Subscriptions | `subscriptionAutoUpdateMode` (`none`, `auto_update`, `auto_update_at_intervals`), `subscriptionAutoUpdateIntervalHour` (1–8760 for interval mode; 0 is allowed otherwise), `proxyModeWhenSubscribe` (`direct`, `proxy`, `pac`) | The app only sets v2rayA's own updater; it runs no timer itself. Interval is preserved when auto-update is off. |
| Routing | `pacMode` (`whitelist`, `gfwlist`, `routingA`; legacy `custom` is preserved if already stored), `pacAutoUpdateMode`, `pacAutoUpdateIntervalHour` | Split mode for the rule port (default 20172). |
| Ports/LAN | `portSharing` | Local ports themselves are in `/api/ports`, below. |
| TinyTun | `tunAutoRoute`, `tunBypassInterfaces`, `tunProcessBackend` (`""` or `"ebpf"`), `tunExcludeProcesses`, `tunRouteShellType`, `tunRouteShellPath`, `tunSetupScript`, `tunTeardownScript` | All TUN controls, and their Save button, are disabled with an explanation when `tinytunSupported` is false; their stored values remain visible and are preserved by other saves. |

### `PUT /api/ports` — inbound ports

`GET` returns the complete `Ports` object: `socks5`, `http`, `socks5WithPac`, `httpWithPac`, `vmess`, and `api: {port, services}`. The client re-reads the object, merges changed keys, and sends the complete object (full-object replacement; missing fields become zero). The backend rejects duplicate non-zero ports and ports in use, restarts the core if running, and may return `{"vmessLink": ...}` when VMess is enabled (the desktop client does not display or store that link). Client-side checks reject duplicates against **both changed and untouched current ports**, out-of-range values (0–65535), and the v2rayA web service port. Zero disables an inbound. API services are `HandlerService`, `LoggerService`, `StatsService`; unknown service names reported by a newer backend are preserved. The backend may add `LoggerService` when the API port changes. Changing ports makes the app refresh its derived endpoints and proxy reachability rows.

### `GET /api/routingA` and `PUT /api/routingA`

`GET` returns `{"routingA": "<rules>"}`; `PUT` takes the same shape. v2rayA parses RoutingA and rejects syntax errors; a successful save stores the rules and does **not** restart the core — the rules apply the next time v2rayA generates the core configuration (for example on reconnect or when another core setting is applied). The client shows that fact next to the editor. Its timeout is 35 s.

### `GET /api/domainsExcluded` and `PUT /api/domainsExcluded`

`GET` returns `{"domains": "<text>"}`; `PUT` takes the same shape. One domain per line (v2rayA splits on non-empty lines). No core restart; applies on the next configuration generation.

### `GET /api/remoteGFWListVersion` and `PUT`/`DELETE /api/gfwList`

- `GET /api/remoteGFWListVersion` → `{"remoteGFWListVersion": "YYYY-MM-DD"}` (the version advertised by the source).
- `PUT /api/gfwList` with `{"downloadLink": "<optional URL>"}` downloads and stores GFWList; an empty string asks v2rayA to use its default source. Response: `{"localGFWListVersion": "YYYY-MM-DD"}`. This can take a long time; the client uses a 125 s timeout and disables conflicting controls while it runs.
- `DELETE /api/gfwList` removes local GFWList data. The UI asks for confirmation and warns that GFWList-dependent modes may fail until it is updated again.
- `GET /api/setting` also carries `localGFWListVersion`, which the client displays alongside the remote version.

### `GET /api/pingLatency` — TCP Ping test

`GET /api/pingLatency?whiches=<urlencoded JSON>` where `whiches` is a JSON array of `{"id": <1-based node id>, "_type": "server"|"subscriptionServer", "sub": <null for manual nodes | 0-based subscription index>}`. Example:

```json
[{"id":1,"_type":"server","sub":null},{"id":2,"_type":"subscriptionServer","sub":0}]
```

The response is `{"whiches": [{... , "pingLatency": "45ms" | "TIMEOUT" | "<error text>"}]}`. The backend uses a TCP connect with a 1 s per-node timeout, temporarily disables transparent proxying during the test (and restores it), and **does not save** Ping results. Client-side validation reduces nodes to manual servers and subscription nodes; subscriptions themselves cannot be tested. The app shows the real returned value or a mapped error; it never measures latency itself. Its HTTP timeout is 45 s.

### `GET /api/httpLatency` — HTTP latency test

Same `whiches` parameter, plus optional `&testUrl=<url>` (the client leaves it empty to use v2rayA's default `https://gstatic.com/generate_204`). This is a **different backend operation**: it starts a temporary test core and, if the real core is running afterwards, restarts the real config. It saves HTTP latencies into the legacy `pingLatency` field of `/api/touch`, and its response still uses `{"whiches": [{... "pingLatency": "120ms" | "TIMEOUT" | "BAD RESPONSE" | "INVALID" | "NOT STABLE" | "UNSUPPORTED PROTOCOL" | "SYSTEM ERROR" | "<error>"}]}`. Per-node timeout is about 8 s, with up to 32 parallel tests. The client maps `TIMEOUT`, `UNSUPPORTED PROTOCOL`, `BAD RESPONSE`, `INVALID`, `NOT STABLE`, `SYSTEM ERROR`, DNS/lookup errors, empty/no-result, and generic failures into distinct red error labels while keeping v2rayA's raw detail in the tooltip. HTTP timeout is 120 s.

Both endpoints share v2rayA's internal `updating` guard with other mutating work; they return `FAIL "processing"` if another such operation is in progress. The desktop client serialises its latency requests in one queue (one in-flight HTTP request; batches chunked at 8 nodes) and marks the controller busy so connect/select/delete/settings work cannot overlap. The UI keeps Ping and HTTP results separate per node; neither result is derived from the other. The web UI sends one batch request, but the desktop client deliberately chunks large "Test all" batches to keep the request size and load moderate. Both test operations can briefly affect an active tunnel. To keep latency tests strictly inline, the app opens **no dialog or new window** for them: while the tunnel is connected it shows a persistent inline notice above the server list explaining the possible brief effect, and starts the explicitly requested test directly. A test never disconnects the tunnel.

---

## Deliberately not used

### `/api/message` WebSocket telemetry

v2rayA 2.4.20's message bus offers products such as `observatory` and `running_state` (for its own UI observatory panel). It does **not** provide per-tunnel byte counters in a form this client can use. The app therefore does not open a WebSocket and does not show per-tunnel usage. This is a backend limitation, not a UI omission.

The Traffic page uses two real, separately labelled sources instead:

1. **System network I/O** — `/proc/net/dev` on the interface that owns the default route (found via `/proc/net/route`, preferring the lowest-metric default route and falling back to the busiest non-loopback interface). 1 Hz sampling, 60-second chart, session totals. These are kernel counters for the whole interface, not the tunnel.
2. **Provider quota** — parsed from subscription `info` (if present). This is the provider's accounting, not measured traffic.

Neither number is presented as per-tunnel throughput.

### Other v2rayA settings surfaces

The v2rayA web UI also exposes management areas that are not part of its `PUT /api/setting` form: custom inbounds, outbound/proxy groups beyond the default proxy selection, DNS rules, custom PAC/site data (`customSiteDAT`), and custom tproxy white-IP groups. This update does not build editors for those surfaces; it also does not read or edit `/etc/v2raya` or any config file directly. The Settings page is limited to the real fields of `Setting`, `Ports`, `RoutingA`, `domainsExcluded`, and GFWList listed above. In particular, custom inbounds/DNS entries and VMess links returned by backend operations are left to v2rayA's own panel.

### Backend control

The app never calls systemd, `v2raya`, package managers, or any service-control API. It does not install, upgrade, or control the v2rayA **system service**. Its settings operations are ordinary authenticated HTTP API requests to the already-running backend, and it never edits `/etc/v2raya` or other config files. `PUT /api/setting` and `PUT /api/ports` can cause v2rayA itself to restart its core when you confirm an apply; connect/disconnect are ordinary API requests too. Quitting the app still never stops or disconnects the backend.

---

## Verified behavior summary

| Area | Verification |
| --- | --- |
| Public version/account reads | Live v2rayA 2.4.20, read-only |
| Auth-required endpoints | Live: `/api/touch`, `/api/ports` return 401 without a token |
| Login/registration | Source-verified (30-day JWT, 6–32 char password, 500 ms login serialisation); mock-tested with wrong password, setup, and correct login |
| All mutating flows | Exercised against the mock backend only; no authenticated write was sent to the live v2rayA |
| Touch shape, subscription index semantics, selection resolution | Source + live public version/account inspection; mock mirrors shape |
| Settings fields, ports, RoutingA, domainsExcluded, GFWList, latency payload shapes | Source + v2rayA 2.4.20 web bundle inspection; mock mirrors shape and validation; verified read-only `/api/version` on the live service includes `tinytunSupported: true`, `isRoot: true`, `lite: 0` |
| Latency and settings writes | Exercised against the mock backend only; no authenticated write was sent to the live v2rayA |
| Traffic counters | Verified not available in the HTTP API / message products; UI uses system I/O and provider quota instead |
| Launch path without `--backend-url` | Exercised live via XFCE menu search (after fixing a controller bug) and in `e2e_startup.py configured` |

If your v2rayA version differs substantially, check `/api/version` and the installed web UI's network requests; the client reports non-v2rayA or incompatible responses rather than guessing.
