"""Sleep export -> DayRecords: the quirks of the real export (repeats, growing sessions, naps)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sources.suunto.mapper import parse_sleep_days

PRAGUE = ZoneInfo("Europe/Prague")


def sleep(start: str, end: str, duration_min: float, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "bedtimeStart": start,
        "bedtimeEnd": end,
        "duration": duration_min * 60,
        "hrAvg": 52.04,
        "hrMin": 44.0,
        "deepSleepDuration": 90 * 60.0,
        "lightSleepDuration": 240 * 60.0,
        "remSleepDuration": 100 * 60.0,
        "avgHrv": 61.26,
        "quality": 0.7849,
    }
    data.update(extra)
    return {"timestamp": start, "entryData": data}


NIGHT = sleep("2026-12-20T23:30:00.000+01:00", "2026-12-21T07:30:00.000+01:00", 450)


def test_maps_a_night_to_the_day_it_ends() -> None:
    [day] = parse_sleep_days([NIGHT])
    assert day.day == date(2026, 12, 21)
    assert day.bedtime == datetime(2026, 12, 20, 23, 30, tzinfo=PRAGUE)
    assert day.wake_time == datetime(2026, 12, 21, 7, 30, tzinfo=PRAGUE)
    assert (day.deep_sleep_min, day.rem_sleep_min) == (90.0, 100.0)
    assert (day.sleep_hr_avg, day.hrv_avg, day.source) == (52.0, 61.3, "suunto")
    assert day.sleep_quality == 0.785
    assert day.sleep_hours is None  # derived by the database on write, never taken from a source


def test_times_are_converted_to_local_time() -> None:
    entry = sleep("2026-12-20T22:30:00.000Z", "2026-12-21T06:30:00.000Z", 450)
    [day] = parse_sleep_days([entry])
    assert day.bedtime == datetime(2026, 12, 20, 23, 30, tzinfo=PRAGUE)
    assert day.day == date(2026, 12, 21)


def test_repeats_collapse_to_one_day() -> None:
    assert len(parse_sleep_days([NIGHT] * 5)) == 1


def test_a_growing_session_keeps_its_latest_end() -> None:
    early = sleep("2026-11-24T23:25:00+01:00", "2026-11-25T05:04:00+01:00", 300)
    late = sleep("2026-11-24T23:25:00+01:00", "2026-11-25T09:30:00+01:00", 540)
    for order in ([early, late], [late, early]):
        [day] = parse_sleep_days(order)
        assert day.wake_time == datetime(2026, 11, 25, 9, 30, tzinfo=PRAGUE)


def test_naps_are_skipped_but_a_missing_flag_is_a_night() -> None:
    nap = sleep("2026-12-21T13:00:00+01:00", "2026-12-21T15:00:00+01:00", 120, isNap=True)
    old = sleep("2026-12-19T23:00:00+01:00", "2026-12-20T07:00:00+01:00", 480)  # no isNap at all
    flagged_false = {**NIGHT, "entryData": {**NIGHT["entryData"], "isNap": False}}
    days = parse_sleep_days([nap, old, flagged_false])
    assert [d.day for d in days] == [date(2026, 12, 20), date(2026, 12, 21)]
    assert days[1].wake_time == datetime(2026, 12, 21, 7, 30, tzinfo=PRAGUE)


def test_the_longest_sleep_of_a_day_wins() -> None:
    short = sleep("2026-12-21T09:00:00+01:00", "2026-12-21T10:00:00+01:00", 60)
    [day] = parse_sleep_days([short, NIGHT])
    assert day.wake_time == datetime(2026, 12, 21, 7, 30, tzinfo=PRAGUE)


def test_days_come_out_oldest_first() -> None:
    older = sleep("2026-12-18T23:00:00+01:00", "2026-12-19T07:00:00+01:00", 480)
    assert [d.day for d in parse_sleep_days([NIGHT, older])] == [
        date(2026, 12, 19),
        date(2026, 12, 21),
    ]


def test_missing_optional_fields_stay_none() -> None:
    bare = {
        "timestamp": "x",
        "entryData": {
            "bedtimeStart": "2026-12-20T23:30:00+01:00",
            "bedtimeEnd": "2026-12-21T07:30:00+01:00",
            "duration": 27000.0,
        },
    }
    [day] = parse_sleep_days([bare])
    assert (day.deep_sleep_min, day.rem_sleep_min, day.sleep_hr_avg, day.hrv_avg) == (None,) * 4
    assert day.sleep_quality is None


def test_bad_entries_are_skipped() -> None:
    good = NIGHT["entryData"]
    bad: list[Any] = [
        {},
        {"entryData": "x"},
        {"entryData": {**good, "bedtimeStart": "nope"}},
        {"entryData": {**good, "bedtimeStart": "2026-12-20T23:30:00"}},  # naive time
        {"entryData": {**good, "bedtimeEnd": "2026-12-20T22:00:00+01:00"}},  # ends before start
        {"entryData": {**good, "bedtimeEnd": "2026-12-23T07:30:00+01:00"}},  # over 24 h
        {"entryData": {**good, "duration": 0}},
        {"entryData": {**good, "duration": True}},
        {"entryData": {**good, "duration": float("nan")}},
    ]
    assert parse_sleep_days(bad) == []


def test_nonsense_stage_values_become_none() -> None:
    entry = sleep(
        "2026-12-20T23:30:00+01:00",
        "2026-12-21T07:30:00+01:00",
        450,
        deepSleepDuration=-5,
        remSleepDuration="lots",
        avgHrv=float("inf"),
        quality=1.7,
    )
    [day] = parse_sleep_days([entry])
    assert (day.deep_sleep_min, day.rem_sleep_min, day.hrv_avg) == (None, None, None)
    assert day.sleep_quality is None
