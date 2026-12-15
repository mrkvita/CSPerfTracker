"""Facade for workouts: the operations the app needs, on top of the generic repository."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import date

from core.db.repository import Repository, TableSpec
from core.models import WorkoutRecord


def _to_row(w: WorkoutRecord) -> tuple[object, ...]:
    return (w.day.isoformat(), w.type, w.minutes, w.source)


def _from_row(row: sqlite3.Row) -> WorkoutRecord:
    return WorkoutRecord(
        day=date.fromisoformat(row["day"]),
        type=row["type"],
        minutes=row["minutes"],
        source=row["source"],
    )


# No natural key: a day can have several workouts, so rows are inserted, never upserted.
WORKOUT_SPEC = TableSpec[WorkoutRecord](
    table="workouts",
    columns=("day", "type", "minutes", "source"),
    order_by=("day", "id"),
    range_column="day",
    to_row=_to_row,
    from_row=_from_row,
)


class WorkoutFacade:
    def __init__(self, repository: Repository[WorkoutRecord]) -> None:
        self._repo = repository

    def replace_for_day(self, user_id: str, day: date, workouts: Iterable[WorkoutRecord]) -> None:
        """Replace all of one day's workouts atomically. The merge rule decides what to pass in."""
        items = list(workouts)
        if any(w.day != day for w in items):
            raise ValueError(f"All workouts must be on {day.isoformat()}")
        with self._repo.transaction():
            self._repo.delete_where(user_id, "day", day.isoformat())
            self._repo.insert_many(user_id, items)

    def list_range(self, user_id: str, start: date, end: date) -> list[WorkoutRecord]:
        """Workouts from `start` to `end` inclusive, oldest first."""
        return self._repo.select(user_id, date_range=(start.isoformat(), end.isoformat()))
