"""Bounded navigation hints learned from verified tasks, keyed by a complete view.

Only the caller can establish that a task succeeded. A match suggests a
label from the current screen, never a command or an old click position.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import suppress
from pathlib import Path

MAX_ROUTES = 512
MAX_AGE_S = 30 * 24 * 60 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS nav_routes (
    source BLOB PRIMARY KEY NOT NULL,
    target BLOB,
    confirmations INTEGER NOT NULL,
    saved_at REAL NOT NULL
)
"""


def _source(task: str, app: str, labels: list[str]) -> bytes | None:
    if not isinstance(task, str) or not task.strip() or not isinstance(app, str) or not app.strip():
        return None
    if not isinstance(labels, (list, tuple)) or not 1 <= len(labels) <= 256:
        return None
    if any(not isinstance(label, str) or not label.strip() or len(label) > 128 for label in labels):
        return None
    # Preserve multiplicity and all task qualifiers. Another page with more
    # menu items or a request for another account must not inherit the route.
    parts = ["nav-v1", task.strip(), app.strip(), sorted(label.strip() for label in labels)]
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode("ascii")).digest()


def _target(source: bytes, label: str) -> bytes:
    # Scope even the label digest to this task, application, and source page.
    return hashlib.sha256(source + label.strip().encode("utf-8", "surrogatepass")).digest()


class RouteStore:
    """Optional SQLite cache. None, a closed store, or an unavailable DB yields no hints."""

    def __init__(self, path: Path | None):
        self._db: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        if path is None:
            return
        try:
            path = Path(path)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._db = sqlite3.connect(path, timeout=0.1, check_same_thread=False)
            self._db.execute(_SCHEMA)
        except (OSError, ValueError, sqlite3.Error):
            self.close()

    def __enter__(self) -> RouteStore:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                with suppress(sqlite3.Error):
                    self._db.close()
                self._db = None

    def lookup(self, task: str, app: str, labels: list[str]) -> str | None:
        source = _source(task, app, labels)
        if source is None:
            return None
        with self._lock:
            if self._db is None:
                return None
            try:
                row = self._db.execute(
                    "SELECT target FROM nav_routes WHERE source = ? AND saved_at > ?",
                    (source, time.time() - MAX_AGE_S),
                ).fetchone()
            except sqlite3.Error:
                return None
        if not row or row[0] is None:
            return None
        hits = [label for label in labels if _target(source, label) == row[0]]
        return hits[0] if len(hits) == 1 else None

    def save(self, task: str, app: str, steps: list[tuple[list[str], str]]) -> int:
        """Count distinct, usable sources confirmed by this successful task.

        A NULL target records conflicting choices for an otherwise identical
        view. Replaying either branch as if it were unambiguous is unsafe.
        """
        choices: dict[bytes, bytes | None] = {}
        for labels, selected in steps:
            key = _source(task, app, labels)
            if key is None or not isinstance(selected, str):
                continue
            if sum(label.strip() == selected.strip() for label in labels) != 1:
                continue
            target = _target(key, selected)
            choices[key] = target if choices.get(key, target) == target else None
        if not choices:
            return 0

        with self._lock:
            db = self._db
            if db is None:
                return 0
            now = time.time()
            usable = 0
            try:
                with db:
                    db.execute("DELETE FROM nav_routes WHERE saved_at <= ?", (now - MAX_AGE_S,))
                    for key, choice in list(choices.items())[-MAX_ROUTES:]:
                        previous = db.execute(
                            "SELECT target, confirmations FROM nav_routes WHERE source = ?", (key,)
                        ).fetchone()
                        if previous and previous[0] != choice:
                            choice = None
                        count = previous[1] + 1 if previous else 1
                        db.execute(
                            "INSERT OR REPLACE INTO nav_routes (source, target, confirmations, saved_at) "
                            "VALUES (?,?,?,?)",
                            (key, choice, count, now),
                        )
                        usable += int(choice is not None)
                    db.execute(
                        "DELETE FROM nav_routes WHERE rowid IN ("
                        "SELECT rowid FROM nav_routes ORDER BY saved_at DESC, rowid DESC LIMIT -1 OFFSET ?)",
                        (MAX_ROUTES,),
                    )
            except sqlite3.Error:
                return 0
            return usable
