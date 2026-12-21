"""SQLite owns configuration revisions and bounded event history."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import WorkbenchError
from .auth import principal
from .audit import AuditChain
from .models import Profile

EVENT_LIMIT = 10_000


class Store:
    def __init__(self, path: Path | str, initial: Profile):
        self._lock = threading.RLock()
        self._process_lock = None
        if str(path) != ":memory:":
            import fcntl
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._process_lock = open(path.with_suffix(".lock"), "a+b")
            try:
                fcntl.flock(self._process_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                self._process_lock.close()
                raise RuntimeError("Only one Workbench process may own this state directory") from exc
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA busy_timeout=3000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS profile (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                revision INTEGER NOT NULL,
                document TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                time TEXT NOT NULL,
                kind TEXT NOT NULL,
                document TEXT NOT NULL
            );
        """)
        self.db.execute("INSERT OR IGNORE INTO profile VALUES(1,1,?)",
                        (initial.model_dump_json(),))
        try:
            self.audit = AuditChain(self.db,path)
            self.profile()  # Corrupt/incompatible persisted configuration fails closed.
        except BaseException:
            self.close()
            raise

    def profile(self) -> tuple[int, Profile]:
        with self._lock:
            revision, raw = self.db.execute(
                "SELECT revision,document FROM profile WHERE singleton=1").fetchone()
            return revision, Profile.model_validate_json(raw)

    def save_profile(self, profile: Profile, expected_revision: int) -> int:
        raw = profile.model_dump_json()
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                cursor = self.db.execute(
                    "UPDATE profile SET revision=revision+1,document=? WHERE singleton=1 AND revision=?",
                    (raw, expected_revision),
                )
                if cursor.rowcount != 1:
                    raise WorkbenchError("revision_conflict", "Reload the profile before saving", 409)
                revision = expected_revision + 1
                self._append("profile.saved", {"revision": revision})
                self.db.execute("COMMIT")
                return revision
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def _append(self, kind: str, document: dict[str, Any]) -> dict:
        actor = principal.get()
        document = {**document, "actor": {"user": actor.username, "role": actor.role}}
        raw = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(raw.encode()) > 32768:
            raw = json.dumps({"truncated": True, "reason": "event exceeds 32 KiB", "actor":document["actor"]})
        timestamp = datetime.now(timezone.utc).isoformat()
        cursor = self.db.execute("INSERT INTO events(time,kind,document) VALUES(?,?,?)",
                                 (timestamp, kind, raw))
        event_id = cursor.lastrowid
        digest=self.audit.append(event_id,timestamp,kind,raw,EVENT_LIMIT)
        return {"id": event_id, "time": timestamp, "kind": kind, "data": json.loads(raw)}

    def event(self, kind: str, document: dict[str, Any]) -> dict:
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                event=self._append(kind, document)
                self.db.execute("COMMIT")
                return event
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def events(self, after: int = 0, limit: int = 200) -> list[dict]:
        if after < 0 or not 1 <= limit <= 1000:
            raise ValueError("Invalid event cursor or limit")
        with self._lock:
            rows = self.db.execute(
                "SELECT id,time,kind,document FROM events WHERE id>? ORDER BY id LIMIT ?",
                (after, limit),
            ).fetchall()
        return [{"id": i, "time": t, "kind": k, "data": json.loads(d)} for i,t,k,d in rows]

    def recent(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT id,time,kind,document FROM events ORDER BY id DESC LIMIT ?",
                (min(max(limit, 1), 1000),),
            ).fetchall()
        return [{"id": i, "time": t, "kind": k, "data": json.loads(d)} for i,t,k,d in reversed(rows)]

    def close(self) -> None:
        self.db.close()
        if self._process_lock:
            self._process_lock.close()
