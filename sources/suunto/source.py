"""The adapter: Suunto behind our `DaySource` interface.

`SuuntoSource` drives the client (the adaptee) and hands the export to the mapper, so the rest of
the app only ever sees `DayRecord`s. Workouts are not mapped yet (F9), so that list is empty.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import DayRecord, WorkoutRecord
from sources.suunto.client import SuuntoClient
from sources.suunto.mapper import parse_sleep_days

_LOCAL = ZoneInfo(LOCAL_TIMEZONE)


class SuuntoSource:
    """Implements `DaySource` for my own Suunto account."""

    def __init__(self, client: SuuntoClient) -> None:
        self._client = client

    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        """Complete sleep days from the day of `since` onwards (None = everything), oldest first.

        Suunto filters on the sleep's *start*, and a night ending on day D starts on D or the day
        before. So the export is asked from the start of the previous day and the days before
        `since`'s day are dropped: every returned day has all of its sleeps, and the longest one
        is really the longest (a short afternoon sleep never stands in for a cut-off night).
        """
        if since is None:
            return parse_sleep_days(self._client.get_sleep_export(0)), []
        first_day = since.astimezone(_LOCAL).date()
        request_from = datetime.combine(first_day - timedelta(days=1), time.min, tzinfo=_LOCAL)
        entries = self._client.get_sleep_export(max(0, int(request_from.timestamp() * 1000)))
        return [d for d in parse_sleep_days(entries) if d.day >= first_day], []
