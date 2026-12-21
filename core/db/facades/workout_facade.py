"""Facade for workouts: the operations the app needs, on top of the generic repository.

Merge rule from CLAUDE.md, the same as for the other fields: Suunto wins over manual, per workout
type. A sync that brings endurance workouts for a day replaces that day's manual endurance ones
(and a strength sync the strength ones); a type Suunto has nothing for keeps its manual workouts.
So there are two write paths: `save_manual` (the form) and `merge_synced` (Suunto).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from datetime import date

from core.db.repository import Repository, TableSpec
from core.db.timestamps import date_bounds
from core.models import WorkoutRecord

MANUAL = "manual"
# Only these types count (in the day totals, the graphs, the score). Anything else a source reports
# is still stored, as "other", and starts to count the moment its activity is classified as one of
# these (`reclassify`): no new sync needed.
COUNTED_TYPES: tuple[str, ...] = ("endurance", "strength")
OTHER = "other"


def _to_row(w: WorkoutRecord) -> tuple[object, ...]:
    return (w.day.isoformat(), w.type, w.minutes, w.source, w.activity)


def _from_row(row: sqlite3.Row) -> WorkoutRecord:
    return WorkoutRecord(
        day=date.fromisoformat(row["day"]),
        type=row["type"],
        minutes=row["minutes"],
        source=row["source"],
        activity=row["activity"],
    )


# No natural key: a day can have several workouts, so rows are inserted, never upserted.
WORKOUT_SPEC = TableSpec[WorkoutRecord](
    table="workouts",
    columns=("day", "type", "minutes", "source", "activity"),
    order_by=("day", "id"),
    range_column="day",
    to_row=_to_row,
    from_row=_from_row,
)


def _check(day: date, workouts: list[WorkoutRecord], *, manual: bool) -> None:
    if any(w.day != day for w in workouts):
        raise ValueError(f"All workouts must be on {day.isoformat()}")
    if any((w.source == MANUAL) != manual for w in workouts):
        raise ValueError(f"Workouts must {'be' if manual else 'not be'} manual")


class WorkoutFacade:
    def __init__(self, repository: Repository[WorkoutRecord]) -> None:
        self._repo = repository

    def list_range(self, user_id: str, start: date, end: date) -> list[WorkoutRecord]:
        """Workouts from `start` to `end` inclusive, oldest first."""
        return self._repo.select(user_id, value_range=date_bounds(start, end))

    def save_manual(
        self,
        user_id: str,
        day: date,
        workouts: Iterable[WorkoutRecord],
        types: Iterable[str] = COUNTED_TYPES,
    ) -> None:
        """Replace the day's workouts of `types` (Suunto ones too) with the manual ones given.

        Workouts of any other type stay as they are: a form that edited only the strength total
        must not turn Suunto's endurance into a manual value or delete its "other" workouts.
        No manual workouts for a type clears it, which hands it back to the next sync.
        """
        items = list(workouts)
        replaced = set(types)
        _check(day, items, manual=True)
        if any(w.type not in replaced for w in items):
            raise ValueError(f"Workouts must be of the types {sorted(replaced)}")
        with self._repo.transaction():
            existing = self._repo.select(user_id, value_range=date_bounds(day, day))
            kept = [w for w in existing if w.type not in replaced]
            self._repo.delete_where(user_id, "day", day.isoformat())
            self._repo.insert_many(user_id, [*kept, *items])

    def merge_synced(self, user_id: str, day: date, workouts: Iterable[WorkoutRecord]) -> None:
        """Store the synced workouts of the day (all of them, as Suunto reports the whole day).

        They replace the day's earlier synced workouts, and the manual ones of every type they
        contain. Manual workouts of a type Suunto has none of are kept.
        """
        items = list(workouts)
        _check(day, items, manual=False)
        synced_types = {w.type for w in items}
        with self._repo.transaction():
            existing = self._repo.select(user_id, value_range=date_bounds(day, day))
            kept = [w for w in existing if w.source == MANUAL and w.type not in synced_types]
            self._repo.delete_where(user_id, "day", day.isoformat())
            self._repo.insert_many(user_id, [*kept, *items])

    def reclassify(self, user_id: str, classify: Callable[[str], str]) -> int:
        """Set the type of every synced workout from its activity name; returns how many changed.

        `classify` maps an activity name ("RUNNING") to "endurance", "strength" or "other".
        Manual workouts have no activity and are never reclassified. A synced workout that starts
        to count replaces the day's manual workouts of its type, as a sync would (Suunto wins).
        """
        with self._repo.transaction():
            activities = {w.activity for w in self._repo.select(user_id) if w.activity}
            changed = sum(
                self._repo.update_where(user_id, "type", classify(name), "activity", name)
                for name in sorted(activities)
            )
            if changed:
                self._drop_manual_replaced_by_synced(user_id)
            return changed

    def _drop_manual_replaced_by_synced(self, user_id: str) -> None:
        """Remove manual workouts of a counted type on days that also have synced ones of it."""
        by_day: dict[date, list[WorkoutRecord]] = {}
        for workout in self._repo.select(user_id):
            by_day.setdefault(workout.day, []).append(workout)
        for day, workouts in by_day.items():
            synced_types = {w.type for w in workouts if w.source != MANUAL}
            kept = [
                w
                for w in workouts
                if not (w.source == MANUAL and w.type in COUNTED_TYPES and w.type in synced_types)
            ]
            if len(kept) != len(workouts):
                self._repo.delete_where(user_id, "day", day.isoformat())
                self._repo.insert_many(user_id, kept)
