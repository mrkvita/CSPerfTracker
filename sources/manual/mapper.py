"""`DayRow` -> our record shapes.

- `wake_time` is on the row's day; `bedtime` is the latest moment before it with that clock time
  (so 23:30 is the evening before and 00:30 is just after midnight). With no wake-up time, a
  bedtime before noon is on the day itself and a later one is the evening before.
- Workouts are two totals (endurance, strength minutes); each non-zero total becomes one workout.
  A 0 the user just typed is kept as a 0-minute workout when nothing else is left, so "no
  endurance today" outlasts a sync; only empty cells hand the day back to the sync.
- Times are plain local wall-clock times; one that the spring-forward change skips (02:30 on
  2026-03-29) does not exist and is reported by `validation`, not stored shifted.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from core.models import DayRecord, WorkoutRecord
from sources.manual.row import LOCAL_TZ, DayRow

_NOON = time(12, 0)


def exists_locally(value: datetime) -> bool:
    """False for a local clock time that the spring-forward change skips (it is stored shifted)."""
    round_trip = value.astimezone(UTC).astimezone(LOCAL_TZ)
    return round_trip.replace(tzinfo=None) == value.replace(tzinfo=None)


def sleep_times(row: DayRow) -> tuple[datetime | None, datetime | None]:
    """Aware (bedtime, wake_time) for the row.

    Which day the bedtime is on is decided by the clock times as typed (not by instants), so it
    doesn't depend on DST.
    """
    wake = (
        None if row.wake_time is None else datetime.combine(row.day, row.wake_time, tzinfo=LOCAL_TZ)
    )
    if row.bedtime is None:
        return None, wake
    night = row.day if row.bedtime < (row.wake_time or _NOON) else row.day - timedelta(days=1)
    return datetime.combine(night, row.bedtime, tzinfo=LOCAL_TZ), wake


def day_record(row: DayRow) -> DayRecord:
    """The manual part of a `DayRecord` (workout totals are derived from workouts on read)."""
    bedtime, wake = sleep_times(row)
    return DayRecord(
        day=row.day,
        bedtime=bedtime,
        wake_time=wake,
        coffee=row.coffee,
        mood=row.mood,
        warmup_min=row.warmup_min,
    )


def workouts(row: DayRow, changed: frozenset[str] = frozenset()) -> list[WorkoutRecord]:
    """One manual workout per non-zero total.

    If no total is above zero, a total in `changed` that is 0 becomes a 0-minute workout (the
    user said "none": that must not look like an empty day, which a sync would fill). Totals
    that are 0 only because the other type has workouts need no workout of their own.
    """
    totals = (
        ("endurance", row.endurance_min, "endurance_min"),
        ("strength", row.strength_min, "strength_min"),
    )
    result = [
        WorkoutRecord(day=row.day, type=kind, minutes=minutes, source="manual")
        for kind, minutes, _ in totals
        if minutes
    ]
    if not result:
        result = [
            WorkoutRecord(day=row.day, type=kind, minutes=0, source="manual")
            for kind, minutes, field in totals
            if minutes == 0 and field in changed
        ][:1]
    return result
