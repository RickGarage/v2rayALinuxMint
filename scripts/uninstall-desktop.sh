#!/usr/bin/env bash
# V2RayA Desktop — remove only the user-local integration files this client
# created.  It never touches the v2rayA service, its configuration, or its data.
set -euo pipefail

APP_ID="v2raya-desktop"
APP_NAME="V2RayA Desktop"
APP_VERSION="1.0.0"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
ASSETS_DIR="$PROJECT_ROOT/assets"

say() { printf '%s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    -h|--help)
      cat <<EOF
Usage: $0 [--purge]

Removes the V2RayA Desktop menu entry, desktop shortcut, application icons,
user launcher, owned autostart entry, and install manifest.

  --purge   Also remove this client's saved preferences and the session token
            stored in your system keyring. Does not touch the v2rayA service.

The v2rayA backend is never stopped, uninstalled, or modified.
EOF
      exit 0
      ;;
    *) die "Unknown option: $arg (try --help)" ;;
  esac
done

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  die "Run this script as your normal desktop user, without sudo or root."
fi

TARGET_HOME="${HOME:-}"
if [[ -z "$TARGET_HOME" || ! -d "$TARGET_HOME" ]]; then
  TARGET_HOME="$(getent passwd "$(id -un)" 2>/dev/null | cut -d: -f6 || true)"
fi
[[ -n "$TARGET_HOME" && -d "$TARGET_HOME" ]] || die "Could not determine your home directory."
TARGET_HOME="$(cd -- "$TARGET_HOME" && pwd -P)"

CONFIG_HOME="${XDG_CONFIG_HOME:-$TARGET_HOME/.config}"
DATA_HOME="${XDG_DATA_HOME:-$TARGET_HOME/.local/share}"
[[ "$CONFIG_HOME" = /* ]] || CONFIG_HOME="$TARGET_HOME/$CONFIG_HOME"
[[ "$DATA_HOME" = /* ]] || DATA_HOME="$TARGET_HOME/$DATA_HOME"

APPS_DIR="$DATA_HOME/applications"
ICONS_DIR="$DATA_HOME/icons/hicolor"
APP_DIR="$DATA_HOME/v2raya-desktop"
MANIFEST="$APP_DIR/install-manifest.txt"
WRAPPER="$TARGET_HOME/.local/bin/$APP_ID"
MENU_ENTRY="$APPS_DIR/$APP_ID.desktop"
AUTOSTART_ENTRY="$CONFIG_HOME/autostart/$APP_ID.desktop"
CONFIG_DIR="$CONFIG_HOME/v2raya-desktop"
SIZES=(16 24 32 48 64 128 256 512)

detect_desktop_dir() {
  local candidate="" dirs_file="$CONFIG_HOME/user-dirs.dirs"
  # The XDG user-dirs file is authoritative.  Read it first: on some systems
  # (e.g. a home path containing spaces) /usr/bin/xdg-user-dir's shell wrapper
  # can fail and silently fall back to ~/Desktop.
  if [[ -f "$dirs_file" ]]; then
    candidate="$(sed -n 's/^[[:space:]]*XDG_DESKTOP_DIR="\(.*\)"[[:space:]]*$/\1/p' "$dirs_file" | tail -n 1)"
    candidate="${candidate//\$HOME/$TARGET_HOME}"
    candidate="${candidate//\$\{HOME\}/$TARGET_HOME}"
    candidate="${candidate/#\~/$TARGET_HOME}"
  fi
  if [[ -z "$candidate" || "$candidate" != /* ]]; then
    candidate=""
    if command -v xdg-user-dir >/dev/null 2>&1; then
      candidate="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    fi
  fi
  if [[ -z "$candidate" || "$candidate" != /* ]]; then
    candidate="$TARGET_HOME/Desktop"
  fi
  printf '%s' "$candidate"
}
DESKTOP_DIR="$(detect_desktop_dir)"
if [[ "$DESKTOP_DIR" == "$TARGET_HOME" || "$DESKTOP_DIR" == "/" ]]; then
  DESKTOP_DIR=""
fi
DESKTOP_ENTRY=""
if [[ -n "$DESKTOP_DIR" ]]; then
  DESKTOP_ENTRY="$DESKTOP_DIR/$APP_ID.desktop"
fi

# --------------------------------------------------------------------- helpers
declare -A OWNED_HASH=()
load_manifest() {
  OWNED_HASH=()
  [[ -f "$MANIFEST" ]] || return 0
  grep -q '^# V2RayA Desktop install manifest' "$MANIFEST" 2>/dev/null || return 0
  local line hash path
  while IFS= read -r line; do
    if [[ "$line" =~ ^([0-9a-fA-F]{64})[[:space:]][[:space:]](.+)$ ]]; then
      hash="${BASH_REMATCH[1],,}"
      path="${BASH_REMATCH[2]}"
      OWNED_HASH["$path"]="$hash"
    fi
  done <"$MANIFEST"
}
load_manifest

sha256_of() { sha256sum -- "$1" | awk '{print $1}'; }

REMOVED=()
KEPT=()

remove_owned_text() {
  local path="$1" label="$2"
  if [[ -L "$path" ]]; then
    warn "$label is a symlink; leaving it untouched: $path"
    KEPT+=("$path")
    return 0
  fi
  if [[ ! -e "$path" ]]; then
    return 0
  fi
  if [[ -f "$path" ]] && grep -qF 'X-V2RayA-Desktop-Owned=true' "$path" 2>/dev/null; then
    rm -f -- "$path"
    REMOVED+=("$path")
  else
    warn "$label was not created by $APP_NAME; leaving it untouched: $path"
    KEPT+=("$path")
  fi
}

remove_owned_icon() {
  local path="$1" label="$2" source="${3:-}"
  if [[ -L "$path" ]]; then
    warn "$label is a symlink; leaving it untouched: $path"
    KEPT+=("$path")
    return 0
  fi
  if [[ ! -e "$path" ]]; then
    return 0
  fi
  local known now owned=0
  known="${OWNED_HASH[$path]:-}"
  if [[ -n "$known" ]]; then
    now="$(sha256_of "$path")"
    [[ "${now,,}" == "$known" ]] && owned=1
  fi
  if [[ "$owned" -eq 0 && -n "$source" && -f "$source" ]] && cmp -s -- "$path" "$source"; then
    owned=1
  fi
  if [[ "$owned" -eq 1 ]]; then
    rm -f -- "$path"
    REMOVED+=("$path")
  else
    warn "$label doesn't match what $APP_NAME installed; leaving it untouched: $path"
    KEPT+=("$path")
  fi
}

# ---------------------------------------------------------- remove integration
remove_owned_text "$MENU_ENTRY" "Menu entry"
remove_owned_text "$WRAPPER" "Launcher"
if [[ -n "$DESKTOP_ENTRY" ]]; then
  remove_owned_text "$DESKTOP_ENTRY" "Desktop shortcut"
fi
# The autostart entry is managed by the app; only remove it when it carries our marker.
if [[ -f "$AUTOSTART_ENTRY" ]] && grep -qF 'X-V2RayA-Desktop-Owned=true' "$AUTOSTART_ENTRY" 2>/dev/null && grep -qF 'X-V2RayA-Desktop-Autostart=true' "$AUTOSTART_ENTRY" 2>/dev/null && [[ ! -L "$AUTOSTART_ENTRY" ]]; then
  rm -f -- "$AUTOSTART_ENTRY"
  REMOVED+=("$AUTOSTART_ENTRY")
fi

# Icons: remove only files whose contents match the manifest or the shipped asset.
remove_owned_icon "$ICONS_DIR/scalable/apps/$APP_ID.svg" "Scalable icon" "$ASSETS_DIR/icon.svg"
for size in "${SIZES[@]}"; do
  remove_owned_icon "$ICONS_DIR/${size}x${size}/apps/$APP_ID.png" "${size}px icon" "$ASSETS_DIR/icon-$size.png"
done

# Manifest and app directory (never rm -rf).
if [[ -f "$MANIFEST" && ! -L "$MANIFEST" ]] && grep -q '^# V2RayA Desktop install manifest' "$MANIFEST" 2>/dev/null; then
  rm -f -- "$MANIFEST"
  REMOVED+=("$MANIFEST")
fi
if [[ -d "$APP_DIR" ]]; then
  rmdir -- "$APP_DIR" 2>/dev/null || true
fi

# --------------------------------------------------------------------- purge
if [[ "$PURGE" -eq 1 ]]; then
  # Remove only this app's keyring service entry/entries, if keyring is
  # installed.  Read the configured backend before deleting the settings file
  # so we never fall back to (and delete) the default backend's session.
  PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"
  if [[ -n "$PYTHON_BIN" && -d "$PROJECT_ROOT/src" ]]; then
    PYTHONPATH="$PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - "$CONFIG_HOME" "$APP_ID" <<'PY' || true
import json
import sys
from pathlib import Path

config_home = Path(sys.argv[1])
urls = set()
settings = config_home / "v2raya-desktop" / "settings.json"
try:
    data = json.loads(settings.read_text(encoding="utf-8"))
    if isinstance(data, dict) and data.get("backend_url"):
        urls.add(str(data["backend_url"]))
except Exception:
    pass
if not urls:
    # No saved preferences: only the default local backend can have a session.
    urls.add("http://127.0.0.1:2017")
try:
    from v2raya_desktop.services.credentials import CredentialStore

    store = CredentialStore()
    for url in urls:
        store.delete(url)
except Exception:
    pass
PY
  fi
  if [[ -d "$CONFIG_DIR" ]]; then
    shopt -s nullglob
    for f in "$CONFIG_DIR"/settings.json "$CONFIG_DIR"/settings.json.corrupt-*; do
      if [[ -f "$f" && ! -L "$f" ]]; then
        rm -f -- "$f"
        REMOVED+=("$f")
      fi
    done
    shopt -u nullglob
    rmdir -- "$CONFIG_DIR" 2>/dev/null || true
  fi
fi

# ------------------------------------------------------------- cache refresh
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi
if command -v xdg-icon-resource >/dev/null 2>&1; then
  xdg-icon-resource forceupdate --theme hicolor >/dev/null 2>&1 || true
fi
if [[ -f "$ICONS_DIR/index.theme" ]] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$ICONS_DIR" >/dev/null 2>&1 || true
fi

# --------------------------------------------------------------------- report
if [[ ${#REMOVED[@]} -eq 0 ]]; then
  say "Nothing to remove — $APP_NAME's desktop integration doesn't appear to be installed for $(id -un)."
else
  say "Removed $APP_NAME's user-local desktop integration:"
  for f in "${REMOVED[@]}"; do info "$f"; done
fi
if [[ ${#KEPT[@]} -gt 0 ]]; then
  warn "Left untouched (not owned by $APP_NAME or modified):"
  for f in "${KEPT[@]}"; do info "$f"; done
fi
if [[ "$PURGE" -eq 0 ]]; then
  if [[ -d "$CONFIG_DIR" ]]; then
    info "Preserved preferences: $CONFIG_DIR (use --purge to remove)"
  fi
  info "Any saved session token remains in your system keyring (use --purge to remove)."
fi
info "The v2rayA service, its configuration, and the VPN connection were not touched."
say "Done."
