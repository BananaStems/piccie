#!/usr/bin/env bash
# Install a code-only release from /data/app/incoming and roll back on failure.
set -euo pipefail
export PATH=/usr/bin:/bin
# A dropped SSH link must not kill the updater before its health check: that
# would leave the rollback note behind and undo a good release at the next boot.
trap '' HUP

[[ "$(id -u)" -ne 0 ]] || {
  echo "piccie-update must run as the unprivileged pi user" >&2
  exit 2
}

ARCHIVE="${1:-}"
APP_DIR=/data/app
PYTHON=/opt/piccie/venv/bin/python
HEALTH_TRIES=30
if [[ "${BASH_SOURCE[0]}" != "/usr/local/sbin/piccie-update" ]]; then
  # Test seams (image/test-update.sh); the installed updater ignores them.
  APP_DIR="${PICCIE_UPDATE_APP_DIR:-${APP_DIR}}"
  PYTHON="${PICCIE_UPDATE_PYTHON:-${PYTHON}}"
  HEALTH_TRIES="${PICCIE_UPDATE_HEALTH_TRIES:-${HEALTH_TRIES}}"
  PATH="${PICCIE_UPDATE_TEST_BIN:+${PICCIE_UPDATE_TEST_BIN}:}${PATH}"
fi
INCOMING="${APP_DIR}/incoming"
RELEASES="${APP_DIR}/releases"
CURRENT="${APP_DIR}/current"
# Present from just before the switch until the new release proves healthy. If
# the booth loses power in between, piccie-engine.service restores it at boot.
ROLLBACK="${APP_DIR}/rollback"
# On tmpfs, so it vanishes at power-off: tells the engine unit "the updater is
# running and will roll back itself".
UPDATING=/dev/shm/piccie-update

case "${ARCHIVE}" in
  "${INCOMING}"/*.tar.gz) ;;
  *) echo "update archive must be under ${INCOMING}" >&2; exit 2 ;;
esac
[[ -f "${ARCHIVE}" ]] || { echo "update archive not found" >&2; exit 2; }

RELEASE_ID="$(basename "${ARCHIVE}" .tar.gz)"
case "${RELEASE_ID}" in *[!A-Za-z0-9._-]*) echo "invalid release name" >&2; exit 2;; esac
DEST="${RELEASES}/${RELEASE_ID}"
TMP="${DEST}.new"
[[ ! -e "${DEST}" && ! -e "${TMP}" ]] || { echo "release already exists" >&2; exit 2; }
mkdir -p "${TMP}"

cleanup() { rm -rf -- "${TMP}"; }
trap cleanup EXIT

python3 - "${ARCHIVE}" "${TMP}" <<'PY'
import pathlib, sys, tarfile
archive, destination = sys.argv[1:]
root = pathlib.Path(destination).resolve()
with tarfile.open(archive, "r:gz") as bundle:
    for member in bundle.getmembers():
        parts = pathlib.PurePosixPath(member.name).parts
        if "__MACOSX" in parts or any(part.startswith("._") for part in parts):
            raise SystemExit(f"unsupported macOS metadata entry: {member.name}")
        target = (root / member.name).resolve()
        if root not in target.parents and target != root:
            raise SystemExit(f"unsafe archive path: {member.name}")
        if member.issym() or member.islnk() or member.isdev():
            raise SystemExit(f"unsupported archive entry: {member.name}")
    bundle.extractall(root)
PY

for required in engine web templates scripts requirements.txt constraints.txt VERSION BUILD; do
  [[ -e "${TMP}/${required}" ]] || { echo "release missing ${required}" >&2; exit 2; }
done

# The immutable image owns the Python environment. Code-only updates are safe and
# rollbackable; a dependency change requires a versioned appliance image.
if ! cmp -s "${CURRENT}/requirements.txt" "${TMP}/requirements.txt"; then
  echo "dependencies changed; install a new appliance image for this release" >&2
  rm -f -- "${ARCHIVE}"
  exit 3
fi
if ! cmp -s "${CURRENT}/constraints.txt" "${TMP}/constraints.txt"; then
  echo "dependency constraints changed; install a new appliance image for this release" >&2
  rm -f -- "${ARCHIVE}"
  exit 3
fi

"${PYTHON}" -m compileall -q "${TMP}/engine"
mv "${TMP}" "${DEST}"
trap 'rm -f -- "${UPDATING}"' EXIT

# A healthy engine can need 8 s to answer while NetworkManager is stuck.
engine_status() { curl -fsS --max-time 10 http://127.0.0.1:8080/api/status 2>/dev/null || true; }
# The engine starts without its camera too, so a release that loses it must be caught here.
HEALTHY_STATUS='"camera_available":'
[[ "$(engine_status)" != *'"camera_available":true'* ]] || HEALTHY_STATUS+=true

PREVIOUS="$(readlink -f "${CURRENT}")"
: >"${UPDATING}"
printf '%s\n' "${PREVIOUS}" >"${ROLLBACK}"
# The new files and the rollback note must be on disk before the link moves.
sync -f "${DEST}"
rm -f -- "${APP_DIR}/current.next"
ln -s "${DEST}" "${APP_DIR}/current.next"
mv -Tf "${APP_DIR}/current.next" "${CURRENT}"
sudo -n /usr/local/sbin/piccie-restart-engine

HEALTHY=false
for _ in $(seq 1 "${HEALTH_TRIES}"); do
  if [[ "$(engine_status)" == *"${HEALTHY_STATUS}"* ]]; then
    HEALTHY=true
    break
  fi
  sleep 1
done

if [[ "${HEALTHY}" != true ]]; then
  rm -f -- "${APP_DIR}/current.next"
  ln -s "${PREVIOUS}" "${APP_DIR}/current.next"
  mv -Tf "${APP_DIR}/current.next" "${CURRENT}"
  rm -f -- "${ROLLBACK}"
  sudo -n /usr/local/sbin/piccie-restart-engine
  # A failed release must not count as one of the kept fallbacks.
  rm -rf -- "${DEST}"
  rm -f -- "${ARCHIVE}"
  # Last: after Ctrl-C on deploy.sh nobody reads this, and writing it ends the script.
  echo "release failed health check; rolled back to $(basename "${PREVIOUS}")" >&2
  exit 4
fi
rm -f -- "${ROLLBACK}"

# Chromium can keep running the old JavaScript after the atomic release switch.
# The openbox loop relaunches it against the now-healthy engine.
pkill -f "chromium.*--app=http://localhost:8080" 2>/dev/null || true

rm -f -- "${ARCHIVE}"
echo "installed ${RELEASE_ID}"

# Keep the current release plus the three most recent fallbacks. The image's own
# copy in /opt/piccie always remains.
mapfile -t OLD_RELEASES < <(
  find "${RELEASES}" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' |
    sort -nr | tail -n +5 | cut -d' ' -f2-
)
for old in "${OLD_RELEASES[@]}"; do
  [[ "$(readlink -f "${CURRENT}")" == "${old}" ]] || rm -rf -- "${old}"
done
