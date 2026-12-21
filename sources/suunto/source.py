"""The adapter: Suunto behind our `DaySource` interface.

`SuuntoSource` drives the client (the adaptee) and hands the exports to the mapper, so the rest of
the app only ever sees `DayRecord`s and `WorkoutRecord`s: sleep (with its extras), steps per day
and workouts. Recovery is not read: the account's `/v1/recovery/export` came back empty.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import DayRecord, WorkoutRecord
from sources.suunto.client import SuuntoClient
from sources.suunto.mapper import parse_sleep_days, parse_step_days, parse_workouts

_LOCAL = ZoneInfo(LOCAL_TIMEZONE)


def _local_today() -> date:
    return datetime.now(_LOCAL).date()


class SuuntoSource:
    """Implements `DaySource` for my own Suunto account."""

    def __init__(self, client: SuuntoClient, today: Callable[[], date] = _local_today) -> None:
        self._client = client
        self._today = today
        # Workouts of the last `fetch_days` that are stored but not counted (activity -> number).
        self.uncounted_workouts: Counter[str] = Counter()

    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        """Complete days from the day of `since` onwards (None = everything), oldest first.

        Suunto filters on the sleep's *start*, and a night ending on day D starts on D or the day
        before. So the exports are asked from the start of the previous day and the days before
        `since`'s day are dropped: every returned day has all of its sleeps, and the longest one
        is really the longest (a short afternoon sleep never stands in for a cut-off night).
        Today is left out of the steps (the day isn't over, the count would be too low).
        """
        if since is None:
            first_day = None
            request_ms = 0
        else:
            first_day = since.astimezone(_LOCAL).date()
            start = datetime.combine(first_day - timedelta(days=1), time.min, tzinfo=_LOCAL)
            request_ms = max(0, int(start.timestamp() * 1000))

        sleeps = parse_sleep_days(self._client.get_sleep_export(request_ms))
        steps = parse_step_days(self._client.get_activity_export(request_ms), before=self._today())
        parsed = parse_workouts(self._client.get_workouts(request_ms))
        self.uncounted_workouts = parsed.not_counted

        days = _combine(sleeps, steps)
        workouts = parsed.workouts
        if first_day is not None:
            days = [d for d in days if d.day >= first_day]
            workouts = [w for w in workouts if w.day >= first_day]
        return days, workouts


def _combine(sleeps: list[DayRecord], steps: list[DayRecord]) -> list[DayRecord]:
    """One record per day: the sleep of that day with its steps added, oldest first."""
    by_day = {d.day: d for d in sleeps}
    for step_day in steps:
        known = by_day.get(step_day.day)
        by_day[step_day.day] = step_day if known is None else replace(known, steps=step_day.steps)
    return [by_day[day] for day in sorted(by_day)]
