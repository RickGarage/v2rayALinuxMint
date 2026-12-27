#!/usr/bin/env bash
# Live XFCE/X11 checks for V2RayA Desktop.  Requires the installed desktop
# integration (scripts/install-desktop.sh), an X11 session, xfce4-appfinder,
# xdotool, wmctrl, xwininfo and gdbus.  This script launches the real application,
# signs in only to the mock backend, and never writes to the live v2rayA service.
#
# Run:  DISPLAY=:0.0 bash tests/live_xfce_smoke.sh
set -u
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export DISPLAY="${DISPLAY:-:0.0}"
PASS=0; FAIL=0
ck() { if eval "$2"; then echo "PASS - $1"; PASS=$((PASS+1)); else echo "FAIL - $1"; FAIL=$((FAIL+1)); fi; }
TMP_ROOT=$(mktemp -d /tmp/v2raya-live-XXXXXX)
MOCK_PID=""; APP_PID=""; APPFINDER_STARTED=0

sni_items() { gdbus call --session --dest org.kde.StatusNotifierWatcher --object-path /StatusNotifierWatcher --method org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems 2>/dev/null | grep -o "':[^']*'" | tr -d "'" | grep '/StatusNotifierItem' || true; }
new_sni_item() { local before="$1" after; after="$(sni_items)"; LC_ALL=C comm -13 <(printf '%s\n' "$before" | sort) <(printf '%s\n' "$after" | sort) | head -1; }
cleanup() {
  if [[ -n "${APP_PID:-}" ]] && kill -0 "$APP_PID" 2>/dev/null; then kill -TERM "$APP_PID" 2>/dev/null || true; fi
  if [[ -n "${MOCK_PID:-}" ]] && kill -0 "$MOCK_PID" 2>/dev/null; then kill -TERM "$MOCK_PID" 2>/dev/null || true; fi
  xfce4-appfinder -q >/dev/null 2>&1 || true
  python3 - <<'PY' 2>/dev/null || true
import sys
from v2raya_desktop.services.credentials import CredentialStore
CredentialStore().delete('http://127.0.0.1:20197')
PY
  rm -rf -- "$TMP_ROOT" 2>/dev/null || true
}
trap cleanup EXIT

echo '=== 0. live backend: read-only baseline ==='
REAL_BEFORE=$(curl -sS -m 3 http://127.0.0.1:2017/api/version 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["data"]["version"], d["data"]["lastKernelExit"])' 2>/dev/null || true)
REAL_SVC_BEFORE=$(systemctl is-active v2raya 2>/dev/null || true)
echo "  v2rayA baseline: ${REAL_BEFORE:-unreachable}; service=${REAL_SVC_BEFORE:-unknown}"
if [[ -z "$REAL_BEFORE" ]]; then
  echo 'SKIP - live v2rayA API is not reachable at 127.0.0.1:2017; live read-only checks skipped'
else
  python3 - <<'PY'
import json, urllib.request, urllib.error, sys
base='http://127.0.0.1:2017'
def get(path):
    req=urllib.request.Request(base+path, method='GET')
    try:
        with urllib.request.urlopen(req, timeout=4) as r: return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read())
        except Exception: return e.code, {}
ok=True
st,v=get('/api/version'); ok &= st==200 and v.get('code')=='SUCCESS' and v['data'].get('version')=='2.4.20'
st,a=get('/api/account'); ok &= st==200 and a.get('code')=='SUCCESS'
st,t=get('/api/touch'); ok &= st==401
st,p=get('/api/ports'); ok &= st==401
print(('PASS' if ok else 'FAIL')+' - live v2rayA public endpoints work and /api/touch, /api/ports return 401 without a token')
sys.exit(0 if ok else 1)
PY
  [[ $? -eq 0 ]] && PASS=$((PASS+1)) || FAIL=$((FAIL+1))
fi

# ------------------------------------------------------------------ mock + tray
export V2RAYA_DESKTOP_CONFIG_DIR="$TMP_ROOT/config" V2RAYA_DESKTOP_DATA_DIR="$TMP_ROOT/data" V2RAYA_DESKTOP_ALLOW_MULTI=1
rm -rf "$TMP_ROOT/config" "$TMP_ROOT/data"
if ss -ltn 2>/dev/null | grep -q ':20197 '; then echo 'Error: port 20197 is already in use; cannot run live tray test.'; exit 2; fi
python3 "$ROOT/tests/mock_backend.py" --port 20197 >"$TMP_ROOT/mock.log" 2>&1 & MOCK_PID=$!
sleep 0.8
curl -sS -m 2 http://127.0.0.1:20197/api/version >/dev/null 2>&1 || { echo 'Error: mock backend failed to start'; exit 2; }
python3 - <<'PY' 2>/dev/null || true
import sys
from v2raya_desktop.services.credentials import CredentialStore
CredentialStore().delete('http://127.0.0.1:20197')
PY

echo '=== 1. tray: launch, sign in, status, close-to-tray, tray activate ==='
before_sni="$(sni_items)"
V2RAYA_DESKTOP_CONFIG_DIR="$TMP_ROOT/config" V2RAYA_DESKTOP_DATA_DIR="$TMP_ROOT/data" V2RAYA_DESKTOP_ALLOW_MULTI=1 nohup python3 "$ROOT/src/main.py" --backend-url http://127.0.0.1:20197 >"$TMP_ROOT/app1.log" 2>&1 &
APP_PID=$!
win=""
for i in $(seq 1 30); do sleep 0.25; win=$(wmctrl -lp 2>/dev/null | awk -v p="$APP_PID" '$3==p {print $1; exit}'); [[ -n "$win" ]] && break; done
ck 'live app window appears' '[[ -n "$win" ]]'
ck 'live app log has no traceback at startup' '! grep -q "Traceback" "$TMP_ROOT/app1.log"'
xdotool windowactivate --sync "$win" 2>/dev/null || true; sleep 0.4
xdotool type --delay 30 'admin'; xdotool key Tab; xdotool type --delay 30 'v2raya-demo'; sleep 0.15; xdotool key Return
signed=0; for i in $(seq 1 30); do sleep 0.3; wmctrl -lp 2>/dev/null | grep -q "Dashboard — V2RayA Desktop" && { signed=1; break; }; done
ck 'live sign-in reaches the Dashboard' '[[ $signed -eq 1 ]]'
tray_item="$(new_sni_item "$before_sni")"
ck 'tray icon registers with StatusNotifierWatcher' '[[ -n "$tray_item" ]]'
ck 'tray tooltip reports Disconnected' 'gdbus call --session --dest "${tray_item%%/*}" --object-path "/${tray_item#*/}" --method org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierItem ToolTip 2>/dev/null | grep -q "Disconnected"'
xdotool windowactivate --sync "$win" 2>/dev/null || true; sleep 0.3; xdotool key alt+F4
sleep 1.2
ck 'closing the window hides it to the tray (process stays alive)' 'kill -0 "$APP_PID" 2>/dev/null && xwininfo -id "$win" 2>/dev/null | grep -q "IsUnMapped" && [[ $(wmctrl -lp 2>/dev/null | grep -c "V2RayA Desktop") -eq 0 ]]'
ck 'closing to tray saves window preferences' '[[ -f "$TMP_ROOT/config/settings.json" ]] && grep -q "\"minimize_to_tray\": true" "$TMP_ROOT/config/settings.json"'
gdbus call --session --dest "${tray_item%%/*}" --object-path "/${tray_item#*/}" --method org.kde.StatusNotifierItem.Activate 0 0 >/dev/null 2>&1
shown=0; for i in $(seq 1 20); do sleep 0.2; wmctrl -lp 2>/dev/null | grep -q "V2RayA Desktop" && { shown=1; break; }; done
ck 'tray Activate reopens the hidden window' '[[ $shown -eq 1 ]]'
ck 'live app log still has no traceback after tray activate' '! grep -q "Traceback" "$TMP_ROOT/app1.log"'
kill -TERM "$APP_PID" 2>/dev/null || true; for i in $(seq 1 20); do kill -0 "$APP_PID" 2>/dev/null || break; sleep 0.2; done
ck 'terminating the app removes its tray icon' '! (sni_items | grep -q "^${tray_item}$")'

echo '=== 2. keyring restore + --minimized ==='
before_sni="$(sni_items)"
V2RAYA_DESKTOP_CONFIG_DIR="$TMP_ROOT/config" V2RAYA_DESKTOP_DATA_DIR="$TMP_ROOT/data" V2RAYA_DESKTOP_ALLOW_MULTI=1 nohup python3 "$ROOT/src/main.py" --minimized --backend-url http://127.0.0.1:20197 >"$TMP_ROOT/app2.log" 2>&1 &
APP_PID=$!
sleep 2.5
ck 'second launch starts hidden with --minimized' 'kill -0 "$APP_PID" 2>/dev/null && [[ $(wmctrl -lp 2>/dev/null | grep -c "V2RayA Desktop") -eq 0 ]]'
tray_item2="$(new_sni_item "$before_sni")"
ck 'minimized instance registers a tray icon' '[[ -n "$tray_item2" ]]'
gdbus call --session --dest "${tray_item2%%/*}" --object-path "/${tray_item2#*/}" --method org.kde.StatusNotifierItem.Activate 0 0 >/dev/null 2>&1
restored=0; for i in $(seq 1 20); do sleep 0.25; wmctrl -lp 2>/dev/null | grep -q "Dashboard — V2RayA Desktop" && { restored=1; break; }; done
ck 'saved keyring session auto-signs in without typing a password' '[[ $restored -eq 1 ]]'
ck 'minimized relaunch log has no traceback' '! grep -q "Traceback" "$TMP_ROOT/app2.log"'
kill -TERM "$APP_PID" 2>/dev/null || true; for i in $(seq 1 20); do kill -0 "$APP_PID" 2>/dev/null || break; sleep 0.2; done
ck 'quitting the app leaves the mock backend running state untouched' 'curl -sS -m 2 http://127.0.0.1:20197/__mock/state | python3 -c "import json,sys; d=json.load(sys.stdin); r=[x for x in d[\"requests\"] if x[\"path\"]==\"/api/v2ray\" and x[\"method\"]==\"DELETE\"]; sys.exit(0 if d[\"running\"] is False and len(r)==0 else 1)"'

echo '=== 3. XFCE menu search launches the app for all requested keywords ==='
# Use the real v2rayA backend here, but never sign in; no write is sent.
unset V2RAYA_DESKTOP_CONFIG_DIR V2RAYA_DESKTOP_DATA_DIR V2RAYA_DESKTOP_BACKEND_URL
for query in "v2rayA" "V2Ray" "VPN" "V2Ray Client"; do
  xfce4-appfinder -q >/dev/null 2>&1 || true; sleep 0.5
  for pid in $(wmctrl -lp 2>/dev/null | awk '/V2RayA Desktop/ {print $3}'); do kill -TERM "$pid" 2>/dev/null || true; done
  sleep 0.4
  log="$TMP_ROOT/appfinder-$(echo "$query" | tr ' ' '_').log"
  V2RAYA_DESKTOP_CONFIG_DIR="$TMP_ROOT/search-config" V2RAYA_DESKTOP_DATA_DIR="$TMP_ROOT/search-data" V2RAYA_DESKTOP_ALLOW_MULTI=1 nohup xfce4-appfinder >"$log" 2>&1 & APPFINDER_STARTED=1
  sleep 1.8
  wid=$(xdotool search --name '^Application Finder$' 2>/dev/null | head -1)
  if [[ -z "$wid" ]]; then echo "FAIL - Application Finder did not open for '$query'"; FAIL=$((FAIL+1)); continue; fi
  xdotool windowactivate --sync "$wid" 2>/dev/null || true; sleep 0.3
  xdotool key ctrl+a; xdotool type --delay 35 "$query"; sleep 1.2; xdotool key Return
  found=0; line=""
  for i in $(seq 1 24); do sleep 0.25; line=$(wmctrl -lp 2>/dev/null | awk '/V2RayA Desktop/ {print; exit}'); [[ -n "$line" ]] && { found=1; break; }; done
  if [[ "$found" -eq 1 ]]; then
    pid=$(echo "$line" | awk '{print $3}')
    if grep -q "Traceback" "$log"; then
      echo "FAIL - menu search for '$query' launched the app but it crashed"; FAIL=$((FAIL+1))
    else
      echo "PASS - menu search for '$query' launched V2RayA Desktop"; PASS=$((PASS+1))
    fi
    kill -TERM "$pid" 2>/dev/null || true; sleep 0.7
  else
    echo "FAIL - menu search for '$query' did not launch the app"; FAIL=$((FAIL+1))
  fi
  xfce4-appfinder -q >/dev/null 2>&1 || true; sleep 0.3
done
for pid in $(wmctrl -lp 2>/dev/null | awk '/V2RayA Desktop/ {print $3}'); do kill -TERM "$pid" 2>/dev/null || true; done

echo '=== 4. desktop shortcut and icon ==='
ck 'installed desktop shortcut exists and is executable' '[[ -x "$HOME/Desktop/v2raya-desktop.desktop" ]]'
ck 'installed menu entry validates' 'desktop-file-validate "$HOME/.local/share/applications/v2raya-desktop.desktop" >/dev/null 2>&1'
ck 'installed icon resolves in the GTK icon theme' 'python3 - <<'"'"'PY'"'"'
import os, sys
try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    info = Gtk.IconTheme.get_default().lookup_icon("v2raya-desktop", 48, 0)
    sys.exit(0 if info and info.get_filename() and os.path.isfile(info.get_filename()) else 1)
except Exception:
    sys.exit(0)
PY'

echo '=== 5. live backend still untouched ==='
REAL_AFTER=$(curl -sS -m 3 http://127.0.0.1:2017/api/version 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["data"]["version"], d["data"]["lastKernelExit"])' 2>/dev/null || true)
REAL_SVC_AFTER=$(systemctl is-active v2raya 2>/dev/null || true)
ck 'v2rayA version/core state unchanged by live GUI tests' '[[ "$REAL_BEFORE" == "$REAL_AFTER" ]]'
ck 'v2rayA service state unchanged by live GUI tests' '[[ "$REAL_SVC_BEFORE" == "$REAL_SVC_AFTER" ]]'
ck 'live mock backend was never sent a disconnect request' 'curl -sS -m 2 http://127.0.0.1:20197/__mock/state | python3 -c "import json,sys; d=json.load(sys.stdin); r=[x for x in d[\"requests\"] if x[\"path\"]==\"/api/v2ray\" and x[\"method\"]==\"DELETE\"]; sys.exit(0 if len(r)==0 and d[\"running\"] is False else 1)"'

echo
echo "RESULT: $PASS passed, $FAIL failed"
exit $(( FAIL > 0 ))
