#!/usr/bin/env bash
# Offscreen/headless test suite for V2RayA Desktop.  No live v2rayA requests are
# made and no real user settings or keyring entries are changed.
#
# The live XFCE/X11 checks (real tray, menu search, real backend read-only) are
# separate:  DISPLAY=:0.0 bash tests/live_xfce_smoke.sh
set -u
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT" || exit 2
export QT_QPA_PLATFORM=offscreen
FAIL=0
run() {
  local name="$1"; shift
  echo
  echo "########## $name ##########"
  if "$@"; then echo "---- OK: $name"; else echo "---- FAILED: $name"; FAIL=$((FAIL+1)); fi
}
run "unit tests (pytest)" python3 -m pytest -q tests/test_units.py tests/test_features_unit.py tests/test_controller_features.py tests/test_subscription_units.py
run "E2E UI (mock backend, offscreen)" python3 tests/e2e_ui.py
run "E2E latency + v2rayA settings (mock backend)" python3 tests/e2e_features.py
run "E2E servers, subscriptions, grid, selection, scroll (mock backend)" python3 tests/e2e_subscriptions.py
run "E2E capability/permission paths (TUN/lite)" python3 tests/e2e_capabilities.py
run "E2E window stability (single window, no flicker)" python3 tests/e2e_window_stability.py
run "E2E single-instance / repeated launch" python3 tests/e2e_single_instance.py
for scenario in setup empty offline configured; do
  run "startup scenario: $scenario" python3 tests/e2e_startup.py "$scenario"
done
run "saved-session restore / expiry" python3 tests/e2e_remember.py
run "backend address switch safety" python3 tests/e2e_backend_switch.py
run "tray logic + startup toggles" python3 tests/e2e_tray_logic.py
run "desktop install/uninstall scripts (sandbox)" bash tests/test_desktop_integration.sh
echo
if [[ "$FAIL" -eq 0 ]]; then echo "ALL HEADLESS TEST GROUPS PASSED"; else echo "$FAIL TEST GROUP(S) FAILED"; fi
exit "$FAIL"
