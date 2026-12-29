from io import BytesIO
import json
import sys
import threading
import time
from unittest.mock import MagicMock

import pytest
from PIL import Image

from engine import camera as camera_mod
from engine.camera import (
    PREVIEW_FRAME_TIMEOUT_SECONDS,
    STILL_CAPTURE_TIMEOUT_SECONDS,
    CameraService,
    PicameraBackend,
)


def test_picamera_uses_bounded_capture_waits():
    backend = PicameraBackend.__new__(PicameraBackend)
    backend._preview_size = (640, 480)
    backend._picam = MagicMock()

    def write_jpeg(buf: BytesIO, **_kwargs):
        buf.write(b"jpeg")

    backend._picam.capture_file.side_effect = write_jpeg
    assert backend.capture_still_jpeg() == b"jpeg"
    assert backend._picam.capture_file.call_args.kwargs["wait"] == STILL_CAPTURE_TIMEOUT_SECONDS

    request = MagicMock()
    request.make_image.return_value = Image.new("RGB", (640, 480))
    backend._picam.capture_request.return_value = request
    backend.capture_preview_jpeg()
    assert backend._picam.capture_request.call_args.kwargs["wait"] == PREVIEW_FRAME_TIMEOUT_SECONDS


def test_any_picamera_capture_error_forces_supervisor_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_CAMERA", "mock")
    camera = CameraService()
    camera._mode = "picamera"
    monkeypatch.setattr(
        camera,
        "_capture_still_jpeg",
        lambda _label: (_ for _ in ()).throw(RuntimeError("camera wedged")),
    )
    monkeypatch.setattr(
        camera,
        "_restart_for_camera_failure",
        lambda _reason: (_ for _ in ()).throw(SystemExit("restart requested")),
    )
    try:
        with pytest.raises(SystemExit, match="restart requested"):
            camera.capture_to_file(tmp_path / "photo.jpg")
    finally:
        camera._mode = "mock"
        camera.close()


def test_settings_preview_waits_for_a_new_producer_frame():
    camera = CameraService.__new__(CameraService)
    camera._frame_lock = threading.Lock()
    camera._frame_cond = threading.Condition(camera._frame_lock)
    camera._camera_lock = threading.Lock()
    camera._viewers = 0
    camera._frame_seq = 3
    camera._latest_jpeg = b"old"
    camera._stop_event = threading.Event()
    camera._preview_interval = 1 / 15
    camera._available = True

    producer_started = threading.Event()

    def produce_frame():
        with camera._frame_cond:
            camera._frame_cond.wait_for(lambda: camera._viewers == 1, timeout=1)
            producer_started.set()
            camera._latest_jpeg = b"fresh"
            camera._frame_seq += 1
            camera._frame_cond.notify_all()

    producer = threading.Thread(target=produce_frame)
    producer.start()
    assert camera.capture_preview_frame() == b"fresh"
    producer.join(timeout=1)

    assert producer_started.is_set()
    assert not producer.is_alive()
    assert camera._viewers == 0


@pytest.fixture
def mock_camera(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_CAMERA", "mock")
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    camera = CameraService()
    yield camera
    camera.close()


def _wait_until(condition, timeout=5):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_empty_photo_is_an_error():
    backend = PicameraBackend.__new__(PicameraBackend)
    backend._picam = MagicMock()
    with pytest.raises(RuntimeError, match="empty photo"):
        backend.capture_still_jpeg()


def test_booth_starts_without_its_camera_and_uses_it_once_it_answers(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_CAMERA", "picamera")
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(camera_mod, "CAMERA_OPEN_RETRY_SECONDS", 0)
    monkeypatch.setattr(camera_mod, "CAMERA_RECHECK_SECONDS", 0.01)
    monkeypatch.setattr(
        CameraService,
        "_restart_for_camera_failure",
        lambda _self, reason: pytest.fail(f"engine restarted: {reason}"),
    )
    backend = MagicMock()
    backend.capture_still_jpeg.return_value = b"photo"
    plugged_in = threading.Event()
    tries = []

    def open_backend():
        tries.append(1)
        if not plugged_in.is_set():
            raise RuntimeError("no camera")
        return backend

    monkeypatch.setattr(camera_mod, "PicameraBackend", open_backend)
    camera = CameraService()
    try:
        assert len(tries) >= camera_mod.CAMERA_OPEN_TRIES
        assert camera.available is False
        # A session that was running before the restart may still ask for a photo.
        with pytest.raises(RuntimeError, match="Camera unavailable"):
            camera.capture_to_file(tmp_path / "photo.jpg")

        plugged_in.set()
        _wait_until(lambda: backend.apply_settings.called)
        camera.capture_to_file(tmp_path / "photo.jpg")
        assert (tmp_path / "photo.jpg").read_bytes() == b"photo"
    finally:
        camera.close()


def test_half_opened_camera_is_released_for_the_next_try(monkeypatch):
    picam = MagicMock()
    picam.start.side_effect = RuntimeError("camera busy")
    monkeypatch.setitem(sys.modules, "picamera2", MagicMock(Picamera2=lambda: picam))
    with pytest.raises(RuntimeError, match="camera busy"):
        PicameraBackend()
    picam.close.assert_called_once()


def test_stalled_preview_restarts_the_engine(mock_camera, monkeypatch):
    restarts = []

    def restart(reason):
        restarts.append(reason)
        mock_camera._stop_event.set()

    monkeypatch.setattr(mock_camera, "_restart_for_camera_failure", restart)
    monkeypatch.setattr(
        mock_camera,
        "_capture_preview_jpeg",
        lambda: (_ for _ in ()).throw(RuntimeError("no frame")),
    )
    mock_camera.add_viewer()
    mock_camera._preview_thread.join(timeout=5)

    assert restarts == ["preview stream stalled"]
    assert mock_camera._preview_failures == camera_mod.MAX_PREVIEW_FAILURES


def test_reset_is_not_undone_by_a_pending_save(mock_camera, tmp_path):
    mock_camera.update_settings({"filter_name": "mono"})
    mock_camera.reset_settings()
    mock_camera._save_timer.join(timeout=5)

    assert json.loads((tmp_path / "camera-settings.json").read_text())["filter_name"] == "clean"


def test_new_viewer_never_gets_the_last_groups_frame(mock_camera, monkeypatch):
    frame = [b"first group"]
    monkeypatch.setattr(mock_camera, "_capture_preview_jpeg", lambda: frame[0])
    mock_camera.add_viewer()
    _wait_until(lambda: mock_camera._latest_jpeg == b"first group")
    mock_camera.remove_viewer()
    _wait_until(lambda: mock_camera._latest_jpeg is None)

    frame[0] = b"second group"
    mock_camera.add_viewer()
    assert b"second group" in next(mock_camera.mjpeg_stream(threading.Event()))


def test_preview_wait_includes_the_time_spent_on_the_frame(monkeypatch):
    camera = CameraService.__new__(CameraService)
    camera._frame_lock = threading.Lock()
    camera._frame_cond = threading.Condition(camera._frame_lock)
    camera._camera_lock = threading.Lock()
    camera._capture_pending = threading.Event()
    camera._stop_event = threading.Event()
    camera._viewers = 1
    camera._frame_seq = 0
    camera._preview_interval = 0.066
    camera._available = True
    clock = [0.0]
    sleeps = []

    def capture():
        clock[0] += 0.030
        return b"frame"

    def sleep(seconds):
        sleeps.append(seconds)
        camera._stop_event.set()

    camera._capture_preview_jpeg = capture
    monkeypatch.setattr(camera_mod, "time", MagicMock(monotonic=lambda: clock[0], sleep=sleep))
    camera._preview_loop()

    assert sleeps == [pytest.approx(0.036)]
