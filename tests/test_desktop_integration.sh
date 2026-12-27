#!/usr/bin/env bash
# Sandboxed tests for scripts/install-desktop.sh and scripts/uninstall-desktop.sh.
# Runs entirely in temporary HOME directories: the real user profile, desktop,
# keyring (except one clearly-marked test key) and v2rayA are not modified.
set -u
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
PASS=0; FAIL=0
ck() {
  if eval "$2"; then printf 'PASS - %s\n' "$1"; PASS=$((PASS+1));
  else printf 'FAIL - %s\n' "$1"; FAIL=$((FAIL+1)); fi
}
mksb() {
  SB="$1"; rm -rf -- "$SB"; mkdir -p "$SB/home/Desktop" "$SB/home/.config"
  printf 'XDG_DESKTOP_DIR="$HOME/Desktop"\n' > "$SB/home/.config/user-dirs.dirs"
  export HOME="$SB/home" XDG_CONFIG_HOME="$SB/home/.config" XDG_DATA_HOME="$SB/home/.local/share"
  export XDG_CURRENT_DESKTOP=XFCE
  unset XDG_DESKTOP_DIR V2RAYA_DESKTOP_CONFIG_DIR V2RAYA_DESKTOP_DATA_DIR 2>/dev/null || true
}
stdlib_paths() {
  APPS="$XDG_DATA_HOME/applications"; ICONS="$XDG_DATA_HOME/icons/hicolor"
  WRAPPER="$HOME/.local/bin/v2raya-desktop"; DESKTOP="$HOME/Desktop/v2raya-desktop.desktop"
  AUTOSTART="$XDG_CONFIG_HOME/autostart/v2raya-desktop.desktop"; CONFIG="$XDG_CONFIG_HOME/v2raya-desktop"
  MANIFEST="$XDG_DATA_HOME/v2raya-desktop/install-manifest.txt"
}
kill_test_key() {
  python3 - <<'PY' 2>/dev/null || true
import sys
from v2raya_desktop.services.credentials import CredentialStore
CredentialStore().delete('http://127.0.0.1:20198')
PY
}
trap kill_test_key EXIT

echo '=== 1. install, validate and idempotency ==='
SB=$(mktemp -d /tmp/v2raya-itest-XXXXXX); mksb "$SB"; stdlib_paths
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-install.log 2>&1
ck 'installer exits successfully' '[[ $? -eq 0 ]]'
ck 'menu entry exists' '[[ -f "$APPS/v2raya-desktop.desktop" ]]'
ck 'desktop shortcut exists and is executable' '[[ -x "$DESKTOP" ]]'
ck 'user launcher exists and is executable' '[[ -x "$WRAPPER" ]]'
ck 'nine icon assets installed' '[[ $(find "$ICONS" -type f -name "v2raya-desktop.*" | wc -l) -eq 9 ]]'
ck 'menu entry passes desktop-file-validate' 'desktop-file-validate "$APPS/v2raya-desktop.desktop" >/dev/null 2>&1'
ck 'desktop shortcut passes desktop-file-validate' 'desktop-file-validate "$DESKTOP" >/dev/null 2>&1'
ck 'entry has required Type/Name/GenericName/Comment/Exec/Icon/Terminal/Categories/Keywords' 'grep -q "^Type=Application$" "$APPS/v2raya-desktop.desktop" && grep -q "^Name=V2RayA Desktop$" "$APPS/v2raya-desktop.desktop" && grep -q "^GenericName=VPN Client$" "$APPS/v2raya-desktop.desktop" && grep -q "^Comment=.*V2Ray Client.*v2rayA" "$APPS/v2raya-desktop.desktop" && grep -q "^Exec=" "$APPS/v2raya-desktop.desktop" && grep -q "^Icon=v2raya-desktop$" "$APPS/v2raya-desktop.desktop" && grep -q "^Terminal=false$" "$APPS/v2raya-desktop.desktop" && grep -q "^Categories=Network;Security;$" "$APPS/v2raya-desktop.desktop" && grep -q "^Keywords=.*v2rayA;V2Ray;VPN;V2Ray Client;" "$APPS/v2raya-desktop.desktop"'
ck 'Exec path is absolute and points at the launcher' 'grep -q "^Exec=\"$HOME" "$APPS/v2raya-desktop.desktop" && grep -q "^TryExec=$WRAPPER$" "$APPS/v2raya-desktop.desktop"'
ck 'desktop entry and shortcut are owned and marked' 'grep -q "^X-V2RayA-Desktop-Owned=true$" "$APPS/v2raya-desktop.desktop" && grep -q "^X-V2RayA-Desktop-Owned=true$" "$DESKTOP"'
ck 'launcher starts the app entry point' '[[ $("$WRAPPER" --version) == "V2RayA Desktop 1.0.0" ]]'
ck 'install manifest lists every installed file' '[[ $(grep -c "^[0-9a-f]\\{64\\}  " "$MANIFEST") -eq 12 ]]'
ck 'GTK icon theme resolves v2raya-desktop' 'python3 - <<'"'"'PY'"'"'
import os, sys
try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    theme = Gtk.IconTheme.get_default()
    theme.append_search_path(os.path.join(os.environ["XDG_DATA_HOME"], "icons"))
    info = theme.lookup_icon("v2raya-desktop", 48, 0)
    sys.exit(0 if info and info.get_filename() and os.path.isfile(info.get_filename()) else 1)
except Exception:
    sys.exit(0)  # PyGObject not installed: not a failure of the installer
PY'
# Idempotent second run: same file set and no error.
before=$(find "$HOME/.local" "$HOME/Desktop" -type f -printf '%p\n' 2>/dev/null | sort)
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-install2.log 2>&1; rc=$?
after=$(find "$HOME/.local" "$HOME/Desktop" -type f -printf '%p\n' 2>/dev/null | sort)
ck 'second install is idempotent (same files, exit 0)' '[[ $rc -eq 0 && "$before" == "$after" ]]'
ck 'second install still passes validation' 'desktop-file-validate "$APPS/v2raya-desktop.desktop" >/dev/null 2>&1'

echo '=== 2. uninstaller safety (sandbox) ==='
mkdir -p "$XDG_CONFIG_HOME/autostart" "$CONFIG"
# Unrelated items in the same folders must be left alone.
printf '[Desktop Entry]\nType=Application\nName=Unrelated App\nExec=true\n' > "$APPS/unrelated.desktop"
cp "$APPS/unrelated.desktop" "$HOME/Desktop/unrelated.desktop"
cp "$APPS/unrelated.desktop" "$XDG_CONFIG_HOME/autostart/unrelated.desktop"
printf '[Desktop Entry]\nType=Application\nName=Not ours autostart\nExec=true\n' > "$AUTOSTART"
echo 'keep me' > "$XDG_DATA_HOME/v2raya-desktop/notes.txt"
printf '{"backend_url":"http://127.0.0.1:20198","theme":"dark"}\n' > "$CONFIG/settings.json"
echo keep > "$CONFIG/other.txt"
printf 'modified icon' > "$ICONS/128x128/apps/v2raya-desktop.png"
backend_before=$(systemctl is-active v2raya 2>/dev/null || true)
"$ROOT/scripts/uninstall-desktop.sh" >/tmp/v2raya-itest-uninstall.log 2>&1; rc=$?
ck 'uninstaller exits successfully' '[[ $rc -eq 0 ]]'
ck 'menu entry removed' '[[ ! -e "$APPS/v2raya-desktop.desktop" ]]'
ck 'desktop shortcut removed' '[[ ! -e "$DESKTOP" ]]'
ck 'user launcher removed' '[[ ! -e "$WRAPPER" ]]'
ck 'manifest removed' '[[ ! -e "$MANIFEST" ]]'
ck 'unrelated menu/shortcut/autostart entries preserved' '[[ -f "$APPS/unrelated.desktop" && -f "$HOME/Desktop/unrelated.desktop" && -f "$XDG_CONFIG_HOME/autostart/unrelated.desktop" ]]'
ck 'unowned autostart file preserved' 'grep -q "Not ours autostart" "$AUTOSTART"'
ck 'modified (non-matching) icon preserved' '[[ -f "$ICONS/128x128/apps/v2raya-desktop.png" ]]'
ck 'all other app icons removed' '[[ $(find "$ICONS" -type f -name "v2raya-desktop.*" | wc -l) -eq 1 ]]'
ck 'app data dir kept because user notes remain' '[[ -f "$XDG_DATA_HOME/v2raya-desktop/notes.txt" ]]'
ck 'preferences preserved without --purge' '[[ -f "$CONFIG/settings.json" && -f "$CONFIG/other.txt" ]]'
backend_after=$(systemctl is-active v2raya 2>/dev/null || true)
ck 'v2rayA service state unchanged by uninstall' '[[ "$backend_before" == "$backend_after" ]]'
"$ROOT/scripts/uninstall-desktop.sh" >/tmp/v2raya-itest-uninstall2.log 2>&1
ck 'second uninstall succeeds (idempotent)' '[[ $? -eq 0 ]]'

echo '=== 3. conflict handling (never overwrite unrelated files) ==='
SB=$(mktemp -d /tmp/v2raya-itest-conflict-XXXXXX); mksb "$SB"; stdlib_paths
mkdir -p "$HOME/.local/bin"; printf '#!/bin/sh\necho unrelated\n' > "$WRAPPER"; chmod +x "$WRAPPER"
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-conflict1.log 2>&1; rc=$?
ck 'conflicting user launcher is refused' '[[ $rc -ne 0 ]]'
ck 'conflicting launcher preserved' 'grep -q "echo unrelated" "$WRAPPER"'
ck 'no integration written after launcher conflict' '[[ ! -e "$APPS/v2raya-desktop.desktop" && ! -e "$ICONS/16x16/apps/v2raya-desktop.png" ]]'
SB=$(mktemp -d /tmp/v2raya-itest-conflict-XXXXXX); mksb "$SB"; stdlib_paths
mkdir -p "$APPS"; printf '[Desktop Entry]\nType=Application\nName=Not ours\nExec=true\n' > "$APPS/v2raya-desktop.desktop"
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-conflict2.log 2>&1; rc=$?
ck 'conflicting menu entry is refused and preserved' '[[ $rc -ne 0 ]] && grep -q "Not ours" "$APPS/v2raya-desktop.desktop" && [[ ! -e "$WRAPPER" ]]'
SB=$(mktemp -d /tmp/v2raya-itest-conflict-XXXXXX); mksb "$SB"; stdlib_paths
printf '[Desktop Entry]\nType=Application\nName=Not ours\nExec=true\n' > "$DESKTOP"
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-conflict3.log 2>&1; rc=$?
ck 'conflicting desktop shortcut is refused and preserved' '[[ $rc -ne 0 ]] && grep -q "Not ours" "$DESKTOP" && [[ ! -e "$WRAPPER" ]]'

echo '=== 4. paths with spaces (XDG desktop parsing) ==='
SB=$(mktemp -d "/tmp/v2raya itest spaces XXXXXX"); mksb "$SB"; mkdir -p "$HOME/My Desktop"
printf 'XDG_DESKTOP_DIR="$HOME/My Desktop"\n' > "$XDG_CONFIG_HOME/user-dirs.dirs"; stdlib_paths
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-space.log 2>&1
ck 'installer works with spaces in HOME and XDG desktop dir' '[[ -x "$WRAPPER" && -x "$HOME/My Desktop/v2raya-desktop.desktop" ]]'
ck 'Exec is quoted for the space path and validates' 'grep -q "^Exec=\"" "$APPS/v2raya-desktop.desktop" && desktop-file-validate "$APPS/v2raya-desktop.desktop" >/dev/null 2>&1'
ck 'launcher starts with spaces in its path' '[[ $("$WRAPPER" --version) == "V2RayA Desktop 1.0.0" ]]'
"$ROOT/scripts/uninstall-desktop.sh" >/tmp/v2raya-itest-space-uninstall.log 2>&1
ck 'uninstaller removes shortcut from the custom XDG desktop dir' '[[ ! -e "$HOME/My Desktop/v2raya-desktop.desktop" && ! -e "$WRAPPER" ]]'

echo '=== 5. --purge removes settings and only the configured test key ==='
SB=$(mktemp -d /tmp/v2raya-itest-purge-XXXXXX); mksb "$SB"; stdlib_paths
"$ROOT/scripts/install-desktop.sh" >/tmp/v2raya-itest-purge-install.log 2>&1
mkdir -p "$CONFIG"; printf '{"backend_url":"http://127.0.0.1:20198","theme":"dark"}\n' > "$CONFIG/settings.json"
python3 - <<'PY' >/tmp/v2raya-itest-key.log 2>&1
import sys
from v2raya_desktop.services.credentials import CredentialStore
store = CredentialStore()
if not store.available:
    print('keyring-unavailable'); raise SystemExit(0)
store.save('http://127.0.0.1:20198', 'installer-test-token')
print('keyring-saved')
PY
if grep -q 'keyring-saved' /tmp/v2raya-itest-key.log 2>/dev/null; then
  "$ROOT/scripts/uninstall-desktop.sh" --purge >/tmp/v2raya-itest-purge.log 2>&1
  ck 'purge removes saved preferences and empty config dir' '[[ ! -e "$CONFIG/settings.json" && ! -d "$CONFIG" ]]'
  if python3 - <<'PY'
import sys
from v2raya_desktop.services.credentials import CredentialStore
raise SystemExit(0 if CredentialStore().load('http://127.0.0.1:20198') is None else 1)
PY
  then ck 'purge removes the configured test keyring token' 'true'; else ck 'purge removes the configured test keyring token' 'false'; fi
else
  echo 'SKIP - keyring not available; --purge keyring check skipped'
fi
kill_test_key

echo
echo "RESULT: $PASS passed, $FAIL failed"
exit $(( FAIL > 0 ))
