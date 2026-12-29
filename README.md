<div align="center">

# V2RayA Desktop

**A calm, native Linux desktop client for your existing v2rayA service.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](#requirements)
[![PyQt6 6.6+](https://img.shields.io/badge/PyQt6-6.6%2B-41CD52?logo=qt&logoColor=white)](#requirements)
[![Platform: Linux Mint / XFCE](https://img.shields.io/badge/Platform-Linux%20Mint%20%7C%20XFCE-87CF3E?logo=linuxmint&logoColor=white)](#requirements)
[![Tests: 828 headless + 26 live](https://img.shields.io/badge/Tests-828%20headless%20%2B%2026%20live-2ea44f)](#testing)

</div>

> **Not a VPN. Not a repackaged v2rayA. Not Electron.**
>
> A focused front end for the v2rayA service already running on your machine — real connection state, real per-node latency tests, and v2rayA's own operating, core, routing, and port settings through its authenticated HTTP API.

Built with Python and PyQt6 for **Linux Mint 22.3 / XFCE 4.18** (X11). XDG-compliant, installed entirely in your home directory, with a dark default theme, a fully designed light theme, and a System option.

![V2RayA Desktop — Dashboard in dark mode](docs/screenshots/dashboard-dark.png)

*Dashboard in dark mode against the mock test backend. Selected server, connection state, duration, and local reachability are live data.*

> [!TIP]
> **Quick start:** `python3 src/main.py` from this checkout, or `./scripts/install-desktop.sh` for menu, desktop, icon, and tray integration.

## Highlights

| | |
| --- | --- |
| **Real, never simulated** — connection state, system traffic, per-node Ping/HTTP latencies, ports, and settings all come from the live v2rayA backend. | **Calm window lifecycle** — one persistent main window; latency results update in place; tests never open dialogs, popups, or extra windows. |
| **Nine settings categories** — General, Operating Mode, Core, Sniffing, Multiplexing, Subscriptions, Routing, Ports & Network, and Advanced. | **Safe by construction** — fresh backend reads, merge-only full-object writes, validation, conflict checks, restart confirmations, and preserved drafts. |
| **Native XFCE integration** — menu search, desktop shortcut, nine icon sizes, StatusNotifier tray, and user-owned autostart. | **Privacy-first** — token only in the system keyring; no cloud, analytics, telemetry, or update pings; opt-in diagnostics never log secrets. |
| **Servers, organised** — All / Manual / Subscriptions tabs, compact List or 1–3 column Grid, saved view preferences, and safe bulk deletion of manual nodes. | **Real subscription metadata** — traffic, quota, and expiration from provider metadata through v2rayA; extras are shown only when the provider supplies them. |

## Contents

- [What it does](#what-it-does) · [Screenshots](#screenshots) · [Requirements](#requirements)
- [Run from source](#run-from-source) · [Install desktop integration](#install-desktop-integration) · [Uninstall](#uninstall-desktop-integration)
- [Using the app](#using-the-app) · [Privacy and security](#privacy-and-security) · [Testing](#testing)
- [Important limitations](#important-limitations) · [Troubleshooting](#troubleshooting) · [Technical reference](#technical-reference)
- [License](#license) · [Credits and provenance](#credits-and-provenance)

---

## What it does

- **Real connection control** — a large custom-painted power button with Disconnected, Connecting, Connected, Reconnecting, Error, and Disconnecting states from v2rayA. Selections update the default `proxy` group; connect/disconnect use the backend's own API.
- **Servers workspace** — All / Manual / Subscriptions tabs, search by name/address/group/protocol, a compact List view or a responsive 1–3 column Grid, and saved view/column preferences. Manual configurations can be selected individually or with Select All and deleted in one confirmed batch; subscription nodes are clearly marked as group-managed.
- **Subscription management** — add a named subscription via the **+** tab with URL validation and duplicate protection; each group shows imported node count, last update, status, traffic/quota, and expiration when available. Refresh, rename, view details, and remove groups with an explicit confirmation that explains node and URL removal. v2rayA remains the source of truth for nodes, metadata, and scheduled updates.
- **Real Ping and HTTP tests** — separate **Ping test** and **HTTP test** actions on every node, with exact milliseconds or mapped errors, independent Ping/HTTP results, loading/queued states, retry, and **Ping all** / **HTTP all** batches through one controlled queue. Results update inline; no separate window is opened.
- **A real settings centre** — nine categories covering mode, core, sniffing, Mux, subscriptions, GFWList, RoutingA, ports, TinyTun, and the core API. Values are read from v2rayA, validated, merged into a fresh copy, written only on Save, and confirmed when a running core would restart.
- **Honest traffic view** — real system-wide I/O from `/proc/net/dev` for the default-route interface plus provider subscription quota. Per-tunnel counters do not exist in v2rayA 2.4.20, so none are invented.
- **Native tray and desktop integration** — a real StatusNotifierItem with status, Open, Connect/Disconnect, and Quit; menu search for `v2rayA`, `V2Ray`, `VPN`, and `V2Ray Client`; icons at nine sizes; user-owned autostart. **Quitting the app never stops or disconnects the backend.**
- **Privacy-first and local-first** — the session token lives in the system keyring, errors are redacted, and there is no telemetry, cloud, or update check.

**Scope:** V2RayA Desktop is a client only. It never installs, replaces, starts, stops, or restarts the v2rayA service, never edits config files, and runs no VPN or latency probes of its own. See [Scope and non-goals](TECHNICAL_THINGS.md#scope-and-non-goals) and [Known limitations](#important-limitations).

---

## Screenshots

All screenshots use the mock backend and a non-production demo account.

| All servers — tabs, sources, and latency results | Subscriptions — groups with real quota and expiration metadata |
| --- | --- |
| ![Servers list view](docs/screenshots/servers-dark.png) | ![Subscriptions tab](docs/screenshots/subscriptions-dark.png) |
| **Grid view — 3 columns** | **Bulk selection — manual configurations only** |
| ![Servers grid view](docs/screenshots/servers-grid.png) | ![Bulk selection toolbar](docs/screenshots/servers-selection.png) |
| **Settings — Operating Mode (light)** | **Settings — Routing, GFWList & RoutingA** |
| ![Settings — Operating Mode in light theme](docs/screenshots/settings-operating-light.png) | ![Settings — Routing](docs/screenshots/settings-routing.png) |

More views — including dashboard, traffic, settings, about, and login in dark and light themes: [full gallery](TECHNICAL_THINGS.md#screenshots) · [docs/screenshots](docs/screenshots).

---

## Requirements

| Component | Requirement | Tested with |
| --- | --- | --- |
| OS / desktop | Linux, XFCE recommended; X11 session | Linux Mint 22.3 (Zena), XFCE 4.18.3, X11 |
| Python | 3.10 or newer | 3.12.3 |
| Qt / PyQt6 | PyQt6 6.6+, Qt 6 with QtSvg and QtNetwork | PyQt6 6.6.1, Qt 6.4.2 |
| Session storage | `keyring` + a Secret Service — optional | keyring 24.3.1, Secret Service |
| v2rayA | Existing v2rayA 2.4.x service, normally `http://127.0.0.1:2017` | v2rayA 2.4.20 |
| Display | 1040×640 minimum logical size; 1200×700 default | 1360×768 |

```bash
sudo apt update
sudo apt install python3-pyqt6 python3-pyqt6.qtsvg python3-keyring
```

`python3-keyring` is optional: without it (or without a running Secret Service), sign-in works for the session but is not remembered across restarts. There are no other Python dependencies.

---

## Run from source

```bash
cd /home/amirreza/Desktop/Apps/v2ray
python3 src/main.py
```

Useful options:

```text
python3 src/main.py --version
python3 src/main.py --help
python3 src/main.py --backend-url http://127.0.0.1:2017
python3 src/main.py --minimized          # start hidden in the tray (requires a tray)
```

The default backend is `http://127.0.0.1:2017`. A second launch hands off to the running instance and exits; single-instance is scoped per user and config directory. On first launch the client probes `/api/version` and shows login for the existing v2rayA account, or v2rayA's own first-run setup when no account exists. Environment overrides for development are in [Run options](TECHNICAL_THINGS.md#run-options-and-environment-variables).

---

## Install desktop integration

```bash
cd /home/amirreza/Desktop/Apps/v2ray
./scripts/install-desktop.sh
```

Run as your normal desktop user, without `sudo`. It installs only into your home directory, is safe to re-run, and never calls v2rayA or system services. It creates a launcher, menu entry, desktop shortcut, nine icon sizes, and an ownership manifest.

Search the XFCE menu or `xfce4-appfinder` for `v2rayA`, `V2Ray`, `VPN`, or `V2Ray Client`. The installer's exact file list, conflict rules, and ownership behavior are in [Installer internals](TECHNICAL_THINGS.md#installer-internals-and-safety).

---

## Uninstall desktop integration

```bash
cd /home/amirreza/Desktop/Apps/v2ray
./scripts/uninstall-desktop.sh
```

Run as your normal user. It removes only this client's launcher, menu entry, desktop shortcut, owned icons, manifest, and owned autostart entry. Use `--purge` to also remove saved preferences and the session token for the configured backend. It preserves unrelated files, your source checkout, the v2rayA service, its configuration, and any active tunnel. Full behavior: [Uninstaller internals](TECHNICAL_THINGS.md#uninstaller-internals).

---

## Using the app

### First run and signing in

- The client probes the existing v2rayA service and signs in to your account. Only the returned session token is remembered, in the system keyring; your password is never saved.
- With no existing account, it offers v2rayA's own admin-account setup. Existing accounts are never changed.
- If the backend is unreachable, an offline card offers Retry and automatic retry/backoff. An expired session returns to the login page with a notice; the tunnel is left alone.
- Signing out clears the local session only. It never disconnects or stops the tunnel or service.

### Servers: tabs, views, and bulk selection

- **Tabs:** **All** shows manual and subscription configurations together; **Manual** shows only configurations you added yourself; **Subscriptions** shows named subscription groups and their imported servers. The **+** tab opens a menu for **Add subscription…** (name + URL) and **Add share link…** (the existing import dialog). The header's **Add configuration** button still imports share links or subscription URLs.
- **List and Grid:** [List] shows compact rows; [Grid] shows cards in 1, 2, or 3 columns (default 2). The column selector appears only in Grid view. The view mode and chosen column count are saved and restored after restart; the grid reduces its effective columns when the window is too narrow so cards stay readable. Switching views never reloads data.
- **Sources and selection:** Every card shows its source (`Manual` or the subscription group name). Clicking **Select** shows checkboxes and a compact bulk bar with **Select All**, **Deselect All**, and **Delete Selected**. Selected cards are highlighted, the bar shows the count, and deletion always asks for confirmation first.
- **Manual only:** v2rayA 2.4.20 cannot delete a single imported subscription node; Delete Selected therefore removes only manual configurations, and subscription-node checkboxes are visibly disabled with an explanation. Use the group's **Remove** action to remove a whole subscription. Select All only selects manual configurations.
- **Latency tests:** Each node still has separate **Ping test** and **HTTP test** buttons calling v2rayA's own endpoints, with exact milliseconds or mapped errors (`Timeout`, `Bad response`, `Unsupported`, `System error`, …). Results are independent; green = normal, amber = high, red = failed, grey = untested. **Ping all** / **HTTP all** run through one controlled queue in chunks of 8 and update in place.
- **Stable scrolling:** Starting Ping all or HTTP all never rebuilds the list, opens a dialog, steals focus, or moves the scrollbar. You can scroll freely while tests run, and a manual Refresh during testing keeps your chosen position. When the tunnel is connected, a persistent inline notice explains the possible brief effect of v2rayA's own tests; the tunnel stays connected.

### Subscriptions

- **Add:** choose **+ → Add subscription…**, enter a name such as *Personal* or *Work*, and paste an `http://` or `https://` URL. Invalid URLs are rejected inline before any request; duplicate URLs are refused. v2rayA downloads and imports the subscription, then the app stores the group name via its supported subscription update. Success is reported only after the import succeeds; if naming fails, the group is still imported and the app warns you to rename it later.
- **Groups and metadata:** Each group shows its name, provider host, imported node count, status (`Ready`, `Expired`, `Quota used`, `Empty`, or `Not updated`), last update, and—when the provider supplies `Subscription-Userinfo` or SIP008 data—traffic usage, quota, remaining allowance, and expiration. Remaining traffic is calculated only when the required values exist, expiry dates use the system's local timezone, and missing or malformed metadata shows **Subscription information unavailable** rather than zeros. Open a group with **View servers** / **Hide servers**; **Details** shows the full metadata card.
- **Refresh:** **Refresh** re-downloads through v2rayA, preserves the group's identity and name, replaces its node list without duplicates, and refreshes metadata when the provider sends it. Automatic subscription updates remain v2rayA's own scheduler under Settings → Subscriptions; this app adds no competing scheduler.
- **Rename:** changes only the group's v2rayA remarks; its URL, nodes, and refresh history stay untouched.
- **Remove:** asks first and explains that the group, its imported nodes, and the subscription URL record are removed from v2rayA. Manual configurations and other groups are not affected. The full URL is never shown again in the UI or written to this app's logs or settings; v2rayA stores it as the source of truth.

### Traffic

Two real, separately labelled sources are shown: **system network I/O** from `/proc/net/dev` for the default-route interface (60-second chart, session totals), and **subscription quota** from the provider's `info` field when present. These are never presented as per-tunnel usage. The backend exposes no per-tunnel counters.

### Settings

| Category | What you can change |
| --- | --- |
| **General** | Appearance (Dark / Light / System), launch at startup, start minimized, close-to-tray, backend/account, local proxy details, diagnostics |
| **Operating Mode** | Proxy mode vs VPN mode, active-mode indicator, VPN policy and implementation, IP forwarding, excluded interfaces |
| **Core Settings** | Log level, TCP Fast Open |
| **Sniffing** | Sniffing mode, RouteOnly, excluded domains |
| **Multiplexing** | Mux on/off and concurrency (1–1024) |
| **Subscriptions** | Auto-update mode/interval and update-time routing |
| **Routing** | Rule-port split mode, GFWList auto-update/data, RoutingA rules |
| **Ports & Network** | SOCKS5 / HTTP / PAC / VMess ports, LAN sharing |
| **Advanced** | TinyTun options, core API port and services |

Every value is read from v2rayA, shown with its purpose and restart behavior, validated, and merged into a fresh backend copy; untouched fields are preserved. No-op saves are not sent. Changes that make v2rayA restart a running core ask first; RoutingA and excluded domains apply on the next config generation. Unsaved backend-form edits survive category switches and leaving/re-entering Settings. Unsupported options (for example TinyTun on a build without it) are disabled and explained, not faked. Full field-by-field details: [Application behavior details](TECHNICAL_THINGS.md#application-behavior-details).

### System tray

- The tray icon shows connection state and offers Open, Connect/Disconnect, and Quit.
- Closing the window hides it to the tray by default when a tray host exists; without a tray, closing quits.
- **Quit only stops this GUI.** It never calls disconnect or stops the v2rayA service; the tunnel keeps running.

---

## Privacy and security

- **Session:** only the v2rayA session token is stored, in the system keyring (`v2raya-desktop-session`); it is never written to settings, logs, errors, or diagnostics. Without a keyring, it stays in memory.
- **No telemetry:** no analytics, cloud requests, update checks, or tracking. Network traffic is only to your configured v2rayA backend and local proxy ports.
- **Redacted diagnostics:** copied reports omit usernames, passwords, tokens, subscription URLs, node addresses, and keyring details.
- **Opt-in debug logging:** set `V2RAYA_DESKTOP_LOG=1` (or a file path) to log window/backend/latency lifecycle events; it is silent by default and never logs credentials, tokens, query payloads, or node data.

Full data table and security details: [Data, privacy, and security](TECHNICAL_THINGS.md#data-privacy-and-security).

---

## Testing

| Check | Result |
| --- | --- |
| Headless suite (`bash tests/run_all.sh`) | **828 checks** — 110 pytest + 718 scripted E2E/sandbox, all passing |
| Servers/subscriptions E2E (`tests/e2e_subscriptions.py`) | **112/112** (scroll stability, tabs, List/Grid, selection, add/refresh/rename/remove, metadata, restart) |
| Live XFCE/X11 smoke | **26/26** (earlier baseline; not repeated in this incremental update) |
| Live X11 Servers/subscriptions suite | **112/112** |
| Live X11 window stability | **206/206** |
| Live X11 single-instance | **25/25** |

Run the headless suite:

```bash
cd /home/amirreza/Desktop/Apps/v2ray
bash tests/run_all.sh
```

Run the live XFCE smoke test (requires the installed integration and an X11 session):

```bash
DISPLAY=:0.0 bash tests/live_xfce_smoke.sh
```

Test environment, exact commands, full results, and remaining gaps are documented in [docs/TESTING.md](docs/TESTING.md) and [Testing and verification](TECHNICAL_THINGS.md#testing-and-verification). Live mutating checks use the mock backend; the real v2rayA service was only read-only and its active tunnel was left untouched. The earlier XFCE smoke run was not repeated; the X11 window, single-instance, and Servers/subscriptions suites were rerun under X11 for this update.

---

## Important limitations

- **No per-tunnel traffic counters** exist in v2rayA 2.4.20; the Traffic page shows real system-wide I/O and provider quota instead.
- **Individual subscription nodes cannot be deleted in v2rayA 2.4.20.** Its DELETE endpoint ignores `subscriptionServer`, so bulk selection covers manual configurations only; remove a whole subscription group from Subscriptions (the dialog explains that its imported nodes and URL record go with it).
- **No Persian/RTL localization** exists in this version; the interface, including all new Servers and subscription labels, is English-only and left-to-right. Persian/RTL remains a documented future task.
- **Subscription metadata depends on the provider.** Quota and expiration appear only when the provider includes supported metadata through v2rayA; the app never invents values and keeps no separate local metadata cache. Subscription URLs stay in v2rayA; names are stored in v2rayA remarks.
- **Backend writes (settings, subscription add/rename/refresh/remove, bulk deletion) were tested against the mock backend**, not the live service; no live credentials were available. The live backend was not modified.
- **No custom user-defined groups** are added: subscription groups mirror v2rayA's own subscriptions. Selecting and deleting manual nodes in bulk does not delete subscription groups; removing a subscription does not touch manual nodes.
- **Not every v2rayA management surface is covered:** custom inbounds, DNS rules, extra outbound groups, custom PAC/site data, and tproxy white-IP groups remain in v2rayA's panel. The VMess link returned by `/api/ports` is not displayed.
- **XFCE/X11 on v2rayA 2.4.20 is the tested environment;** other desktops/Wayland and other v2rayA versions were not exercised. No packaging (AppImage/DEB/RPM) is provided.

See [Known limitations](TECHNICAL_THINGS.md#known-limitations) for the complete list.

---

## Troubleshooting

- **“PyQt6 is required”** — install `python3-pyqt6` and `python3-pyqt6.qtsvg`; test with `python3 src/main.py`.
- **Backend offline** — check `systemctl status v2raya` (read-only) and that the address matches `http://127.0.0.1:2017`. The app does not start the service.
- **No tray icon** — the XFCE panel needs a StatusNotifier/systray plugin. Without one, the app opens normally and close-to-tray is disabled.
- **Session not remembered** — install `python3-keyring` and ensure a Secret Service (for example gnome-keyring) is running; otherwise the token is memory-only.

More fixes and explanations: [Troubleshooting details](TECHNICAL_THINGS.md#troubleshooting-details).

---

## Technical reference

- **[TECHNICAL_THINGS.md](TECHNICAL_THINGS.md)** — architecture, window lifecycle, servers/subscription internals, scroll-stability fix, full settings/latency/API behavior, installer internals, privacy table, complete test matrix, limitations, and troubleshooting.
- **[docs/API.md](docs/API.md)** — verified v2rayA API notes, request/response shapes, timeouts, and deliberately unused endpoints.
- **[docs/FEATURE-MAP.md](docs/FEATURE-MAP.md)** — feature-to-endpoint/field/permissions/restart mapping.
- **[docs/TESTING.md](docs/TESTING.md)** — test environment, exact commands, results, bugs fixed, and gaps.
- **[docs/screenshots](docs/screenshots)** — full screenshot set.

---

## License

MIT © 2026 Rick Garage. See [LICENSE](LICENSE) for the full text.

---

## Credits and provenance

Application, UI, theme, diagnostics, installer, tests, and icon concept are original to this project. It uses only Qt/PyQt6 and the Python standard library; no third-party UI frameworks, stock icon sets, or brand assets are bundled. The existing v2rayA installation is used only through its public HTTP API; no v2rayA files, packages, services, or configuration are modified.
