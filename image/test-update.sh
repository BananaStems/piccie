#!/usr/bin/env bash
# Exercise piccie-update.sh against a fake /data/app: install, failed health
# check -> rollback, archives it must refuse, and what it keeps for later.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$(uname -s)" != "Linux" ]]; then
  echo "test-update: skipped (the updater needs GNU coreutils)"
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf -- "${TMP}"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

mkdir -p "${TMP}/bin"
cat >"${TMP}/bin/sudo" <<'EOF'
#!/bin/sh
# Stands in for the engine restart (sudo) and the health check (curl). Logs what
# a power cut at this moment would leave behind.
app="${PICCIE_UPDATE_APP_DIR}"
flag=no; [ ! -e /dev/shm/piccie-update ] || flag=yes
echo "${0##*/} runs=$(basename "$(readlink "${app}/current")") note=$(basename "$(cat "${app}/rollback" 2>/dev/null)") flag=${flag}" >>"${app}/log"
[ "${0##*/}" = curl ] || exit 0
kill -HUP "${PPID}" # the SSH link drops while the updater waits
# Without a time limit, curl would wait forever on a release that hangs. Under
# 8 s it would give up on a healthy one that waits for a stuck NetworkManager.
case "$*" in *"--max-time 10 "*) ;; *) exit 1 ;; esac
camera=true
if [ "${flag}" = yes ]; then # the new release is running
  [ "${FAKE_HEALTH:-ok}" != down ] || exit 1
  [ "${FAKE_HEALTH:-ok}" != no-camera ] || camera=false
fi
echo "{\"camera_available\":${camera}}"
EOF
cp "${TMP}/bin/sudo" "${TMP}/bin/curl"
printf '#!/bin/sh\nexit 0\n' >"${TMP}/bin/pkill"
chmod +x "${TMP}/bin/"*
# The updater looks only in /usr/bin and /bin.
ln -s "$(command -v python3)" "${TMP}/bin/python3"

make_release() { # dir
  mkdir -p "$1/engine" "$1/web" "$1/templates" "$1/scripts"
  : >"$1/engine/__init__.py"
  echo "fastapi" >"$1/requirements.txt"
  echo "pins" >"$1/constraints.txt"
  echo 1 >"$1/VERSION"
  echo 1 >"$1/BUILD"
}

CASE=0
fresh_app() {
  CASE=$((CASE + 1))
  APP="${TMP}/app-${CASE}"
  mkdir -p "${APP}/incoming" "${APP}/releases"
  make_release "${APP}/releases/factory"
  ln -s "${APP}/releases/factory" "${APP}/current"
}

update() { # archive, extra env...
  local archive="$1"; shift
  env PICCIE_UPDATE_APP_DIR="${APP}" PICCIE_UPDATE_PYTHON="$(command -v python3)" \
    PICCIE_UPDATE_HEALTH_TRIES=1 PICCIE_UPDATE_TEST_BIN="${TMP}/bin" "$@" \
    bash "${ROOT}/image/piccie-update.sh" "${archive}"
}

make_release "${TMP}/good"

fresh_app
tar -C "${TMP}/good" -czf "${APP}/incoming/good.tar.gz" .
update "${APP}/incoming/good.tar.gz" >/dev/null
[[ "$(readlink "${APP}/current")" == "${APP}/releases/good" ]] || fail "good release not current"
[[ ! -e "${APP}/rollback" && ! -e /dev/shm/piccie-update ]] || fail "update markers left behind"
[[ ! -e "${APP}/incoming/good.tar.gz" ]] || fail "installed archive not removed"
[[ "$(<"${APP}/log")" == "curl runs=factory note= flag=no
sudo runs=good note=factory flag=yes
curl runs=good note=factory flag=yes" ]] || fail "a power cut during the update would not roll back: $(<"${APP}/log")"

fresh_app
tar -C "${TMP}/good" -czf "${APP}/incoming/bad.tar.gz" .
status=0
update "${APP}/incoming/bad.tar.gz" FAKE_HEALTH=down >/dev/null 2>&1 || status=$?
[[ "${status}" -eq 4 ]] || fail "unhealthy release exited ${status}, expected 4"
[[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "no rollback to factory"
[[ ! -e "${APP}/releases/bad" && ! -e "${APP}/incoming/bad.tar.gz" ]] || fail "failed release kept"
[[ ! -e "${APP}/rollback" && ! -e /dev/shm/piccie-update ]] || fail "rollback markers left behind"
[[ "$(<"${APP}/log")" == "curl runs=factory note= flag=no
sudo runs=bad note=factory flag=yes
curl runs=bad note=factory flag=yes
sudo runs=factory note= flag=yes" ]] || fail "wrong steps while rolling back: $(<"${APP}/log")"

# The engine answers without its camera too, but such a release must not stay.
fresh_app
tar -C "${TMP}/good" -czf "${APP}/incoming/bad.tar.gz" .
if update "${APP}/incoming/bad.tar.gz" FAKE_HEALTH=no-camera >/dev/null 2>&1; then fail "release without a camera kept"; fi
[[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "no rollback after the camera was lost"

# Ctrl-C on deploy.sh during the health check: nobody reads the output any more.
fresh_app
tar -C "${TMP}/good" -czf "${APP}/incoming/bad.tar.gz" .
update "${APP}/incoming/bad.tar.gz" FAKE_HEALTH=down 2>&1 |
  timeout 60 sh -c "until grep -qs 'curl runs=bad' '${APP}/log'; do sleep 0.1; done" || true
[[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "no rollback after an interrupted deploy"

# The image owns the Python packages, so code that needs others must not install.
for changed in requirements.txt constraints.txt; do
  fresh_app
  cp -R "${TMP}/good" "${TMP}/${changed}"
  echo "other" >"${TMP}/${changed}/${changed}"
  tar -C "${TMP}/${changed}" -czf "${APP}/incoming/deps.tar.gz" .
  status=0
  update "${APP}/incoming/deps.tar.gz" >/dev/null 2>&1 || status=$?
  [[ "${status}" -eq 3 ]] || fail "changed ${changed} exited ${status}, expected 3"
  [[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "changed ${changed} was installed"
done

# Keeps the running release, even when it was built longest ago, and the newest four.
fresh_app
for n in 1 2 3 4 5; do
  make_release "${APP}/releases/old-${n}"
  touch -d "2026-01-0${n}" "${APP}/releases/old-${n}"
done
cp -R "${TMP}/good" "${TMP}/oldest"
touch -d 2025-01-01 "${TMP}/oldest"
tar -C "${TMP}/oldest" -czf "${APP}/incoming/new.tar.gz" .
update "${APP}/incoming/new.tar.gz" >/dev/null
[[ "$(cd "${APP}/releases" && echo *)" == "factory new old-3 old-4 old-5" ]] \
  || fail "wrong releases kept: $(ls "${APP}/releases")"

fresh_app
cp -R "${TMP}/good" "${TMP}/link"
ln -s ../engine "${TMP}/link/web/alias"
tar -C "${TMP}/link" -czf "${APP}/incoming/link.tar.gz" .
if update "${APP}/incoming/link.tar.gz" >/dev/null 2>&1; then fail "archive with a link accepted"; fi

fresh_app
python3 - "${APP}/incoming/evil.tar.gz" <<'PY'
import io, sys, tarfile
with tarfile.open(sys.argv[1], "w:gz") as bundle:
    info = tarfile.TarInfo("../escaped.txt")
    info.size = 1
    bundle.addfile(info, io.BytesIO(b"x"))
PY
if update "${APP}/incoming/evil.tar.gz" >/dev/null 2>&1; then fail "unsafe archive accepted"; fi
[[ ! -e "${APP}/releases/escaped.txt" ]] || fail "archive wrote outside its release"
[[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "unsafe archive changed current"

# Boot after a power cut mid-update: note present, updater not running.
make_release "${TMP}/image"
restore() { env PICCIE_UPDATE_APP_DIR="${APP}" PICCIE_UPDATE_FLAG="${TMP}/updating" PICCIE_UPDATE_IMAGE_DIR="${TMP}/image" bash "${ROOT}/image/piccie-restore-release"; }
fresh_app
make_release "${APP}/releases/unproven"
ln -sfn "${APP}/releases/unproven" "${APP}/current"
echo "${APP}/releases/factory" >"${APP}/rollback"
echo 1 >"${APP}/image-build"
: >"${TMP}/updating"
restore
[[ "$(readlink "${APP}/current")" == "${APP}/releases/unproven" ]] || fail "restored while the updater was running"
rm -f -- "${TMP}/updating"
restore >/dev/null
[[ "$(readlink "${APP}/current")" == "${APP}/releases/factory" ]] || fail "unproven release not rolled back at boot"
[[ ! -e "${APP}/rollback" ]] || fail "rollback note kept after restore"

# A new system image brings its own code; going back brings the old code back.
current() { readlink -f "${APP}/current"; }
echo 2 >"${TMP}/image/BUILD"
restore >/dev/null
[[ "$(current)" == "$(readlink -f "${TMP}/image")" ]] || fail "new image still runs the old code"
echo 1 >"${TMP}/image/BUILD"
restore >/dev/null
[[ "$(current)" == "$(readlink -f "${APP}/releases/factory")" ]] || fail "old image lost its code after going back"

# First boot: nothing on /data yet.
APP="${TMP}/app-first"
mkdir -p "${APP}"
restore >/dev/null
[[ "$(current)" == "$(readlink -f "${TMP}/image")" ]] || fail "first boot has no code to run"

echo "test-update: ok"
