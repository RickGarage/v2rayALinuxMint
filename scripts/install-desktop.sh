#!/usr/bin/env bash
# V2RayA Desktop — user-local XFCE/XDG desktop integration installer.
# Does NOT build, package, install dependencies, or modify the v2rayA service.
set -euo pipefail

APP_ID="v2raya-desktop"
APP_NAME="V2RayA Desktop"
APP_VERSION="1.0.0"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
SOURCE_MAIN="$PROJECT_ROOT/src/main.py"
ASSETS_DIR="$PROJECT_ROOT/assets"

say() { printf '%s\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- user & paths
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
  die "Run this script as your normal desktop user, without sudo or root. It installs only for your user account."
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
WRAPPER_DIR="$TARGET_HOME/.local/bin"
WRAPPER="$WRAPPER_DIR/$APP_ID"
MENU_ENTRY="$APPS_DIR/$APP_ID.desktop"
AUTOSTART_DIR="$CONFIG_HOME/autostart"
AUTOSTART_ENTRY="$AUTOSTART_DIR/$APP_ID.desktop"
SIZES=(16 24 32 48 64 128 256 512)

# ------------------------------------------------------------- desktop detection
DESKTOP_NAME="${XDG_CURRENT_DESKTOP:-${DESKTOP_SESSION:-unknown}}"
DESKTOP_LOWER="$(printf '%s' "$DESKTOP_NAME" | tr '[:upper:]' '[:lower:]')"
if [[ "$DESKTOP_LOWER" == *xfce* || "$DESKTOP_LOWER" == *xubuntu* ]]; then
  DESKTOP_LABEL="XFCE"
elif [[ "$DESKTOP_LOWER" == *gnome* ]]; then
  DESKTOP_LABEL="GNOME"
elif [[ "$DESKTOP_LOWER" == *kde* || "$DESKTOP_LOWER" == *plasma* ]]; then
  DESKTOP_LABEL="KDE Plasma"
elif [[ "$DESKTOP_LOWER" == *cinnamon* ]]; then
  DESKTOP_LABEL="Cinnamon"
else
  DESKTOP_LABEL="${DESKTOP_NAME:-Unknown desktop}"
fi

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

# ------------------------------------------------------------------ dependencies
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"
[[ -n "$PYTHON_BIN" && -x "$PYTHON_BIN" ]] || die "python3 was not found. Install python3 first."
PYTHON_BIN="$(cd -- "$(dirname -- "$PYTHON_BIN")" && pwd -P)/$(basename -- "$PYTHON_BIN")"
if ! "$PYTHON_BIN" -c 'import PyQt6, PyQt6.QtSvg, PyQt6.QtNetwork' >/dev/null 2>&1; then
  die "PyQt6 is required. On Linux Mint / Ubuntu run: sudo apt install python3-pyqt6 python3-pyqt6.qtsvg"
fi
[[ -f "$SOURCE_MAIN" ]] || die "Application source not found at $SOURCE_MAIN"
[[ -f "$ASSETS_DIR/icon.svg" ]] || die "Application icon not found at $ASSETS_DIR/icon.svg"

# Render PNGs only if any are missing (the project ships all of them).
missing_png=0
for size in "${SIZES[@]}"; do
  [[ -f "$ASSETS_DIR/icon-$size.png" ]] || missing_png=1
done
if [[ "$missing_png" -eq 1 ]]; then
  say "Generating PNG icons from icon.svg using QtSvg…"
  "$PYTHON_BIN" "$SCRIPT_DIR/render_icons.py" >/dev/null || die "Could not render the PNG icons."
fi

# ------------------------------------------------------------------- ownership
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

text_is_owned() {
  local path="$1"
  [[ -f "$path" && ! -L "$path" ]] && grep -qF 'X-V2RayA-Desktop-Owned=true' "$path" 2>/dev/null
}

icon_is_owned() {
  local path="$1" source="$2" known now
  [[ -f "$path" && ! -L "$path" ]] || return 1
  cmp -s -- "$path" "$source" && return 0
  known="${OWNED_HASH[$path]:-}"
  if [[ -n "$known" ]]; then
    now="$(sha256_of "$path")"
    [[ "${now,,}" == "$known" ]] && return 0
  fi
  return 1
}

refuse_existing() { die "Refusing to overwrite a file not created by $APP_NAME: $1"; }

# Conflict checks before changing anything.
if [[ -e "$MENU_ENTRY" || -L "$MENU_ENTRY" ]]; then text_is_owned "$MENU_ENTRY" || refuse_existing "$MENU_ENTRY"; fi
if [[ -e "$WRAPPER" || -L "$WRAPPER" ]]; then text_is_owned "$WRAPPER" || refuse_existing "$WRAPPER"; fi
if [[ -e "$MANIFEST" || -L "$MANIFEST" ]]; then
  if [[ ! -f "$MANIFEST" ]] || ! grep -q '^# V2RayA Desktop install manifest' "$MANIFEST"; then
    refuse_existing "$MANIFEST"
  fi
fi
for size in "${SIZES[@]}"; do
  target="$ICONS_DIR/${size}x${size}/apps/$APP_ID.png"
  if [[ -e "$target" || -L "$target" ]]; then icon_is_owned "$target" "$ASSETS_DIR/icon-$size.png" || refuse_existing "$target"; fi
done
icon_svg_target="$ICONS_DIR/scalable/apps/$APP_ID.svg"
if [[ -e "$icon_svg_target" || -L "$icon_svg_target" ]]; then icon_is_owned "$icon_svg_target" "$ASSETS_DIR/icon.svg" || refuse_existing "$icon_svg_target"; fi
DESKTOP_ENTRY=""
if [[ -n "$DESKTOP_DIR" && -d "$DESKTOP_DIR" ]]; then
  DESKTOP_ENTRY="$DESKTOP_DIR/$APP_ID.desktop"
  if [[ -e "$DESKTOP_ENTRY" || -L "$DESKTOP_ENTRY" ]]; then text_is_owned "$DESKTOP_ENTRY" || refuse_existing "$DESKTOP_ENTRY"; fi
fi

# ------------------------------------------------------------------ build files
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/v2raya-desktop.XXXXXX")"
trap 'rm -rf -- "$TMP_DIR"' EXIT

desktop_quote() {
  local s="$1"
  s="${s//%/%%}"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//\`/\\\`}"
  s="${s//\$/\\\$}"
  printf '"%s"' "$s"
}

cat >"$TMP_DIR/launcher" <<EOF
#!/usr/bin/env bash
# $APP_NAME launcher — generated by scripts/install-desktop.sh
# X-V2RayA-Desktop-Owned=true
exec $(printf '%q' "$PYTHON_BIN") $(printf '%q' "$SOURCE_MAIN") "\$@"
EOF
chmod 0755 "$TMP_DIR/launcher"

WRAPPER_EXEC="$(desktop_quote "$WRAPPER")"
TRYEXEC_LINE=""
if [[ "$WRAPPER" =~ ^[^[:space:]]+$ ]]; then
  TRYEXEC_LINE="TryExec=$WRAPPER"
fi
build_desktop_entry() {
  cat <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=$APP_NAME
GenericName=VPN Client
Comment=Modern V2Ray Client for your existing v2rayA service
Exec=$WRAPPER_EXEC
${TRYEXEC_LINE}
Icon=$APP_ID
Terminal=false
Categories=Network;Security;
Keywords=v2rayA;V2Ray;VPN;V2Ray Client;VPN Client;proxy;network;tunnel;privacy;client;desktop;
StartupNotify=true
StartupWMClass=$APP_ID
X-V2RayA-Desktop-Owned=true
EOF
}
build_desktop_entry >"$TMP_DIR/menu.desktop"

if command -v desktop-file-validate >/dev/null 2>&1; then
  if ! desktop-file-validate "$TMP_DIR/menu.desktop" >"$TMP_DIR/validate.out" 2>&1; then
    cat "$TMP_DIR/validate.out" >&2 || true
    die "The generated desktop entry failed validation."
  fi
fi

# --------------------------------------------------------------------- install
install -d -m 0755 "$APPS_DIR" "$APP_DIR" "$WRAPPER_DIR" "$ICONS_DIR/scalable/apps"
INSTALLED=()

# Icons
install -m 0644 "$ASSETS_DIR/icon.svg" "$ICONS_DIR/scalable/apps/$APP_ID.svg"
INSTALLED+=("$ICONS_DIR/scalable/apps/$APP_ID.svg")
for size in "${SIZES[@]}"; do
  install -d -m 0755 "$ICONS_DIR/${size}x${size}/apps"
  install -m 0644 "$ASSETS_DIR/icon-$size.png" "$ICONS_DIR/${size}x${size}/apps/$APP_ID.png"
  INSTALLED+=("$ICONS_DIR/${size}x${size}/apps/$APP_ID.png")
done

# Launcher
install -m 0755 "$TMP_DIR/launcher" "$WRAPPER"
INSTALLED+=("$WRAPPER")

# Menu entry
install -m 0644 "$TMP_DIR/menu.desktop" "$MENU_ENTRY"
INSTALLED+=("$MENU_ENTRY")

# Desktop shortcut
DESKTOP_RESULT="skipped (desktop directory not found)"
if [[ -n "$DESKTOP_DIR" ]]; then
  if mkdir -p -- "$DESKTOP_DIR" 2>/dev/null; then
    install -m 0755 "$TMP_DIR/menu.desktop" "$DESKTOP_ENTRY"
    INSTALLED+=("$DESKTOP_ENTRY")
    DESKTOP_RESULT="$DESKTOP_ENTRY"
  else
    DESKTOP_RESULT="skipped (cannot write to $DESKTOP_DIR)"
    warn "Could not create the desktop directory $DESKTOP_DIR; menu entry and icons were still installed."
  fi
else
  warn "The XDG desktop directory is disabled or unavailable; skipping the desktop shortcut. The menu entry was installed."
fi

# Manifest (not itself listed)
{
  printf '%s\n' "# V2RayA Desktop install manifest v1"
  printf '# project_root=%s\n' "$PROJECT_ROOT"
  printf '# installed_at=%s\n' "$(date -Iseconds 2>/dev/null || date)"
  for file in "${INSTALLED[@]}"; do
    sha256sum -- "$file"
  done
} >"$TMP_DIR/manifest"
install -m 0600 "$TMP_DIR/manifest" "$MANIFEST"

# ------------------------------------------------------------- cache refresh
refresh_note=""
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
  refresh_note="desktop database updated"
fi
if command -v xdg-icon-resource >/dev/null 2>&1; then
  xdg-icon-resource forceupdate --theme hicolor >/dev/null 2>&1 || true
fi
if [[ -f "$ICONS_DIR/index.theme" ]] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$ICONS_DIR" >/dev/null 2>&1 || true
fi
# XFCE's menu reads ~/.local/share/applications live; nothing needs restarting.

say "Installed $APP_NAME $APP_VERSION for user $(id -un)"
info "Desktop detected: $DESKTOP_LABEL"
info "Source:          $PROJECT_ROOT"
info "Launcher:        $WRAPPER"
info "Menu entry:      $MENU_ENTRY"
info "Desktop shortcut: $DESKTOP_RESULT"
info "Icons:           $ICONS_DIR/{scalable,16x16,…,512x512}/apps/$APP_ID.*"
info "Autostart:       managed from Settings → Startup & tray"
if [[ "$refresh_note" == "desktop database updated" ]]; then
  info "Caches:          desktop database updated"
else
  info "Caches:          refreshed where tools were available"
fi
info "Search the XFCE application menu for: v2rayA, V2Ray, VPN, or V2Ray Client."
info "Run from source at any time: $PYTHON_BIN $SOURCE_MAIN"
if [[ ":$PATH:" != *":$WRAPPER_DIR:"* ]]; then
  info "Tip: add $WRAPPER_DIR to your PATH to launch with '$APP_ID' from a terminal."
fi
if [[ "$DESKTOP_RESULT" == skipped* ]]; then
  warn "Desktop shortcut not created: $DESKTOP_RESULT"
fi
say "Done. The v2rayA backend was not modified."
