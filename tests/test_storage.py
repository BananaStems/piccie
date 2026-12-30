import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image

os.environ["PICCIE_CAMERA"] = "mock"

from engine.storage import Storage


@pytest.fixture
def storage(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    events = tmp_path / "events"
    monkeypatch.setattr("engine.storage.DB_PATH", db)
    monkeypatch.setattr("engine.storage.EVENTS_DIR", events)
    monkeypatch.setattr("engine.storage.DATA_DIR", tmp_path)
    return Storage(db_path=db, events_dir=events)


def test_create_event_and_session(storage):
    event = storage.create_event(
        "Wedding",
        "2026-06-14",
        "classic",
        line1="Sarah & James",
        line2="Forever",
        ends_at="2026-06-14T22:30:00",
        date_separator="/",
    )
    assert event.name == "Wedding"
    assert event.line1 == "Sarah & James"
    assert event.line2 == "Forever"
    assert event.date_separator == "/"
    assert event.ends_at == "2026-06-14T22:30:00"
    assert event.photo_count == 0
    assert event.r2_folder == f"wedding-2026-06-14-{event.id[:8]}"
    session = storage.create_session(event.id)
    assert session.strip_number == 1
    assert Path(session.local_path).exists()
    storage.mark_session_finalized(session.id)
    updated = storage.get_event(event.id)
    assert updated.photo_count == 1


def test_same_event_on_a_new_card_gets_its_own_cloud_folder(storage, tmp_path):
    new_card = Storage(tmp_path / "new" / "test.db", tmp_path / "new" / "events")
    targets = [
        card.get_session_target(
            card.create_session(card.create_event("Wedding", "2026-06-14", "classic").id).id
        )
        for card in (storage, new_card)
    ]

    folders = [target.split(":")[3] for target in targets]
    assert folders[0] != folders[1]
    assert all(folder.startswith("wedding-2026-06-14-") for folder in folders)


def test_events_from_an_older_version_keep_their_cloud_folder(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    storage.mark_session_finalized(session.id)
    with storage._connect() as conn:
        conn.execute("UPDATE events SET r2_folder = 'wedding-2026-06-14'")

    upgraded = Storage(storage.db_path, storage.events_dir)
    upgraded.update_event(event.id, "Renamed", "2026-06-15")

    assert upgraded.get_event(event.id).r2_folder == "wedding-2026-06-14"
    assert upgraded.delete_event(event.id)[1] == [
        f"event:{event.id}",
        f"named-event:{event.id}:wedding-2026-06-14",
    ]


def test_deleted_strip_numbers_are_not_reused(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    first_session = storage.create_session(event.id)
    assert first_session.strip_number == 1
    assert storage.delete_session(first_session.id)[0] is True
    second_session = storage.create_session(event.id)
    assert second_session.strip_number == 2


def test_list_event_sessions(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    first = storage.create_session(event.id)
    second = storage.create_session(event.id)
    assert {session.id for session in storage.list_event_sessions(event.id)} == {first.id, second.id}


def test_update_event(storage):
    event = storage.create_event(
        "Wedding",
        "2026-06-14",
        "classic",
        line1="Sarah & James",
        line2="Forever",
    )
    updated = storage.update_event(
        event.id,
        "Anniversary",
        "2027-01-01",
        line1="Sarah & James",
        line2="Forever",
    )
    assert updated is not None
    assert updated.name == "Anniversary"
    assert updated.line1 == "Sarah & James"
    assert updated.line2 == "Forever"
    assert updated.date == "2027-01-01"
    switched = storage.update_event(
        event.id,
        "Anniversary",
        "2027-01-01",
        line1="Sarah & James",
        line2="Forever",
        template_id="love",
    )
    assert switched.template_id == "love"
    stored = storage.get_event(event.id)
    assert stored.line1 == "Sarah & James"
    assert stored.line2 == "Forever"
    assert stored.date == "2027-01-01"
    assert stored.template_id == "love"
    assert not (storage.events_dir / event.id / "meta.json").exists()


def test_event_strip_line1_falls_back_to_name(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    assert event.strip_line1() == "Wedding"
    assert event.line2 == ""


def test_db_migration_adds_line_columns(storage):
    with storage._connect() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
    assert "line1" in cols
    assert "line2" in cols
    assert "date_separator" in cols
    assert "share_url" in cols
    assert "share_token" in cols
    assert "ends_at" in cols
    assert "r2_folder" in cols
    assert "next_strip_number" in cols


def test_migration_assigns_stable_folder_and_strip_numbers(tmp_path):
    db = tmp_path / "legacy.db"
    events_dir = tmp_path / "events"
    with sqlite3.connect(db) as conn:
        conn.executescript(
            """
            CREATE TABLE events (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, date TEXT NOT NULL,
                template_id TEXT NOT NULL, photo_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY, event_id TEXT NOT NULL, created_at TEXT NOT NULL,
                r2_strip_url TEXT, local_path TEXT NOT NULL,
                upload_status TEXT NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE r2_deletions (
                basename TEXT PRIMARY KEY, created_at TEXT NOT NULL
            );
            INSERT INTO events VALUES (
                'event-1', 'Sarah & James', '2026-06-14', 'classic', 2,
                '2026-01-01T00:00:00+00:00'
            );
            INSERT INTO sessions VALUES (
                'session-1', 'event-1', '2026-01-01T01:00:00+00:00', NULL,
                '/tmp/session-1', 'complete'
            );
            INSERT INTO sessions VALUES (
                'session-2', 'event-1', '2026-01-01T02:00:00+00:00', NULL,
                '/tmp/session-2', 'complete'
            );
            """
        )

    migrated = Storage(db, events_dir)

    assert migrated.get_event("event-1").r2_folder == "sarah-james-2026-06-14-event-1"
    assert migrated.get_session("session-1").strip_number == 1
    assert migrated.get_session("session-2").strip_number == 2
    assert migrated.create_session("event-1").strip_number == 3


def test_event_concludes_24_hours_after_end(storage):
    event = storage.create_event(
        "Wedding", "2026-06-14", "classic", ends_at="2026-06-14T22:00:00"
    )
    from datetime import datetime

    assert event.is_concluded(datetime.fromisoformat("2026-06-15T21:59:00")) is False
    assert event.is_concluded(datetime.fromisoformat("2026-06-15T22:00:00")) is True


def test_event_ending_in_year_9999_never_concludes(storage):
    event = storage.create_event(
        "Permanent booth", "2026-06-14", "classic", ends_at="9999-12-31T23:59"
    )

    assert event.launch_until().year == 9999
    assert event.is_concluded() is False


def test_migration_removes_abandoned_host_email_data(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    with storage._connect() as conn:
        conn.execute("ALTER TABLE events ADD COLUMN host_email TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE events SET host_email = 'host@example.com' WHERE id = ?", (event.id,))
        storage._migrate_events(conn)
        value = conn.execute("SELECT host_email FROM events WHERE id = ?", (event.id,)).fetchone()[0]
    assert value == ""


def test_clear_event_photos(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    session_dir = Path(session.local_path)
    (session_dir / "strip.jpg").write_bytes(b"fake")
    storage.mark_session_finalized(session.id)
    ok, basenames = storage.clear_event_photos(event.id)
    assert ok is True
    assert basenames == [
        f"named-event-session:{event.id}:{session.id}:{event.r2_folder}:wedding-strip-00001",
        f"event-archive:{event.id}",
        f"named-event-archive:{event.id}:{event.r2_folder}",
    ]
    assert storage.get_session(session.id) is None
    assert not session_dir.exists()
    refreshed = storage.get_event(event.id)
    assert refreshed.photo_count == 0


def test_clear_event_photos_collects_r2_targets(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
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
    ok, basenames = storage.clear_event_photos(event.id)
    assert ok is True
    named_archive = f"named-event-archive:{event.id}:{event.r2_folder}"
    assert basenames == [target, f"event-archive:{event.id}", named_archive]
    assert storage.pending_r2_deletions() == [
        target,
        f"event-archive:{event.id}",
        named_archive,
    ]
    storage.complete_r2_deletion(target)
    storage.complete_r2_deletion(f"event-archive:{event.id}")
    storage.complete_r2_deletion(named_archive)
    assert storage.pending_r2_deletions() == []


def test_clear_event_photos_invalidates_existing_event_share(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    token = f"{event.id}.secret"
    storage.set_event_share(event.id, "https://gallery.example/shared", token)
    archive = storage.events_dir / event.id / "download-all.zip"
    archive.write_bytes(b"old archive")

    ok, targets = storage.clear_event_photos(event.id)

    assert ok is True
    assert f"event-share:{event.id}:{token}" in targets
    refreshed = storage.get_event(event.id)
    assert refreshed.share_url is None
    assert refreshed.share_token is None
    assert not archive.exists()


def test_delete_session_removes_only_one_strip_and_invalidates_shared_gallery(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    first = storage.create_session(event.id)
    second = storage.create_session(event.id)
    for session in (first, second):
        (Path(session.local_path) / "strip.jpg").write_bytes(b"fake")
        storage.mark_session_finalized(session.id)
    token = f"{event.id}.secret"
    storage.set_event_share(event.id, "https://gallery.example/shared", token)

    ok, targets = storage.delete_session(first.id)

    assert ok is True
    assert targets == [
        f"named-event-session:{event.id}:{first.id}:{event.r2_folder}:wedding-strip-00001",
        f"event-archive:{event.id}",
        f"named-event-archive:{event.id}:{event.r2_folder}",
        f"event-share:{event.id}:{token}",
    ]
    assert storage.get_session(first.id) is None
    assert not Path(first.local_path).exists()
    assert storage.get_session(second.id) is not None
    assert Path(second.local_path).exists()
    refreshed = storage.get_event(event.id)
    assert refreshed.photo_count == 1
    assert refreshed.share_url is None
    assert refreshed.share_token is None
    assert set(storage.pending_r2_deletions()) == set(targets)
    assert storage.delete_session(first.id) == (False, [])


def test_delete_event_removes_db_and_files(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    event_dir = Path(storage.events_dir) / event.id
    assert event_dir.exists()
    ok, basenames = storage.delete_event(event.id)
    assert ok is True
    # Two folder deletes, not one request or more for every strip.
    assert basenames == [
        f"event:{event.id}",
        f"named-event:{event.id}:{event.r2_folder}",
    ]
    assert storage.get_event(event.id) is None
    assert storage.get_session(session.id) is None
    assert not event_dir.exists()
    ok, basenames = storage.delete_event(event.id)
    assert ok is False
    assert basenames == []


def test_event_share_roundtrip(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    updated = storage.set_event_share(event.id, "https://gallery.example/g/token", "token")
    assert updated.share_url == "https://gallery.example/g/token"
    assert updated.share_token == "token"
    disabled = storage.set_event_share(event.id, None, None, "event-share:old")
    assert disabled.share_url is None
    assert disabled.share_token is None
    assert storage.pending_r2_deletions() == ["event-share:old"]


def test_corrupt_completed_session_is_terminal(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    session_dir = Path(session.local_path)
    (session_dir / "strip.jpg").write_bytes(b"\xff\xd8truncated")

    assert storage.list_sessions_needing_upload() == []
    assert storage.get_session(session.id).upload_status == "corrupt"


def test_valid_strip_resumes_without_source_photos(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    Image.new("RGB", (2, 2)).save(Path(session.local_path) / "strip.jpg")

    assert [item.id for item in storage.list_sessions_needing_upload()] == [session.id]


def test_orphan_photo_tree_is_quarantined_not_deleted(storage):
    orphan = storage.events_dir / "missing-database-event"
    orphan.mkdir()
    photo = orphan / "strip.jpg"
    photo.write_bytes(b"guest photo")

    assert storage.sweep_orphan_dirs() == 1

    recovered = storage.events_dir.parent / "recovered-orphans" / orphan.name
    assert (recovered / "strip.jpg").read_bytes() == b"guest photo"
    assert not orphan.exists()


def test_finalized_strip_reconciliation_repairs_count_exactly_once(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    Image.new("RGB", (2, 2)).save(Path(session.local_path) / "strip.jpg")

    assert storage.reconcile_finalized_sessions() == 1
    assert storage.get_event(event.id).photo_count == 1
    assert storage.get_session(session.id).finalized_at is not None

    storage.reconcile_finalized_sessions()
    storage.mark_session_finalized(session.id)
    assert storage.get_event(event.id).photo_count == 1


def test_failed_upload_uses_persistent_exponential_backoff(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    Image.new("RGB", (2, 2)).save(Path(session.local_path) / "strip.jpg")
    storage.update_session_upload(
        session.id,
        "failed",
        error="offline",
        increment_attempt=True,
    )
    failed = storage.get_session(session.id)
    updated = datetime.fromisoformat(failed.upload_updated_at)

    assert storage.list_sessions_needing_upload(now=updated) == []
    assert [
        item.id
        for item in storage.list_sessions_needing_upload(
            now=updated + timedelta(seconds=31)
        )
    ] == [session.id]


def test_upload_summary_is_database_backed(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    storage.create_session(event.id)  # walked away before the strip: nothing to upload
    storage.mark_session_finalized(storage.create_session(event.id).id)
    failed = storage.create_session(event.id)
    storage.mark_session_finalized(failed.id)
    storage.update_session_upload(
        failed.id,
        "failed",
        error="venue internet unavailable",
        increment_attempt=True,
    )

    assert storage.upload_summary() == {"pending": 1, "failed": 1}
    refreshed = storage.get_session(failed.id)
    assert refreshed.upload_attempts == 1
    assert refreshed.upload_error == "venue internet unavailable"


def test_legacy_skipped_uploads_are_requeued_by_migration(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    with storage._connect() as conn:
        conn.execute(
            "UPDATE sessions SET upload_status = 'skipped' WHERE id = ?",
            (session.id,),
        )
        storage._migrate_sessions(conn)

    migrated = storage.get_session(session.id)
    assert migrated.upload_status == "failed"
    assert "not configured" in migrated.upload_error


def test_clearing_photos_does_not_rename_the_event_folder(storage):
    event = storage.create_event("Party", "2026-11-14", "classic")
    storage.create_session(event.id)
    storage.clear_event_photos(event.id)  # queues deletions under its own folder

    updated = storage.update_event(event.id, "Party", "2026-11-14")

    assert updated.r2_folder == event.r2_folder


@pytest.mark.parametrize("action", ["delete_event", "clear_event_photos", "delete_session"])
def test_deleted_photos_stay_deleted_after_a_power_cut(storage, monkeypatch, action):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    (Path(session.local_path) / "strip.jpg").write_bytes(b"guest photo")

    with monkeypatch.context() as power_cut:
        power_cut.setattr("engine.storage.shutil.rmtree", lambda *_args, **_kwargs: None)
        getattr(storage, action)(session.id if action == "delete_session" else event.id)
    storage.sweep_orphan_dirs()

    assert list(storage.events_dir.parent.rglob("*.jpg")) == []


@pytest.mark.parametrize("action", ["clear_event_photos", "delete_session"])
def test_cloud_copies_still_go_when_power_is_cut_during_a_delete(storage, monkeypatch, action):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    storage.mark_session_finalized(session.id)
    storage.set_event_share(event.id, "https://share.example", "token")
    mark = storage._mark_deleted

    def cut(folder):
        mark(folder)
        raise SystemExit("power cut")

    monkeypatch.setattr(storage, "_mark_deleted", cut)
    with pytest.raises(SystemExit):
        getattr(storage, action)(session.id if action == "delete_session" else event.id)

    restarted = Storage(storage.db_path, storage.events_dir)
    queued = " ".join(restarted.pending_r2_deletions())
    assert session.id in queued and f"event-share:{event.id}:token" in queued
    assert restarted.get_event(event.id).share_url is None
    # The strip is still listed, so the same delete can simply be repeated.
    assert restarted.get_event(event.id).photo_count == 1
    assert restarted.clear_event_photos(event.id)[0]
    assert restarted.get_event(event.id).photo_count == 0


def test_boot_removes_a_gallery_zip_cut_off_by_a_power_loss(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    for name in ("download-all.zip", "download-all.zip.new"):
        (storage.events_dir / event.id / name).write_bytes(b"guest photos")

    storage.sweep_orphan_dirs()

    assert list((storage.events_dir / event.id).iterdir()) == []


def damage_page(db: Path, content: str) -> bytes:
    """Zero the page holding this text, as a failing card can; return the damaged file."""
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    data = bytearray(db.read_bytes())
    start = data.index(content.encode()) // 4096 * 4096
    data[start : start + 4096] = bytes(4096)
    db.write_bytes(data)
    return bytes(data)


def test_damaged_database_page_loses_only_the_rows_on_it(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic", line1="Sam")
    sessions = [storage.create_session(event.id) for _ in range(120)]
    for session in sessions:
        (Path(session.local_path) / "strip.jpg").write_bytes(b"guest photo")
    storage.delete_event(storage.create_event("Old", "2026-01-01", "classic").id)
    deletions = storage.pending_r2_deletions()
    half_erased = storage.create_event("Half erased", "2026-06-14", "classic")
    with storage._connect() as conn:
        conn.execute("UPDATE events SET ends_at = ends_at || char(0) WHERE id = ?", (half_erased.id,))
    # Only the row itself holds the folder path, so this is not an index page.
    damaged = damage_page(storage.db_path, sessions[60].local_path)

    restarted = Storage(storage.db_path, storage.events_dir)

    assert restarted.event_list_repaired is True
    assert [item.line1 for item in restarted.list_events()] == ["Sam"]
    assert restarted.pending_r2_deletions() == deletions
    kept = {item.id for item in restarted.list_event_sessions(event.id)}
    assert sessions[0].id in kept and sessions[-1].id in kept
    assert sessions[60].id not in kept and len(kept) > 100
    assert restarted.create_session(event.id).strip_number == 121
    [backup] = storage.db_path.parent.glob("test.db.damaged-????????")
    assert backup.read_bytes() == damaged
    restarted.sweep_orphan_dirs()
    assert len(list(storage.events_dir.parent.rglob("strip.jpg"))) == 120
    assert Storage(storage.db_path, storage.events_dir).event_list_repaired is False


def test_two_damaged_pages_do_not_lose_the_strips_between_them(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    sessions = [storage.create_session(event.id) for _ in range(200)]
    for number in (20, 180):
        damage_page(storage.db_path, sessions[number].local_path)

    kept = Storage(storage.db_path, storage.events_dir).list_event_sessions(event.id)

    assert len(kept) > 160


def test_strips_behind_a_long_gap_survive_a_damaged_page(storage):
    old = storage.create_event("Old", "2026-01-01", "classic")
    for _ in range(300):
        storage.create_session(old.id)
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    sessions = [storage.create_session(event.id) for _ in range(60)]
    storage.clear_event_photos(old.id)
    damage_page(storage.db_path, sessions[0].local_path)

    kept = Storage(storage.db_path, storage.events_dir).list_event_sessions(event.id)

    assert len(kept) > 30


def test_repair_ends_when_a_page_holds_older_rows(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    sessions = [storage.create_session(event.id) for _ in range(120)]
    damage_page(storage.db_path, sessions[70].local_path)
    data = bytearray(storage.db_path.read_bytes())
    page = lambda number: data.index(sessions[number].local_path.encode()) // 4096 * 4096
    # The page before the unreadable one still holds what an earlier page holds.
    before = max(page(number) for number in range(70) if sessions[number].local_path.encode() in data)
    data[before : before + 4096] = data[page(5) : page(5) + 4096]
    storage.db_path.write_bytes(data)

    kept = Storage(storage.db_path, storage.events_dir).list_event_sessions(event.id)

    assert len(kept) > 60


def test_an_index_that_does_not_match_is_repaired(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    storage.create_session(event.id)
    with sqlite3.connect(storage.db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'sessions_event_strip_number'").fetchone()[0]
    conn.close()
    earlier = storage.db_path.read_bytes()[(root - 1) * 4096 : root * 4096]
    storage.create_session(event.id)
    with sqlite3.connect(storage.db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    data = bytearray(storage.db_path.read_bytes())
    data[(root - 1) * 4096 : root * 4096] = earlier  # one lost write
    storage.db_path.write_bytes(data)

    repaired = Storage(storage.db_path, storage.events_dir)

    assert repaired.event_list_repaired
    assert len(repaired.list_event_sessions(event.id)) == 2


def test_a_garbled_end_date_hides_no_event(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    with storage._connect() as conn:
        conn.execute("UPDATE events SET ends_at = '2026-06-1x'")

    [listed] = storage.list_events()

    assert listed.id == event.id and not listed.is_concluded()
    assert listed.launch_until().isoformat(timespec="minutes")


@pytest.mark.parametrize("lost_page", ["SQLite format 3", "Sam & Alex"])
def test_booth_starts_when_the_event_itself_is_unreadable(storage, lost_page):
    event = storage.create_event("Wedding", "2026-06-14", "classic", line1="Sam & Alex")
    session = storage.create_session(event.id)
    (Path(session.local_path) / "strip.jpg").write_bytes(b"guest photo")
    damaged = damage_page(storage.db_path, lost_page)

    restarted = Storage(storage.db_path, storage.events_dir)
    restarted.sweep_orphan_dirs()

    assert restarted.event_list_repaired is True
    assert restarted.list_events() == []
    assert restarted.get_session(session.id) is None
    [backup] = storage.db_path.parent.glob("test.db.damaged-????????")
    assert backup.read_bytes() == damaged
    assert len(list(storage.events_dir.parent.rglob("strip.jpg"))) == 1
    assert restarted.create_event("Party", "2026-06-15", "classic")


def test_booth_starts_when_the_damage_garbles_the_error_text(storage):
    with sqlite3.connect(storage.db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    name = b"sessions_event_strip_number"
    storage.db_path.write_bytes(storage.db_path.read_bytes().replace(name, b"\xff" * len(name), 1))

    assert Storage(storage.db_path, storage.events_dir).event_list_repaired is True


@pytest.mark.parametrize("garbage", ["00", "ff"])
def test_a_garbled_photo_path_does_not_stop_the_booth(storage, garbage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    storage.create_session(event.id)
    with storage._connect() as conn:
        conn.execute(f"UPDATE sessions SET local_path = CAST(x'{garbage}' AS TEXT)")

    assert storage.reconcile_finalized_sessions() == 0
    assert storage.list_sessions_needing_upload() == []
    assert storage.delete_event(event.id)[0] is True


def test_a_locked_database_is_not_treated_as_damaged(storage, monkeypatch):
    def locked(_self):
        with sqlite3.connect(storage.db_path, timeout=0) as conn:
            conn.execute("BEGIN IMMEDIATE")
            other = sqlite3.connect(storage.db_path, timeout=0)
            other.execute("BEGIN IMMEDIATE")

    monkeypatch.setattr(Storage, "_connect", locked)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        Storage(storage.db_path, storage.events_dir)

    assert list(storage.db_path.parent.glob("*.damaged-*")) == []


def test_unreadable_meta_file_does_not_stop_the_booth(storage):
    event = storage.create_event("Wedding", "2026-06-14", "classic")
    session = storage.create_session(event.id)
    storage.session_meta_path(session).write_bytes(b"\xff\xfe damaged")

    assert storage.get_session_meta(session) == {}
    assert storage.get_session_target(session.id).endswith(":wedding-strip-00001")
