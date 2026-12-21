"""The adapter: Suunto behind our `DaySource` interface.

`SuuntoSource` drives the client (the adaptee) and hands the export to the mapper, so the rest of
the app only ever sees `DayRecord`s. Workouts are not mapped yet (F9), so that list is empty.
"""

from __future__ import annotations

from datetime import datetime

from core.models import DayRecord, WorkoutRecord
from sources.suunto.client import SuuntoClient
from sources.suunto.mapper import parse_sleep_days


class SuuntoSource:
    """Implements `DaySource` for my own Suunto account."""

    def __init__(self, client: SuuntoClient) -> None:
        self._client = client

    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        """Sleep days from `since` onwards (None = everything), oldest first.

        `since` filters on the sleep's start (Suunto's entry timestamp), so a night that began
        before `since` and ended after it is not returned: callers ask for a little extra.
        """
        since_ms = 0 if since is None else max(0, int(since.timestamp() * 1000))
        entries = self._client.get_sleep_export(since_ms)
        return parse_sleep_days(entries), []
