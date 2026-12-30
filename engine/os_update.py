"""The booth's side of updates from GitHub releases. image/piccie-os-update does the work."""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

HELPER = "/usr/local/sbin/piccie-os-update"
MANIFEST_URL = "https://github.com/BananaStems/piccie/releases/latest/download/piccie-update.json"
# The system image, not APP_VERSION: deploy.sh can put newer app code on an old system.
IMAGE_VERSION_FILE = Path("/opt/piccie/VERSION")
CHECK_EVERY_SECONDS = 6 * 3600
UNIT = "piccie-os-update.service"
STOPPED = "The update stopped before it finished. Nothing changed. Start it again when you're ready."

_lock = threading.Lock()
_latest: dict | None = None
_checked_at: float | None = None


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _check(force: bool) -> str | None:
    """Look up the newest release. Returns a message when that fails."""
    global _latest, _checked_at
    with _lock:
        now = time.monotonic()
        if not force and _checked_at is not None and now - _checked_at < CHECK_EVERY_SECONDS:
            return None
        try:
            with urllib.request.urlopen(MANIFEST_URL, timeout=10) as response:
                manifest = json.loads(response.read(65536))
            _latest = {"version": str(manifest["version"]), "size_mb": round(int(manifest["size"]) / 1_000_000)}
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                return "The update server has a problem. Try again later."
            _latest = None  # the newest release has no update note (yet), so there is nothing to install
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return "Couldn't check for updates. Check the Wi-Fi, then try again."
        _checked_at = now
    return None


def update_status(data_dir: Path, *, check: bool = False) -> dict:
    if not os.path.exists(HELPER):
        return {"supported": False}
    error = _check(check)
    try:
        progress = json.loads((data_dir / "update" / "state.json").read_text())
    except (OSError, ValueError):
        progress = {}
    if progress.get("phase") in ("downloading", "checking") and subprocess.run(
        ["systemctl", "is-active", "--quiet", UNIT], check=False, timeout=10
    ).returncode:
        progress = {"phase": "failed", "message": STOPPED}
    current = IMAGE_VERSION_FILE.read_text().strip()
    latest = _latest or {}
    return {
        "supported": True,
        "current": current,
        "latest": latest.get("version"),
        "size_mb": latest.get("size_mb"),
        "available": bool(latest) and _version_key(latest["version"]) > _version_key(current),
        "phase": progress.get("phase", "idle"),
        "progress": progress.get("progress", 0),
        "version": progress.get("version"),
        "message": progress.get("message", ""),
        "error": error,
    }


def run_helper(command: str) -> None:
    try:
        subprocess.run(["sudo", "-n", HELPER, command], check=True, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        detail = (getattr(exc, "stderr", "") or "").strip()
        logger.error("update helper failed (%s): %s", command, detail or exc)
        prefix = "piccie-os-update: "
        raise RuntimeError(detail.removeprefix(prefix) if detail.startswith(prefix) else "The update could not be started.") from exc
