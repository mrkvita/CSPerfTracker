"""Suunto's sleep export (their JSON) -> our `DayRecord`s.

Responses are untrusted: bad entries are skipped.

What the real export looks like (checked against my own account, see CLAUDE.md "Suunto"):
- each sleep is emitted many times (up to ~95 copies) and a session can come back with the same
  `bedtimeStart` and a later `bedtimeEnd` while it grows: one entry per start, the latest end wins;
- `isNap` is true / false / missing (the oldest entries): only `true` is skipped;
- some days have a second, shorter sleep Suunto didn't flag as a nap: the longest one per day wins;
- a sleep ending on day D belongs to day D (D in local time).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import DayRecord

_LOCAL = ZoneInfo(LOCAL_TIMEZONE)
_MAX_SLEEP = timedelta(hours=24)  # anything longer is not a night's sleep: treated as bad data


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
        sleep_hr_avg=_round(_number(data.get("hrAvg"))),
        hrv_avg=_round(_number(data.get("avgHrv"))),
        sleep_quality=_unit_interval(data.get("quality")),
        source="suunto",
    )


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


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _unit_interval(value: object) -> float | None:
    """A number between 0 and 1 (Suunto's `quality`), else None."""
    number = _number(value)
    return None if number is None or not 0 <= number <= 1 else round(number, 3)


def _minutes(seconds: object) -> float | None:
    value = _number(seconds)
    return None if value is None or value < 0 else round(value / 60, 1)
