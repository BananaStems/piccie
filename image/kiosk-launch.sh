#!/usr/bin/env bash
set -euo pipefail

CHROMIUM="$(command -v chromium-browser || command -v chromium || true)"

if [[ -z "${CHROMIUM}" ]]; then
  echo "Chromium not found" >&2
  exit 1
fi

COMMON_FLAGS=(
  --noerrdialogs
  --disable-infobars
  --disable-session-crashed-bubble
  --disable-dev-shm-usage
  --disable-restore-session-state
  --no-first-run
  --disable-background-networking
  --disable-component-update
  --js-flags=--max-old-space-size=128
  --ozone-platform=x11
  --start-maximized
  --kiosk
  "--app=http://localhost:8080?kiosk"
)

# Dedicated profile dir; clear stale single-instance locks left by an unclean
# power-off (otherwise Chromium refuses to start and the screen stays black).
PROFILE="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/piccie-chromium"
mkdir -p "${PROFILE}"
rm -f "${PROFILE}/SingletonLock" "${PROFILE}/SingletonSocket" "${PROFILE}/SingletonCookie"
COMMON_FLAGS+=( "--user-data-dir=${PROFILE}" )

export DISPLAY="${DISPLAY:-:0}"
exec "${CHROMIUM}" "${COMMON_FLAGS[@]}"
