from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import uuid
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine.atomicio import fsync_dir, jpeg_is_intact, write_json_atomic
from engine.config import DATA_DIR
from engine.paths import (
    r2_named_event_folder,
    r2_named_session_target,
    r2_named_strip_stem,
)

logger = logging.getLogger(__name__)

DB_PATH = DATA_DIR / "piccie.db"
EVENTS_DIR = DATA_DIR / "events"
DISK_LOW_MB = int(os.environ.get("PICCIE_DISK_LOW_MB", "500"))
DELETED_PREFIX = ".deleted-"


def disk_free_mb() -> int:
    usage = shutil.disk_usage(DATA_DIR)
    return usage.free // (1024 * 1024)


def disk_low() -> bool:
    return disk_free_mb() < DISK_LOW_MB


def data_degraded() -> bool:
    """True if /data is missing/read-only and the appliance fell back to a
    volatile tmpfs (set by data-fallback.service). Photos won't persist."""
    if (DATA_DIR / ".DEGRADED").exists():
        return True
    if str(DATA_DIR) == "/data":
        # Must be its own partition. A plain directory (no mount) means writes
        # land on the root fs — a tmpfs overlay after lockdown, wiped at power-off.
        if not os.path.ismount("/data"):
            return True
        # Mounted but not writable (remounted read-only after an ext4 error).
        if not os.access("/data", os.W_OK):
            return True
    return False


@dataclass
class Event:
    id: str
    name: str
    line1: str
    line2: str
    date: str
    ends_at: str
    template_id: str
    photo_count: int
    date_separator: str = "/"
    share_url: str | None = None
    share_token: str | None = None
    r2_folder: str = ""

    def strip_line1(self) -> str:
        return self.line1 or self.name

    def launch_until(self) -> datetime:
        try:
            ends_at = datetime.fromisoformat(self.ends_at)
        except ValueError:  # garbled by a failing card; the event must stay visible to be fixed
            return datetime.max
        try:
            return ends_at + timedelta(hours=24)
        except OverflowError:  # 31/12/9999, typed to mean "never"
            return ends_at

    def is_concluded(self, now: datetime | None = None) -> bool:
        deadline = self.launch_until()
        if deadline.tzinfo is None:
            current = (now or datetime.now().astimezone()).replace(tzinfo=None)
        else:
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            current = current.astimezone(deadline.tzinfo)
        return current >= deadline


@dataclass
class Session:
    id: str
    event_id: str
    created_at: str
    r2_strip_url: str | None
    local_path: str
    upload_status: str
    upload_error: str | None = None
    upload_attempts: int = 0
    upload_updated_at: str | None = None
    finalized_at: str | None = None
    strip_number: int = 0


class Storage:
    def __init__(self, db_path: Path = DB_PATH, events_dir: Path = EVENTS_DIR) -> None:
        self.db_path = db_path
        self.events_dir = events_dir
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.events_dir.mkdir(parents=True, exist_ok=True)
        self.event_list_repaired = self._is_damaged()
        if self.event_list_repaired:
            self._replace_damaged_db()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        # One garbled word on a failing card must not stop every read; the damage check misses it.
        conn.text_factory = lambda raw: raw.decode(errors="replace")
        # Power-loss safety on a yank-to-shutdown appliance: WAL + full fsync.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA wal_autocheckpoint=256")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _is_damaged(self) -> bool:
        try:
            with closing(self._connect()) as conn:
                # Not quick_check: that misses an index that no longer matches its table.
                return conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        except sqlite3.OperationalError as exc:
            # An unreadable card sector is damage; locked, full or read-only is not.
            if exc.sqlite_errorcode != sqlite3.SQLITE_IOERR_CORRUPTFS:
                raise
            return True
        except (sqlite3.DatabaseError, UnicodeDecodeError):  # the error text can be garbage too
            return True

    def _replace_damaged_db(self) -> None:
        """Keep the damaged file for a later rescue; go on with the rows it still gives up."""
        kept = f"{self.db_path}.damaged-{uuid.uuid4().hex[:8]}"
        # The newest rows can still be in -wal, so it must keep the same name as its database.
        for suffix in ("-wal", "-shm", ""):
            if os.path.exists(f"{self.db_path}{suffix}"):
                os.replace(f"{self.db_path}{suffix}", f"{kept}{suffix}")
        logger.error("Event list damaged; kept as %s and rebuilt from its readable rows", kept)
        self._init_db()
        # shortcut: power lost during this copy leaves an empty list and the kept file; build
        # the new database under another name first if that ever happens.
        with self._connect() as conn:
            for table in ("events", "sessions", "r2_deletions"):
                known = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                # A damaged page ends a scan. Go on behind it one row number at a time: a page holds
                # about 20 rows. Then read once from the end, for rows behind a long gap.
                for order, tries in (("ASC", 200), ("DESC", 1)):
                    last_row = failures = 0
                    while failures < tries:
                        try:
                            with closing(sqlite3.connect(kept)) as old:
                                old.row_factory = sqlite3.Row
                                old.text_factory = lambda raw: raw.decode(errors="replace")
                                for row in old.execute(
                                    f"SELECT rowid AS _row, * FROM {table} WHERE rowid > ? ORDER BY rowid {order}",
                                    (last_row,),
                                ):
                                    # A page with older content can jump back; without max() this never ends.
                                    last_row, failures = max(last_row, row["_row"]), 0
                                    if any("\0" in str(value) for value in row):
                                        continue  # half-erased: one broken date hides every event
                                    names = [name for name in row.keys() if name in known]
                                    conn.execute(
                                        f"INSERT OR IGNORE INTO {table} ({', '.join(names)}) "
                                        f"VALUES ({', '.join('?' * len(names))})",
                                        [row[name] for name in names],
                                    )
                            break
                        except (sqlite3.DatabaseError, UnicodeDecodeError) as exc:
                            if not failures:
                                logger.warning("Damaged event list: %s unreadable after row %d: %s", table, last_row, exc)
                            last_row += 1
                            failures += 1
            # Nothing can show or clear a strip whose event is gone; the sweep keeps its photos.
            conn.execute("DELETE FROM sessions WHERE event_id NOT IN (SELECT id FROM events)")

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    date TEXT NOT NULL,
                    ends_at TEXT NOT NULL DEFAULT '',
                    date_separator TEXT NOT NULL DEFAULT '/',
                    template_id TEXT NOT NULL,
                    photo_count INTEGER NOT NULL DEFAULT 0,
                    share_url TEXT,
                    share_token TEXT,
                    r2_folder TEXT NOT NULL DEFAULT '',
                    next_strip_number INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    r2_strip_url TEXT,
                    local_path TEXT NOT NULL,
                    upload_status TEXT NOT NULL DEFAULT 'pending',
                    finalized_at TEXT,
                    strip_number INTEGER,
                    FOREIGN KEY (event_id) REFERENCES events(id)
                );
                CREATE TABLE IF NOT EXISTS r2_deletions (
                    basename TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_events(conn)
            self._migrate_sessions(conn)

    def _migrate_events(self, conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
        if "line1" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN line1 TEXT NOT NULL DEFAULT ''")
        if "line2" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN line2 TEXT NOT NULL DEFAULT ''")
        if "date_separator" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN date_separator TEXT NOT NULL DEFAULT '/'")
        if "ends_at" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN ends_at TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE events SET ends_at = date || 'T23:59:00' WHERE ends_at = ''")
        if "share_url" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN share_url TEXT")
        if "share_token" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN share_token TEXT")
        if "r2_folder" not in cols:
            conn.execute("ALTER TABLE events ADD COLUMN r2_folder TEXT NOT NULL DEFAULT ''")
        if "next_strip_number" not in cols:
            conn.execute(
                "ALTER TABLE events ADD COLUMN next_strip_number INTEGER NOT NULL DEFAULT 1"
            )
        for row in conn.execute(
            "SELECT id, name, date FROM events WHERE r2_folder = ''"
        ).fetchall():
            conn.execute(
                "UPDATE events SET r2_folder = ? WHERE id = ?",
                (self._r2_folder(row["id"], row["name"], row["date"]), row["id"]),
            )
        # The abandoned scheduled-email prototype briefly stored host addresses.
        # Sharing no longer needs them, so remove any retained personal data.
        if "host_email" in cols:
            conn.execute("UPDATE events SET host_email = ''")

    def _migrate_sessions(self, conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        if "upload_error" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN upload_error TEXT")
        if "upload_attempts" not in cols:
            conn.execute(
                "ALTER TABLE sessions ADD COLUMN upload_attempts INTEGER NOT NULL DEFAULT 0"
            )
        if "upload_updated_at" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN upload_updated_at TEXT")
        if "finalized_at" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN finalized_at TEXT")
        if "strip_number" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN strip_number INTEGER")
        event_ids = [row[0] for row in conn.execute("SELECT id FROM events")]
        for event_id in event_ids:
            used_numbers = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT strip_number FROM sessions
                    WHERE event_id = ? AND strip_number IS NOT NULL AND strip_number > 0
                    """,
                    (event_id,),
                )
            }
            next_number = 1
            rows = conn.execute(
                """
                SELECT id FROM sessions
                WHERE event_id = ? AND (strip_number IS NULL OR strip_number <= 0)
                ORDER BY created_at, rowid
                """,
                (event_id,),
            ).fetchall()
            for row in rows:
                while next_number in used_numbers:
                    next_number += 1
                conn.execute(
                    "UPDATE sessions SET strip_number = ? WHERE id = ?",
                    (next_number, row["id"]),
                )
                used_numbers.add(next_number)
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS sessions_event_strip_number
            ON sessions(event_id, strip_number)
            """
        )
        conn.execute(
            """
            UPDATE events
            SET next_strip_number = MAX(
                next_strip_number,
                COALESCE(
                    (SELECT MAX(strip_number) + 1 FROM sessions
                     WHERE sessions.event_id = events.id),
                    1
                )
            )
            """
        )
        conn.execute(
            """
            UPDATE sessions
            SET upload_status = 'failed',
                upload_error = COALESCE(upload_error, 'Cloud delivery was not configured.')
            WHERE upload_status = 'skipped'
            """
        )

    def list_events(self) -> list[Event]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY date DESC, created_at DESC"
            ).fetchall()
        return [self._row_to_event(row) for row in rows]

    def get_event(self, event_id: str) -> Event | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return self._row_to_event(row) if row else None

    def create_event(
        self,
        name: str,
        date: str,
        template_id: str,
        *,
        line1: str = "",
        line2: str = "",
        ends_at: str | None = None,
        date_separator: str = "/",
    ) -> Event:
        event_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()
        ends_at = ends_at or f"{date}T23:59:00"
        event_dir = self.events_dir / event_id
        event_dir.mkdir(parents=True, exist_ok=True)
        r2_folder = self._r2_folder(event_id, name, date)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO events (id, name, line1, line2, date, ends_at, date_separator, template_id, photo_count, r2_folder, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (event_id, name, line1, line2, date, ends_at, date_separator, template_id, r2_folder, created_at),
            )
        return Event(
            id=event_id,
            name=name,
            line1=line1,
            line2=line2,
            date=date,
            ends_at=ends_at,
            date_separator=date_separator,
            template_id=template_id,
            photo_count=0,
            r2_folder=r2_folder,
        )

    @staticmethod
    def _r2_folder(event_id: str, name: str, date: str) -> str:
        # The same event typed in again on a new card must not overwrite the old card's photos.
        return f"{r2_named_event_folder(name, date)}-{event_id[:8]}"

    def create_session(self, event_id: str) -> Session:
        session_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()
        session_dir = self.events_dir / event_id / "sessions" / session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            row = conn.execute(
                """
                UPDATE events
                SET next_strip_number = next_strip_number + 1
                WHERE id = ?
                RETURNING next_strip_number - 1
                """,
                (event_id,),
            ).fetchone()
            if not row:
                shutil.rmtree(session_dir, ignore_errors=True)
                raise ValueError("Event not found")
            strip_number = int(row[0])
            conn.execute(
                """
                INSERT INTO sessions
                    (id, event_id, created_at, local_path, upload_status, strip_number)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (session_id, event_id, created_at, str(session_dir), strip_number),
            )
        return Session(
            id=session_id,
            event_id=event_id,
            created_at=created_at,
            r2_strip_url=None,
            local_path=str(session_dir),
            upload_status="pending",
            strip_number=strip_number,
        )

    def get_session(self, session_id: str) -> Session | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return self._row_to_session(row) if row else None

    def list_event_sessions(self, event_id: str) -> list[Session]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE event_id = ? ORDER BY created_at DESC, rowid DESC",
                (event_id,),
            ).fetchall()
        return [self._row_to_session(row) for row in rows]

    def update_session_upload(
        self,
        session_id: str,
        status: str,
        r2_strip_url: str | None = None,
        *,
        error: str | None = None,
        increment_attempt: bool = False,
    ) -> None:
        updated_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            if r2_strip_url:
                conn.execute(
                    """
                    UPDATE sessions
                    SET upload_status = ?, r2_strip_url = ?, upload_error = ?,
                        upload_updated_at = ?,
                        upload_attempts = upload_attempts + ?
                    WHERE id = ?
                    """,
                    (
                        status,
                        r2_strip_url,
                        error,
                        updated_at,
                        int(increment_attempt),
                        session_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE sessions
                    SET upload_status = ?, upload_error = ?, upload_updated_at = ?,
                        upload_attempts = upload_attempts + ?
                    WHERE id = ?
                    """,
                    (status, error, updated_at, int(increment_attempt), session_id),
                )

    def upload_summary(self) -> dict:
        with self._connect() as conn:
            counts = {
                row["upload_status"]: row["count"]
                for row in conn.execute(
                    """
                    SELECT upload_status, COUNT(*) AS count
                    FROM sessions
                    -- Without a finished strip there is nothing to upload.
                    WHERE finalized_at IS NOT NULL OR upload_status = 'corrupt'
                    GROUP BY upload_status
                    """
                )
            }
        pending = sum(counts.get(status, 0) for status in ("pending", "uploading"))
        return {
            "pending": pending,
            "failed": counts.get("failed", 0) + counts.get("corrupt", 0),
        }

    def update_event(
        self,
        event_id: str,
        name: str,
        date: str,
        *,
        line1: str = "",
        line2: str = "",
        ends_at: str | None = None,
        date_separator: str = "/",
        template_id: str | None = None,
    ) -> Event | None:
        event = self.get_event(event_id)
        if not event:
            return None
        resolved_template_id = template_id or event.template_id
        resolved_ends_at = ends_at or event.ends_at
        r2_folder = event.r2_folder
        if event.photo_count == 0 and not event.share_url:
            r2_folder = self._r2_folder(event_id, name, date)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE events
                SET name = ?, line1 = ?, line2 = ?, date = ?, ends_at = ?,
                    date_separator = ?, template_id = ?, r2_folder = ?
                WHERE id = ?
                """,
                (
                    name,
                    line1,
                    line2,
                    date,
                    resolved_ends_at,
                    date_separator,
                    resolved_template_id,
                    r2_folder,
                    event_id,
                ),
            )
        return Event(
            id=event_id,
            name=name,
            line1=line1,
            line2=line2,
            date=date,
            ends_at=resolved_ends_at,
            date_separator=date_separator,
            template_id=resolved_template_id,
            photo_count=event.photo_count,
            share_url=event.share_url,
            share_token=event.share_token,
            r2_folder=r2_folder,
        )

    def set_event_share(
        self,
        event_id: str,
        share_url: str | None,
        share_token: str | None,
        *obsolete: str,
    ) -> Event | None:
        """Save the link and queue the cloud files it replaces, both or neither."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET share_url = ?, share_token = ? WHERE id = ?",
                (share_url, share_token, event_id),
            )
            self._record_r2_deletions(conn, obsolete)
        event = self.get_event(event_id)
        if not event:
            return None
        return event

    def clear_event_photos(self, event_id: str) -> tuple[bool, list[str]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, r2_folder, share_token FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if not row:
                return False, []
            session_rows = conn.execute(
                """
                SELECT sessions.id, sessions.event_id, sessions.local_path,
                       sessions.strip_number, events.name, events.r2_folder
                FROM sessions JOIN events ON events.id = sessions.event_id
                WHERE sessions.event_id = ?
                """,
                (event_id,),
            ).fetchall()
            # Tombstone each cleared strip, never the whole sessions/ prefix:
            # strips guests take after the clear must survive a deletion that is
            # still waiting for Wi-Fi.
            targets = [self._r2_target_for_session_row(row) for row in session_rows]
            targets.append(f"event-archive:{event_id}")
            targets.append(f"named-event-archive:{event_id}:{row['r2_folder']}")
            if row["share_token"]:
                targets.append(
                    f"event-share:{event_id}:{row['share_token']}"
                )
            self._record_r2_deletions(conn, targets)
            conn.execute(
                "UPDATE events SET share_url = NULL, share_token = NULL WHERE id = ?", (event_id,)
            )
            # Saved before the photos go: after a power cut the cloud copies are still deleted.
            conn.commit()
            doomed = self._mark_deleted(self.events_dir / event_id / "sessions")
            conn.execute("DELETE FROM sessions WHERE event_id = ?", (event_id,))
            conn.execute("UPDATE events SET photo_count = 0 WHERE id = ?", (event_id,))
        shutil.rmtree(doomed, ignore_errors=True)
        (self.events_dir / event_id / "download-all.zip").unlink(missing_ok=True)
        return True, targets

    def delete_session(self, session_id: str) -> tuple[bool, list[str]]:
        """Permanently remove one session while keeping local and R2 state aligned."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT sessions.id, sessions.event_id, sessions.local_path,
                       sessions.finalized_at, sessions.strip_number,
                       events.name, events.r2_folder, events.share_token
                FROM sessions
                JOIN events ON events.id = sessions.event_id
                WHERE sessions.id = ?
                """,
                (session_id,),
            ).fetchone()
            if not row:
                return False, []

            event_id = row["event_id"]
            targets = [self._r2_target_for_session_row(row)]
            # Even without a live link: Disable or a failed publish can leave the ZIP behind.
            targets.append(f"event-archive:{event_id}")
            targets.append(f"named-event-archive:{event_id}:{row['r2_folder']}")
            if row["share_token"]:
                targets.append(f"event-share:{event_id}:{row['share_token']}")
            self._record_r2_deletions(conn, targets)
            conn.execute(
                "UPDATE events SET share_url = NULL, share_token = NULL WHERE id = ?", (event_id,)
            )
            conn.commit()  # before the photos go, as in clear_event_photos
            doomed = self._mark_deleted(Path(row["local_path"]))
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            if row["finalized_at"]:
                conn.execute(
                    "UPDATE events SET photo_count = MAX(photo_count - 1, 0) WHERE id = ?", (event_id,)
                )

        shutil.rmtree(doomed, ignore_errors=True)
        (self.events_dir / event_id / "download-all.zip").unlink(missing_ok=True)
        return True, targets

    def delete_event(self, event_id: str) -> tuple[bool, list[str]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, r2_folder FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            if not row:
                return False, []
            # These two folders hold every strip of the event.
            targets = [f"event:{event_id}", f"named-event:{event_id}:{row['r2_folder']}"]
            self._record_r2_deletions(conn, targets)
            conn.execute("DELETE FROM sessions WHERE event_id = ?", (event_id,))
            conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            doomed = self._mark_deleted(self.events_dir / event_id)
        shutil.rmtree(doomed, ignore_errors=True)
        return True, targets

    def _mark_deleted(self, folder: Path) -> Path:
        """Rename a folder before its rows go, so a power cut cannot bring the photos back."""
        doomed = self.events_dir / f"{DELETED_PREFIX}{uuid.uuid4().hex}"
        if folder.exists():
            os.replace(folder, doomed)
            fsync_dir(self.events_dir)
        return doomed

    def _r2_target_for_session_row(self, row: sqlite3.Row) -> str:
        return self._read_meta(row["local_path"]).get("r2_target") or r2_named_session_target(
            row["event_id"],
            row["id"],
            row["r2_folder"],
            r2_named_strip_stem(row["name"], row["strip_number"]),
        )

    def queue_r2_deletion(self, target: str) -> None:
        with self._connect() as conn:
            self._record_r2_deletions(conn, [target])

    @staticmethod
    def _record_r2_deletions(conn: sqlite3.Connection, targets: Iterable[str]) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        conn.executemany(
            "INSERT OR IGNORE INTO r2_deletions (basename, created_at) VALUES (?, ?)",
            ((target, created_at) for target in targets),
        )

    def pending_r2_deletions(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT basename FROM r2_deletions ORDER BY created_at").fetchall()
        return [row["basename"] for row in rows]

    def r2_deletion_pending(self, target: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM r2_deletions WHERE basename = ?", (target,)
            ).fetchone()
        return row is not None

    def complete_r2_deletion(self, target: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM r2_deletions WHERE basename = ?", (target,))

    def mark_session_finalized(self, session_id: str) -> None:
        """Atomically count a composed strip exactly once."""
        finalized_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT event_id FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not row:
                return
            updated = conn.execute(
                """
                UPDATE sessions SET finalized_at = ?
                WHERE id = ? AND finalized_at IS NULL
                """,
                (finalized_at, session_id),
            )
            if updated.rowcount:
                conn.execute(
                    "UPDATE events SET photo_count = photo_count + 1 WHERE id = ?",
                    (row["event_id"],),
                )

    def reconcile_finalized_sessions(self) -> int:
        """Repair finalization interrupted after the atomic strip write."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, local_path, finalized_at FROM sessions"
            ).fetchall()
        completed = {
            row["id"]
            for row in rows
            if jpeg_is_intact(Path(row["local_path"]) / "strip.jpg")
        }
        incomplete = [
            row["id"]
            for row in rows
            if row["finalized_at"] is not None and row["id"] not in completed
        ]
        with self._connect() as conn:
            conn.executemany(
                "UPDATE sessions SET finalized_at = NULL WHERE id = ?",
                ((session_id,) for session_id in incomplete),
            )
            conn.executemany(
                """
                UPDATE sessions
                SET finalized_at = COALESCE(finalized_at, ?)
                WHERE id = ?
                """,
                (
                    (datetime.now(timezone.utc).isoformat(), session_id)
                    for session_id in completed
                ),
            )
            conn.execute("UPDATE events SET photo_count = 0")
            conn.execute(
                """
                UPDATE events
                SET photo_count = (
                    SELECT COUNT(*) FROM sessions
                    WHERE sessions.event_id = events.id
                      AND sessions.finalized_at IS NOT NULL
                )
                """
            )
        return len(completed)

    def template_event_count(self, template_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM events WHERE template_id = ?", (template_id,)
            ).fetchone()
        return int(row[0])

    def session_meta_path(self, session: Session) -> Path:
        return Path(session.local_path) / "meta.json"

    def write_session_meta(self, session: Session, meta: dict) -> None:
        write_json_atomic(self.session_meta_path(session), meta)

    def merge_session_meta(self, session: Session, patch: dict) -> dict:
        meta = self.get_session_meta(session)
        meta.update(patch)
        self.write_session_meta(session, meta)
        return meta

    def get_session_meta(self, session: Session) -> dict:
        return self._read_meta(session.local_path)

    @staticmethod
    def _read_meta(session_dir: str) -> dict:
        try:
            return json.loads((Path(session_dir) / "meta.json").read_text())
        except (OSError, ValueError):  # missing, or damaged by the card
            return {}

    def list_sessions_needing_upload(
        self, *, now: datetime | None = None
    ) -> list[Session]:
        current = now or datetime.now(timezone.utc)
        sessions: list[Session] = []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM sessions
                WHERE upload_status IN ('pending', 'failed', 'uploading')
                ORDER BY
                    CASE upload_status
                        WHEN 'pending' THEN 0
                        WHEN 'uploading' THEN 1
                        ELSE 2
                    END,
                    created_at DESC
                """
            ).fetchall()
        for row in rows:
            session = self._row_to_session(row)
            if session.upload_status == "failed" and session.upload_updated_at:
                try:
                    updated = datetime.fromisoformat(session.upload_updated_at)
                    if updated.tzinfo is None:
                        updated = updated.replace(tzinfo=timezone.utc)
                    delay = timedelta(
                        seconds=30 * (2 ** min(max(session.upload_attempts - 1, 0), 5))
                    )
                    if current < updated + delay:
                        continue
                except ValueError:
                    pass
            session_dir = Path(session.local_path)
            strip = session_dir / "strip.jpg"
            # Legacy jobs publish only the strip. New named-layout jobs validate
            # their source photos in UploadQueue before any R2 object is exposed.
            if not strip.exists():
                continue
            if not jpeg_is_intact(strip):
                logger.warning("session %s output corrupt; marking terminal", session.id)
                self.update_session_upload(
                    session.id,
                    "corrupt",
                    error="The composed strip is missing or corrupt.",
                )
                continue
            sessions.append(session)
        return sessions

    def get_session_target(self, session_id: str) -> str | None:
        """Where the session lives in R2, or None once it or its event is deleted."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT sessions.id, sessions.event_id, sessions.local_path,
                       sessions.strip_number, events.name, events.r2_folder
                FROM sessions JOIN events ON events.id = sessions.event_id
                WHERE sessions.id = ?
                """,
                (session_id,),
            ).fetchone()
        return self._r2_target_for_session_row(row) if row else None

    def sweep_orphan_dirs(self) -> int:
        """Quarantine directories missing a DB row; never destroy guest photos.

        Their rows can be lost with a damaged database. An interrupted delete is
        recognised by its folder name and finished here.
        """
        if not self.events_dir.exists():
            return 0
        with self._connect() as conn:
            event_ids = {row[0] for row in conn.execute("SELECT id FROM events")}
            session_ids = {row[0] for row in conn.execute("SELECT id FROM sessions")}
        quarantined = 0
        recovery_dir = self.events_dir.parent / "recovered-orphans"

        def quarantine(path: Path) -> None:
            nonlocal quarantined
            recovery_dir.mkdir(parents=True, exist_ok=True)
            target = recovery_dir / path.name
            if target.exists():
                target = recovery_dir / f"{path.name}-{uuid.uuid4().hex[:8]}"
            os.replace(path, target)
            quarantined += 1

        for event_dir in self.events_dir.iterdir():
            if not event_dir.is_dir():
                continue
            if event_dir.name.startswith(DELETED_PREFIX):
                shutil.rmtree(event_dir, ignore_errors=True)
                continue
            if event_dir.name not in event_ids:
                quarantine(event_dir)
                continue
            # Nothing is being shared at boot: a ZIP here was cut off by a power loss.
            for archive in event_dir.glob("download-all.zip*"):
                archive.unlink()
            sessions_dir = event_dir / "sessions"
            if not sessions_dir.exists():
                continue
            for session_dir in sessions_dir.iterdir():
                if session_dir.is_dir() and session_dir.name not in session_ids:
                    quarantine(session_dir)
        if quarantined:
            logger.warning(
                "Quarantined %s unindexed photo director(ies) in %s",
                quarantined,
                recovery_dir,
            )
        return quarantined

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> Event:
        return Event(**{field.name: row[field.name] for field in fields(Event)})

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> Session:
        return Session(**{field.name: row[field.name] for field in fields(Session)})
