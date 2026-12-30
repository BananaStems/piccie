"""image/piccie-os-update against a fake card and a local release server."""

import functools
import hashlib
import http.server
import json
import lzma
import os
import shutil
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[1] / "image" / "piccie-os-update"
DISK_ID = "50494343"
# start and size in 512-byte sectors: boot, slot a, slot b, data
LAYOUT = [(8, 16), (24, 64), (88, 64), (152, 32)]
CONFIG = "arm_64bit=1\n"
PERFORMANCE = "# BEGIN PICCIE PERFORMANCE\n[pi4]\narm_boost=1\n[all]\n# END PICCIE PERFORMANCE\n"

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen")


def card(root: bytes, layout=LAYOUT, data_size=32) -> bytes:
    image = bytearray((layout[3][0] + data_size) * 512)
    image[440:444] = bytes.fromhex(DISK_ID)[::-1]
    image[510:512] = b"\x55\xaa"
    for index, (start, size) in enumerate([*layout[:3], (layout[3][0], data_size)]):
        image[446 + 16 * index + 8 : 462 + 16 * index] = struct.pack("<II", start, size)
    start = layout[1][0] * 512
    image[start : start + len(root)] = root
    return bytes(image)


class Releases(http.server.SimpleHTTPRequestHandler):
    """Static files with Range support that drops the first image download halfway."""

    dropped = False

    def do_GET(self):  # noqa: N802
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            return self.send_error(404)
        body = path.read_bytes()
        start = int(self.headers.get("Range", "bytes=0-")[6:-1])
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        if path.suffix == ".xz" and not Releases.dropped:
            Releases.dropped = True
            self.wfile.write(body[: len(body) // 2])
            self.close_connection = True
            return None
        self.wfile.write(body[start:])
        return None

    def log_message(self, *_args):
        pass


class Engine(http.server.BaseHTTPRequestHandler):
    status = {}

    def do_GET(self):  # noqa: N802
        body = {"heartbeat_age_seconds": 2} if "kiosk" in self.path else Engine.status
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_args):
        pass


@pytest.fixture
def serve():
    servers = []

    def start(handler):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()


class Booth:
    def __init__(self, tmp: Path, serve):
        self.tmp = tmp
        self.boot, self.data, self.releases = tmp / "boot", tmp / "data", tmp / "releases"
        self.new_boot = tmp / "new-boot"
        for folder in (self.boot, self.data, self.releases / "latest" / "download", self.new_boot / "overlays", tmp / "parts"):
            folder.mkdir(parents=True)
        self.old_root, self.new_root = b"old system" * 100, os.urandom(20000)
        self.disk = tmp / "disk"
        self.disk.write_bytes(card(self.old_root, data_size=4000))
        for number in (2, 3):
            (tmp / "parts" / f"{DISK_ID}-0{number}").write_bytes(bytes(64 * 512))
        (self.boot / "config.txt").write_text(CONFIG + PERFORMANCE)
        (self.boot / "kernel8.img").write_text("old kernel")
        for name in ("kernel8.img", "bcm2711-rpi-4-b.dtb", "initramfs8", "overlays/README"):
            (self.new_boot / name).write_text(f"new {name}")
        (self.new_boot / "config.txt").write_text(CONFIG + "new=1\n")
        (self.new_boot / "cmdline.txt").write_text(f"console=tty1 root=PARTUUID={DISK_ID}-02 ro\n")
        self.cmdline("2")
        self.version("1.0.0")
        self.log = tmp / "systemctl.log"
        self.log.touch()
        self.script("systemctl", f'echo "$*" >>"{self.log}"')
        self.script("mount", f'cp -R "{self.new_boot}/." "$4"')
        self.script("umount", 'rm -rf "$1"/*')
        self.key = tmp / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.key)], check=True)
        (tmp / "signers").write_text("piccie-release " + (tmp / "key.pub").read_text())
        Releases.dropped = False
        Engine.status = {"active_event_id": None, "camera_available": True, "data_degraded": False}
        self.env = {
            **os.environ,
            **{
                f"PICCIE_OS_UPDATE_{name}": str(value)
                for name, value in {
                    "RELEASES": serve(functools.partial(Releases, directory=str(self.releases))),
                    "ENGINE": serve(Engine),
                    "SIGNERS": tmp / "signers",
                    "BOOT": self.boot,
                    "DATA": self.data,
                    "CMDLINE": tmp / "cmdline",
                    "PARTITIONS": tmp / "parts",
                    "DISK": self.disk,
                    "IMAGE_VERSION": tmp / "VERSION",
                    "SYSTEMCTL": tmp / "systemctl",
                    "MOUNT": tmp / "mount",
                    "UMOUNT": tmp / "umount",
                    "RETRY_SECONDS": "0.01",
                    "HEALTH_SECONDS": "0.3",
                }.items()
            },
        }

    def script(self, name, body):
        (self.tmp / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.tmp / name).chmod(0o755)

    def cmdline(self, partition):
        (self.tmp / "cmdline").write_text(f"console=tty1 root=PARTUUID={DISK_ID}-0{partition} ro\n")

    def version(self, version):
        (self.tmp / "VERSION").write_text(version + "\n")

    def publish(self, version, image=None, key=None, **changes):
        archive = lzma.compress(image or card(self.new_root))
        name = f"piccie-v{version}-arm64.img.xz"
        folder = self.releases / "download" / f"v{version}"
        folder.mkdir(parents=True)
        (folder / name).write_bytes(archive)
        manifest = {"version": version, "image": name, "size": len(archive), "sha256": hashlib.sha256(archive).hexdigest(), **changes}
        path = self.releases / "latest" / "download" / "piccie-update.json"
        path.write_text(json.dumps(manifest))
        Path(f"{path}.sig").unlink(missing_ok=True)
        subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key or self.key), "-n", "piccie-update", str(path)], check=True)

    def run(self, command):
        return subprocess.run([sys.executable, "-I", str(HELPER), command], env=self.env, capture_output=True, text=True, timeout=60)

    def slot(self, number):
        return (self.tmp / "parts" / f"{DISK_ID}-0{number}").read_bytes()

    @property
    def state(self):
        return json.loads((self.data / "update" / "state.json").read_text())

    @property
    def tryboot(self):
        return self.boot / "tryboot.txt"


@pytest.fixture
def booth(tmp_path, serve):
    return Booth(tmp_path, serve)


def test_update_installs_in_the_other_slot_and_is_kept_when_healthy(booth):
    booth.publish("1.1.0")
    result = booth.run("install")
    assert result.returncode == 0, result.stderr

    assert Releases.dropped, "the download never had to resume"
    assert booth.slot(3).startswith(booth.new_root)
    assert booth.slot(2) == bytes(64 * 512), "the running system was touched"
    assert (booth.boot / "kernel8.img").read_text() == "old kernel"
    assert (booth.boot / "b" / "kernel8.img").read_text() == "new kernel8.img"
    assert f"root=PARTUUID={DISK_ID}-03 " in (booth.boot / "b" / "cmdline.txt").read_text()
    # Until the trial start succeeds, a normal start still uses the old system.
    assert "os_prefix" not in (booth.boot / "config.txt").read_text()
    trial = booth.tryboot.read_text()
    assert "new=1" in trial and PERFORMANCE in trial and "[all]\nos_prefix=b/\n" in trial
    assert booth.log.read_text() == "reboot --reboot-argument=0 tryboot\n"
    assert [path.name for path in (booth.data / "update").iterdir()] == ["state.json"]

    booth.cmdline("3")
    booth.version("1.1.0")
    assert booth.run("confirm").returncode == 0
    assert (booth.boot / "config.txt").read_text() == trial
    assert not booth.tryboot.exists()
    assert booth.state["phase"] == "installed"

    # The next update goes back into slot a, whose boot files sit at the top.
    booth.publish("1.2.0")
    assert booth.run("install").returncode == 0
    assert booth.slot(2).startswith(booth.new_root)
    assert (booth.boot / "kernel8.img").read_text() == "new kernel8.img"
    assert f"root=PARTUUID={DISK_ID}-02 " in (booth.boot / "cmdline.txt").read_text()
    assert "os_prefix" not in booth.tryboot.read_text()


@pytest.mark.parametrize(
    "fault, reason", [({"camera_available": False}, "camera wasn't found"), ({"data_degraded": True}, "photo storage")]
)
def test_unhealthy_system_restarts_into_the_old_one(booth, fault, reason):
    booth.publish("1.1.0")
    booth.run("install")
    booth.cmdline("3")
    booth.version("1.1.0")
    Engine.status = {**Engine.status, **fault}
    old_config = (booth.boot / "config.txt").read_text()
    booth.run("confirm")
    assert (booth.boot / "config.txt").read_text() == old_config
    assert booth.log.read_text().splitlines()[-1] == "reboot"

    booth.cmdline("2")
    booth.version("1.0.0")
    booth.run("confirm")
    assert booth.state["phase"] == "failed"
    assert "went back to v1.0.0" in booth.state["message"] and reason in booth.state["message"]
    assert not booth.tryboot.exists()


def test_open_event_is_never_interrupted(booth):
    booth.publish("1.1.0")
    Engine.status = {**Engine.status, "active_event_id": "wedding"}
    assert booth.run("install").returncode == 0
    assert booth.state["phase"] == "ready"
    assert booth.log.read_text() == ""
    # Performance mode was switched off while the update waited.
    (booth.boot / "config.txt").write_text(CONFIG)
    assert booth.run("restart").returncode == 0
    assert "tryboot" in booth.log.read_text()
    assert "PERFORMANCE" not in booth.tryboot.read_text() and "os_prefix=b/" in booth.tryboot.read_text()


def test_files_planted_by_user_pi_are_neither_used_nor_followed(booth):
    booth.publish("1.1.0")
    work = booth.data / "update"
    work.mkdir()
    (work / "boot.img").write_text("pi's own kernel")
    (work / "state.new").symlink_to(booth.boot / "config.txt")
    # The real mount gets an open file, never a name on /data that pi could swap.
    booth.script("mount", f'case "$3" in /proc/self/fd/*) cp -R "{booth.new_boot}/." "$4" ;; *) exit 1 ;; esac')
    old_config = (booth.boot / "config.txt").read_text()

    result = booth.run("install")

    assert result.returncode == 0, result.stderr
    assert (booth.boot / "config.txt").read_text() == old_config
    assert (work / "boot.img").read_text() == "pi's own kernel"


def test_release_without_an_update_note_does_not_blame_the_wifi(booth):
    assert booth.run("install").returncode == 1
    assert "can't be installed from here yet" in booth.state["message"]


def test_a_failed_check_is_tried_again_and_never_says_up_to_date(booth, monkeypatch):
    from engine import os_update

    monkeypatch.setattr(os_update, "_checked_at", None)
    monkeypatch.setattr(os_update, "_latest", None)
    monkeypatch.setattr(os_update, "MANIFEST_URL", "http://127.0.0.1:1/piccie-update.json")
    assert "Check the Wi-Fi" in os_update._check(False)
    assert "Check the Wi-Fi" in os_update._check(False)

    url = booth.env["PICCIE_OS_UPDATE_RELEASES"] + "/latest/download/piccie-update.json"
    monkeypatch.setattr(os_update, "MANIFEST_URL", url)
    assert os_update._check(False) is None and os_update._latest is None  # a release without the note
    booth.publish("1.1.0")
    assert os_update._check(True) is None
    assert os_update._latest["version"] == "1.1.0"


def test_helper_messages_reach_the_screen_but_tracebacks_do_not(monkeypatch, tmp_path):
    from engine import os_update

    for stderr, shown in (("piccie-os-update: Not enough free space.", "Not enough free space."),
                          ("Traceback (most recent call last):\n  boom", "The update could not be started.")):
        def fail(command, **_kwargs):
            raise subprocess.CalledProcessError(1, command, stderr=stderr)

        monkeypatch.setattr(os_update.subprocess, "run", fail)
        with pytest.raises(RuntimeError) as error:
            os_update.run_helper("start")
        assert str(error.value) == shown


def test_older_or_same_release_is_not_installed(booth):
    booth.publish("1.0.0")
    assert booth.run("install").returncode == 0
    assert booth.state["phase"] == "idle"
    assert booth.slot(3) == bytes(64 * 512)


def test_release_signed_by_someone_else_is_refused(booth):
    stranger = booth.tmp / "stranger"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(stranger)], check=True)
    booth.publish("1.1.0", key=stranger)
    assert booth.run("install").returncode == 1
    assert "isn't signed" in booth.state["message"]
    assert booth.slot(3) == bytes(64 * 512)


def test_damaged_download_never_becomes_startable(booth):
    booth.publish("1.1.0", sha256="0" * 64)
    assert booth.run("install").returncode == 1
    assert booth.state["phase"] == "failed"
    assert not booth.tryboot.exists()
    assert booth.log.read_text() == ""


def test_other_card_layout_is_refused_before_writing(booth):
    booth.publish("1.1.0", image=card(booth.new_root, layout=[(8, 16), (24, 72), (96, 72), (168, 32)]))
    assert booth.run("install").returncode == 1
    assert "laid out" in booth.state["message"]
    assert booth.slot(3) == bytes(64 * 512)
