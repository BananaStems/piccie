#!/usr/bin/env bash
# Reproducible release gate: clean tagged source, tests, image, QEMU, checksum,
# and the signed note that lets booths install this release by themselves.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "${ROOT}"
PUBLISH=0
[[ "${1:-}" == "--publish" ]] && { PUBLISH=1; shift; }
[[ "$#" -eq 0 ]] || { echo "usage: $0 [--publish]" >&2; exit 2; }

VERSION="$(tr -d '[:space:]' <VERSION)"
TAG="v${VERSION}"
[[ -z "$(git status --porcelain)" ]] || {
  echo "release requires a clean worktree" >&2
  exit 2
}
git tag --points-at HEAD | grep -Fxq "${TAG}" || {
  echo "HEAD must carry tag ${TAG}" >&2
  exit 2
}
COMMIT="$(git rev-parse HEAD)"  # now: another commit could land during the build

SIGNERS=image/files/release-signers
DEPLOY=.pi-gen/deploy
ARCHIVE="piccie-${TAG}-arm64.img.xz"
MANIFEST="${DEPLOY}/piccie-update.json"

# --publish sends the files of an earlier run, so booths get the image that was tested.
if [[ "${PUBLISH}" -eq 0 ]]; then
  # Checked first: finding out after an hour of building would be a waste.
  RELEASE_KEY="${PICCIE_RELEASE_KEY:-${HOME}/.ssh/piccie_release}"
  [[ -f "${RELEASE_KEY}" && -f "${RELEASE_KEY}.pub" ]] \
    && grep -qF "$(cut -d' ' -f1,2 "${RELEASE_KEY}.pub")" "${SIGNERS}" || {
    echo "release key ${RELEASE_KEY} is missing or not listed in ${SIGNERS}; see CONTRIBUTING.md" >&2
    exit 2
  }

  python3 -m pytest -q
  node --test web/test/*.test.mjs
  bash image/test-grow-data.sh
  bash image/test-readonly-root.sh
  bash image/test-performance.sh
  bash image/test-shutdown.sh
  bash image/test-clock-sync.sh
  bash image/test-update.sh
  bash image/test-appliance.sh

  shopt -s nullglob
  IMAGES=(.pi-gen/deploy/*-piccie.img)
  ((${#IMAGES[@]})) || { echo "built image not found" >&2; exit 3; }
  IMAGE="$(ls -t "${IMAGES[@]}" | head -1)"
  xz -T0 -f -k -c "${IMAGE}" >"${DEPLOY}/${ARCHIVE}"
  # From inside the folder, so "sha256sum -c" works for people who download both.
  (cd "${DEPLOY}" && shasum -a 256 "${ARCHIVE}" >"${ARCHIVE}.sha256")

  python3 - "${VERSION}" "${DEPLOY}/${ARCHIVE}" >"${MANIFEST}" <<'PY'
import json, os, sys
version, archive = sys.argv[1:]
digest = open(f"{archive}.sha256").read().split()[0]
print(json.dumps({"version": version, "image": os.path.basename(archive), "size": os.path.getsize(archive), "sha256": digest}))
PY
  rm -f -- "${MANIFEST}.sig"
  ssh-keygen -Y sign -q -f "${RELEASE_KEY}" -n piccie-update "${MANIFEST}"
  echo "${COMMIT}" >"${DEPLOY}/${ARCHIVE}.commit"
fi

[[ "$(<"${DEPLOY}/${ARCHIVE}.commit")" == "${COMMIT}" ]] || {
  echo "this image was built from another commit; run $0 without --publish first" >&2
  exit 3
}

ssh-keygen -Y verify -f "${SIGNERS}" -I piccie-release -n piccie-update -s "${MANIFEST}.sig" <"${MANIFEST}"
(cd "${DEPLOY}" && shasum -a 256 -c "${ARCHIVE}.sha256")
grep -qF "\"$(cut -d' ' -f1 "${DEPLOY}/${ARCHIVE}.sha256")\"" "${MANIFEST}" || {
  echo "piccie-update.json belongs to another image" >&2
  exit 3
}

if [[ "${PUBLISH}" -eq 1 ]]; then
  command -v gh >/dev/null || { echo "gh is required to publish" >&2; exit 4; }
  gh release view "${TAG}" >/dev/null
  gh release upload "${TAG}" "${DEPLOY}/${ARCHIVE}" "${DEPLOY}/${ARCHIVE}.sha256" --clobber
  # Last: booths see the release as soon as this note is up.
  gh release upload "${TAG}" "${MANIFEST}" "${MANIFEST}.sig" --clobber
fi
echo "release ready: ${DEPLOY}/${ARCHIVE}"
