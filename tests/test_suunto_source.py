"""SuuntoSource: the client's export through the mapper, behind the DaySource interface."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any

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


def test_since_is_sent_as_epoch_milliseconds() -> None:
    client = FakeClient([])
    make_source(client).fetch_days(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    assert client.since_ms == [1_796_126_400_000]
