"""Facade for daily records: the operations the app needs, on top of the generic repository.

Implements the merge rule from CLAUDE.md: per field, a value from Suunto wins over a manual one,
and manual values stay wherever Suunto has none. The facade stores which fields were set by hand
(`manual_fields`); a sync that brings a value for such a field replaces it and clears the mark.
There is deliberately no plain "upsert a whole day" operation: the two
write paths are `save_manual` (the form) and `merge_synced` (Suunto).

`sleep_hours` is never taken from a caller: every write recomputes it from the stored bedtime and
wake_time, so it can't disagree with the times (e.g. manual times next to Suunto's duration).

`endurance_min` / `strength_min` are not stored in `days` at all: they are summed from the
`workouts` table whenever a day is read, so they can never disagree with the workouts. Workouts
are written through `WorkoutFacade`; a day that has workouts but no `days` row still shows up.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, date, datetime
from typing import Any

from core.db.facades.workout_facade import COUNTED_TYPES
from core.db.repository import Repository, TableSpec
from core.db.timestamps import date_bounds, from_db, require_aware, to_db
from core.models import MANUAL_DEFAULTS, DayRecord, WorkoutRecord

# Fields the user can enter by hand. Only these are tracked in `manual_fields`.
MANUAL_FIELDS: frozenset[str] = frozenset(
    {
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
    }
)
# Derived on write / read, so never taken from a caller or a source.
_DERIVED_FIELDS = ("sleep_hours", "endurance_min", "strength_min")
# Everything a sync may fill: all DayRecord fields except the key, the source label and the
# derived fields (see `_with_sleep_hours`, `_with_workout_totals`).
_SYNCABLE_FIELDS: tuple[str, ...] = tuple(
    f.name for f in fields(DayRecord) if f.name not in ("day", "source", *_DERIVED_FIELDS)
)


# Suunto has nothing for these (CLAUDE.md: "Coffee, mood and warm-up are manual-only"), so a sync
# never replaces a value of them that was entered by hand.
_MANUAL_ONLY_FIELDS = frozenset({"coffee", "mood", "warmup_min"})


@dataclass
class StoredDay:
    """Storage-internal row shape: a day plus which of its fields were entered by hand."""

    record: DayRecord
    manual_fields: frozenset[str]


def _elapsed_seconds(start: datetime, end: datetime) -> float:
    """Real time from `start` to `end`. In UTC: two datetimes that share one tzinfo (all of ours
    are in Europe/Prague) subtract as wall-clock times, which is an hour off across a DST change.
    """
    return (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()


def _with_sleep_hours(record: DayRecord) -> DayRecord:
    """`record` with sleep_hours derived from bedtime -> wake_time (None if not computable)."""
    hours: float | None = None
    if record.bedtime is not None and record.wake_time is not None:
        seconds = _elapsed_seconds(record.bedtime, record.wake_time)
        if seconds > 0:  # a non-positive span (bad data) leaves sleep_hours unset
            hours = seconds / 3600
    return replace(record, sleep_hours=hours)


def _with_source(record: DayRecord, manual: frozenset[str], default: str) -> DayRecord:
    """`record` labelled by what it actually holds, not by what it held before.

    Manual fields and synced values (any other filled field) -> "merged"; only manual ->
    "manual"; only synced -> "suunto". A row that holds nothing gets `default`.
    """
    has_synced = any(
        getattr(record, name) is not None for name in _SYNCABLE_FIELDS if name not in manual
    )
    if manual and has_synced:
        source = "merged"
    elif manual:
        source = "manual"
    elif has_synced:
        source = "suunto"
    else:
        source = default
    return replace(record, source=source)


def _with_workout_totals(record: DayRecord, workouts: Sequence[WorkoutRecord]) -> DayRecord:
    """`record` with endurance/strength minutes summed from that day's workouts.

    No workouts at all means "nothing logged" (None); otherwise a type without workouts is 0.
    """
    if not workouts:
        return replace(record, endurance_min=None, strength_min=None)
    return replace(
        record,
        endurance_min=sum(w.minutes for w in workouts if w.type == "endurance"),
        strength_min=sum(w.minutes for w in workouts if w.type == "strength"),
    )


def _counted(workouts: Sequence[WorkoutRecord]) -> list[WorkoutRecord]:
    """The workouts that count: stored ones of another type (e.g. an unclassified activity) are
    kept in the database but are neither totalled nor make a day appear.
    """
    return [w for w in workouts if w.type in COUNTED_TYPES]


def _workout_only_day(day: date, workouts: Sequence[WorkoutRecord]) -> DayRecord:
    """A day that has workouts but no `days` row yet."""
    source = "manual" if any(w.source == "manual" for w in workouts) else "suunto"
    return DayRecord(day=day, source=source)


def _opt_to_db(value: datetime | None) -> str | None:
    return None if value is None else to_db(value)


def _opt_from_db(value: str | None) -> datetime | None:
    return None if value is None else from_db(value)


def _require_aware_times(record: DayRecord) -> None:
    """Reject naive bedtime/wake_time up front (they can't be compared with aware ones)."""
    for value in (record.bedtime, record.wake_time):
        if value is not None:
            require_aware(value)


def _to_row(s: StoredDay) -> tuple[object, ...]:
    d = s.record
    return (
        d.day.isoformat(),
        _opt_to_db(d.bedtime),
        _opt_to_db(d.wake_time),
        None if d.coffee is None else int(d.coffee),
        d.mood,
        d.warmup_min,
        d.sleep_hours,
        d.deep_sleep_min,
        d.rem_sleep_min,
        d.sleep_hr_avg,
        d.hrv_avg,
        d.sleep_quality,
        d.recovery,
        d.steps,
        d.source,
        ",".join(sorted(s.manual_fields)),
    )


def _from_row(row: sqlite3.Row) -> StoredDay:
    coffee: int | None = row["coffee"]
    record = DayRecord(
        day=date.fromisoformat(row["day"]),
        bedtime=_opt_from_db(row["bedtime"]),
        wake_time=_opt_from_db(row["wake_time"]),
        coffee=None if coffee is None else bool(coffee),
        mood=row["mood"],
        warmup_min=row["warmup_min"],
        sleep_hours=row["sleep_hours"],
        deep_sleep_min=row["deep_sleep_min"],
        rem_sleep_min=row["rem_sleep_min"],
        sleep_hr_avg=row["sleep_hr_avg"],
        hrv_avg=row["hrv_avg"],
        sleep_quality=row["sleep_quality"],
        recovery=row["recovery"],
        steps=row["steps"],
        source=row["source"],
    )
    manual = frozenset(name for name in row["manual_fields"].split(",") if name)
    return StoredDay(record, manual)


DAY_SPEC = TableSpec[StoredDay](
    table="days",
    columns=(
        "day",
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
        "sleep_hours",
        "deep_sleep_min",
        "rem_sleep_min",
        "sleep_hr_avg",
        "hrv_avg",
        "sleep_quality",
        "recovery",
        "steps",
        "source",
        "manual_fields",
    ),
    key=("day",),
    order_by=("day",),
    range_column="day",
    to_row=_to_row,
    from_row=_from_row,
)


class DayFacade:
    def __init__(
        self, repository: Repository[StoredDay], workouts: Repository[WorkoutRecord]
    ) -> None:
        self._repo = repository
        self._workouts = workouts

    def get(self, user_id: str, day: date) -> DayRecord | None:
        """The day with workout totals filled in, or None if it has neither a row nor workouts."""
        with self._repo.transaction():  # one consistent snapshot of both tables
            stored = self._repo.get(user_id, day.isoformat())
            workouts = _counted(self._workouts.select(user_id, value_range=date_bounds(day, day)))
        if stored is None and not workouts:
            return None
        record = _workout_only_day(day, workouts) if stored is None else stored.record
        return _with_workout_totals(record, workouts)

    def list_range(self, user_id: str, start: date, end: date) -> list[DayRecord]:
        """Days from `start` to `end` inclusive, oldest first, with workout totals filled in."""
        bounds = date_bounds(start, end)
        with self._repo.transaction():  # one consistent snapshot of both tables
            rows = {s.record.day: s.record for s in self._repo.select(user_id, value_range=bounds)}
            workouts = _counted(self._workouts.select(user_id, value_range=bounds))
        by_day: dict[date, list[WorkoutRecord]] = {}
        for workout in workouts:
            by_day.setdefault(workout.day, []).append(workout)
        result: list[DayRecord] = []
        for day in sorted(rows.keys() | by_day.keys()):
            day_workouts = by_day.get(day, [])
            record = rows[day] if day in rows else _workout_only_day(day, day_workouts)
            result.append(_with_workout_totals(record, day_workouts))
        return result

    def manual_fields(self, user_id: str, day: date) -> frozenset[str]:
        """Names of the fields of that day that were entered by hand (for the UI)."""
        stored = self._repo.get(user_id, day.isoformat())
        return frozenset() if stored is None else stored.manual_fields

    def save_manual(self, user_id: str, record: DayRecord, field_names: Iterable[str]) -> None:
        """Save the values the user entered for `field_names`; other fields are left untouched.

        A field saved with a value is marked manual (a later sync that has a value for it
        replaces it). A field saved as None is cleared and handed back to the sync.
        """
        chosen = frozenset(field_names)
        unknown = chosen - MANUAL_FIELDS
        if unknown:
            raise ValueError(f"Not manually editable: {sorted(unknown)}")
        values = {name: getattr(record, name) for name in chosen}
        for value in values.values():
            if isinstance(value, datetime):
                require_aware(value)
        with self._repo.transaction():
            stored = self._repo.get(user_id, record.day.isoformat())
            base = DayRecord(day=record.day) if stored is None else stored.record
            previous = frozenset() if stored is None else stored.manual_fields
            manual = (previous - chosen) | {name for name, v in values.items() if v is not None}
            updated = replace(base, **values)
            if (
                updated.bedtime is not None
                and updated.wake_time is not None
                and _elapsed_seconds(updated.bedtime, updated.wake_time) <= 0
            ):
                raise ValueError("wake_time must be after bedtime")
            labelled = _with_source(_with_sleep_hours(updated), manual, default="manual")
            self._repo.upsert_many(user_id, [StoredDay(labelled, manual)])

    def fill_defaults(self, user_id: str, days: Iterable[date]) -> None:
        """Store the defaults (`MANUAL_DEFAULTS`: coffee No, mood Normal, warm-up 0) for those days
        where the field is empty, as manual values. Fields that already hold a value stay as they
        are; a day without a row gets one. Called for the days a sync brings in.
        """
        with self._repo.transaction():
            for day in days:
                stored = self._repo.get(user_id, day.isoformat())
                base = DayRecord(day=day) if stored is None else stored.record
                previous = frozenset() if stored is None else stored.manual_fields
                missing: dict[str, Any] = {
                    n: v for n, v in MANUAL_DEFAULTS.items() if getattr(base, n) is None
                }
                if not missing:
                    continue
                manual = previous | missing.keys()
                labelled = _with_source(replace(base, **missing), manual, default=base.source)
                self._repo.upsert_many(user_id, [StoredDay(labelled, manual)])

    def merge_synced(self, user_id: str, records: Iterable[DayRecord]) -> None:
        """Merge days fetched from a source (Suunto): its values win over manual ones.

        Every value the source has (not None) is written, also over a manual one, and that field
        is no longer marked manual (it now comes from the source). Fields the source has no value
        for are left alone, so a sync can't blank out data that is already stored. Coffee, mood
        and warm-up entered by hand are the exception: they are manual-only and never replaced.
        """
        with self._repo.transaction():
            for incoming in records:
                _require_aware_times(incoming)
                stored = self._repo.get(user_id, incoming.day.isoformat())
                if stored is None:
                    # (its endurance/strength totals are not stored: derived from workouts)
                    record = _with_source(_with_sleep_hours(incoming), frozenset(), "suunto")
                    merged = StoredDay(record, frozenset())
                else:
                    protected = stored.manual_fields & _MANUAL_ONLY_FIELDS
                    changes = {
                        name: value
                        for name in _SYNCABLE_FIELDS
                        if name not in protected and (value := getattr(incoming, name)) is not None
                    }
                    manual = stored.manual_fields - changes.keys()
                    record = _with_sleep_hours(replace(stored.record, **changes))
                    record = _with_source(record, manual, default="suunto")
                    merged = StoredDay(record, manual)
                self._repo.upsert_many(user_id, [merged])
