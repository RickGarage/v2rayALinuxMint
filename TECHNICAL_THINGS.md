# V2RayA Desktop — Technical Reference

This companion to [README.md](README.md) contains the implementation-level details behind V2RayA Desktop: scope, full application behavior, settings and latency internals, backend API usage, privacy, installation internals, architecture, window lifecycle, tests, limitations, and troubleshooting.

**Quick links:** [README.md](README.md) (overview and quick start) · [docs/API.md](docs/API.md) (deep API notes) · [docs/FEATURE-MAP.md](docs/FEATURE-MAP.md) (feature-to-backend mapping) · [docs/TESTING.md](docs/TESTING.md) (test environment and results).

## Contents

- [Scope and non-goals](#scope-and-non-goals)
- [Run options and environment variables](#run-options-and-environment-variables)
- [Installer internals and safety](#installer-internals-and-safety)
- [Uninstaller internals](#uninstaller-internals)
- [Application behavior details](#application-behavior-details)
- [Backend API surface](#backend-api-surface)
- [Data, privacy, and security](#data-privacy-and-security)
- [Desktop integration details](#desktop-integration-details)
- [Icon](#icon)
- [Screenshots](#screenshots)
- [Project layout](#project-layout)
- [Architecture in brief](#architecture-in-brief)
- [Window lifecycle, stability, and diagnostics](#window-lifecycle-stability-and-diagnostics)
- [Testing and verification](#testing-and-verification)
- [Known limitations](#known-limitations)
- [Troubleshooting details](#troubleshooting-details)

---

## Scope and non-goals

- It does not install, rebuild, replace, upgrade, start, stop, or restart the v2rayA **system service**. There is no `systemctl`, `v2raya`, or package-manager call anywhere in the app, the installer, or the uninstaller. `PUT /api/setting` and `PUT /api/ports` may make v2rayA itself restart its core when you explicitly confirm an apply; that is the backend's own behaviour through its API.
- It does not edit `/etc/v2raya`, v2rayA's systemd unit, firewall rules, config files, or DNS files. Settings, including transparent/VPN mode, routing, RoutingA, and ports, are changed **only** through v2rayA's authenticated HTTP API, with the backend as the final authority. The app does not manage system routing or DNS itself.
- It does not build AppImage, DEB, RPM, or any packaged executable. It is delivered as source plus user-local desktop integration.
- It does not implement its own VPN/tunnel or its own latency probes; all connection, transparent-proxy, and latency work is done by v2rayA. It also does not provide editors for v2rayA management areas that are outside its `Setting`/`Ports` APIs (custom inbounds, DNS rules, extra outbound groups); those stay in v2rayA's own panel.
- It has no Persian/RTL localization yet (see [Known limitations](#known-limitations)). The interface is English-only in this version.

---

## Run options and environment variables

The default backend address is `http://127.0.0.1:2017`.

```text
python3 src/main.py
python3 src/main.py --version
python3 src/main.py --help
python3 src/main.py --backend-url http://127.0.0.1:2017
python3 src/main.py --minimized          # start hidden in the tray (requires a tray)
python3 src/main.py --allow-multiple     # development: bypass single-instance handling
```

Environment overrides for development/testing:

| Environment variable | Purpose |
| --- | --- |
| `V2RAYA_DESKTOP_BACKEND_URL` | Default backend URL for this run when no setting/CLI override exists |
| `V2RAYA_DESKTOP_CONFIG_DIR` | Override the settings directory |
| `V2RAYA_DESKTOP_DATA_DIR` | Override the app data directory |
| `V2RAYA_DESKTOP_ALLOW_MULTI=1` | Same as `--allow-multiple` |
| `V2RAYA_DESKTOP_HOME` | Override the app home used for config/data paths |

A second launch hands off to the running instance and exits; single-instance enforcement is scoped per user and per config directory (verified live: the second process exited 0 while the first kept one window).

On first launch the client probes `/api/version` and shows a login page for the existing v2rayA account. If the backend reports `hasAccounts: false`, it offers v2rayA's own first-run admin-account setup (`POST /api/account`); existing accounts are never changed.

---

## Installer internals and safety

```bash
cd /home/amirreza/Desktop/Apps/v2ray
./scripts/install-desktop.sh
```

Run it **as your normal desktop user, without `sudo`**. It installs only into your own home directory and is safe to run repeatedly. It never calls v2rayA or system services.

What it creates:

| Path | Purpose |
| --- | --- |
| `~/.local/bin/v2raya-desktop` | Executable launcher pointing at this source tree |
| `~/.local/share/applications/v2raya-desktop.desktop` | Application-menu entry |
| `~/Desktop/v2raya-desktop.desktop` | Desktop shortcut (XDG desktop directory; executable) |
| `~/.local/share/icons/hicolor/{scalable,16x16,24x24,32x32,48x48,64x64,128x128,256x256,512x512}/apps/v2raya-desktop.*` | SVG and PNG icons |
| `~/.local/share/v2raya-desktop/install-manifest.txt` | Install manifest with SHA-256 hashes for safe uninstall |

The launcher contains absolute paths to the project's `src/main.py` and the Python interpreter. The menu entry uses `Type=Application`, `Name=V2RayA Desktop`, `GenericName=VPN Client`, a `Comment` mentioning “V2Ray Client” and v2rayA, `Exec` pointing at the launcher, `Icon=v2raya-desktop`, `Terminal=false`, `Categories=Network;Security;`, and `Keywords` including `v2rayA;V2Ray;VPN;V2Ray Client;`. `StartupWMClass=v2raya-desktop` matches the app window (`WM_CLASS = "main.py", "v2raya-desktop"`).

Search the XFCE application menu (or `xfce4-appfinder`) for any of:

- `v2rayA`
- `V2Ray`
- `VPN`
- `V2Ray Client`

The installer refreshes the desktop database and icon resources when the tools are available. It does not restart the panel or your session. Open the menu and search; XFCE discovers the new entry live.

### Installer safety and idempotency

- Refuses to run as root / with `sudo`.
- Uses only XDG user directories; finds the real desktop directory from `XDG_DESKTOP_DIR` in `user-dirs.dirs` (falling back to `xdg-user-dir DESKTOP` and then `~/Desktop`). A missing desktop directory is created when possible; if it cannot be, the menu entry and icons are still installed and the shortcut step is skipped with a warning. Disabled desktop directories (`$HOME` or `/`) are respected.
- Works with spaces in the home, desktop, and project paths; `Exec` is quoted according to the Desktop Entry specification.
- Owns its files via `X-V2RayA-Desktop-Owned=true` and records icon hashes in the manifest. Before writing, it checks every target. It **refuses to overwrite** a file at one of its paths that was not created by this app (for example an unrelated `v2raya-desktop` launcher, menu entry, icon, or desktop shortcut). Nothing is written if a conflict is found.
- Running it again updates owned files in place and keeps the same file set. The manifest is regenerated without duplicates.
- It does not create an autostart entry; that is an explicit Settings action.
---

## Uninstaller internals

```bash
cd /home/amirreza/Desktop/Apps/v2ray
./scripts/uninstall-desktop.sh
```

Run as your normal user (not root). It removes only files created by this client:

- its menu entry, desktop shortcut, user launcher, and install manifest;
- its own icon assets, but only when the content still matches the manifest hash or the shipped asset (a modified or replaced file is left untouched with a warning);
- its autostart entry, but only when it carries both ownership markers (`X-V2RayA-Desktop-Owned=true` and `X-V2RayA-Desktop-Autostart=true`);
- with `--purge`, its saved preferences and the session token for the configured backend in the keyring.

It intentionally preserves:

- your source checkout and any files you added to the app data directory;
- your settings and saved session token without `--purge`;
- every unrelated menu entry, desktop shortcut, autostart entry, and icon;
- the v2rayA service, its configuration, and any active tunnel. The uninstaller never stops or changes v2rayA.

`--purge` only deletes the session key for the backend URL saved in this app's settings (or the default `http://127.0.0.1:2017` when no settings exist). It does not touch other keyring entries.

The uninstaller also refreshes desktop and icon caches when possible and is idempotent.

---

## Application behavior details

### First run and signing in

The client talks to the existing v2rayA web API. On the login page:

- **Backend online, existing account** → enter your v2rayA username and password. “Remember me” stores only the returned session token in the system keyring.
- **Backend online, no account yet** → the page switches to a setup form and calls v2rayA's own account-creation endpoint. The password must be 6–32 characters.
- **Backend unreachable** → an offline card with Retry and automatic retry/backoff. Entering a different backend address is available from the footer.
- **Wrong credentials** → a calm inline error; the password is cleared and focus returns to it.
- **Expired session** → the login page explains that the session expired. The tunnel, if running, is left alone and reconnecting after sign-in shows its real state.

Signing out clears the client's local session and stored token. It does **not** disconnect or stop the backend tunnel.

### Dashboard

- The power button triggers Connect when a server is selected and the backend is online, otherwise Disconnect. It also exposes the current state to screen readers.
- A selected server is required to connect; with none selected, the app explains what to do and links to Servers.
- “Session duration” is time since this client observed the tunnel running. It is not a billing timer and resets when the app restarts.
- The Active Server card shows the resolved selection and its source (manual configuration or subscription). Selecting a server that is currently running asks for confirmation because v2rayA's proxy group must be updated and the core restarted.
- The Local Proxy card lists reachable endpoints, copies addresses, and shows TCP reachability. TCP reachability only means “something is listening on that local port”; it is not an internet connectivity test.
- The System Network card shows traffic for the kernel default-route interface. This is real system-wide I/O, labeled as such.

### Servers and subscriptions

- **Tabs:** All, Manual, Subscriptions, and a `+` menu. Counts in the tooltips; the toolbar count reflects the current tab/filter. All shows manual nodes and every subscription group; Manual shows only `/api/touch`'s `servers`; Subscriptions shows each group as a card (nodes under the card when expanded; search forces expansion). No extra tabs or empty custom groups.
- **View modes:** List (rows) and Grid (1–3 columns, default 2). `servers_view_mode` and `servers_grid_columns` are saved immediately through `SettingsStore.update()` (mode 0600 `settings.json`) and validated on load. Grid columns are additionally capped at what fits the available list width (minimum card width 280 px, 12 px gaps), so a saved 3-column preference adapts to 2 or 1 at narrow window sizes without horizontal overflow. Column reflow is coalesced with `QTimer.singleShot(0, …)` and only rebuilds when the effective count changes. Switching List/Grid or columns never re-reads `/api/touch` and never changes node data.
- **Search:** name, address, protocol, and subscription group label; `n of m` counts; clear empty states for no configurations, no manual configurations, no subscriptions, and no matches.
- **Sources on cards:** each server shows `Source: Manual` or `Source: <subscription label>`. The manual/subscription type comes from v2rayA; subscription labels come from the group's remarks (falling back to host). URLs and configuration credentials are not shown. Grid cards keep the same actions and in-place latency widgets; buttons use short `Ping` / `HTTP` labels to stay readable at 3 columns.
- **Use:** clicking a row or **Use** selects that server for v2rayA's default `proxy` outbound group. Single-choice; other outbound groups/routing rules are untouched. Selection mode intercepts row clicks so selecting does not accidentally connect.
- **Bulk selection:** **Select** enters selection mode; checkboxes appear on every card, selected cards get a highlighted `selected` QSS state, and a compact `BulkBar` shows `N servers selected` with **Select All**, **Deselect All**, and **Delete Selected**. Select All only checks manual configurations visible in the current tab/search. Subscription-node checkboxes are visible but disabled with a tooltip and an inline hint explaining why. Selection state is in-memory, pruned on data/search/tab changes, kept during latency progress, and cleared after successful deletion, Done, leaving to Subscriptions, or going offline. Row/latency updates never rebuild widgets or steal focus.
- **Delete Selected:** `BulkDeleteDialog` shows the count, up to six names, and explains that only those manual configurations are removed, subscription groups are untouched, and an in-use selection may drop the connection. The dialog disables its button while a request is in flight; `BackendController.delete_configurations` also rejects duplicate IDs and any non-`server` type, sends one `DELETE /api/touch`, and reports `N configurations removed.` only after the backend returns success. Cancel sends nothing. Errors stay inline and keep the selection so the user can retry.
- **Why individual subscription nodes can't be deleted:** v2rayA 2.4.20's `DeleteWhich` explicitly `continue`s for `subscriptionServer` (source `service/server/service/touch.go`), so `DELETE /api/touch` silently ignores a per-node delete. The client therefore never offers a checkbox or bulk action that would pretend to delete one; removing a whole subscription is the only supported path, and it is confirmed separately.
- **Add configuration:** the header button still opens `AddConfigurationDialog` for share links or subscription URLs and sends `POST /api/import`; errors stay inline. This existing path is preserved for compatibility and manual imports.
- **Add subscription:** the `+` tab opens a `QMenu` with **Add subscription…** and **Add share link…**. `AddSubscriptionDialog` validates the name (1–80 chars after whitespace normalization) and URL (`http`/`https`, host present, no whitespace) locally, then calls `BackendController.add_subscription`. The controller: (1) refuses a URL already present in the current touch subscriptions; (2) snapshots subscription IDs; (3) sends one `POST /api/import {url}` with the import timeout; (4) identifies the newly created subscription from the returned touch; (5) sends one `PATCH /api/subscription` with the new group's `id`, `_type: "subscription"`, `remarks: name`, unchanged `address`, and unchanged `autoSelect`. Success is surfaced only after the import succeeds. If naming fails, the group exists, the user gets a warning to rename it, and no rollback/delete is attempted. If no new group appears, the import is reported as not completed. The page then clears search, switches to Subscriptions, expands the new group, and reveals its card. Duplicate/invalid entries make no request.
- **Rename:** `RenameSubscriptionDialog` calls `PATCH /api/subscription` with the same address/autoSelect and the new remarks; identity, URL, nodes, and update history stay the same. No-op names return success without a request.
- **Refresh:** `UpdateSubscriptionDialog` confirms, then `PUT /api/subscription {id,_type:"subscription"}` lets v2rayA re-download and replace the node list. v2rayA preserves the group index/identity and deduplicates nodes by link, so repeated refreshes do not duplicate servers; metadata and status are replaced with whatever the provider returns. The UI keeps expansion state by subscription ID. Auto-update stays v2rayA's own scheduler (Settings → Subscriptions); there is no client-side scheduler. Per the backend, a refresh can briefly reload the core if a connected node's configuration changes; the dialog says so when the group is in use.
- **Remove:** `DeleteConfigurationDialog` asks first and now spells out that the group, its imported nodes, and its subscription URL record are removed from v2rayA; manual configurations and other groups are untouched. If the group is in use, the dialog warns that the connection may be interrupted. Cancel sends nothing. Success removes the group, its collapsed state, and refreshes the list; none of its nodes are deleted through the manual-server path.
- **Details:** `SubscriptionDetailsDialog` shows name, provider host (not the full URL), node count, derived status, last update, full traffic/quota/expiration metadata, and a reminder that Refresh/Rename/Remove live on the Subscriptions tab.
- **URL and persistence:** full subscription URLs are never stored in `settings.json`, never logged by `diagnostics.py` (backend requests log method + path only), and never shown in normal cards or dialogs. v2rayA is the source of truth for the URL, imported nodes, names (`remarks`), status timestamps, and info metadata; restarting restores groups from `/api/touch`. There is no local copy of node configs or metadata, so there is nothing stale to reconcile. Backend errors pass through `redact_urls` before display.
- **Refresh:** (header button and `Ctrl+R`) re-reads `/api/touch`; a manual read-only refresh is also allowed while latency tests run so the user can check for external changes without being moved or having rows rebuilt. Cached data is never used. The footer note explains that selecting sets v2rayA's default `proxy` group and that removing a subscription never removes manual configurations.
- **Scroll causes investigated:** the earlier flicker/scroll work replaced full-list rebuilds on every latency state change with in-place `ServerRow` updates and excluded latency state from `_data_sig`. For the new tabs/grid, `_data_sig` also excludes view mode, effective columns, selection, and expansion. `_rebuild_list` keeps the same `_list_layout` object, never calls `ensureWidgetVisible` except after a deliberate add, restores the captured scrollbar value immediately and after one event-loop layout pass, and uses a token so a pending restore cannot override a newer rebuild. Ping All / HTTP All do not touch scroll, focus, or selection; tests assert the scrollbar value stays fixed, manual scrolling during a batch survives, Refresh during a batch preserves the position, and row/widget/list identities survive.

### Latency tests

Each row shows two independent, real results — `Ping: …` and `HTTP: …` — and two actions, **Ping test** and **HTTP test**.

| State | Appearance | Meaning |
| --- | --- | --- |
| Untested | grey pill `Not tested` | No result in this session. The old saved value from `/api/touch`, if any, is shown separately as `Saved ping 42ms`. |
| Queued / Testing | accent pill `Queued` / `Testing…`; button disabled | Waiting in, or currently using, the single latency queue. |
| Success | green pill with exact milliseconds | Backend returned `<n>ms` below the display threshold. |
| High latency | amber pill | Backend returned a valid `<n>ms` at or above **300 ms for Ping** or **800 ms for HTTP**. These are display thresholds only; the number is v2rayA's real value. |
| Error | red pill (`Timeout`, `Unsupported`, `Bad response`, `Invalid response`, `Not stable`, `System error`, `DNS failed`, `No result`, `v2rayA busy`, `Failed`) | v2rayA returned an error or no result. The raw backend text is in the tooltip; no number is invented. |

- **Ping test** calls `GET /api/pingLatency`; **HTTP test** calls `GET /api/httpLatency`. They are different backend operations, and one never populates the other. HTTP tests may temporarily start a test core and restart the running config; v2rayA itself decides that.
- **Ping all** / **HTTP all** send the same real operation for every manual and subscription node. They run through one controlled queue in chunks of 8 nodes (one HTTP request in flight), so the UI and backend are not flooded. Rows show live per-node progress while the batch runs; individual and batch buttons are mutually disabled while a batch is in flight.
- **No dialog, no new window, no scroll jump:** clicking Ping Test, HTTP Test, Ping all, or HTTP all runs the operation directly and inline. There is no modal confirmation, popup, or temporary top-level window; the list is not rebuilt and the scrollbar/focus are left alone. When the tunnel is running, the persistent inline notice above the list says that Ping may briefly pause transparent proxying and HTTP may briefly restart a test core; the app itself never calls connect/disconnect for a test and never stops the tunnel after one. The same notice stays visible before you click.
- While a latency queue is non-empty, other backend mutations (Use, delete, settings apply, …) are disabled so v2rayA's own mutating-operation lock cannot collide with the test. Results are keyed by node and method and are cleared on logout/backend switch, or when the node list changes. Stored backend latencies are never overwritten by a Ping test; v2rayA saves HTTP results itself, which is why the saved badge may change after an HTTP test.
- This is faithful to v2rayA 2.4.20's limits: **the app never computes latency, never tests a subscription object itself, never marks an untested node as reachable, and never treats a saved value as a fresh test.**

### Traffic

Two distinct, real data sources are shown and never conflated:

1. **System network I/O** — `/proc/net/dev` for the interface carrying the default route, sampled at 1 Hz. Download/upload rates, a 60-second chart, and session totals. These are system-wide numbers, not per-tunnel numbers.
2. **Subscription quota** — parsed from the provider's `info` field. v2rayA builds that text from `Subscription-Userinfo` (`download`, `upload`, `total`, `expire`) or SIP008 (`Used`, `Remaining`). `parse_subscription_info` accepts both forms, supports `KB/MB/GB/TB`/`KiB` style units, computes `used = download + upload` and `remaining = total - used` only when those inputs exist, and exposes an aware `expire_dt` converted to the system timezone. Malformed dates are dropped; missing or invalid metadata yields `None`/the `Subscription information unavailable` state. Zero is shown only when the provider actually reported zero.

v2rayA 2.4.20 exposes no per-tunnel byte counters through its HTTP API, so the app does not show per-tunnel usage. See [Backend API surface](#backend-api-surface).

### Settings

Settings is a category rail (General, Operating Mode, Core Settings, Sniffing, Multiplexing, Subscriptions, Routing, Ports & Network, Advanced) with a scrollable page per category. Opening Settings re-reads v2rayA's actual values. Backend controls show **name, current value, purpose, and what Save will do**; Apply buttons are disabled while another operation is running. Source-of-truth details and exact endpoints are in [docs/API.md](docs/API.md#get-apisetting-and-put-apisetting--the-full-setting).

#### General

- **Appearance** — Dark (default), Light, System. System uses XFCE's `xfconf` theme name, GNOME's color-scheme/GTK theme, `GTK_THEME`, and GTK settings files, and re-checks every 30 seconds while in System mode. Changing the setting applies immediately and is saved.
- **Startup & tray** — Launch at startup writes a user-owned XDG autostart entry that calls this source tree. Start minimized is available only when launch-at-startup is on and a tray is available, and adds `--minimized` to that entry. Minimize to tray on close is disabled with an explanation when no tray is available.
- **v2rayA backend** — shows the current address and account; Change address opens a validated dialog (http/https only, no embedded credentials, query, or fragment), persists it, clears the local session, and probes the new backend. Sign out asks for confirmation. Changing the backend never sends a disconnect to the old one; a tunnel left running there keeps running.
- **Local proxies** — the same endpoints as the dashboard, with Check and Copy. Edit the actual values under Ports & Network.
- **Diagnostics** — Run diagnostics performs a live refresh plus proxy checks and builds a redacted report. The report deliberately omits usernames, passwords, tokens, subscription URLs, server addresses, and keyring details.

#### Backend settings

Every backend category reads `/api/setting`, `/api/ports`, `/api/routingA`, `/api/domainsExcluded`, and `/api/remoteGFWListVersion` freshly. Saving re-reads the relevant backend object immediately before writing, merges only the keys shown as changed, and sends the backend's complete object; untouched fields — including fields the UI doesn't expose — are preserved. A save with no changes is not sent, so it cannot cause an unnecessary restart. Backend errors, permission failures, validation failures, and timeouts stay inline on the card; controls remain available for correction.

- Opening Settings also preserves unsaved backend-form edits while switching categories or leaving and returning; a clean page re-reads the real backend values. Category switches never re-read or rebuild forms.
- **Operating Mode** — shows the **active** mode as a pill (“Active: Proxy mode” or “Active: VPN mode · tproxy”). **Proxy mode** means `transparent: close`: system traffic is untouched and apps use local SOCKS5/HTTP. **VPN mode** means one of `proxy`, `whitelist`, `gfwlist`, or `pac` (which follows the rule-port split mode). Also edits the implementation (`tproxy`/`redirect`, plus `tun` only when reported supported and `system_proxy` where v2rayA offers it), IP forwarding, and excluded interface prefixes. The hint notes that VPN mode needs v2rayA's routing/root privileges; if the backend cannot apply a mode, its error is shown and the old state is re-read. A lite v2rayA build is treated like its web UI: system proxy only, IP forwarding disabled, TUN unavailable.
- **Core Settings** — log level (`trace`/`debug`/`info`/`warn`/`error`) and TCP Fast Open (`default`/`yes`/`no`).
- **Sniffing** — `disable` / `http,tls` / `http,tls,quic`, RouteOnly (disabled while sniffing is off), and a separate **Excluded domains** card (one domain per line, via `/api/domainsExcluded`). Excluded domains save immediately and apply on the next config generation; no core restart.
- **Multiplexing** — Mux on/off and concurrency 1–1024 (editable only when on). Invalid values are rejected before any request. Turning Mux off preserves the stored concurrency.
- **Subscriptions** — v2rayA's own subscription auto-update mode (off / on service start / at intervals), interval in hours (1–8760 when intervals are used), and the mode used while updating subscriptions and GFWList (direct / proxy / PAC). Switching auto-update off preserves the stored interval. The app runs no timer of its own.
- **Routing** — rule-port split mode (whitelist / GFWList / custom RoutingA; a legacy `custom` value is preserved), GFWList auto-update mode/interval, live local/remote GFWList version labels, manual **Update GFWList** (optional custom http/https link; empty uses v2rayA's default), **Remove local** (danger confirmation), and a monospace **RoutingA** editor. RoutingA and excluded domains say clearly that they apply on the next config generation and do **not** restart the core immediately. Invalid RoutingA is rejected by v2rayA and the editor keeps your text for fixing.
- **Ports & Network** — all five inbound ports (`socks5`, `http`, `socks5WithPac`, `httpWithPac`, `vmess`) with current values, 0-to-disable semantics, and LAN sharing (`portSharing`). Ports are validated as whole numbers 0–65535, against each other, against **untouched existing ports**, and against the v2rayA web service port; the backend remains the final judge (duplicates, occupied ports). Changing ports while connected asks for confirmation because v2rayA restarts the core and local endpoints change; the app re-reads ports and refreshes its endpoint list afterwards. It never silently overwrites an existing port: fields are prefilled from the backend and only changed values are saved. v2rayA 2.4.20 has no separate bind-address setting for these inbounds; the UI states that and offers LAN sharing instead. Enabling VMess may make v2rayA generate a VMess link; the app currently does not display it (use v2rayA's panel for that link).
- **Advanced** — TinyTun options (`tunAutoRoute`, `tunBypassInterfaces`, `tunProcessBackend`, `tunExcludeProcesses`, route shell type/path, setup/teardown scripts) and the core API port/services (`HandlerService`, `LoggerService`, `StatsService`). When `/api/version` reports `tinytunSupported: false`, all TUN controls and their Save button are disabled with an explanation while their stored values stay visible and are preserved by other saves. Unknown API service names reported by a newer backend are preserved even though only known ones get checkboxes.

**Restart confirmation:** v2rayA restarts a running core for `PUT /api/setting` and `PUT /api/ports`; the app asks “Apply these settings while connected?” / “Change ports while connected?” first and explains the brief drop. Cancelling sends nothing. RoutingA, excluded domains, and GFWList operations do not restart the core. Every save re-reads actual state afterwards; applying an unrelated category never clobbers values you didn't change.

**Not in this screen:** custom inbounds, DNS rules, outbound groups beyond the default proxy selection, custom PAC/site data, and tproxy white-IP groups are separate v2rayA management areas, not fields of its settings form; they remain in v2rayA's own panel. The app never edits config files.

- **Keyboard** — `Ctrl+1`…`Ctrl+5` switch pages; `Ctrl+R` refreshes; `Esc` closes dialogs. Shortcuts are also listed on the About page.

### System tray

When a StatusNotifierItem host is available (XFCE panel's `systray`/StatusNotifier plugin works):

- Tray icon carries a status dot: green when connected, cyan while connecting, amber when offline/reconnecting, red on error, muted when disconnected.
- Tooltip shows the current state and, when connected, the selected server.
- Menu: status line, **Open V2RayA Desktop**, **Connect** / **Disconnect** (dynamic), **Quit V2RayA Desktop**.
- Closing the window hides to the tray only while “Minimize to tray on close” is on and a tray exists (a one-time tray notification is attempted; whether it appears depends on your notification daemon).
- **Quit** and the tray Quit action stop only this GUI (and its timers). They never call `/api/v2ray` or system services. The backend and tunnel are left exactly as they were.
- `--minimized` starts hidden with the tray icon; without a tray the app opens normally.

---

## Backend API surface

The client was checked against v2rayA **2.4.20** (web API v5) and a clone of its source. These are the endpoints used:

| Operation | Request | Notes |
| --- | --- | --- |
| Backend identity | `GET /api/version` | Public. `version`, `hasAccounts`, `coreVersionValid`, `lastKernelExit`, etc. |
| Account existence | `GET /api/account` | Public. `hasAnyAccounts`. |
| Login | `POST /api/login` `{username,password}` | Returns a JWT in `data.token` (30 days). |
| First-run account | `POST /api/account` `{username,password}` | Only when v2rayA reports no accounts. |
| State | `GET /api/touch` | `{running, networkPaused, touch:{servers, subscriptions, connectedServer}}`. |
| Connect | `POST /api/v2ray` | Requires a selected proxy server; returns touch state. |
| Disconnect | `DELETE /api/v2ray` | Returns touch state. |
| Select server | `PUT /api/outboundConnections` `{outbound:"proxy", touches:[…]}` | Replaces the default proxy group with the chosen server; restarts the core only if running. |
| Import | `POST /api/import` `{url}` | Share link(s) or subscription URL; a subscription import appends a group and returns touch state. |
| Rename subscription | `PATCH /api/subscription` `{subscription:{id,_type:"subscription",remarks,address,autoSelect}}` | Changes remarks (and can update address/autoSelect); imported nodes and identity stay. |
| Refresh subscription | `PUT /api/subscription` `{id,_type:"subscription"}` | Fetches nodes/metadata from provider, replaces the group's node list, preserves identity and deduplicates by link. |
| Delete config | `DELETE /api/touch` `{touches:[{id,_type}]}` | Manual `server` entries and whole `subscription` groups. v2rayA 2.4.20 skips `subscriptionServer` entries; the client never attempts per-node deletion. |
| Proxy ports | `GET /api/ports` / `PUT /api/ports` | Full `Ports` object including `api:{port,services}`; PUT validates and may restart the core. |
| Settings read/write | `GET /api/setting` / `PUT /api/setting` | Full `Setting`; PUT replaces missing fields with defaults, so the client merges into a fresh read. Restarts a running core. |
| RoutingA rules | `GET`/`PUT /api/routingA` | Validated by v2rayA; applies on next config generation; no core restart. |
| Excluded domains | `GET`/`PUT /api/domainsExcluded` | One domain per line; no core restart. |
| GFWList | `GET /api/remoteGFWListVersion`, `PUT`/`DELETE /api/gfwList` | Update with optional `downloadLink`; delete local data; can be slow. |
| Ping latency | `GET /api/pingLatency?whiches=…` | TCP connect test; temporarily pauses transparent proxy; not saved. |
| HTTP latency | `GET /api/httpLatency?whiches=…[&testUrl=…]` | Separate test core; may restart real config; saves to `pingLatency`. |

Authentication uses the raw token in the `Authorization` header, matching v2rayA's web front end. A missing/invalid token returns HTTP 401; the client treats that as an expired session and returns to the login page with a notice. Mutating requests include a random `X-V2raya-Request-Id` header for v2rayA's request deduplication. Payloads and tokens are never logged.

**Not used, on purpose:**

- `/api/message` WebSocket telemetry. In 2.4.20 its products are `observatory` and `running_state`; there are no byte counters to consume.
- v2rayA management areas outside its `Setting`/`Ports` form: custom inbounds, DNS rules, extra outbound groups, custom PAC/site data, tproxy white-IP groups. Those remain in v2rayA's panel; the app never edits config files.
- Any system-service control or package management. The app never starts/stops/restarts the v2rayA service; `PUT /api/setting` and `PUT /api/ports` can make v2rayA restart its own core when you confirm an apply.

**Latency testing safety:** both latency endpoints are real v2rayA operations with side effects. Ping temporarily disables transparent proxying and restores it; HTTP starts a test core and restarts the real config if it was running. Because a test must never open a dialog or a new window, the app shows a persistent inline notice while the tunnel is connected (it is visible before you click) and runs the explicitly requested test directly, serialising tests in one queue. It never runs its own probes. Every error or timeout comes from v2rayA (or a missing result), never from fabricated values.

**Traffic limitation, restated:** per-tunnel throughput is not offered by this backend. The Traffic page therefore shows real system-wide I/O and provider quota, clearly labeled, and never labels one as the other.

---

## Data, privacy, and security

| Data | Where | Notes |
| --- | --- | --- |
| Preferences | `~/.config/v2raya-desktop/settings.json` | Mode 0600, atomic writes. Theme, backend URL, window geometry/page, startup/tray flags. No credentials. |
| Session token | System keyring, service `v2raya-desktop-session` | Account key derived from a hash of the backend URL. Only the token is stored. |
| Session fallback | Process memory only | If the keyring is unavailable, the session works until the app exits; no plaintext fallback file is created. |
| Autostart | `~/.config/autostart/v2raya-desktop.desktop` | Only created from Settings; owned and marker-tagged. |
| Diagnostics | Clipboard/UI only | Redacted report; the user chooses to copy it. |
| Logs | None persisted by the app | Errors are shown in the UI; raw backend messages are redacted and not written to disk. |

- The app makes no analytics, telemetry, update-check, or cloud requests. Network destinations are the configured v2rayA backend and local proxy ports.
- The app never reads v2rayA's config, the user's browser data, or other applications' secrets.
- Error text is passed through a humanizer and URL redaction; tokens and request headers are never included in errors or the diagnostics report.
- The login form and settings are intentionally not logged. On a bad login the password field is cleared.
- The v2rayA account credentials go directly to the backend over the configured URL (HTTP by default, as v2rayA serves it locally). Use an `https://` address if your v2rayA is exposed through TLS; the app supports both.

---

## Desktop integration details

The menu entry, desktop shortcut, user launcher, icon paths, ownership rules, and uninstall behavior are described in [Installer internals and safety](#installer-internals-and-safety) and [Uninstaller internals](#uninstaller-internals). Implementation: `scripts/install-desktop.sh`, `scripts/uninstall-desktop.sh`, `scripts/render_icons.py`.

Tested on XFCE 4.18.3: `xfce4-appfinder` finds and launches the app for all four requested searches, and the panel's StatusNotifier tray registers the running app.

---

## Icon

- Source: `assets/icon.svg` (viewBox `0 0 512 512`, transparent outside the rounded tile, no embedded raster, original vector geometry).
- Concept “Converging Route”: a deep navy rounded tile with a cyan V-shaped route descending from a white/cyan gateway diamond to two ring endpoint nodes. The geometry stays legible down to 16 px; at tray sizes a status dot is composited over the same base icon.
- PNG sizes: `assets/icon-{16,24,32,48,64,128,256,512}.png`, rendered locally from the SVG by `scripts/render_icons.py` using PyQt6 QtSvg in offscreen mode:

```bash
python3 scripts/render_icons.py
```

- UI pictograms (43 line icons in `assets/ui/*.svg`) are also original SVGs, colorized at runtime from the active theme. No stock VPN icon, brand mark, emoji, or third-party image is used.
- The launcher uses the icon name `v2raya-desktop`, installed into the user's hicolor theme at all listed sizes.

---

## Screenshots

All screenshots use the mock backend and a non-production demo account.

| Dashboard — dark | Dashboard — light |
| --- | --- |
| ![Dashboard dark](docs/screenshots/dashboard-dark.png) | ![Dashboard light](docs/screenshots/dashboard-light.png) |
| **Offline / reconnecting** | **Login** |
| ![Offline](docs/screenshots/offline.png) | ![Login](docs/screenshots/login.png) |
| **Servers — All tab, list view** | **Servers — light** |
| ![Servers dark](docs/screenshots/servers-dark.png) | ![Servers light](docs/screenshots/servers-light.png) |
| **Subscriptions — groups and real metadata** | **Subscription details** |
| ![Subscriptions](docs/screenshots/subscriptions-dark.png) | ![Subscription details](docs/screenshots/subscription-details.png) |
| **Grid view — 3 columns** | **Bulk selection — manual configurations** |
| ![Servers grid](docs/screenshots/servers-grid.png) | ![Bulk selection](docs/screenshots/servers-selection.png) |
| **Settings — General (dark)** | **Settings — General (light)** |
| ![Settings dark](docs/screenshots/settings-dark.png) | ![Settings light](docs/screenshots/settings-light.png) |
| **Operating Mode** | **Operating Mode — light** |
| ![Operating Mode](docs/screenshots/settings-operating.png) | ![Operating Mode light](docs/screenshots/settings-operating-light.png) |
| **Routing, GFWList & RoutingA** | **Ports & Network** |
| ![Routing](docs/screenshots/settings-routing.png) | ![Ports](docs/screenshots/settings-ports.png) |
| **Advanced — TinyTun & core API** | **Traffic** |
| ![Advanced](docs/screenshots/settings-advanced.png) | ![Traffic dark](docs/screenshots/traffic-dark.png) |
| **Traffic — light** | **About — dark** |
| ![Traffic light](docs/screenshots/traffic-light.png) | ![About dark](docs/screenshots/about-dark.png) |
| **About — light** | |
| ![About light](docs/screenshots/about-light.png) | |

---

## Project layout

```text
.
├── README.md                                   # user-facing overview and quick start
├── TECHNICAL_THINGS.md                         # this technical reference
├── LICENSE                                     # MIT
├── requirements.txt
├── assets/
│   ├── icon.svg, icon-16.png … icon-512.png      # original app icon
│   └── ui/*.svg                                  # original line icons
├── docs/
│   ├── API.md                                    # verified backend API notes
│   ├── FEATURE-MAP.md                            # feature → endpoint/fields/permissions/restart map
│   ├── TESTING.md                                # test matrix, commands, actual results
│   └── screenshots/*.png
├── scripts/
│   ├── install-desktop.sh                        # user-local XFCE/XDG installation
│   ├── uninstall-desktop.sh                      # safe, ownership-aware removal
│   └── render_icons.py                           # SVG → PNG renderer
├── src/
│   ├── main.py                                   # entry point
│   └── v2raya_desktop/
│       ├── app.py                                # QApplication, runtime, single instance, CLI
│       ├── paths.py                              # project/user paths and env overrides
│       ├── diagnostics.py                        # opt-in window/backend/latency lifecycle log
│       ├── backend/
│       │   ├── client.py                         # QNetworkAccessManager API client
│       │   ├── errors.py                         # error kinds, redaction, humanization
│       │   └── models.py                         # touch/server/subscription/port models
│       ├── services/
│       │   ├── controller.py                     # state machine, auth, polling, actions
│       │   ├── settings.py                       # atomic JSON preferences (0600)
│       │   ├── credentials.py                    # system keyring token store
│       │   ├── autostart.py                      # owned XDG autostart entry
│       │   ├── backend_settings.py               # Setting/Ports validation, merge, labels
│       │   ├── latency.py                        # queue + Ping/HTTP result state machine
│       │   ├── network_stats.py                  # real /proc network I/O
│       │   ├── proxy_health.py                   # non-blocking TCP checks
│       │   └── system_theme.py                   # XFCE/GNOME/GTK theme detection
│       ├── ui/
│       │   ├── main_window.py                    # shell, page routing, tray, close/quit
│       │   ├── subscription_meta.py              # status + traffic/quota/expiration metadata widgets
│       │   ├── login_page.py                     # login / setup / offline states
│       │   ├── sidebar.py, tray.py
│       │   ├── power_button.py, charts.py        # custom-painted widgets
│       │   ├── components.py, theme.py, icons.py, dialogs.py
│       │   └── pages/                            # dashboard, servers, traffic, settings, about
│       └── utils/                                # formatting, desktop-entry quoting
└── tests/
    ├── mock_backend.py                           # test-only v2rayA 2.4.20 API mock
    ├── test_units.py                             # fast unit tests (pytest)
    ├── test_features_unit.py                     # settings merge/validation + latency parser tests
    ├── test_controller_features.py               # queue/session expiry/no-clobber service tests
    ├── test_subscription_units.py                # metadata parsing, URL/name validation, view prefs
    ├── e2e_ui.py                                 # stateful UI flows against the mock
    ├── e2e_features.py                           # latency UI + every settings category against the mock
    ├── e2e_subscriptions.py                      # scroll, tabs, List/Grid, selection, subscription lifecycle, metadata, restart
    ├── e2e_capabilities.py                       # TinyTun-unsupported and lite build handling
    ├── e2e_window_stability.py                   # persistent window / no dialog / no rebuild checks
    ├── e2e_single_instance.py                    # process-level repeated-launch + window-creation checks
    ├── e2e_startup.py                            # setup / empty / offline / configured startup
    ├── e2e_remember.py                           # session save/restore/expiry
    ├── e2e_backend_switch.py                     # backend address switching safety
    ├── e2e_tray_logic.py                         # tray actions + startup/minimize toggles
    ├── test_desktop_integration.sh               # installer/uninstaller sandbox tests
    ├── live_xfce_smoke.sh                        # live X11/XFCE + read-only real backend
    └── run_all.sh                                # headless suite
```

---

## Architecture in brief

- **No worker threads for networking.** `BackendClient` uses `QNetworkAccessManager` with per-request timeouts, generation-based cancellation, and redacted error handling. A single `BackendController` state machine owns auth/backend/connection state, adaptive polling (about 4 s visible / 12 s hidden, backend-offline backoff 2/4/8/15 s), mutations, and session persistence. Backend configuration is loaded in parallel (setting, RoutingA, excluded domains, remote GFWList version) and every mutation is serialised through one busy guard; the latency tester owns a separate queue that still participates in that guard.
- **Custom-painted, QSS-themed widgets.** The UI uses Fusion style plus a large stylesheet built from a `Theme` token set; custom widget paint code pulls the same tokens and repaints on theme change. No QtQuick, QtCharts, QtWebEngine, or WebSockets are required.
- **No polling of system resources beyond what is shown.** System network sampling runs at 1 Hz only while authenticated; proxy TCP checks are event-driven and timeout after 700 ms; the system-theme watcher runs every 30 s only in System mode.
- **Measured footprint** on the test machine with the app idle on the login page: about **124 MiB RSS**, **1.4% CPU** over a 10-second steady-state window (single-machine observation, not a benchmark). No Electron or Chromium runtime is involved.

---

## Window lifecycle, stability, and diagnostics

The client is **Qt Widgets**, not QML/QtQuick: there is no `QQmlApplicationEngine`, `QQuickView`, or QML reload path. One `MainWindow` (`QMainWindow`) is created once in `DesktopRuntime`; the login/shell switch and all five pages live in `QStackedWidget` containers built once, and navigation only changes the current index. No page refresh recreates the main window or a page. Networking is single-threaded asynchronous (`QNetworkAccessManager`); there are no worker threads to leak or race UI state.

The flicker/closure bugs fixed in this update had concrete, non-visual root causes:

- **Latency tests opened a full-window translucent modal while connected.** Each Ping/HTTP/batch click could create and destroy a temporary top-level `ConfirmDialog` covering the main window, dimming it and stealing focus; under the XFCE compositor that reads as the window flashing, disappearing, or reopening. Latency tests now open **no window at all**; a permanent inline notice explains the possible brief effect when connected.
- **Every latency state change destroyed and rebuilt the whole server list.** Queued → Testing → result (and batch/refresh transitions) recreated all `ServerRow` widgets, including the button that was just clicked, losing focus and flashing the list. Rows, buttons, result pills, and the saved-latency badge now update **in place**. A canonical list rebuild only happens for real node/search/selection changes, not for latency progress or manual refresh.
- **Settings refreshed backend configuration on every category click and re-synced forms while the user was editing.** That caused field churn and could discard unsaved edits when navigating. Category switches are now purely visual; unsaved backend-form edits are tracked and preserved, and the Settings page re-reads from v2rayA only when the forms are clean.
- **A simultaneous-launch race in single-instance handling could steal a live socket.** The old code called `QLocalServer.removeServer()` immediately after a failed `listen()`, which could remove a just-bound live instance's socket and let a second instance start. `acquire_single_instance()` now retries raising the existing instance before treating a socket as stale; secondary launches never construct a runtime or window.
- **Re-raising the window called `show()` unconditionally.** `show_window()` now performs only the needed transition (hidden → show, minimized → restore, visible → raise/activate) so tray Open and a second launch preserve the one mapped window, page, size, and position. No window flags were added and no XFCE compositor setting was changed.
- **Latency batch start toast removed**; progress is shown by the existing inline status/row states instead of a transient overlay.

**Opt-in diagnostics:** set `V2RAYA_DESKTOP_LOG=1` for stderr or `V2RAYA_DESKTOP_LOG=/path/to/file.log` to append timestamped lifecycle events: app startup/shutdown, window creation/show/hide/close/raise/navigation, backend request start/response (method and fixed endpoint path only), latency queue enqueue/start/result/finish, and single-instance events. Nothing is logged by default. Credentials, tokens, request bodies, query strings (`whiches`), server names/addresses, and subscription URLs are never logged. The stability and single-instance tests run with this enabled and assert on it.

More API detail: [docs/API.md](docs/API.md).

---

## Testing and verification

All test commands, environments, actual results, and limitations are documented in **[docs/TESTING.md](docs/TESTING.md)**. Summary of the final runs:

| Suite | Command | Result |
| --- | --- | --- |
| Unit tests | `pytest -q tests/test_units.py tests/test_features_unit.py tests/test_controller_features.py tests/test_subscription_units.py` | 110 passed (35 existing + 49 feature + 7 controller + 19 subscription units) |
| E2E UI (mock backend, offscreen) | `python3 tests/e2e_ui.py` | 99/99 checks |
| E2E latency + settings | `python3 tests/e2e_features.py` | 137/137 checks |
| E2E servers/subscriptions (scroll, List/Grid, selection, add/refresh/rename/remove, metadata, restart) | `python3 tests/e2e_subscriptions.py` | 112/112 checks |
| E2E capability/permission paths | `python3 tests/e2e_capabilities.py` | 17/17 checks |
| Window stability / no flicker / no dialog / in-place updates | `python3 tests/e2e_window_stability.py` | 205/205 offscreen; 206/206 under real X11 |
| Single-instance / repeated launch | `python3 tests/e2e_single_instance.py` | 25/25 offscreen and under real X11 |
| Startup scenarios | `python3 tests/e2e_startup.py {setup,empty,offline,configured}` | 6/6, 10/10, 6/6, 2/2 |
| Session restore / expiry | `python3 tests/e2e_remember.py` | 14/14 |
| Backend switch safety | `python3 tests/e2e_backend_switch.py` | 17/17 |
| Tray logic + startup toggles | `python3 tests/e2e_tray_logic.py` | 29/29 |
| Desktop scripts (sandbox) | `bash tests/test_desktop_integration.sh` | 39 passed, 0 failed |
| Live XFCE/X11 smoke | `DISPLAY=:0.0 bash tests/live_xfce_smoke.sh` | 26 passed (earlier baseline; not repeated for this incremental update) |
| Live X11 window checks (mock backend) | `DISPLAY=:0.0 QT_QPA_PLATFORM=xcb python3 tests/e2e_window_stability.py` | 206/206 passed (rerun in this update) |
| Live X11 single-instance (mock backend) | `DISPLAY=:0.0 QT_QPA_PLATFORM=xcb python3 tests/e2e_single_instance.py` | 25/25 passed (rerun in this update) |
| Live X11 Servers/subscriptions (mock backend) | `DISPLAY=:0.0 QT_QPA_PLATFORM=xcb python3 tests/e2e_subscriptions.py` | 112/112 passed (rerun in this update) |

Headless total for this update: **828 checks** — 110 pytest + 718 scripted E2E/sandbox, all passing (see [docs/TESTING.md](docs/TESTING.md)). X11 checks use the mock backend and open only test windows; they never contact the real v2rayA. The live XFCE smoke run was not repeated because the real backend had an active tunnel; no live subscription, rename, delete, refresh, import, or settings-write was sent to the real backend in this update. `/api/version` before and after still reported v2rayA 2.4.20 with `lastKernelExit: running`.

Run headless suite:

```bash
cd /home/amirreza/Desktop/Apps/v2ray
bash tests/run_all.sh
```

Run the live XFCE suite (requires the installed integration and an X11 session):

```bash
cd /home/amirreza/Desktop/Apps/v2ray
DISPLAY=:0.0 bash tests/live_xfce_smoke.sh
```

The live suite checks the real XFCE tray and menu, installs nothing, and only performs read-only GETs against the real v2rayA API. Sign-in and mutations in it use the test-only mock backend. **No real v2rayA connect/disconnect/import/delete/settings-write/latency-test/subscription operation was performed because no live v2rayA credentials were available**; all such flows were tested against the mock backend. The earlier live run happened while the core was stopped; during this incremental update the live backend reported the core as running (`lastKernelExit: running`) and was only inspected read-only, with no tunnel action taken.

---

## Known limitations

- **Per-tunnel traffic counters are unavailable** in v2rayA 2.4.20; the Traffic page shows real system-wide I/O and provider quota instead, clearly labeled.
- **Individual subscription nodes can't be deleted in v2rayA 2.4.20.** `DELETE /api/touch` ignores `subscriptionServer` entries in the backend source. Bulk selection therefore covers manual servers only; subscription-node checkboxes are disabled with an explanation and Select All selects only manual servers. The only delete path for subscription nodes is removing their whole group (with a dialog that explains node + URL removal).
- **Subscription metadata is provider-dependent.** Quota/traffic/expiry show only when the provider sends supported `Subscription-Userinfo` or SIP008 data through v2rayA. Missing or malformed fields show "Subscription information unavailable"/"Expiration unavailable"; zeros are shown only when reported. Metadata is not cached locally — v2rayA's touch payload is authoritative.
- **No custom user groups.** Subscription groups mirror v2rayA's subscriptions and ids; names are stored in v2rayA remarks. Renaming uses `PATCH /api/subscription` (checked in v2rayA 2.4.20). A naming failure after a successful import is reported as a warning with the group left intact so the user can rename it; it is never silently deleted.
- **No Persian/RTL localization in this version.** The app was English-only before this update and remains English-only; all new Servers/subscription labels, errors, and dialogs are English/LTR. Persian labels, right-to-left layout, and translated strings remain a future task; preserving a localization layer that does not exist was not possible, and the gap is not hidden. New strings are kept in normal Qt widgets/labels so a future translation pass can reach them.
- **Backend settings writes were tested against the mock, not the live service.** The live v2rayA 2.4.20 was inspected read-only (version, account state, web bundle) and its core/service state was left untouched. Every apply/validation/error path in Settings was exercised against `tests/mock_backend.py`, including full-object replacement semantics; real-world permission/routing failures still surface v2rayA's error and the UI re-reads state.
- **No editors for other v2rayA management areas.** Custom inbounds, DNS rules, extra outbound/proxy groups, custom PAC/site data, and tproxy white-IP groups are not part of `Setting`/`Ports` and remain in v2rayA's panel. The VMess link that `/api/ports` may return is not displayed.
- **Latency tests depend on v2rayA's own side effects.** Ping can briefly pause transparent proxying; HTTP starts a test core and may restart a running config. The app shows an inline connected notice and never opens a dialog before a test; it cannot make those backend operations interruption-free. Subscriptions themselves cannot be tested, only their nodes; no test can run while another mutating operation holds v2rayA's lock.
- **System-proxy and TUN availability follow `/api/version`.** `tinytunSupported`, `lite`, `isRoot`, and `os` are read from the backend; if the backend build cannot provide TUN or system proxy, the UI disables/hides those choices and explains why. TUN options are shown only when TinyTun is supported; lite builds are forced to system proxy.
- **Single-choice server selection.** The client manages the default `proxy` group with one chosen server. A multi-server proxy group created elsewhere is displayed via its primary selection and will be replaced if you choose a server here; other outbound groups and routing rules are never touched.
- **Live authenticated backend flows were not tested** against the real service (no credentials; mutating tests were intentionally not run against the live backend). The verified API surface and mock coverage are documented in [docs/API.md](docs/API.md) and [docs/TESTING.md](docs/TESTING.md).
- **XFCE/X11 is the tested desktop.** Other XDG desktops should pick up the menu entry and shortcut, but GNOME/KDE and Wayland were not exercised. The tray requires a StatusNotifierItem host.
- **System theme tracking** was verified by resolving the current desktop theme and switching modes; a live desktop-theme flip while the app is open was not performed.
- **Aesthetic review is subjective.** Layout was checked with automated label-clipping, horizontal-overflow, minimum-size, and widget-geometry audits plus screenshots; a human should still review the screenshots for taste.
- **No packaging** (AppImage/DEB/RPM) is provided by request.
- **v2rayA compatibility** was verified for 2.4.20's API; other versions may differ.

---

## Troubleshooting details

- **“PyQt6 is required”** — install `python3-pyqt6` and `python3-pyqt6.qtsvg`; run `python3 src/main.py` to test.
- **Login page says backend offline** — confirm v2rayA is running (`systemctl status v2raya`, read-only) and the address matches; default is `http://127.0.0.1:2017`. The app does not start the service for you.
- **Tray icon missing** — the XFCE panel needs a StatusNotifier/systray plugin. Without a tray, the app opens normally, close-to-tray is disabled, and `--minimized` falls back to showing the window.
- **Session not remembered** — install `python3-keyring` and ensure a Secret Service (e.g., gnome-keyring) is running for your login session; otherwise the token is memory-only.
- **Icon not showing immediately on the desktop** — the desktop shortcut is installed and executable; XFCE may take a moment or a panel refresh. `xfce4-appfinder` should show the icon immediately; `update-desktop-database` and `xdg-icon-resource forceupdate` are run by the installer.
- **Installer refuses a file** — it found an existing file at one of its target paths that it does not own. Inspect/remove that file yourself (or rename it); the installer intentionally does not overwrite unrelated files.
- **Uninstaller left an icon** — the file no longer matches the installed hash/asset; it is reported as left untouched. Remove it manually if desired.
- **Can't delete one server inside a subscription** — v2rayA 2.4.20 only supports removing the whole subscription group. Use Subscriptions → Remove; Bulk Delete deliberately targets manual configurations only and leaves groups alone.
- **Subscription shows "Subscription information unavailable"** — the provider did not send quota/expiration headers that v2rayA exposes. Refresh the group; if the provider still sends none, only its name, host, node count, and last update can be shown.
- **Add Subscription failed or timed out** — the dialog keeps your name and URL in place with the backend error; v2rayA contacts the provider, so slow/unreachable feeds can take up to its timeout. No group is added on failure.
- **A subscription group was imported but its name is the provider host** — v2rayA created the group but the naming PATCH failed; use Rename on the Subscriptions tab. The imported nodes/URL are intact.

---

For the user-facing overview, screenshots, requirements, quick start, license, and credits, see [README.md](README.md).
