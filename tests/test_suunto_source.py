"""SuuntoSource: the client's export through the mapper, behind the DaySource interface."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from core.db import Database
from core.models import WorkoutRecord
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
    def __init__(
        self,
        entries: list[Mapping[str, Any]],
        activity: list[Mapping[str, Any]] | None = None,
        workouts: list[Mapping[str, Any]] | None = None,
    ) -> None:
        self.entries = entries
        self.activity = activity or []
        self.workouts = workouts or []
        self.since_ms: list[int] = []
        self.activity_since_ms: list[int] = []
        self.workouts_since_ms: list[int] = []

    def get_sleep_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        self.since_ms.append(since_ms)
        return self.entries

    def get_activity_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        self.activity_since_ms.append(since_ms)
        return self.activity

    def get_workouts(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        self.workouts_since_ms.append(since_ms)
        return self.workouts


TODAY = date(2026, 12, 22)


def make_source(client: FakeClient) -> SuuntoSource:
    return SuuntoSource(client, today=lambda: TODAY)  # type: ignore[arg-type]


def test_is_a_day_source() -> None:
    source: DaySource = make_source(FakeClient([]))
    assert source.fetch_days(None) == ([], [])


def test_everything_is_requested_without_since() -> None:
    client = FakeClient([ENTRY])
    days, workouts = make_source(client).fetch_days(None)
    assert client.since_ms == [0]
    assert [(d.day, d.sleep_quality) for d in days] == [(date(2026, 12, 21), 0.7)]
    assert workouts == []
    assert client.activity_since_ms == client.workouts_since_ms == [0]


def test_the_export_is_asked_from_the_start_of_the_previous_day() -> None:
    client = FakeClient([])
    make_source(client).fetch_days(datetime(2026, 12, 10, 10, 0, tzinfo=UTC))  # 11:00 in Prague
    # Dec 9 00:00 Prague = Dec 8 23:00 UTC
    expected = int(datetime(2026, 12, 8, 23, 0, tzinfo=UTC).timestamp() * 1000)
    assert client.since_ms == client.activity_since_ms == client.workouts_since_ms == [expected]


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


def step_bucket(timestamp: str, steps: int) -> dict[str, Any]:
    return {"timestamp": timestamp, "entryData": {"hr": 1.2, "stepCount": steps}}


def test_steps_are_added_to_the_sleep_of_their_day_and_today_is_left_out() -> None:
    client = FakeClient(
        [ENTRY],
        activity=[
            step_bucket("2026-12-21T08:00:00+01:00", 3000),
            step_bucket("2026-12-21T18:00:00+01:00", 4000),
            step_bucket("2026-12-22T08:00:00+01:00", 200),  # today: not over yet
        ],
    )
    days, _ = make_source(client).fetch_days(None)
    assert [(d.day, d.steps, d.sleep_quality) for d in days] == [(date(2026, 12, 21), 7000, 0.7)]


def test_a_day_with_steps_but_no_sleep_is_still_returned() -> None:
    client = FakeClient([ENTRY], activity=[step_bucket("2026-12-19T08:00:00+01:00", 900)])
    days, _ = make_source(client).fetch_days(None)
    assert [(d.day, d.steps, d.bedtime) for d in days] == [
        (date(2026, 12, 19), 900, None),
        (date(2026, 12, 21), None, days[1].bedtime),
    ]


def workout_item(activity: int, start: datetime, seconds: float) -> dict[str, Any]:
    return {
        "activityId": activity,
        "startTime": int(start.timestamp() * 1000),
        "totalTime": seconds,
        "workoutKey": f"{activity}-{start.isoformat()}",
    }


def test_all_workouts_come_with_the_days_and_the_uncounted_ones_are_remembered() -> None:
    client = FakeClient(
        [],
        workouts=[
            workout_item(23, datetime(2026, 12, 20, 17, 0, tzinfo=UTC), 3000.0),
            workout_item(4, datetime(2026, 12, 20, 18, 0, tzinfo=UTC), 3000.0),
        ],
    )
    source = make_source(client)
    _, workouts = source.fetch_days(None)
    assert [(w.day, w.type, w.minutes, w.activity) for w in workouts] == [
        (date(2026, 12, 20), "strength", 50, "GYM"),
        (date(2026, 12, 20), "other", 50, "OTHER_1"),
    ]
    assert dict(source.uncounted_workouts) == {"Other 1": 1}


def test_workouts_before_the_since_day_are_dropped() -> None:
    client = FakeClient(
        [],
        workouts=[
            workout_item(1, datetime(2026, 12, 9, 17, 0, tzinfo=UTC), 1800.0),
            workout_item(1, datetime(2026, 12, 10, 17, 0, tzinfo=UTC), 1800.0),
        ],
    )
    _, workouts = make_source(client).fetch_days(datetime(2026, 12, 10, 10, 0, tzinfo=UTC))
    assert [w.day for w in workouts] == [date(2026, 12, 10)]


def test_a_sync_stores_sleep_steps_and_workouts_and_suunto_wins_over_manual(
    tmp_path: Path,
) -> None:
    client = FakeClient(
        [ENTRY],
        activity=[step_bucket("2026-12-20T09:00:00+01:00", 1234)],
        workouts=[workout_item(1, datetime(2026, 12, 20, 17, 0, tzinfo=UTC), 2700.0)],
    )
    day = date(2026, 12, 20)
    with Database(tmp_path / "t.sqlite") as db:
        db.workouts.save_manual("local", day, [WorkoutRecord(day, "endurance", 10, "manual")])
        result = sync_days(
            db, make_source(client), "suunto", "local", datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
        )
        stored = db.days.get("local", day)
    assert (result.days, result.workouts) == (2, 1)
    assert stored is not None
    assert (stored.steps, stored.endurance_min, stored.source) == (1234, 45, "suunto")
