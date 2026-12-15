"""Facade for Elo snapshots: one reading of the current FACEIT Elo per refresh."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from core.db.repository import Repository, TableSpec
from core.db.timestamps import from_db, to_db


@dataclass
class EloSnapshot:
    """Storage-internal row shape (not one of the app's record types)."""

    taken_at: datetime
    elo: int


def _to_row(s: EloSnapshot) -> tuple[object, ...]:
    return (to_db(s.taken_at), s.elo)


def _from_row(row: sqlite3.Row) -> EloSnapshot:
    return EloSnapshot(taken_at=from_db(row["taken_at"]), elo=row["elo"])


ELO_SPEC = TableSpec[EloSnapshot](
    table="elo_snapshots",
    columns=("taken_at", "elo"),
    key=("taken_at",),
    order_by=("taken_at",),
    to_row=_to_row,
    from_row=_from_row,
)


class EloFacade:
    def __init__(self, repository: Repository[EloSnapshot]) -> None:
        self._repo = repository

    def add(self, user_id: str, taken_at: datetime, elo: int) -> None:
        """Store one snapshot (the same instant stored twice keeps the later value)."""
        self._repo.upsert_many(user_id, [EloSnapshot(taken_at, elo)])

    def list_all(self, user_id: str) -> list[EloSnapshot]:
        """All snapshots, oldest first."""
        return self._repo.select(user_id)

    def latest(self, user_id: str) -> EloSnapshot | None:
        newest = self._repo.select(user_id, descending=True, limit=1)
        return newest[0] if newest else None
