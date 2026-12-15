"""Facade for daily records: the operations the app needs, on top of the generic repository.

Implements the merge rule from CLAUDE.md: per field, a manual value wins over Suunto, and Suunto
fills gaps. The facade stores which fields were set by hand (`manual_fields`), so a later sync
can never overwrite them. There is deliberately no plain "upsert a whole day" operation: the two
write paths are `save_manual` (the form) and `merge_synced` (Suunto).

`sleep_hours` is never taken from a caller: every write recomputes it from the stored bedtime and
wake_time, so it can't disagree with the times (e.g. manual times next to Suunto's duration).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, fields, replace
from datetime import date, datetime

from core.db.repository import Repository, TableSpec
from core.models import DayRecord

# Fields the user can enter by hand. Only these are tracked in `manual_fields`.
MANUAL_FIELDS: frozenset[str] = frozenset(
    {
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
        "endurance_min",
        "strength_min",
    }
)
# Everything a sync may fill: all DayRecord fields except the key, the source label and the
# derived sleep_hours (see `_with_sleep_hours`).
_SYNCABLE_FIELDS: tuple[str, ...] = tuple(
    f.name for f in fields(DayRecord) if f.name not in ("day", "source", "sleep_hours")
)


@dataclass
class StoredDay:
    """Storage-internal row shape: a day plus which of its fields were entered by hand."""

    record: DayRecord
    manual_fields: frozenset[str]


def _with_sleep_hours(record: DayRecord) -> DayRecord:
    """`record` with sleep_hours derived from bedtime -> wake_time (None if not computable)."""
    hours: float | None = None
    if record.bedtime is not None and record.wake_time is not None:
        seconds = (record.wake_time - record.bedtime).total_seconds()
        if seconds > 0:  # a non-positive span (bad data) leaves sleep_hours unset
            hours = seconds / 3600
    return replace(record, sleep_hours=hours)


def _opt_iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _opt_datetime(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _to_row(s: StoredDay) -> tuple[object, ...]:
    d = s.record
    return (
        d.day.isoformat(),
        _opt_iso(d.bedtime),
        _opt_iso(d.wake_time),
        None if d.coffee is None else int(d.coffee),
        d.mood,
        d.warmup_min,
        d.endurance_min,
        d.strength_min,
        d.sleep_hours,
        d.deep_sleep_min,
        d.rem_sleep_min,
        d.sleep_hr_avg,
        d.hrv_avg,
        d.recovery,
        d.steps,
        d.source,
        ",".join(sorted(s.manual_fields)),
    )


def _from_row(row: sqlite3.Row) -> StoredDay:
    coffee: int | None = row["coffee"]
    record = DayRecord(
        day=date.fromisoformat(row["day"]),
        bedtime=_opt_datetime(row["bedtime"]),
        wake_time=_opt_datetime(row["wake_time"]),
        coffee=None if coffee is None else bool(coffee),
        mood=row["mood"],
        warmup_min=row["warmup_min"],
        endurance_min=row["endurance_min"],
        strength_min=row["strength_min"],
        sleep_hours=row["sleep_hours"],
        deep_sleep_min=row["deep_sleep_min"],
        rem_sleep_min=row["rem_sleep_min"],
        sleep_hr_avg=row["sleep_hr_avg"],
        hrv_avg=row["hrv_avg"],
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
        "endurance_min",
        "strength_min",
        "sleep_hours",
        "deep_sleep_min",
        "rem_sleep_min",
        "sleep_hr_avg",
        "hrv_avg",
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
    def __init__(self, repository: Repository[StoredDay]) -> None:
        self._repo = repository

    def get(self, user_id: str, day: date) -> DayRecord | None:
        stored = self._repo.get(user_id, day.isoformat())
        return None if stored is None else stored.record

    def list_range(self, user_id: str, start: date, end: date) -> list[DayRecord]:
        """Days from `start` to `end` inclusive, oldest first."""
        rows = self._repo.select(user_id, date_range=(start.isoformat(), end.isoformat()))
        return [row.record for row in rows]

    def manual_fields(self, user_id: str, day: date) -> frozenset[str]:
        """Names of the fields of that day that were entered by hand (for the UI)."""
        stored = self._repo.get(user_id, day.isoformat())
        return frozenset() if stored is None else stored.manual_fields

    def save_manual(self, user_id: str, record: DayRecord, field_names: Iterable[str]) -> None:
        """Save the values the user entered for `field_names`; other fields are left untouched.

        A field saved with a value becomes protected from syncs. A field saved as None is
        cleared and handed back to the sync.
        """
        chosen = frozenset(field_names)
        unknown = chosen - MANUAL_FIELDS
        if unknown:
            raise ValueError(f"Not manually editable: {sorted(unknown)}")
        values = {name: getattr(record, name) for name in chosen}
        with self._repo.transaction():
            stored = self._repo.get(user_id, record.day.isoformat())
            base = DayRecord(day=record.day) if stored is None else stored.record
            previous = frozenset() if stored is None else stored.manual_fields
            manual = (previous - chosen) | {name for name, v in values.items() if v is not None}
            source = "manual" if stored is None or base.source == "manual" else "merged"
            updated = replace(base, source=source, **values)
            if (
                updated.bedtime is not None
                and updated.wake_time is not None
                and updated.wake_time <= updated.bedtime
            ):
                raise ValueError("wake_time must be after bedtime")
            self._repo.upsert_many(user_id, [StoredDay(_with_sleep_hours(updated), manual)])

    def merge_synced(self, user_id: str, records: Iterable[DayRecord]) -> None:
        """Merge days fetched from a source (Suunto): fills gaps, never touches manual fields.

        Only values the source actually has (not None) are written, so a sync can't blank
        out data that is already stored.
        """
        with self._repo.transaction():
            for incoming in records:
                stored = self._repo.get(user_id, incoming.day.isoformat())
                if stored is None:
                    merged = StoredDay(
                        _with_sleep_hours(replace(incoming, source="suunto")), frozenset()
                    )
                else:
                    changes = {
                        name: value
                        for name in _SYNCABLE_FIELDS
                        if name not in stored.manual_fields
                        and (value := getattr(incoming, name)) is not None
                    }
                    source = "merged" if stored.manual_fields else "suunto"
                    record = _with_sleep_hours(replace(stored.record, source=source, **changes))
                    merged = StoredDay(record, stored.manual_fields)
                self._repo.upsert_many(user_id, [merged])
