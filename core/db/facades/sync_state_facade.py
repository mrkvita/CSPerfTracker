"""Facade for per-source sync timestamps (e.g. "Suunto at most once a day")."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from core.db.repository import Repository, TableSpec
from core.db.timestamps import from_db, to_db


@dataclass
class SyncState:
    """Storage-internal row shape (not one of the app's record types)."""

    source: str
    last_synced_at: datetime


def _to_row(s: SyncState) -> tuple[object, ...]:
    return (s.source, to_db(s.last_synced_at))


def _from_row(row: sqlite3.Row) -> SyncState:
    return SyncState(source=row["source"], last_synced_at=from_db(row["last_synced_at"]))


SYNC_STATE_SPEC = TableSpec[SyncState](
    table="sync_state",
    columns=("source", "last_synced_at"),
    key=("source",),
    to_row=_to_row,
    from_row=_from_row,
)


class SyncStateFacade:
    def __init__(self, repository: Repository[SyncState]) -> None:
        self._repo = repository

    def get_last_sync(self, user_id: str, source: str) -> datetime | None:
        state = self._repo.get(user_id, source)
        return None if state is None else state.last_synced_at

    def set_last_sync(self, user_id: str, source: str, when: datetime) -> None:
        self._repo.upsert_many(user_id, [SyncState(source, when)])
