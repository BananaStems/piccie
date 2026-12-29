#!/usr/bin/env bash
# Carry a booth's events, photos, templates and settings over to a new card.
# Usage: ./scripts/copy-booth.sh save|restore <booth-ip|pi@booth-ip> <file.tar.gz>
set -euo pipefail
umask 077 # the file holds guest photos and the cloud keys

ACTION="${1:-}"
FILE="${3:-}"
if [[ "$#" -ne 3 || ! "${ACTION}" =~ ^(save|restore)$ ]]; then
  echo "Usage: ./scripts/copy-booth.sh save|restore <booth-ip|pi@booth-ip> <file.tar.gz>" >&2
  exit 2
fi
HOST="$2"
[[ "${HOST}" == *@* ]] || HOST="pi@${HOST}"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new "${HOST}")

# The database is copied through SQLite: its newest changes can still sit in a second file.
# Nothing is written to /data, because the old card may be full or failing.
SAVE='set -euo pipefail
cd /data
stage="$(mktemp -d)"
trap "rm -rf -- ${stage}" EXIT
/opt/piccie/venv/bin/python - "${stage}/piccie.db" >&2 <<"PY"
import shutil, sqlite3, sys
try:
    copy = sqlite3.connect(sys.argv[1])
    sqlite3.connect("/data/piccie.db").backup(copy)
    count = lambda table: copy.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print("Saving", count("events"), "events and", count("sessions"), "strips")
    copy.close()
except sqlite3.DatabaseError as error:
    shutil.copy("/data/piccie.db", sys.argv[1])
    print(f"The event list is damaged ({error}). Saving it as it is; the new card repairs what it can.")
PY
files=()
for name in events recovered-orphans templates config.json local.json camera-settings.json piccie.db.damaged-*; do
  [[ ! -e "${name}" ]] || files+=("${name}")
done
tar -czf - "${files[@]}" -C "${stage}" piccie.db'

# Everything is unpacked first, so a broken file or a full card changes nothing.
RESTORE='set -euo pipefail
cd /data
stage="$(mktemp -d /data/.copy-XXXXXX)"
trap "rm -rf -- ${stage}" EXIT
tar -xzf - -C "${stage}"
mkdir -p "${stage}/events" events
/opt/piccie/venv/bin/python - "${stage}/piccie.db" <<"PY"
import sqlite3, sys
count = lambda db, table: sqlite3.connect(db).execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
if count("/data/piccie.db", "events"):
    raise SystemExit("This booth already has events. Nothing was changed.")
try:
    print("Restoring", count(sys.argv[1], "events"), "events and", count(sys.argv[1], "sessions"), "strips")
except sqlite3.DatabaseError:
    print("Restoring a damaged event list. The booth repairs what it can.")
PY
rmdir events
for name in templates recovered-orphans; do
  if [[ -d "${stage}/${name}" ]]; then
    mkdir -p "${name}"
    cp -a "${stage}/${name}/." "${name}/"
    rm -rf -- "${stage:?}/${name}"
  fi
done
rm -f -- piccie.db-wal piccie.db-shm
mv -f -- "${stage}"/* .
sync
sudo -n /usr/local/sbin/piccie-restart-engine'

if [[ "${ACTION}" == save ]]; then
  [[ ! -e "${FILE}" ]] || { echo "${FILE} already exists" >&2; exit 2; }
  trap 'rm -f -- "${FILE}.part"' EXIT
  "${SSH[@]}" "${SAVE}" >"${FILE}.part"
  tar -tzf "${FILE}.part" >/dev/null
  mv -- "${FILE}.part" "${FILE}"
  echo "Saved to ${FILE}. It holds guest photos and your cloud keys: keep it private."
else
  tar -tzf "${FILE}" >/dev/null
  "${SSH[@]}" "${RESTORE}" <"${FILE}"
  echo "Restored. The booth is restarting its software."
fi
