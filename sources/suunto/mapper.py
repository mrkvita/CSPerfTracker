"""Suunto's exports (their JSON) -> our `DayRecord`s and `WorkoutRecord`s.

Responses are untrusted: bad entries are skipped.

What the real export looks like (checked against my own account, see CLAUDE.md "Suunto"):
- each sleep is emitted many times (up to ~95 copies) and a session can come back with the same
  `bedtimeStart` and a later `bedtimeEnd` while it grows: one entry per start, the latest end wins;
- `isNap` is true / false / missing (the oldest entries): only `true` is skipped;
- some days have a second, shorter sleep Suunto didn't flag as a nap: the longest one per day wins;
- a sleep ending on day D belongs to day D (D in local time);
- heart rates are in beats per second (1.05 = 63 bpm), so they are multiplied by 60;
- `avgHrv` is 0.0 when there was no measurement (the sample count is then 1): not a value.

The activity export is one entry per 10 minutes (`stepCount` in each); a day's steps are their sum.
A workout (`/v1/workouts`) belongs to the local day it started; its minutes are `totalTime` (time
spent moving, pauses excluded).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import DayRecord, WorkoutRecord
from sources.manual.validation import MAX_WORKOUT_MIN
from sources.suunto.activities import activity_name, has_duration_limit, workout_type

_LOCAL = ZoneInfo(LOCAL_TIMEZONE)
_MAX_SLEEP = timedelta(hours=24)  # anything longer is not a night's sleep: treated as bad data
_BPM_PER_HZ = 60  # Suunto sends heart rates as beats per second


def parse_sleep_days(entries: Iterable[Mapping[str, Any]]) -> list[DayRecord]:
    """One `DayRecord` per day with a sleep, oldest first."""
    latest_per_start: dict[datetime, _Sleep] = {}
    for entry in entries:
        sleep = _parse_sleep(entry)
        if sleep is None:
            continue
        known = latest_per_start.get(sleep.start)
        if known is None or sleep.end >= known.end:
            latest_per_start[sleep.start] = sleep

    longest_per_day: dict[date, _Sleep] = {}
    for sleep in latest_per_start.values():
        day = sleep.end.date()
        known = longest_per_day.get(day)
        if known is None or sleep.duration_s > known.duration_s:
            longest_per_day[day] = sleep
    return [_to_record(day, longest_per_day[day]) for day in sorted(longest_per_day)]


class _Sleep:
    """The parts of one export entry we use, already validated."""

    def __init__(
        self,
        start: datetime,
        end: datetime,
        duration_s: float,
        data: Mapping[str, Any],
    ) -> None:
        self.start = start
        self.end = end
        self.duration_s = duration_s
        self.data = data


def _parse_sleep(entry: Mapping[str, Any]) -> _Sleep | None:
    data = entry.get("entryData")
    if not isinstance(data, Mapping) or data.get("isNap") is True:
        return None
    start = _local_time(data.get("bedtimeStart"))
    end = _local_time(data.get("bedtimeEnd"))
    duration = _number(data.get("duration"))
    if start is None or end is None or duration is None or duration <= 0:
        return None
    if not timedelta(0) < end - start <= _MAX_SLEEP:
        return None
    return _Sleep(start, end, duration, data)


def _to_record(day: date, sleep: _Sleep) -> DayRecord:
    data = sleep.data
    return DayRecord(
        day=day,
        bedtime=sleep.start,
        wake_time=sleep.end,
        deep_sleep_min=_minutes(data.get("deepSleepDuration")),
        rem_sleep_min=_minutes(data.get("remSleepDuration")),
        sleep_hr_avg=_bpm(data.get("hrAvg")),
        hrv_avg=_hrv(data.get("avgHrv")),
        sleep_quality=_unit_interval(data.get("quality")),
        source="suunto",
    )


def parse_step_days(
    entries: Iterable[Mapping[str, Any]], before: date | None = None
) -> list[DayRecord]:
    """One `DayRecord` (with `steps` only) per local day in the activity export, oldest first.

    Days from `before` on are left out: a day still going would be stored with too few steps.
    """
    per_bucket: dict[datetime, int] = {}  # a bucket seen twice counts once
    for entry in entries:
        data = entry.get("entryData")
        moment = _local_time(entry.get("timestamp"))
        steps = _number(data.get("stepCount")) if isinstance(data, Mapping) else None
        if moment is None or steps is None or steps < 0:
            continue
        per_bucket[moment] = round(steps)
    per_day: dict[date, int] = {}
    for moment, steps in per_bucket.items():
        if before is None or moment.date() < before:
            per_day[moment.date()] = per_day.get(moment.date(), 0) + steps
    return [DayRecord(day=d, steps=per_day[d], source="suunto") for d in sorted(per_day)]


@dataclass
class WorkoutParse:
    workouts: list[WorkoutRecord] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)  # reason -> how many workouts


def parse_workouts(payload: Iterable[Mapping[str, Any]]) -> WorkoutParse:
    """Our workouts from `/v1/workouts`, oldest first, plus what was left out and why.

    Activities that don't count as endurance or strength (see `activities.py`) are skipped and
    counted by name, as are workouts shorter than a minute or longer than the manual limit (a
    recording left running; hikes and treks are exempt from the limit). Malformed entries are
    dropped without a trace, as in the sleep export.
    """
    result = WorkoutParse()
    seen: set[str] = set()
    for item in payload:
        started = _epoch_ms(item.get("startTime"))
        seconds = _number(item.get("totalTime"))
        activity = item.get("activityId")
        if started is None or seconds is None or isinstance(activity, bool):
            continue
        if not isinstance(activity, int):
            continue
        key = item.get("workoutKey") or item.get("key")
        if isinstance(key, str):
            if key in seen:
                continue
            seen.add(key)
        kind = workout_type(activity)
        if kind is None:
            result.skipped[activity_name(activity)] += 1
            continue
        minutes = round(seconds / 60)
        if minutes < 1:
            result.skipped["shorter than a minute"] += 1
        elif minutes > MAX_WORKOUT_MIN and has_duration_limit(activity):
            result.skipped[f"longer than {MAX_WORKOUT_MIN} minutes"] += 1
        else:
            result.workouts.append(WorkoutRecord(started.date(), kind, minutes, "suunto"))
    result.workouts.sort(key=lambda w: w.day)
    return result


def _epoch_ms(value: object) -> datetime | None:
    """Milliseconds since the epoch -> aware local time; None if not a sane number."""
    number = _number(value)
    if number is None or number <= 0:
        return None
    try:
        return datetime.fromtimestamp(number / 1000, _LOCAL)
    except (OverflowError, OSError, ValueError):
        return None


def _local_time(value: object) -> datetime | None:
    """An ISO-8601 string with an offset -> aware local time; None if missing, naive or invalid."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment.astimezone(_LOCAL) if moment.tzinfo is not None else None


def _number(value: object) -> float | None:
    """A finite number (bool excluded), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _bpm(beats_per_second: object) -> float | None:
    """A heart rate sent as beats per second -> beats per minute (None if missing or <= 0)."""
    value = _number(beats_per_second)
    return None if value is None or value <= 0 else round(value * _BPM_PER_HZ, 1)


def _hrv(value: object) -> float | None:
    """HRV in ms; 0 is Suunto's "no measurement", not a value."""
    number = _number(value)
    return None if number is None or number <= 0 else round(number, 1)


def _unit_interval(value: object) -> float | None:
    """A number between 0 and 1 (Suunto's `quality`), else None."""
    number = _number(value)
    return None if number is None or not 0 <= number <= 1 else round(number, 3)


def _minutes(seconds: object) -> float | None:
    value = _number(seconds)
    return None if value is None or value < 0 else round(value / 60, 1)
