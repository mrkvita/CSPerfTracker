"""SuuntoSource: the client's export through the mapper, behind the DaySource interface."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from core.db import Database
from core.refresh import sync_days
from sources.base import DaySource
from sources.suunto import SuuntoSource

ENTRY = {
    "timestamp": "2026-12-20T23:30:00+01:00",
    "entryData": {
        "bedtimeStart": "2026-12-20T23:30:00+01:00",
        "bedtimeEnd": "2026-12-21T07:30:00+01:00",
        "duration": 27000.0,
        "quality": 0.7,
    },
}


class FakeClient:
    def __init__(self, entries: list[Mapping[str, Any]]) -> None:
        self.entries = entries
        self.since_ms: list[int] = []

    def get_sleep_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        self.since_ms.append(since_ms)
        return self.entries


def make_source(client: FakeClient) -> SuuntoSource:
    return SuuntoSource(client)  # type: ignore[arg-type]


def test_is_a_day_source() -> None:
    source: DaySource = make_source(FakeClient([]))
    assert source.fetch_days(None) == ([], [])


def test_everything_is_requested_without_since() -> None:
    client = FakeClient([ENTRY])
    days, workouts = make_source(client).fetch_days(None)
    assert client.since_ms == [0]
    assert [(d.day, d.sleep_quality) for d in days] == [(date(2026, 12, 21), 0.7)]
    assert workouts == []  # workouts come with F9


def test_the_export_is_asked_from_the_start_of_the_previous_day() -> None:
    client = FakeClient([])
    make_source(client).fetch_days(datetime(2026, 12, 10, 10, 0, tzinfo=UTC))  # 11:00 in Prague
    # Dec 9 00:00 Prague = Dec 8 23:00 UTC
    assert client.since_ms == [int(datetime(2026, 12, 8, 23, 0, tzinfo=UTC).timestamp() * 1000)]


def test_days_before_the_since_day_are_dropped() -> None:
    older = sleep_entry("2026-12-08T23:00:00+01:00", "2026-12-09T07:00:00+01:00", 480, 0.5)
    newer = sleep_entry("2026-12-09T23:00:00+01:00", "2026-12-10T07:00:00+01:00", 480, 0.9)
    days, _ = make_source(FakeClient([older, newer])).fetch_days(
        datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    )
    assert [d.day for d in days] == [date(2026, 12, 10)]


class FilteringClient(FakeClient):
    """Like Suunto: returns the entries whose sleep *started* at or after `since`."""

    def get_sleep_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        super().get_sleep_export(since_ms)
        return [
            e
            for e in self.entries
            if datetime.fromisoformat(e["timestamp"]).timestamp() * 1000 >= since_ms
        ]


def sleep_entry(start: str, end: str, minutes: float, quality: float) -> dict[str, Any]:
    return {
        "timestamp": start,
        "entryData": {
            "bedtimeStart": start,
            "bedtimeEnd": end,
            "duration": minutes * 60,
            "isNap": False,
            "quality": quality,
        },
    }


def test_an_afternoon_sleep_does_not_replace_the_night_on_the_window_edge(
    tmp_path: Path,
) -> None:
    night = sleep_entry("2026-12-09T23:00:00+01:00", "2026-12-10T07:00:00+01:00", 450, 0.9)
    afternoon = sleep_entry("2026-12-10T14:00:00+01:00", "2026-12-10T15:00:00+01:00", 60, 0.3)
    source = make_source(FilteringClient([night, afternoon]))
    with Database(tmp_path / "t.sqlite") as db:
        sync_days(db, source, "suunto", "local", datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
        # the next sync's window starts Dec 10 11:00 Prague, after the night began
        sync_days(db, source, "suunto", "local", datetime(2026, 12, 13, 11, 0, tzinfo=UTC))
        stored = db.days.get("local", date(2026, 12, 10))
    assert stored is not None
    assert (stored.sleep_hours, stored.sleep_quality) == (8.0, 0.9)
