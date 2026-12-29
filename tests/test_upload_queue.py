import json
import itertools
import queue
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from engine.config import ConfigStore
from engine.storage import Storage
from engine.upload_queue import UploadJob, UploadQueue


def test_delete_requested_during_upload_wins(tmp_path, monkeypatch):
    local = tmp_path / "local.json"
    local.write_text(
        json.dumps(
            {
                "r2": {
                    "account_id": "acct",
                    "access_key": "key",
                    "secret_key": "secret",
                    "bucket": "photos",
                }
            }
        )
    )
    monkeypatch.setattr("engine.config.LOCAL_CONFIG_PATH", local)
    store = ConfigStore(tmp_path / "config.json")
    store.ensure()
    storage = Storage(tmp_path / "piccie.db", tmp_path / "events")
    event = storage.create_event("Wedding", "2026-08-01", "classic")
    session = storage.create_session(event.id)
    target = f"event-session:{event.id}:{session.id}"
    storage.write_session_meta(
        session,
        {
            "session_id": session.id,
            "event_id": event.id,
            "r2_target": target,
        },
    )
    Image.new("RGB", (2, 2)).save(Path(session.local_path) / "strip.jpg")

    class RacingUploader:
        deleted = []

        def upload_session(
            self,
            _session_dir,
            _event_id,
            _session_id,
            *,
            cloud_target=None,
        ):
            assert cloud_target == target
            ok, targets = storage.clear_event_photos(event.id)
            assert ok and targets == [
                target,
                f"event-archive:{event.id}",
                f"named-event-archive:{event.id}:{event.r2_folder}",
            ]
            return "https://photos.example.com/strip"

        def delete_target(self, value):
            self.deleted.append(value)

    uploader = RacingUploader()
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue.storage = storage
    upload_queue.config_store = store
    upload_queue._get_uploader = lambda _config: uploader

    upload_queue._process(UploadJob(session.id, event.id, Path(session.local_path)))

    assert uploader.deleted == [target]
    assert storage.pending_r2_deletions() == [
        f"event-archive:{event.id}",
        f"named-event-archive:{event.id}:{event.r2_folder}",
    ]
    assert storage.get_session(session.id) is None


def test_named_upload_never_publishes_without_all_original_photos(tmp_path, monkeypatch):
    local = tmp_path / "local.json"
    local.write_text(
        json.dumps(
            {
                "r2": {
                    "account_id": "acct",
                    "access_key": "key",
                    "secret_key": "secret",
                    "bucket": "photos",
                }
            }
        )
    )
    monkeypatch.setattr("engine.config.LOCAL_CONFIG_PATH", local)
    store = ConfigStore(tmp_path / "config.json")
    store.ensure()
    storage = Storage(tmp_path / "piccie.db", tmp_path / "events")
    event = storage.create_event("Wedding", "2026-08-01", "classic")
    session = storage.create_session(event.id)
    Image.new("RGB", (2, 2)).save(Path(session.local_path) / "strip.jpg")
    calls = []
    uploader = type(
        "UploaderStub",
        (),
        {"upload_session": lambda self, *args, **kwargs: calls.append((args, kwargs))},
    )()
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue.storage = storage
    upload_queue.config_store = store
    upload_queue._get_uploader = lambda _config: uploader

    upload_queue._process(UploadJob(session.id, event.id, Path(session.local_path)))

    assert calls == []
    failed = storage.get_session(session.id)
    assert failed.upload_status == "corrupt"
    assert "photo-1.jpg" in failed.upload_error


def test_worker_persists_one_failure_without_immediate_retry_storm(tmp_path):
    storage = Storage(tmp_path / "piccie.db", tmp_path / "events")
    event = storage.create_event("Wedding", "2026-08-01", "classic")
    session = storage.create_session(event.id)
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue.storage = storage
    upload_queue._queue = queue.PriorityQueue()
    upload_queue._queue.put(
        (0, 0, UploadJob(session.id, event.id, Path(session.local_path)))
    )
    upload_queue._stop_event = threading.Event()
    upload_queue._inflight_lock = threading.Lock()
    upload_queue._inflight = {session.id}
    upload_queue._inflight_events = {session.id: event.id}
    upload_queue._cloud_lock = threading.Lock()
    upload_queue._cloud_reachable = None
    upload_queue._cloud_error = None
    calls = []

    def fail_once(_job):
        calls.append(True)
        upload_queue._stop_event.set()
        raise RuntimeError("venue network dropped")

    upload_queue._process = fail_once
    upload_queue._worker()
    assert len(calls) == 1
    failed = storage.get_session(session.id)
    assert failed.upload_status == "failed"
    assert failed.upload_attempts == 1
    assert failed.upload_error == "venue network dropped"


def test_current_guest_job_precedes_historical_backlog():
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue._queue = queue.PriorityQueue()
    upload_queue._sequence = itertools.count()
    upload_queue._inflight = set()
    upload_queue._inflight_events = {}
    upload_queue._inflight_lock = threading.Lock()
    old = UploadJob("old", "event", Path("/old"))
    current = UploadJob("current", "event", Path("/current"))

    upload_queue.enqueue(old, block=False, historical=True)
    upload_queue.enqueue(current, block=False)

    assert upload_queue._queue.get_nowait()[2].session_id == "current"


def test_cloud_health_fails_closed_then_recovers(tmp_path, monkeypatch):
    local = tmp_path / "local.json"
    monkeypatch.setattr("engine.config.LOCAL_CONFIG_PATH", local)
    store = ConfigStore(tmp_path / "config.json")
    store.ensure()
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue.config_store = store
    upload_queue._cloud_lock = threading.Lock()
    upload_queue._probe_lock = threading.Lock()
    upload_queue._cloud_reachable = None
    upload_queue._cloud_error = None

    assert upload_queue.check_cloud_health() == (
        False,
        "Cloud photo delivery is not configured.",
    )

    local.write_text(
        json.dumps(
            {
                "r2": {
                    "account_id": "acct",
                    "access_key": "key",
                    "secret_key": "secret",
                    "bucket": "photos",
                }
            }
        )
    )
    monkeypatch.setattr("engine.provisioning._r2_probe", lambda _config: None)

    assert upload_queue.check_cloud_health() == (True, None)
    assert upload_queue.cloud_health == (True, None)


def test_rescan_retries_failed_cloud_health_without_reboot():
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue._cloud_lock = threading.Lock()
    upload_queue._cloud_reachable = False
    upload_queue._cloud_error = "Wi-Fi was not ready"
    calls = []
    answers = iter([False, True])

    def check():
        calls.append(("health", None))
        upload_queue._cloud_reachable = next(answers)
        return upload_queue.cloud_health

    upload_queue.check_cloud_health = check
    upload_queue.resume_pending = lambda: calls.append(("uploads", None))
    upload_queue.retry_pending_deletions = lambda: calls.append(("deletions", None))

    # Exit after the successful retry reaches the normal 30-second cadence.
    def stop_on_normal_cadence(seconds):
        calls.append(("wait", seconds))
        return seconds == 30

    upload_queue._stop_event = type(
        "StopStub", (), {"wait": staticmethod(stop_on_normal_cadence)}
    )()
    upload_queue._rescan_loop()

    # Still offline after the first check: nothing is tried, so no strip backs off.
    assert calls == [
        ("wait", 5),
        ("health", None),
        ("wait", 5),
        ("health", None),
        ("uploads", None),
        ("deletions", None),
        ("wait", 30),
    ]


def test_event_deletions_wait_for_inflight_upload():
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue._inflight_lock = threading.Lock()
    upload_queue._inflight_events = {"session-1": "event-1"}
    conflicts = upload_queue._deletion_conflicts_with_upload

    assert conflicts("event-session:event-1:session-1")
    assert conflicts("named-event-session:event-1:session-1:wedding:strip-1")
    assert conflicts("event-content:event-1")
    assert conflicts("event:event-1")
    assert conflicts("named-event:event-1:wedding")
    assert not conflicts("named-event-session:event-1:session-2:wedding:strip-2")
    assert not conflicts("event:event-2")
    assert not conflicts("named-event:event-2:party")
    # Strip uploads never write these, so a busy event must not keep an old link alive.
    assert not conflicts("event-share:event-1:token")
    assert not conflicts("event-archive:event-1")
    assert not conflicts("named-event-archive:event-1:wedding")


class Uploader:
    """Records what reaches the cloud; `failing` targets cannot be deleted."""

    def __init__(self):
        self.uploaded, self.deleted, self.failing = [], [], set()
        self.while_verifying = lambda: None

    def upload_session(self, _session_dir, _event_id, session_id, *, cloud_target):
        self.uploaded.append(cloud_target)
        return f"https://photos.example.com/{session_id}"

    def verify_guest_download(self, _url, _strip):
        self.while_verifying()

    def delete_target(self, target):
        if target in self.failing:
            raise RuntimeError("venue network dropped")
        self.deleted.append(target)


@pytest.fixture
def booth(tmp_path):
    """Three finished strips and an upload queue whose threads are not running."""
    storage = Storage(tmp_path / "piccie.db", tmp_path / "events")
    event = storage.create_event("Wedding", "2026-08-01", "classic")
    sessions = [storage.create_session(event.id) for _ in range(3)]
    for session in sessions:
        for name in ("strip", "photo-1", "photo-2", "photo-3"):
            Image.new("RGB", (2, 2)).save(Path(session.local_path) / f"{name}.jpg")
        storage.mark_session_finalized(session.id)
    upload_queue = UploadQueue.__new__(UploadQueue)
    upload_queue.storage = storage
    upload_queue.config_store = SimpleNamespace(load=lambda: None)
    upload_queue._queue = queue.PriorityQueue()
    upload_queue._sequence = itertools.count()
    upload_queue._stop_event = threading.Event()
    upload_queue._inflight = set()
    upload_queue._inflight_events = {}
    upload_queue._inflight_lock = threading.Lock()
    upload_queue._deletion_lock = threading.Lock()
    upload_queue._cloud_lock = threading.Lock()
    upload_queue._cloud_reachable = upload_queue._cloud_error = None
    uploader = Uploader()
    upload_queue._get_uploader = lambda _config: uploader
    return upload_queue, uploader, event, sessions


def drain(upload_queue):
    while not upload_queue._queue.empty():
        upload_queue._process(upload_queue._queue.get()[2])


def test_upload_thread_survives_a_failed_database_write(booth, monkeypatch):
    upload_queue, _uploader, _event, sessions = booth
    upload_queue.resume_pending()
    tried = []

    def process(job):
        tried.append(job.session_id)
        if len(tried) == 3:
            upload_queue._stop_event.set()
        raise RuntimeError("venue network dropped")

    def full_card(*_args, **_kwargs):
        raise sqlite3.OperationalError("database or disk is full")

    upload_queue._process = process
    with monkeypatch.context() as card:
        card.setattr(upload_queue.storage, "update_session_upload", full_card)
        upload_queue._worker()

    assert set(tried) == {session.id for session in sessions}
    assert upload_queue.cloud_health == (False, "venue network dropped")
    assert upload_queue.resume_pending() == 3  # nothing is left marked as in flight


@pytest.mark.parametrize("delete", ["clear_event_photos", "delete_event"])
def test_strips_deleted_while_queued_are_never_uploaded(booth, delete):
    upload_queue, uploader, event, _sessions = booth
    assert upload_queue.resume_pending() == 3
    assert getattr(upload_queue.storage, delete)(event.id)[0]

    drain(upload_queue)

    assert uploader.uploaded == []
    assert upload_queue.cloud_health[0] is None  # no false "downloads unavailable"


def test_event_deleted_during_an_upload_is_not_a_cloud_failure(booth):
    upload_queue, uploader, event, _sessions = booth
    upload_queue.resume_pending()

    def files_are_gone():
        upload_queue.storage.delete_event(event.id)
        upload_queue._stop_event.set()
        raise FileNotFoundError("strip.jpg")

    uploader.while_verifying = files_are_gone
    upload_queue._worker()

    assert upload_queue.cloud_health[0] is None
    assert len(upload_queue._inflight_events) == 2  # the strip no longer blocks the deletion


def test_delete_requested_during_the_guest_link_check_wins(booth):
    upload_queue, uploader, event, sessions = booth
    session = sessions[0]
    target = upload_queue.storage.get_session_target(session.id)
    uploader.while_verifying = lambda: upload_queue.storage.delete_session(session.id)

    upload_queue._process(UploadJob(session.id, event.id, Path(session.local_path)))

    assert uploader.uploaded == uploader.deleted == [target]
    assert target not in upload_queue.storage.pending_r2_deletions()


def test_cloud_deletions_stay_queued_until_they_succeed(booth):
    upload_queue, uploader, event, sessions = booth
    storage = upload_queue.storage
    uploading, first, second = (storage.get_session_target(item.id) for item in sessions)
    for session in sessions:
        storage.delete_session(session.id)
    queued = storage.pending_r2_deletions()
    upload_queue._inflight_events = {sessions[0].id: event.id}

    uploader.failing = set(queued)
    assert upload_queue.retry_pending_deletions() == 0
    assert storage.pending_r2_deletions() == queued

    uploader.failing = {first}
    upload_queue.retry_pending_deletions()
    assert storage.pending_r2_deletions() == [uploading, first]
    assert second in uploader.deleted and uploading not in uploader.deleted

    uploader.failing = set()
    upload_queue._inflight_events = {}
    upload_queue.retry_pending_deletions()
    assert storage.pending_r2_deletions() == []
    assert sorted(uploader.deleted) == sorted(queued)


def test_deletion_finished_elsewhere_is_not_repeated(booth):
    upload_queue, uploader, event, sessions = booth
    storage = upload_queue.storage
    archive = f"named-event-archive:{event.id}:{event.r2_folder}"
    storage.delete_session(sessions[0].id)
    delete = uploader.delete_target

    def slow_delete(target):
        storage.complete_r2_deletion(archive)  # a new gallery was published meanwhile
        delete(target)

    uploader.delete_target = slow_delete
    upload_queue.retry_pending_deletions()

    assert uploader.deleted and archive not in uploader.deleted
