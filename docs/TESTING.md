# Testing V2RayA Desktop

This page records what was actually run, on what machine, and what remains untested. No test result below is inferred: every listed suite was executed during development and again for the final state described here.

Final counts for the Servers/subscription update: **828 headless checks** (110 pytest cases + 718 scripted E2E/sandbox checks), all passing. The earlier live XFCE smoke baseline remains **26 checks** in `live_xfce_smoke.sh`; it was **not repeated** for this incremental update because the live v2rayA had an active tunnel. Under real X11 with the mock backend, this update reran **206 window-stability checks**, **25 process-level single-instance checks**, and **112 Servers/subscription checks**, all passing. The real backend was not contacted by these X11 suites; `/api/version` before and after still reported v2rayA 2.4.20 and `lastKernelExit: running`. No live mutation, subscription operation, or tunnel action was performed. The new subscription suite adds 19 pytest cases and 112 E2E checks.

## Test environment

| Item | Value |
| --- | --- |
| OS | Linux Mint 22.3 (Zena), kernel 7.0.0-56-generic, x86_64 |
| Desktop | XFCE 4.18.3; X11 session (`DISPLAY=:0.0`); XFCE panel StatusNotifier host present |
| Hardware | HP EliteDesk 800 G3 SFF, Intel Core i5-6500, 8 GB RAM, Intel HD 530 |
| Display | 1360×768, 96 DPI |
| Python / Qt | Python 3.12.3, PyQt6 6.6.1, Qt 6.4.2 |
| Keyring | `keyring` 24.3.1 with Secret Service (ChainerBackend) |
| Existing backend | v2rayA 2.4.20, `v2raya.service` active, HTTP API at `http://127.0.0.1:2017`; during the earlier live baseline the core was stopped. During this incremental update `/api/version` reported `lastKernelExit: running` (an active tunnel); it was inspected read-only and left untouched |
| Test framework | pytest 9.1.1; custom scripted E2E; bash sandbox tests |

No live v2rayA credentials were available and none were extracted. The real backend was exercised **read-only** (public version/account, 401 protections, login-page rendering) in the earlier baseline; this incremental update only read `/api/version` and cloned/fetched the v2rayA 2.4.20 source and web bundle read-only to confirm subscription endpoints. All login, connect, disconnect, selection, import, subscription add/rename/refresh/remove, metadata, bulk deletion, and settings flows ran against the mock backend. No live core was started or stopped, and no live subscription/import/delete/settings write was sent.

## Headless suite

```bash
cd /home/amirreza/Desktop/Apps/v2ray
bash tests/run_all.sh
```

Result: **exit 0 — all headless test groups passed.**

| Group | Command | Checks | Result |
| --- | --- | --- | --- |
| Unit tests | `python3 -m pytest -q tests/test_units.py tests/test_features_unit.py tests/test_controller_features.py tests/test_subscription_units.py` | 110 tests | **110 passed** (35 existing + 49 feature units + 7 controller/service tests + 19 subscription units) |
| Full UI flows against mock | `python3 tests/e2e_ui.py` | 99 | **99/99 passed** |
| Latency tests + v2rayA settings | `python3 tests/e2e_features.py` | 137 | **137/137 passed** |
| Servers, subscriptions, grid, selection, scroll | `python3 tests/e2e_subscriptions.py` | 112 | **112/112 passed** |
| Capability/permission paths (no TinyTun, lite) | `python3 tests/e2e_capabilities.py` | 17 | **17/17 passed** |
| Window stability / no flicker / no dialog / in-place updates | `python3 tests/e2e_window_stability.py` | 205 (offscreen; 206 under X11) | **205/205 passed** offscreen; **206/206 passed** on real X11 (both rerun in this update) |
| Single-instance / repeated launch | `python3 tests/e2e_single_instance.py` | 25 | **25/25 passed** offscreen and **25/25** under real X11 (rerun in this update) |
| Startup: first-run setup | `python3 tests/e2e_startup.py setup` | 6 | **6/6 passed** |
| Startup: empty configurations | `python3 tests/e2e_startup.py empty` | 10 | **10/10 passed** |
| Startup: offline then recovery | `python3 tests/e2e_startup.py offline` | 6 | **6/6 passed** |
| Startup: saved backend URL, no override | `python3 tests/e2e_startup.py configured` | 2 | **2/2 passed** |
| Session save / restore / expiry | `python3 tests/e2e_remember.py` | 14 | **14/14 passed** |
| Backend address switch safety | `python3 tests/e2e_backend_switch.py` | 17 | **17/17 passed** |
| Tray actions + startup/tray settings | `python3 tests/e2e_tray_logic.py` | 29 | **29/29 passed** |
| Installer/uninstaller sandbox | `bash tests/test_desktop_integration.sh` | 39 | **39 passed, 0 failed** |

Headless total: **828 checks** — 110 pytest + 718 scripted E2E/sandbox. Under real X11, the Servers/subscription suite also passed **112/112** with the mock backend. The live XFCE smoke row is historical baseline evidence and was not rerun in this update because the real backend had an active tunnel; no real backend mutation was made.

The E2E scripts run offscreen (`QT_QPA_PLATFORM=offscreen`) in isolated temporary HOME/XDG directories. Screenshots and a per-check results file from `e2e_ui.py` are written to a temp directory printed at the end.

### What the Servers/subscription suite covers

`tests/e2e_subscriptions.py` (112 checks, mock backend only):
- **Scroll stability:** starts Ping all and HTTP all, samples the scrollbar while results stream in, scrolls manually mid-batch, triggers a manual read-only Refresh during the batch, and asserts the scrollbar, row/widget objects, and layout object identity survive. Covers List and Grid modes, no dialog/top-level window, no focus steal, and an inline error path. Root cause investigated: earlier list rebuilds on latency updates; this update keeps latency/selection/expansion out of the rebuild signature, updates cards in place, allows read-only refresh during latency, restores scroll only on explicit rebuilds with a staleness token, and never auto-`ensureWidgetVisible` except after a deliberate Add Subscription.
- **Tabs:** All, Manual, Subscriptions, + menu; counts; source labels; group expansion/collapse; details dialog; no extra tabs or custom groups.
- **List/Grid:** list, grid default 2 columns, 3 columns, 1 column, equal card widths, no horizontal overflow, responsive reduction at 1040 px, saved `settings.json`, and restore after a full runtime restart.
- **Selection/bulk:** checkboxes visible, subscription-node checkboxes disabled and explained, Select All selects manual only, individual toggle, highlight, count, Delete Selected dialog content, cancel sends nothing, confirm sends exactly one DELETE, manual servers only removed while subscription groups remain, success toast, exit selection mode, failed deletion stays inline and preserves selection with exactly one request, no duplicate request.
- **Subscriptions:** + menu → Add Subscription dialog; invalid URL rejected with no request; valid URL imports nodes, names group via PATCH, switches to Subscriptions, reveals group, shows success; secret URL/token absent from diagnostics and settings; duplicate URL refused inline with no request; unreachable/timeout failure inline, dialog re-enabled, no group added, no PATCH; metadata-free add shows "Subscription information unavailable"; repeated Refresh preserves id/URL/node count and updates node names/metadata with exactly one PUT; Rename preserves identity and URL; Remove cancel/confirm messages, node + URL explanation, only that group removed, manual servers untouched; individual subscription-node delete refused by controller and never attempted; full URL never displayed in normal cards.
- **Metadata:** standard `Subscription-Userinfo` upload/download/total/used/remaining/percent, local-timezone expiry, expired status/pill, quota exhausted status, SIP008 Used/Remaining without fake total/percentage, missing metadata unavailable phrase and no fake zeros, malformed date rejected.
- **Persistence:** `servers_view_mode=grid`, `servers_grid_columns=3` saved, a fresh `SettingsStore` reloads them, and a second `DesktopRuntime` with the same config restores Grid + 3 columns and groups/metadata after restart.

**Unit tests (`tests/test_subscription_units.py`, 19 cases):** standard/SIP008 metadata parsing, used/remaining/percent calculations, expired/quota-exhausted, malformed metadata rejection, quota KB/MB/GB/TB formatting, http/https URL validation and whitespace/host/scheme rejection, name trimming/length, persisted view/column preferences, and fallback clamping.

### What the headless suites cover

**Unit tests (`tests/test_units.py`)**
- URL normalisation and rejection of malformed/unsafe backend addresses.
- Error humanisation, error-kind classification, retryability, URL/credential redaction.
- Byte/rate/duration/relative-time/quota/protocol/routing formatting.
- Touch payload parsing; node and subscription resolution; zero-based `sub` handling; selected proxy vs other outbounds; dangling selections; quota parsing; proxy port defaults/endpoints.
- Settings round-trip, atomic 0600 file, reload, validation/clamping, corrupt-file backup, unknown fields, non-numeric width.
- Autostart ownership markers, 0644 mode, `--minimized` sync, refusal to overwrite/remove unowned files.
- Desktop-entry Exec quoting (spaces, `%`, quotes, `$`).
- `/proc/net/route` and `/proc/net/dev` parsing (default-route metric selection, byte counters, missing files).
- Real keyring save/load/delete round-trip under a throw-away URL (test key cleaned up; skipped if keyring unavailable).

**E2E UI (`tests/e2e_ui.py`)** — real widgets, theme manager, controller, dialogs, proxy health, network stats, and mock backend:
- Login page validation: bad credentials → inline error, password cleared; correct login; initial selection.
- Dashboard states and labels: disconnected, connected, duration tick, proxy checks, selected server card.
- Server selection while disconnected; switching while running through the confirmation dialog; mock backend confirms the outbound group was replaced.
- Connect and disconnect through the power button; mock running state verified each time.
- Add configuration success (subscription) and failure (inline error, cancel preserves state); inserted subscription rendered; **delete subscription removes it and its nodes**; search filter, no-match state, search clear; delete standalone server with confirmation; update subscription and refreshed node label; manual **Refresh** button performs a real `/api/touch` and returns to idle; toast paths.
- Backend address dialog validation (bad scheme rejected, shorthand normalised).
- Auth expiry: `/api/touch` 401 → login page notice, token cleared, mock tunnel still running; sign-in restores connected state.
- Backend offline while authenticated: offline banner, Reconnecting hero/power button, disabled Add; backend restarts; state recovers as connected; Add re-enabled. No writes on interruption.
- Settings: theme cards; dark → light → system → dark; light stylesheet applied and persisted; system-mode hint; proxy availability pills; routing/diagnostics values; diagnostics run and copy report; report redaction assertions (no teacher/token/server hostname/username); autostart launch on/off, owned file, no `--minimized` initially; sign-out confirmation returns to login without touching mock running state; login again.
- About: version pill; copy version info; Open panel button enabled when online.
- Traffic: subscription usage signal rendered.
- Window resizing at 1040×640, 1180×700, 1360×760 across all five pages: no horizontal scrollbar/overflow; minimum size enforced.
- Close without tray (offscreen): `_quitting` set; no `DELETE /api/v2ray`; backend running state untouched.
- Label-clipping audit (run separately, documented below): no clipped labels on login or any page at 1200×700 and 1040×640 after fixes.

**Feature units (`tests/test_features_unit.py`)**
- Setting patch validation: every real enum (`logLevel`, `tcpFastOpen`, `inboundSniffing`, `transparent`, `transparentType`, `pacMode`, `proxyModeWhenSubscribe`, auto-update modes), Mux range, interval range/mode rules, boolean/string types, unsupported keys.
- Merge helpers preserve unknown/unrelated backend fields (e.g. `dnsCacheSize`, future keys) and never inject invented keys; port merge preserves untouched ports and API fields. Port validation covers duplicates, service-port conflicts, invalid values, duplicate API ports, API services.
- Model payload shapes for `whiches` (`sub: null` for manual nodes, zero-based for subscription nodes) and full `Ports`/API payloads.
- `parse_latency`: milliseconds, TIMEOUT, UNSUPPORTED PROTOCOL, BAD RESPONSE, INVALID, NOT STABLE, SYSTEM ERROR, DNS/lookup, empty/no-result, generic errors, raw-detail preservation, thresholds, loading/success helpers.

**Controller/service tests (`tests/test_controller_features.py`)** — QCoreApplication, real controller, mock backend:
- Ping and HTTP are serialised in one queue, both result sets are kept separately, and the backend request order is Ping then HTTP.
- Session expiry during queued latency clears the queue, resets the tester, ends the session, shows a login notice, and refuses new tests.
- Busy latency blocks settings mutation with a friendly reason and no backend write; invalid Mux/unknown keys are rejected before any HTTP request.
- A changed port that conflicts with an **untouched** current port is rejected after merging, with no PUT and no state change.
- Unknown API services reported by a newer backend are preserved while changing another port; untouched ports stay intact.
- RoutingA and excluded-domain saves do not touch `/api/v2ray` or unrelated settings; invalid RoutingA is rejected and the stored rules survive.
- Applying one setting merges into a fresh read and preserves unknown/unrelated fields (`dnsCacheSize`, TUN values, sniffing).

**Latency + settings E2E (`tests/e2e_features.py`)** — 133 checks against the real widgets, controller, and mock backend:
- *Latency:* initial grey/untested state; old saved latency kept as a separate badge; per-row Ping and HTTP buttons; exact values; Ping/HTTP independence and endpoint isolation; red timeout/bad-response/unsupported/system-error mapping with raw tooltip; amber high latency (Ping 420 ms, HTTP 980 ms); loading and queued states; buttons/rows disabled while busy; queue order; batch Ping and HTTP split into 8+3 chunks for 11 nodes; batch progress text and button reset; independent results after batches; **connected Ping/HTTP/batch run inline with no dialog, popup, or extra top-level window**; the persistent inline connected notice is visible; tunnel stays running and no DELETE is sent; queue/session behaviour is additionally covered in controller tests.
- *Settings:* all nine categories and category rail navigation; no horizontal overflow in each category; every category's controls prefilled from non-default backend values (mode/policy/type/ipforward/exclusions, log/TFO, sniffing/RouteOnly/domains, mux, subscription modes/intervals/update policy, pac mode/GFW auto-update/versions/RoutingA, five ports + LAN sharing, TUN fields, API port/services); real active-mode pill; no-op save sends no PUT; mode/policy/type/ipforward/exclusions apply; core log/TFO apply; sniffing + RouteOnly apply; RouteOnly disabled while sniffing off; domains apply via `/api/domainsExcluded` without settings PUT or core restart; Mux invalid rejected locally, valid applied, off preserves stored concurrency; subscription interval mode validation and interval preservation; routing split mode + GFW auto-update; RoutingA save, invalid rejection, editor text kept, no-change not resent, no core restart; GFWList custom-link update + label refresh + link cleared, invalid link rejected locally, download failure shown without changing data, delete confirmation reject/accept and label refresh; port duplicates against untouched ports, service-port conflict, non-numeric input, valid save/re-read, derived endpoints updated, untouched VMess/API/TUN fields preserved; LAN sharing applied; TUN options and core API port/services applied and re-read, out-of-range API port rejected; v2rayA permission failure on setting apply, backend port-bind failure with busy state cleared; connected settings save confirm/reject; connected port-change confirm/reject; tunnel stays running and no DELETE during confirmed settings apply.
- *Observability:* request counts/paths/PUT bodies are checked for no-clobber and restart behaviour; errors stay inline; apply buttons re-enable after failures.

**Capability/permission E2E (`tests/e2e_capabilities.py`)** — 17 checks:
- `tinytunSupported: false`: TUN controls and Save disabled, note explains why, stored TUN values remain visible and are preserved by an unrelated save; disabled button sends nothing; `tun` and `system_proxy` (root/Linux) are not offered; VPN mode still works with tproxy/redirect.
- `lite: 1` (re-read via backend version): only `system_proxy` is offered, IP forwarding is disabled with an explanation, TUN remains disabled.

**Window stability (`tests/e2e_window_stability.py`)** — real `MainWindow`, controller, pages, mock backend; offscreen in the default suite and also run under real `DISPLAY=:0.0`/`xcb`/XFCE:
- Main-window event filter counts Show/Hide/Close/WindowStateChange during every operation; extra visible top-level windows and active modal dialogs are checked after each step.
- Cold login and config load; one visible main window; all page objects persistent.
- Two full navigation rounds across all five pages: same window object, geometry, page, shell stack; no show/hide/close/state events; no extra top-level; page widget objects unchanged.
- Re-raising the already-visible window via `rt.show_window()` on three pages (tray Open / second-launch path): same window/page/geometry; no mapping events; no extra window.
- Settings: category switches do not GET `/api/setting` and create no window events; clean navigate away/back re-reads values; user edit marks forms dirty; draft survives category switches and leaving/re-entering Settings without a config refresh; applying while disconnected works inline (toast only) and clears dirty; light/dark theme switches keep window/page/geometry and create no window events.
- Minimize/restore uses the same window, page, page object, and geometry; no extra windows.
- Backend temporarily unavailable (mock stopped): refresh detects offline; offline navigation through all five pages keeps the window mapped and page correct; no window events; mock restarted → controller recovers; window/page/geometry unchanged.
- Servers/latency: delayed single Ping and HTTP (0.35 s) inspected mid-flight and after completion — same `ServerRow` and button object identities, same list layout, loading/result pills update inline, window/page/geometry unchanged, no dialog/top-level, no show/hide/close/state events. Batch Ping and batch HTTP keep all row/button identities; repeated navigation during a background Ping keeps the window stable; returning shows the result with the original row.
- Request timeout: per-instance Ping timeout shortened to 250 ms against a 0.6 s backend delay; timeout becomes a red `Ping: Timeout` pill; window stays mapped with no dialog/top-level; test completes and UI recovers.
- Connected inline path: inline notice says Connected; Ping, HTTP, and batch run with no dialog/extra window, tunnel running, no DELETE; window event counts unchanged.
- Settings confirmation dialog (explicit, parented, modal): while open it is the only extra visible top-level window and the main window stays visible; closing it leaves the main window on Settings with unchanged geometry and no window events; tunnel stays running.
- Close while a latency test is in flight: offscreen/no-tray path closes and quits without reopening; real X11/tray path hides to tray (`window.close_to_tray`), the hidden in-flight test finishes without creating a window, and explicit Quit then shuts down cleanly. In both paths the tunnel stays running and no DELETE is sent; in-flight callbacks after shutdown do not recreate the window.
- Diagnostics log assertions: `window.created` appears exactly once; navigation, show/raise, close/quit, shutdown, latency queue, and backend request/response events are present; no password, token, `whiches` query, node name/address, or `Authorization` text appears.

**Single-instance (`tests/e2e_single_instance.py`)** — process-level, run offscreen and under real X11:
- Starts one real `src/main.py` process against the mock; waits for `instance.server_listening` and `window.created`.
- Launches the real app twice more against the same config/socket; both secondary processes exit 0 quickly, never log `window.created`/`app.runtime_created`/`window.shown`, log `instance.existing_found` + `instance.secondary_exit`, and leave no traceback.
- First process remains alive; its log still has exactly one `window.created`, at least two `instance.raise_requested` and `window.show_requested` re-raises, one `window.shown`; no `window.hidden`.
- `/proc` environment scan shows exactly one process owns the test socket after cold start and after both repeated launches.
- SIGTERM cleanly exits the GUI (exit 0); log contains `app.shutdown`; no extra window creation; mock backend running state unchanged and no `/api/v2ray` DELETE; no process remains; logs contain no demo password/token/node data.
- This exercises the fixed `acquire_single_instance()` retry path (no live socket stealing) and the idempotent `show_window()` path.

**Startup scenarios**
- `setup`: backend with no account; setup form; mismatched passwords rejected locally; account created through `POST /api/account`; signed-in state; mock has the account.
- `empty`: signed in with zero configurations; no selection; Connect disabled; Servers empty state; Add enabled; import a share link via the controller; row rendered; select; Connect enabled.
- `offline`: started against an unreachable port; offline card, retry button, scheduled auto-retry; backend started on the same port; automatic recovery to the login form; sign-in works.
- `configured`: backend URL stored in `settings.json`, app launched with no `--backend-url` override and no env URL; reaches login using saved settings. (This guards the path used by the installed desktop launcher.)

**Session restore (`tests/e2e_remember.py`)** — controller-level with a fake credential store:
- Sign-in with remember writes the token only to the credential store; settings contain no token/password.
- A second controller with the same settings auto-restores the session without a second `/api/login`; selected server loads.
- Expired token → unauthenticated, login notice, stored token removed, `session_persisted` cleared.

**Backend address switch (`tests/e2e_backend_switch.py`)** — two independent mock backends:
- Invalid URL rejected without changing state.
- Switching A→B persists the address, asks for sign-in, and **does not stop A's running tunnel** (no `DELETE /api/v2ray`).
- B can be signed into and connected independently; both tunnels remain running.
- Switching back to A restores A's saved session and its still-running tunnel; B is untouched; no disconnect request sent to either.

**Tray logic (`tests/e2e_tray_logic.py`)** — real `TrayController`, `QSystemTrayIcon`, menu actions, `SettingsPage`, with `isSystemTrayAvailable()` monkeypatched to `True` (offscreen has no tray host):
- Tray actions at startup (status, Open, Connect, Quit), icon set, tooltip.
- Open shows window; Connect/Disconnect work through the tray actions and update labels/tooltip/backend without touching anything else.
- With tray available: toggles enabled; launch-at-startup writes owned autostart; start-minimized only enabled after launch-at-startup; its toggle adds/removes `--minimized`; launch off removes the entry; minimize-to-tray toggle persists.
- Close-to-tray: window hides, `_quitting` stays false, backend untouched; Open restores it.
- Tray Quit: starts shutdown, sends no disconnect, backend state untouched.

**Desktop scripts (`tests/test_desktop_integration.sh`)** — runs entirely in temp HOME/XDG sandboxes:
- Installs menu entry, desktop shortcut, launcher, 9 icons, manifest; required fields present; `desktop-file-validate`; 0600 manifest; 0755 launcher/shortcut.
- Launcher executes `--version`.
- GTK icon theme resolves `v2raya-desktop`.
- Second install is idempotent (same file set, exit 0).
- Uninstall removes owned menu/shortcut/launcher/manifest/icons; preserves unrelated menu/shortcut/autostart entries, unowned autostart, a modified icon, user files in the app data dir, and preferences (without `--purge`); service state unchanged; second uninstall succeeds.
- Conflicts: unrelated launcher/menu entry/desktop shortcut are refused and byte-preserved; nothing else is installed after a refusal.
- Spaces in HOME/desktop/project path: install and uninstall work; Exec quoted; validator passes; launcher works.
- `--purge`: removes settings and only the configured test keyring token (unavailable-keyring path is skipped gracefully).

## Live XFCE/X11 checks

```bash
cd /home/amirreza/Desktop/Apps/v2ray
DISPLAY=:0.0 bash tests/live_xfce_smoke.sh
```

Result: **26 passed, 0 failed** (final rerun). The first attempt had one transient `xfce4-appfinder` launch miss for the `v2rayA` keyword; an immediate rerun passed all 26, and the same keyword then continued to pass. This is test-harness/appfinder startup flakiness, not an application failure: no traceback or app-side error was logged.

This script uses the real XFCE session, the installed desktop entry, the real tray (StatusNotifierWatcher), and the real application process. It starts the mock backend for sign-in/tray tests and uses the real v2rayA only for entry launches and read-only GETs.

Covered live:
- **Real backend read-only baseline:** `/api/version` is 2.4.20; `/api/account` and `/api/version` succeed; `/api/touch` and `/api/ports` return 401 without a token. v2rayA version, core state (`stopped`), service state (`active`), and the mock's request log are unchanged at the end.
- **Tray registration:** a new StatusNotifierItem appears in `org.kde.StatusNotifierWatcher`; tooltip says “V2RayA Desktop — Disconnected”; after login the app window title becomes “Dashboard — V2RayA Desktop”.
- **Close-to-tray:** Alt+F4/real window close unmaps the window, leaves the process alive, keeps the tray item, and saves preferences (`minimize_to_tray: true`).
- **Tray Activate:** SNI `Activate` reopens the hidden window.
- **Quit cleanup:** terminating the app removes the tray item; no `DELETE /api/v2ray` request was sent; mock running state is untouched.
- **Keyring auto-login and `--minimized`:** a second launch with saved settings starts hidden, registers a tray icon, and—after tray Activate—shows the Dashboard already signed in without typing a password.
- **XFCE menu search:** `xfce4-appfinder` finds and launches V2RayA Desktop for `v2rayA`, `V2Ray`, `VPN`, and `V2Ray Client` (4/4). No traceback in the launch logs.
- Installed desktop shortcut exists and is executable; the installed menu entry validates; the GTK icon theme resolves `v2raya-desktop`.

Additional live checks performed and observed (outside or in addition to the script):
- **Window stability under real X11/XFCE:** `DISPLAY=:0.0 QT_QPA_PLATFORM=xcb python3 tests/e2e_window_stability.py` → **206/206 passed**. This ran the real window manager/compositor path for navigation, re-raise, settings category/draft/apply, themes, minimize/restore, backend outage/recovery, in-flight Ping/HTTP/batches, navigation during background tests, request timeout, connected inline tests, confirmation dialog open/close, close-to-tray while a test runs, explicit Quit, and log assertions.
- **Single-instance under real X11/XFCE:** `DISPLAY=:0.0 QT_QPA_PLATFORM=xcb python3 tests/e2e_single_instance.py` → **25/25 passed**; the first process created one window, two repeated launches exited 0 without creating a window/runtime, and SIGTERM left the mock backend untouched.
- **Single-instance:** with the same config dir and no `--allow-multiple`, a second launch exited 0 while the first stayed alive with one window.
- **Real install → real uninstall → reinstall:** `uninstall-desktop.sh` on the real HOME removed only the app's menu entry, shortcut, launcher, 9 icons, and manifest; the before/after `~/Desktop` and `~/.local/share/applications` listings differed only by `v2raya-desktop.desktop`; unrelated entries remained. Real v2rayA version/core/service state was unchanged (`2.4.20 stopped`, service active). Reinstall restored all integration. `desktop-file-validate` passes with a non-blocking hint that the additional `Security` category could be extended with `Settings` or `System`; it is not an error.
- **Tray live menu clicks** were not clicked with a mouse. The live script verifies tray presence, tooltip, Activate, close-to-tray, and Quit cleanup via process termination; the Connect/Disconnect/Open/Quit QAction wiring is covered by `e2e_tray_logic.py` using the real `TrayController` (offscreen with a patched availability flag). The tray's SNI `ContextMenu` invocation was attempted and did not open a usable keyboard-navigable menu from a synthetic call; that path is therefore not claimed as live-tested.
- **`--minimized` without a tray:** in an offscreen run where no tray host is available, the window opens normally instead of hiding invisibly (fallback path verified).
- **Idle footprint:** on the login page, after startup settled, steady-state CPU over a 10-second window was 1.4% (one sample) and RSS was ~124 MiB. This is a single-machine observation, not a benchmark.

### Additional checks during visual QA

- A label audit checked every visible `QLabel` on the login page and all five app pages at 1200×700 and 1040×640 for horizontal clipping and wrapped-label height. It found no clipped labels after fixing login reassurance wrapping and button height conflicts caused by QSS min-heights.
- The new Settings pages were audited for label, select, pill, and button clipping at 1040×640, 1200×760, and 1360×760. One genuinely clipped option text (`Whitelist — proxy everything except CN sites`) and one long heading were shortened; the remaining 1–2 px sizeHint deltas were font-metric false positives (the labels paint fully).
- Horizontal overflow checks covered all pages at 1040×640, 1180×700, and 1360×760 in `e2e_ui.py`, and all nine settings categories at 1040/1200/1360 in `e2e_features.py`.
- New screenshots cover servers with mixed latency results, all key settings categories, and light/dark versions; see `docs/screenshots/`.
- Screenshots were captured from the real widgets for login, dashboard (dark/light/connected/offline), servers, traffic, settings, and about; see `docs/screenshots/`. These are generated from the mock backend; no screenshot is a mock-up.
- The model used for this work could not inspect images visually; the visual review here is therefore mechanical (geometry, clipping, overflow, screenshots), not a human aesthetic judgement. The screenshots are included so you can judge the look directly.

## Bugs found and fixed while testing

These were real defects caught by the tests/interactive checks, listed for transparency:

1. **`SettingsStore` attribute error on the no-override launch path** — `BackendController` accessed `settings.backend_url` instead of `settings.settings.backend_url`. In-process tests always passed `--backend-url`, masking it; launching from the installed XFCE menu exposed it. Fixed; `e2e_startup.py configured` now guards the path, and menu search is live-tested.
2. **Settings load crash on non-numeric `window_width`** — hand-edited/corrupt JSON could raise `ValueError` in `validate()` during startup. Unit test exposed it; validation now falls back safely.
3. **QSS `min-height` conflicting with fixed button heights** — buttons shrank to 40/38/34 px and clipped; fixed by removing min-heights from button rules.
4. **Tray icon shown before its icon was set** — Qt logged “QSystemTrayIcon::setVisible: No Icon set” at startup. `update()` now runs before `show()`, and icons refresh on theme changes (including when only the effective theme changes).
5. **XDG desktop parsing with spaces in `$HOME`** — `/usr/bin/xdg-user-dir`'s shell wrapper failed silently and fell back to `~/Desktop`, so the shortcut went to the wrong place. Both scripts now read `XDG_DESKTOP_DIR` from `user-dirs.dirs` first, then fall back. Covered by the space-path sandbox test.
6. **`--purge` targeted the default backend's keyring token instead of the configured one** — because settings were removed before the configured URL was read, cleanup fell back to `127.0.0.1:2017`. The test caught that the test token remained; cleanup now runs before deleting the settings file and only removes the configured backend's key. The defective run happened only against a sandbox config; this app had never saved a real v2rayA session on this machine, so there was no real session token to remove. All test tokens were cleaned and the corrected behaviour is covered by the purge test.
7. **Qt abort warning on shutdown** — aborting a reply that had already finished produced `QNetworkReplyImplPrivate::error...`. Aborts are now guarded by `reply.isFinished()`.
8. **Subscription deletion test ordering bug** (test code) and an earlier wrong assertion about humanised error text were fixed in the tests, not the app.
9. **Latency results were all reported as “No result”** — `LatencyTester._on_result` built its result map without the method in the key, while lookups used `(method, type, id, sub)`. The Ping endpoint returned `45ms` correctly (confirmed from the request log), but the UI discarded it. Fixed by keying results by method as well; covered by controller and UI tests that assert separate Ping/HTTP values from the same node.
10. **Port conflict with an untouched existing port slipped past client validation** — validating only the changed-keys patch could not see that `socks5=20171` collided with an existing `http=20171`. The controller now validates the complete merged port object after its fresh read (and the web service port against changed fields); a service test and a UI test cover the case.
11. **Lite build selection** — when `/api/version` reported `lite: 1`, the type list still offered tproxy and the current type was preserved as selectable. It now mirrors v2rayA's web UI: `system_proxy` is the only implementation offered, IP forwarding is disabled, and TUN stays off; covered by `e2e_capabilities.py`.
12. **`QIntValidator` import location** (test-development only) — imported from `QtWidgets` instead of `QtGui`; caught immediately by compile/import checks before any final run. Not a released bug.

### Window/flicker bug-fix round

13. **Latency tests opened a temporary full-window modal.** While the tunnel was running, every individual Ping/HTTP/batch click constructed a frameless translucent `ConfirmDialog` covering the main window, dimming it and taking focus, then destroyed it. On XFCE this could read as the window flashing, disappearing, or reopening, and it violated the requirement that Ping/HTTP never open a new window. Fixed by removing all latency confirmation dialogs; latency tests now run directly and inline with a persistent inline connected-safety notice. The settings/ports confirmation dialogs remain only where the user explicitly applies a restarting change.
14. **Every latency state transition rebuilt the entire server list.** The list signature included latency results/busy state, so `queued` → `testing` → result (and batch start/end) called `_rebuild_list()`, destroying all rows and the clicked button, losing focus and flashing the list. Rows now update pills/buttons/saved-ping badges in place; latency state, batch state, saved-ping updates, and manual refresh are excluded from the rebuild signature. `e2e_window_stability.py` checks row/button identity mid-flight and after completion across Ping, HTTP, and batches.
15. **Settings did config/UI churn on navigation and could lose drafts.** Every Settings category click called `refresh_backend_config()`, and entering Settings always refreshed and resynced all forms, overwriting edits and repainting fields. Category switches are now purely visual; backend-form edits are tracked and block automatic sync/refresh; a clean Settings page still re-reads real values. Drafts survive category switches and leaving/re-entering Settings.
16. **Simultaneous-launch race could create a second instance.** `start_single_instance_server()` called `QLocalServer.removeServer()` immediately after a failed `listen()`. If a second launch raced the first while it was binding, the second could remove the first's live socket, bind it itself, and both processes would run with separate windows. `acquire_single_instance()` now retries raising the existing instance before any stale-socket cleanup and again after cleanup; secondary launches exit before constructing a runtime/window. Covered by the process-level single-instance test under offscreen and real X11.
17. **`show_window()` unconditionally re-showed an already-visible window.** Tray Open and repeated launches called `show()`, `raise_()` and `activateWindow()` every time. It now performs only the needed transition (hidden → show, minimized → restore, visible → raise/activate) and leaves the existing window, page, geometry, and state in place. No window flags or compositor settings were changed.
18. **Transient latency batch-start toast removed.** Batch progress is already shown inline (status text and row states); removing the extra overlay reduces visual motion during tests.
19. **Ping all / HTTP all scroll jump investigated and locked down.** The historical cause was full-list rebuilding on latency state changes and row recreation; the fix remains in-place latency updates with latency excluded from `_data_sig`. The new tabs/grid keep view/selection/expansion out of that signature, keep the `_list_layout` object, never call `ensureWidgetVisible` during tests, and restore scroll with a staleness token only on explicit rebuilds. Manual Refresh is now permitted during latency tests (read-only `/api/touch`) and preserves position. `e2e_subscriptions.py` samples the scrollbar during Ping all and HTTP all, scrolls manually mid-batch, refreshes during a batch, and checks row/layout identity, focus, and absence of dialogs in List and Grid modes (offscreen + X11).
20. **Failed bulk deletion cleared the selection.** The controller's transient `delete_many` busy state was treated like an unrelated operation, causing selection mode to exit and the failed-delete retry selection to vanish. Selection now stays active through `delete_many`; errors stay inline in the confirmation dialog, the backend is unchanged, and exactly one DELETE is sent.
21. **Subscription naming after import.** v2rayA's `POST /api/import` cannot take a group name. The client imports first, identifies the new group, then uses `PATCH /api/subscription` to store the user's name. Duplicate URLs are rejected before any request; success is reported only after the import succeeds; a naming failure is a warning with the group left intact rather than a silent rollback. The full URL is never logged or saved locally (verified in diagnostics/settings).


## Known gaps and limitations

- **No live authenticated v2rayA operations or settings writes.** No credentials were available and we did not read any secrets from the browser, keyring, or v2rayA config. Consequently, live connect/disconnect/select/import/delete/update/register, live settings/ports/routing/GFW writes, live latency tests, and live session expiry were not run against the real backend. They are covered against a faithful mock and were validated at the API-shape level from source, the live web bundle, and live read-only checks. In particular, real routing-permission failures for VPN mode were not exercised live.
- **Per-tunnel traffic counters do not exist** in the backend API used; the app shows system-wide I/O and provider quota with explicit labels. This is not a placeholder; it is the honest maximum available.
- **Single-choice server selection** for the default proxy group. Other groups/routing are never edited. Multi-server load-balancing groups created elsewhere would be replaced by choosing a server in this client.
- **Live tray menu activation by mouse/keyboard** was not verified; action wiring and state updates are covered programmatically. Live tray presence/tooltip/Activate/close-to-tray were verified.
- **System theme change watcher** (30 s re-check) and a live desktop-theme flip were not exercised; resolving the system theme and switching modes were.
- **Other desktops / Wayland** were not tested. The app uses XDG conventions, but XFCE/X11 is the only tested environment. On Wayland, tray support and `xdotool`-based tests would differ.
- **Aesthetic quality** is not objectively testable by these checks; screenshots are provided for review.
- **Uninstaller destructiveness on real HOME** was tested for the normal path; `--purge` was tested only in sandbox with a test key to avoid removing any real saved session. The real reinstall after uninstall preserved the installed state.
- **No packaging** (AppImage/DEB/RPM) was built, by request.
- **No Persian/RTL localization.** The app was English-only before this update, and this Servers/subscription update did not add a language selector, translated strings, or RTL layout. All existing and new labels, dialogs, errors, and settings pages are English-only, left-to-right. **The requested Persian/English switching and RTL checks could not be performed because the feature does not exist**; this remains a known gap, not a claim of support.
- **Individual subscription nodes cannot be deleted** through v2rayA 2.4.20: `DELETE /api/touch` ignores `subscriptionServer`. Bulk selection is intentionally restricted to manual configurations and subscription-node checkboxes are visibly disabled; the only supported delete path for subscription nodes is removing the whole group (clearly confirmed, with URL record and nodes). The app never attempts an unsupported per-node request.
- **Subscription metadata is provider-dependent and not cached locally.** Traffic/quota/expiration appear only when the provider supplies `Subscription-Userinfo` or SIP008 metadata through v2rayA; missing/malformed fields show the unavailable phrases. Names are stored in v2rayA remarks via PATCH; there are no custom groups, and no local copy of nodes/metadata is kept. Subscription URL/token absence from logs and settings was verified; the URL is still stored by v2rayA (by design).
- **Live subscription/mutation flows were not tested against the real backend.** Add/refresh/rename/remove, metadata, bulk delete, and selection were exercised against the mock backend and (for window/scroll behavior) under real X11 with the mock. The live v2rayA had an active tunnel and no credentials; it was only read for `/api/version` and left untouched (`lastKernelExit: running` before and after).
- **No editors for v2rayA surfaces outside Setting/Ports.** Custom inbounds, DNS rules, extra outbound groups, custom PAC/site data, and tproxy white-IP groups remain in v2rayA's panel. VMess links returned by `/api/ports` are not shown.
- **Latency side effects are inherent.** Ping can briefly pause transparent proxying and HTTP can restart a test core; the inline connected notice informs the user, but direct inline execution means there is no blocking confirm step before a latency test (required to avoid opening any window). Only nodes can be tested (not subscription objects).
- **GFWList and HTTP tests can take a long time.** The UI disables conflicting controls and shows button/queue progress, but there is no per-node server-side progress stream; long HTTP tests may take up to the 120 s client timeout.

## Mapping to the requested checks

| Requested check | Evidence |
| --- | --- |
| App startup | Live XFCE launch, menu search, tray script; E2E UI; startup scenarios |
| Backend detection | Live read-only version/account; incompatible/offline paths; startup scenarios; unit URL tests |
| Backend unavailable | Offline startup + auto recovery; offline-while-authenticated + recovery in E2E |
| Authentication | Wrong password, setup/registration, login, keyring persistence, expiry, sign-out — mock E2E + live keyring launch |
| State sync | Dashboard selected server and state, connection duration, adaptive polling observed in flows |
| Connect/disconnect | E2E UI, tray logic (actions), offline/recovery; mock backend request/state assertions; never live |
| Config listing/selection | E2E servers flows, search, add/delete/update, empty state, selection while running confirmation |
| Proxies | Ports from mock, dummy TCP listeners for availability, dashboard/Settings checks, diagnostics report |
| Dark/light | Theme switching, persisted setting, screenshots for all pages in both themes |
| Resize | 1040×640, 1180×700, 1360×760 no horizontal overflow; min size enforced |
| Icon | Original SVG/PNGs, GTK icon theme resolution, installed 9 sizes, desktop/window icon |
| Shortcut/menu search/keywords | Installer tests; live XFCE appfinder launches for 4 keywords; desktop shortcut present/executable |
| Installer idempotency | Sandbox second-run file set; real reinstall after uninstall |
| Uninstaller safety | Sandbox conflicts/unrelated/modified/preserve tests; real uninstall/reinstall; service unchanged |
| Backend never stopped | No `DELETE /api/v2ray` on close/quit/sign-out/switch; service/version unchanged in live tests; mock request-log assertions |
| Persistent main window / no flicker / no unexpected closures | `e2e_window_stability.py` (offscreen 205/205, real X11 206/206): single `window.created`, main-window Show/Hide/Close/State event counters, no extra top-level/modal during navigation/latency/theme, in-place row/button identity, geometry/page preservation, minimize/restore, offline/recovery, close-during-test, close-to-tray; diagnostics log assertions; screenshots not a substitute for event checks |
| No duplicate application instances / repeated opening | `e2e_single_instance.py` (25/25 offscreen and X11): secondary processes exit 0 with no runtime/window logs, existing window raised, one process owns socket, one `window.created`, SIGTERM clean, no backend disconnect |
| Background operations do not block/interrupt UI; no threads | Async `QNetworkAccessManager`; window event counts stay zero during in-flight tests and repeated navigation; batch/queue tested; no worker threads exist; Python signal handler keeps event loop responsive |
| XFCE window management | No custom window flags added; live XFCE smoke 26/26 (earlier baseline, not repeated this update); real X11 stability suite 206/206 and X11 Servers/subscriptions 112/112 (rerun); minimize/restore and close-to-tray exercised; compositor untouched |
| Diagnostics/logging | Opt-in `V2RAYA_DESKTOP_LOG`; stability/single-instance tests assert lifecycle/backend/latency events and absence of credentials/tokens/query/server data; disabled by default |
| No fake stats/no fake settings | Traffic page uses real `/proc` I/O + provider quota only; settings toggles alter real files/settings; disabled state where tray unavailable |
| Ping/HTTP individual, failures, timeouts, batches, UI responsiveness | `e2e_features.py` latency section (real mock Ping/HTTP endpoints, timeout/bad-response/unsupported/system-error, loading/queued, 8+3 batches, connected inline execution); `e2e_window_stability.py` mid-flight row/button identity, timeout, no dialog/top-level, window event counts; `test_controller_features.py` queue/session expiry; `test_features_unit.py` parser |
| Settings read/apply: mode, log level, sniffing, Mux, subscription updates, GFWList, routing, ports | `e2e_features.py` settings section (all nine categories, real `PUT /api/setting`, `/api/ports`, `/api/routingA`, `/api/domainsExcluded`, `/api/gfwList`, per-category confirmations, no-clobber checks); `test_controller_features.py` merge/preserve/no-clobber |
| Unsupported settings/modes/permissions | `e2e_capabilities.py` (TinyTun unsupported, lite); `e2e_features.py` (permission error, port bind failure, out-of-range/invalid values); TUN disabled explanations |
| Dark/Light, Persian RTL, English LTR, resizing, loading/error/success | Dark/Light: theme checks, theme-switch window-stability, new Servers screenshots in both themes; resizing/clipping: E2E overflow checks, responsive Grid at 1040/1220 px, 1–3 columns; loading/error/success: latency pills/queue, subscription/import errors inline, toasts; **Persian/English switching + RTL: not implemented — could not be tested; documented gap** |
| Servers workspace: tabs, List/Grid, persistence, bulk selection | `e2e_subscriptions.py` (offscreen 112/112, X11 112/112): All/Manual/Subscriptions, source labels, group expand/collapse, 1/2/3-column Grid, responsive reduction, equal widths/no overflow, saved/restored preferences after runtime restart; selection mode, disabled subscription checkboxes, Select All/Deselect All, cancel/confirm/failed Delete Selected, one DELETE request, manual-only removal, subscriptions untouched; `test_subscription_units.py` settings persistence |
| Subscription add/refresh/rename/remove and metadata | `e2e_subscriptions.py`: + menu → Add Subscription dialog, invalid URL/no request, duplicate URL/no request, unreachable/timeout inline failure, import + name PATCH, URL/token absent from diagnostics and settings, refresh identity/no duplicates/metadata update, rename identity/URL preservation, remove cancel/confirm with node+URL explanation and manual safety, details dialog; metadata matrix (Userinfo, SIP008 Used/Remaining, expired, quota used, missing, malformed) and local timezone; `test_subscription_units.py` parser/validation/format units; API/source investigation in docs/API.md |
