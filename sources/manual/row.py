"""`DayRow`: one row of the Health table, as the user sees and edits it."""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import DayRecord

LOCAL_TZ = ZoneInfo(LOCAL_TIMEZONE)

SLEEP_FIELDS = ("bedtime", "wake_time")
WORKOUT_FIELDS = ("endurance_min", "strength_min")


@dataclass(frozen=True)
class DayRow:
    """The editable values of one day; times are plain local clock times."""

    day: date
    bedtime: time | None = None  # fall asleep
    wake_time: time | None = None
    coffee: bool | None = None
    mood: int | None = None
    warmup_min: int | None = None
    endurance_min: int | None = None
    strength_min: int | None = None


_EDITABLE = tuple(f.name for f in fields(DayRow) if f.name != "day")


def _clock(value: datetime | None) -> time | None:
    # to the minute: that is what the table shows, so an untouched cell compares equal
    return (
        None
        if value is None
        else value.astimezone(LOCAL_TZ).time().replace(second=0, microsecond=0)
    )


def row_from_record(record: DayRecord) -> DayRow:
    """The table row for a stored day."""
    return DayRow(
        day=record.day,
        bedtime=_clock(record.bedtime),
        wake_time=_clock(record.wake_time),
        coffee=record.coffee,
        mood=record.mood,
        warmup_min=record.warmup_min,
        endurance_min=record.endurance_min,
        strength_min=record.strength_min,
    )


def changed_fields(before: DayRow, after: DayRow) -> frozenset[str]:
    """Names of the editable fields whose value differs. An empty workout total equals 0."""
    changed = set()
    for name in _EDITABLE:
        old, new = getattr(before, name), getattr(after, name)
        if name in WORKOUT_FIELDS:
            old, new = old or 0, new or 0
        if old != new:
            changed.add(name)
    return frozenset(changed)
