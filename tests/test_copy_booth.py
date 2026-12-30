import os
import subprocess
import sys
from pathlib import Path

import pytest

from engine.storage import Storage

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "copy-booth.sh"


@pytest.fixture
def copy_booth(tmp_path):
    """Runs the script with an ssh that executes its commands here, on a folder per booth."""
    ssh = tmp_path / "bin" / "ssh"
    ssh.parent.mkdir()
    ssh.write_text(
        f"""#!/bin/bash
host="${{@: -2:1}}"
remote="${{@: -1}}"
remote="${{remote//\\/data/{tmp_path}/${{host#pi@}}}}"
remote="${{remote//\\/opt\\/piccie\\/venv\\/bin\\/python/{sys.executable}}}"
remote="${{remote//sudo -n/echo RESTART}}"
# The booth has GNU tar; a Mac's tar does not know this option.
tar --version | grep -q GNU || remote="${{remote// --ignore-failed-read/}}"
exec bash -c "$remote"
"""
    )
    ssh.chmod(0o755)

    def run(action, booth, file=tmp_path / "booth.tar.gz"):
        return subprocess.run(
            ["bash", str(SCRIPT), action, booth, str(file)],
            env={**os.environ, "PATH": f"{ssh.parent}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def _booth(root: Path) -> Storage:
    root.mkdir()
    return Storage(root / "piccie.db", root / "events")


def test_events_and_settings_move_to_a_new_card(tmp_path, copy_booth):
    old = _booth(tmp_path / "old")
    event = old.create_event("Party", "2026-12-29", "classic")
    session = old.create_session(event.id)
    (Path(session.local_path) / "strip.jpg").write_bytes(b"strip")
    (tmp_path / "old" / "config.json").write_text('{"admin_pin_hash": "old", "performance_mode": "performance"}')
    set_aside = Path("recovered-orphans", "lost", "strip.jpg")
    (tmp_path / "old" / set_aside).parent.mkdir(parents=True)
    (tmp_path / "old" / set_aside).write_bytes(b"lost strip")
    (tmp_path / "old" / "piccie.db.damaged-1a2b3c4d").write_bytes(b"old list")
    _booth(tmp_path / "new")
    (tmp_path / "new" / "config.json").write_text("new settings")
    (tmp_path / "new" / ".copy-cut-off").mkdir()  # an earlier restore lost its power
    for card, name in (("old", "mine"), ("new", "made-later")):
        (tmp_path / card / "templates" / name).mkdir(parents=True)

    saved = copy_booth("save", "old")
    assert saved.returncode == 0, saved.stderr
    assert (tmp_path / "booth.tar.gz").stat().st_mode & 0o077 == 0
    restored = copy_booth("restore", "new")

    assert restored.returncode == 0, restored.stderr
    assert "RESTART" in restored.stdout
    new = tmp_path / "new"
    moved = Storage(new / "piccie.db", new / "events")
    assert [item.name for item in moved.list_events()] == ["Party"]
    assert [item.id for item in moved.list_event_sessions(event.id)] == [session.id]
    assert (new / Path(session.local_path).relative_to(tmp_path / "old") / "strip.jpg").read_bytes() == b"strip"
    # The performance profile stays behind in the old card's boot files.
    assert (new / "config.json").read_text() == '{"admin_pin_hash": "old", "performance_mode": "standard"}'
    assert (new / set_aside).read_bytes() == b"lost strip"
    assert (new / "piccie.db.damaged-1a2b3c4d").exists()
    assert {path.name for path in (new / "templates").iterdir()} == {"mine", "made-later"}
    assert not list(new.glob(".copy-*")) and not list((tmp_path / "old").glob(".copy-*"))


def test_restore_never_replaces_events_or_uses_a_broken_file(tmp_path, copy_booth):
    _booth(tmp_path / "old").create_event("Party", "2026-12-29", "classic")
    busy = _booth(tmp_path / "busy")
    busy.create_event("Wedding", "2026-12-30", "classic")
    assert copy_booth("save", "old").returncode == 0
    assert copy_booth("save", "old").returncode == 2  # an earlier copy is never overwritten

    refused = copy_booth("restore", "busy")
    assert refused.returncode != 0
    assert "already has events" in refused.stderr
    assert [item.name for item in busy.list_events()] == ["Wedding"]

    fresh = _booth(tmp_path / "fresh")
    cut = tmp_path / "cut.tar.gz"
    cut.write_bytes((tmp_path / "booth.tar.gz").read_bytes()[:300])
    assert copy_booth("restore", "fresh", cut).returncode != 0
    assert fresh.list_events() == []


def test_a_damaged_event_list_still_moves(tmp_path, copy_booth):
    old = _booth(tmp_path / "old")
    session = old.create_session(old.create_event("Party", "2026-12-29", "classic").id)
    (Path(session.local_path) / "strip.jpg").write_bytes(b"strip")
    for suffix in ("-wal", "-shm"):
        (tmp_path / "old" / f"piccie.db{suffix}").unlink(missing_ok=True)
    (tmp_path / "old" / "piccie.db").write_bytes(b"garbage" * 2000)
    _booth(tmp_path / "new")

    assert "damaged" in copy_booth("save", "old").stderr
    assert copy_booth("restore", "new").returncode == 0

    new = tmp_path / "new"
    assert Storage(new / "piccie.db", new / "events").event_list_repaired
    assert [path.read_bytes() for path in new.rglob("strip.jpg")] == [b"strip"]
