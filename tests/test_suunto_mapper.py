"""Sleep export -> DayRecords: the quirks of the real export (repeats, growing sessions, naps)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sources.suunto.mapper import parse_sleep_days, parse_step_days, parse_workouts

PRAGUE = ZoneInfo("Europe/Prague")


def sleep(start: str, end: str, duration_min: float, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "bedtimeStart": start,
        "bedtimeEnd": end,
        "duration": duration_min * 60,
        "hrAvg": 0.8673,  # beats per second, as Suunto sends it
        "hrMin": 0.7333,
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


def test_hrv_of_zero_means_not_measured() -> None:
    entry = sleep("2026-12-20T23:30:00+01:00", "2026-12-21T07:30:00+01:00", 450, avgHrv=0.0)
    [day] = parse_sleep_days([entry])
    assert day.hrv_avg is None


def test_heart_rate_is_converted_from_beats_per_second() -> None:
    entry = sleep("2026-12-20T23:30:00+01:00", "2026-12-21T07:30:00+01:00", 450, hrAvg=1.05)
    [day] = parse_sleep_days([entry])
    assert day.sleep_hr_avg == 63.0
    for bad in (0, -1, "fast"):
        entry["entryData"]["hrAvg"] = bad
        assert parse_sleep_days([entry])[0].sleep_hr_avg is None


# -- steps ---------------------------------------------------------------------------------


def bucket(timestamp: str, steps: object) -> dict[str, Any]:
    return {"timestamp": timestamp, "entryData": {"hr": 1.2, "stepCount": steps}}


def test_steps_are_summed_per_local_day() -> None:
    entries = [
        bucket("2026-12-19T23:50:00.000+01:00", 40),
        bucket("2026-12-20T00:00:00.000+01:00", 10),
        bucket("2026-12-20T08:10:00.000+01:00", 1500),
        bucket("2026-12-20T22:50:00.000Z", 5),  # 23:50 in Prague, still the 20th
    ]
    days = parse_step_days(entries)
    assert [(d.day, d.steps, d.source) for d in days] == [
        (date(2026, 12, 19), 40, "suunto"),
        (date(2026, 12, 20), 1515, "suunto"),
    ]


def test_a_bucket_seen_twice_counts_once() -> None:
    entry = bucket("2026-12-20T08:10:00.000+01:00", 100)
    [day] = parse_step_days([entry, entry])
    assert day.steps == 100


def test_days_from_the_cutoff_on_are_left_out_of_the_steps() -> None:
    entries = [
        bucket("2026-12-20T08:10:00.000+01:00", 100),
        bucket("2026-12-21T08:10:00.000+01:00", 7),
    ]
    assert [d.day for d in parse_step_days(entries, before=date(2026, 12, 21))] == [
        date(2026, 12, 20)
    ]


def test_bad_step_entries_are_skipped() -> None:
    bad: list[Any] = [
        {},
        {"timestamp": "2026-12-20T08:10:00+01:00"},
        bucket("2026-12-20T08:10:00+01:00", "many"),
        bucket("2026-12-20T08:10:00+01:00", -4),
        bucket("2026-12-20T08:10:00+01:00", float("nan")),
        bucket("2026-12-20T08:10:00+01:00", True),
        bucket("nope", 10),
        bucket("2026-12-20T08:10:00", 10),  # naive time
    ]
    assert parse_step_days(bad) == []


# -- workouts ------------------------------------------------------------------------------

# 2026-12-20 18:00 Prague
START_MS = int(datetime(2026, 12, 20, 18, 0, tzinfo=PRAGUE).timestamp() * 1000)


def workout(activity: object, seconds: object = 2400.0, **extra: Any) -> dict[str, Any]:
    return {
        "activityId": activity,
        "startTime": START_MS,
        "totalTime": seconds,
        "workoutKey": f"k{activity}-{seconds}",
        **extra,
    }


def test_workouts_become_endurance_or_strength_records() -> None:
    result = parse_workouts([workout(23, 3000.0), workout(1, 1799.0), workout(11, 5400.0)])
    assert [(w.day, w.type, w.minutes, w.source) for w in result.workouts] == [
        (date(2026, 12, 20), "strength", 50, "suunto"),
        (date(2026, 12, 20), "endurance", 30, "suunto"),
        (date(2026, 12, 20), "endurance", 90, "suunto"),
    ]
    assert not result.skipped


def test_a_workout_belongs_to_the_local_day_it_started() -> None:
    late = int(datetime(2026, 12, 20, 23, 30, tzinfo=PRAGUE).timestamp() * 1000)  # 22:30 UTC
    early = int(datetime(2026, 12, 21, 0, 15, tzinfo=PRAGUE).timestamp() * 1000)
    result = parse_workouts([workout(1, startTime=late), workout(2, startTime=early)])
    assert [w.day for w in result.workouts] == [date(2026, 12, 20), date(2026, 12, 21)]


def test_activities_that_do_not_count_are_skipped_and_counted_by_name() -> None:
    result = parse_workouts([workout(4), workout(4, 600.0), workout(19), workout(999)])
    assert result.workouts == []
    assert dict(result.skipped) == {"Other 1": 2, "Ballgames": 1, "activity 999": 1}


def test_workouts_shorter_than_a_minute_or_beyond_the_manual_limit_are_skipped() -> None:
    result = parse_workouts([workout(1, 29.0), workout(1, 601 * 60.0), workout(1, 600 * 60.0)])
    assert [w.minutes for w in result.workouts] == [600]
    assert dict(result.skipped) == {"shorter than a minute": 1, "longer than 600 minutes": 1}


def test_hikes_and_treks_may_exceed_the_duration_limit() -> None:
    long = 846 * 60.0
    result = parse_workouts([workout(11, long), workout(70, long), workout(1, long)])
    assert [(w.type, w.minutes) for w in result.workouts] == [("endurance", 846)] * 2
    assert dict(result.skipped) == {"longer than 600 minutes": 1}


def test_a_workout_seen_twice_counts_once() -> None:
    item = workout(1)
    assert len(parse_workouts([item, item]).workouts) == 1


def test_bad_workouts_are_dropped() -> None:
    bad: list[Any] = [
        {},
        workout("1"),
        workout(True),
        workout(1, float("nan")),
        workout(1, "long"),
        workout(1, startTime="yesterday"),
        workout(1, startTime=-5),
        workout(1, startTime=float("inf")),
        workout(1, startTime=1e30),
    ]
    result = parse_workouts(bad)
    assert result.workouts == [] and not result.skipped
