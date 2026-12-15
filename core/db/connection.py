"""The one SQLite connection, shared by all repositories."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Connector:
    """Owns the single connection to the SQLite file.

    The connection is opened once, here in `__init__`. Repositories only receive this object and
    can only use the connection through `transaction()`, so they can't open another one.
    Streamlit runs sessions in several threads, so the connection is shared across threads
    (`check_same_thread=False`) and every transaction holds a lock.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._in_transaction = False

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Use the connection exclusively; commit on success, roll back on error.

        Nested calls join the outer transaction: only the outermost one commits or rolls back,
        so a facade can group several repository calls into one atomic operation.
        """
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Database is closed")
            if self._in_transaction:
                yield self._conn
                return
            self._in_transaction = True
            try:
                with self._conn:  # commit on success, roll back on error
                    yield self._conn
            finally:
                self._in_transaction = False

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
