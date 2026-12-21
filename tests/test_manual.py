from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from sources.manual import (
    DayRow,
    changed_fields,
    day_record,
    row_from_record,
    sleep_times,
    validate,
    workouts,
)

PRAGUE = ZoneInfo("Europe/Prague")
DAY = date(2026, 3, 10)


def test_bedtime_before_midnight_is_the_evening_before() -> None:
    bedtime, wake = sleep_times(DayRow(DAY, bedtime=time(23, 30), wake_time=time(7, 0)))
    assert bedtime == datetime(2026, 3, 9, 23, 30, tzinfo=PRAGUE)
    assert wake == datetime(2026, 3, 10, 7, 0, tzinfo=PRAGUE)


def test_bedtime_after_midnight_is_on_the_day_itself() -> None:
    bedtime, _ = sleep_times(DayRow(DAY, bedtime=time(0, 30), wake_time=time(7, 0)))
    assert bedtime == datetime(2026, 3, 10, 0, 30, tzinfo=PRAGUE)


def test_bedtime_without_wake_time_assumes_the_night_before() -> None:
    evening, _ = sleep_times(DayRow(DAY, bedtime=time(23, 0)))
    after_midnight, _ = sleep_times(DayRow(DAY, bedtime=time(1, 0)))
    assert evening == datetime(2026, 3, 9, 23, 0, tzinfo=PRAGUE)
    assert after_midnight == datetime(2026, 3, 10, 1, 0, tzinfo=PRAGUE)


def test_no_times_stay_none() -> None:
    assert sleep_times(DayRow(DAY)) == (None, None)


def test_row_round_trips_through_a_record() -> None:
    row = DayRow(DAY, time(23, 15), time(6, 45), True, 4, 20, 30, 45)
    record = day_record(row)
    assert (record.coffee, record.mood, record.warmup_min) == (True, 4, 20)
    back = row_from_record(record)  # (workout totals are not part of day_record)
    assert (back.day, back.bedtime, back.wake_time) == (DAY, time(23, 15), time(6, 45))
    assert (back.coffee, back.mood, back.warmup_min) == (True, 4, 20)


def test_stored_utc_times_are_shown_as_local_clock_time() -> None:
    record = day_record(DayRow(DAY, bedtime=time(23, 0), wake_time=time(7, 0)))
    record.bedtime = record.bedtime.astimezone(UTC) if record.bedtime else None
    assert row_from_record(record).bedtime == time(23, 0)


def test_workouts_become_one_manual_workout_per_non_zero_total() -> None:
    result = workouts(DayRow(DAY, endurance_min=40, strength_min=0))
    assert [(w.type, w.minutes, w.source) for w in result] == [("endurance", 40, "manual")]
    assert workouts(DayRow(DAY)) == []


def test_changed_fields_tells_an_empty_workout_total_from_zero() -> None:
    before = DayRow(DAY, endurance_min=None, mood=3)
    after = DayRow(DAY, endurance_min=0, mood=4)
    assert changed_fields(before, after) == {"endurance_min", "mood"}


def test_a_zero_total_the_user_typed_is_kept_as_a_zero_minute_workout() -> None:
    row = DayRow(DAY, endurance_min=0, strength_min=0)
    result = workouts(row, frozenset({"endurance_min"}))
    assert [(w.type, w.minutes) for w in result] == [("endurance", 0)]
    assert workouts(row) == []  # a 0 nobody typed (only derived) is not a workout


def test_a_zero_next_to_a_real_workout_needs_no_workout_of_its_own() -> None:
    row = DayRow(DAY, endurance_min=0, strength_min=30)
    result = workouts(row, frozenset({"endurance_min", "strength_min"}))
    assert [(w.type, w.minutes) for w in result] == [("strength", 30)]


def test_clearing_both_totals_leaves_no_workouts() -> None:
    assert workouts(DayRow(DAY), frozenset({"endurance_min", "strength_min"})) == []


def test_valid_row_has_no_errors() -> None:
    row = DayRow(DAY, time(23, 0), time(7, 0), True, 5, 20, 60, 30)
    assert validate(row, changed_fields(DayRow(DAY), row)) == []


def test_out_of_range_values_are_reported() -> None:
    row = DayRow(DAY, mood=6, warmup_min=-5, endurance_min=-3, strength_min=-1)
    errors = validate(row, changed_fields(DayRow(DAY), row))
    assert len(errors) == 4
    assert all(e.startswith("2026-03-10: ") for e in errors)


def test_workout_totals_have_no_upper_limit() -> None:
    row = DayRow(DAY, endurance_min=900, strength_min=700)
    assert validate(row, changed_fields(DayRow(DAY), row)) == []


def test_implausibly_long_sleep_is_reported() -> None:
    row = DayRow(DAY, bedtime=time(7, 0), wake_time=time(7, 0))  # 24 h: AM/PM typo
    assert len(validate(row, frozenset({"bedtime"}))) == 1


def test_unchanged_fields_are_not_validated() -> None:
    odd = DayRow(DAY, mood=9, coffee=True)  # e.g. old data
    assert validate(odd, frozenset({"coffee"})) == []


def test_stored_times_are_shown_to_the_minute() -> None:
    record = day_record(DayRow(DAY, bedtime=time(23, 0), wake_time=time(7, 0)))
    assert record.bedtime is not None
    record.bedtime = record.bedtime.replace(second=40, microsecond=5)
    assert row_from_record(record).bedtime == time(23, 0)


def test_late_night_sleep_belongs_to_the_wake_up_day() -> None:
    # asleep 03:00, up 11:00 on the 10th: 8 hours, all on the 10th
    bedtime, wake = sleep_times(DayRow(DAY, bedtime=time(3, 0), wake_time=time(11, 0)))
    assert bedtime == datetime(2026, 3, 10, 3, 0, tzinfo=PRAGUE)
    assert wake == datetime(2026, 3, 10, 11, 0, tzinfo=PRAGUE)
    assert (
        validate(DayRow(DAY, bedtime=time(3, 0), wake_time=time(11, 0)), frozenset({"bedtime"}))
        == []
    )


SPRING = date(2026, 3, 29)  # clocks go 02:00 -> 03:00
AUTUMN = date(2026, 10, 25)  # clocks go 03:00 -> 02:00


def test_sleep_over_the_spring_change_is_checked_in_real_time() -> None:
    row = DayRow(SPRING, bedtime=time(23, 0), wake_time=time(7, 0))  # 7 h, not 8
    assert validate(row, frozenset({"bedtime"})) == []


def test_a_16_5_hour_sleep_over_the_autumn_change_is_implausible() -> None:
    # wall clock says 15.5 h, but it is 16.5 h of real time
    row = DayRow(AUTUMN, bedtime=time(15, 30), wake_time=time(7, 0))
    assert len(validate(row, frozenset({"bedtime"}))) == 1


def test_a_time_skipped_by_the_spring_change_is_rejected() -> None:
    row = DayRow(SPRING, bedtime=time(2, 50), wake_time=time(3, 10))
    errors = validate(row, frozenset({"bedtime"}))
    assert len(errors) == 1
    assert "02:50 does not exist" in errors[0]
    assert "2026-03-29" in errors[0]


def test_a_skipped_time_is_not_a_problem_if_the_sleep_is_not_edited() -> None:
    row = DayRow(SPRING, bedtime=time(2, 50), mood=3)
    assert validate(row, frozenset({"mood"})) == []


def test_only_the_changed_workout_total_is_checked() -> None:
    row = DayRow(DAY, endurance_min=-5, strength_min=-2)
    errors = validate(row, frozenset({"strength_min"}))
    assert len(errors) == 1
    assert "Strength minutes" in errors[0]
