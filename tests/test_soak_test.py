import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine.r2 import R2Uploader
from scripts.soak_test import check_status, percentile

SOAK_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pi_soak.sh"


def test_percentile_uses_nearest_rank() -> None:
    values = [5.0, 1.0, 4.0, 2.0, 3.0]

    assert percentile(values, 0.50) == 3.0
    assert percentile(values, 0.95) == 5.0


def test_status_limits_fail_closed() -> None:
    healthy = {
        "camera_available": True,
        "data_degraded": False,
        "disk_free_mb": 1000,
        "upload_backlog": 2,
        "r2_reachable": True,
    }

    check_status(healthy, min_disk_free_mb=500, max_upload_backlog=10)

    unhealthy = {**healthy, "upload_backlog": 11}
    try:
        check_status(unhealthy, min_disk_free_mb=500, max_upload_backlog=10)
    except RuntimeError as exc:
        assert "Upload backlog" in str(exc)
    else:
        raise AssertionError("backlog limit should fail the soak test")

    cloud_down = {**healthy, "r2_reachable": False, "r2_last_error": "R2 down"}
    try:
        check_status(cloud_down, min_disk_free_mb=500, max_upload_backlog=10)
    except RuntimeError as exc:
        assert "R2 down" in str(exc)
    else:
        raise AssertionError("cloud failure should fail the soak test")

    check_status(
        cloud_down,
        min_disk_free_mb=500,
        max_upload_backlog=10,
        require_cloud=False,
    )


class _HealthyBooth(BaseHTTPRequestHandler):
    """Answers like the engine once a strip is uploaded; the guest link is a web page."""

    def _reply(self) -> None:
        path = self.path
        if path == "/guest":
            body = R2Uploader._session_html("https://photos.example/strip.jpg")
        elif path == "/api/camera/frame":
            body = b"\xff\xd8frame\xff\xd9"
        else:
            body = json.dumps(
                [{"id": "e1"}]
                if path == "/api/events"
                else {
                    "id": "s1",
                    "local_url": "/photo.jpg",
                    "strip_local_url": "/strip.jpg",
                    "upload_status": "complete",
                    "r2_strip_url": f"http://127.0.0.1:{self.server.server_port}/guest",
                    "camera_available": True,
                    "disk_free_mb": 9000,
                    "upload_backlog": 0,
                    "r2_reachable": True,
                    "heartbeat_age_seconds": 2.0,
                }
            ).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _reply

    def log_message(self, *args) -> None:
        pass


def test_documented_soak_passes_on_a_healthy_booth_without_root(tmp_path) -> None:
    fakes = {
        "systemctl": 'case "$*" in *NRestarts*) echo 0 ;; *ControlGroup*) echo /no-such-group ;; esac',
        "pgrep": "echo 99999999",  # above any real process number
        "vcgencmd": 'case "$1" in measure_temp) echo "temp=55.0\'C" ;; *) echo "throttled=0x0" ;; esac',
        "journalctl": "exit 0",
        "nmcli": """case "$*" in
  "-t -f DEVICE,TYPE,STATE device") echo "wlan0:wifi:connected" ;;
  *GENERAL.CONNECTION*) echo piccie-wifi-current ;;
  *"UUID,FILENAME"*) echo "u-1:/data/system-connections/piccie-wifi-current.nmconnection" ;;
  *connection.uuid*) echo u-1 ;;
esac""",
    }
    for name, body in fakes.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / name).chmod(0o755)

    booth = ThreadingHTTPServer(("127.0.0.1", 0), _HealthyBooth)
    threading.Thread(target=booth.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            ["bash", str(SOAK_SCRIPT), "1"],
            env={
                **os.environ,
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "BASE_URL": f"http://127.0.0.1:{booth.server_port}",
                "LOG_FILE": str(tmp_path / "soak.log"),
                "SESSIONS_PER_ROUND": "1",
                "INTER_ROUND_SECONDS": "0",
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        booth.shutdown()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "soak_pass elapsed" in result.stdout
