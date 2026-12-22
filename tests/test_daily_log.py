from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.daily_log import load_rows, save_rows
from core.db import Database
from core.models import DayRecord, WorkoutRecord
from sources.manual import DayRow, ManualInputError

USER = "u1"
DAY = date(2026, 3, 10)
PRAGUE = ZoneInfo("Europe/Prague")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    with Database(tmp_path / "t.sqlite") as database:
        yield database


def _save(db: Database, after: DayRow) -> int:
    before = load_rows(db, USER, after.day, after.day)
    return save_rows(db, USER, before, [after])


def test_load_rows_has_every_day_newest_first(db: Database) -> None:
    rows = load_rows(db, USER, DAY - timedelta(days=2), DAY)
    assert [r.day for r in rows] == [DAY, DAY - timedelta(days=1), DAY - timedelta(days=2)]
    assert all(r == DayRow(r.day) for r in rows)


def test_a_day_can_be_entered_and_persists(db: Database) -> None:
    row = DayRow(DAY, time(23, 30), time(7, 0), True, 4, 20, 40, 30)
    assert _save(db, row) == 1
    assert load_rows(db, USER, DAY, DAY) == [row]
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert stored.sleep_hours == 7.5
    assert (stored.endurance_min, stored.strength_min) == (40, 30)
    assert db.days.manual_fields(USER, DAY) == {
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
    }


def test_nothing_changed_saves_nothing(db: Database) -> None:
    before = load_rows(db, USER, DAY, DAY)
    assert save_rows(db, USER, before, before) == 0
    assert db.days.get(USER, DAY) is None


def test_only_changed_fields_become_manual(db: Database) -> None:
    db.days.merge_synced(
        USER,
        [
            DayRecord(
                day=DAY,
                bedtime=datetime(2026, 3, 9, 23, 0, tzinfo=PRAGUE),
                wake_time=datetime(2026, 3, 10, 6, 0, tzinfo=PRAGUE),
                hrv_avg=55.0,
            )
        ],
    )
    before = load_rows(db, USER, DAY, DAY)[0]
    assert _save(db, DayRow(DAY, before.bedtime, before.wake_time, coffee=False)) == 1
    # the synced times stay unprotected; saving a row also stores the defaults of the empty fields
    assert db.days.manual_fields(USER, DAY) == {"coffee", "mood", "warmup_min"}


def test_editing_a_time_saves_both_as_one_night(db: Database) -> None:
    assert _save(db, DayRow(DAY, time(23, 0), time(7, 0))) == 1
    assert db.days.manual_fields(USER, DAY) == {
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
    }
    assert _save(db, DayRow(DAY, time(23, 0), time(6, 0))) == 1
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert stored.sleep_hours == 7.0


def test_invalid_rows_save_nothing(db: Database) -> None:
    other = date(2026, 3, 11)
    before = load_rows(db, USER, DAY, other)
    after = [DayRow(other, mood=3), DayRow(DAY, mood=9, warmup_min=-1)]
    with pytest.raises(ManualInputError) as caught:
        save_rows(db, USER, before, after)
    assert len(caught.value.errors) == 2
    assert db.days.list_range(USER, DAY, other) == []


def test_editing_one_total_leaves_the_other_types_synced_workouts_alone(db: Database) -> None:
    run = WorkoutRecord(DAY, "endurance", 60, "suunto", "RUNNING")
    yoga = WorkoutRecord(DAY, "other", 45, "suunto", "YOGA")
    db.workouts.merge_synced(USER, DAY, [run, yoga])
    _save(db, DayRow(DAY, endurance_min=60, strength_min=30))
    assert db.workouts.list_range(USER, DAY, DAY) == [
        run,
        yoga,
        WorkoutRecord(DAY, "strength", 30, "manual"),
    ]


def test_editing_a_total_replaces_that_types_synced_workouts_but_not_the_others(
    db: Database,
) -> None:
    yoga = WorkoutRecord(DAY, "other", 45, "suunto", "YOGA")
    lift = WorkoutRecord(DAY, "strength", 20, "suunto", "GYM")
    db.workouts.merge_synced(USER, DAY, [WorkoutRecord(DAY, "endurance", 60, "suunto"), yoga, lift])
    _save(db, DayRow(DAY, endurance_min=25, strength_min=20))
    assert sorted(db.workouts.list_range(USER, DAY, DAY), key=lambda w: w.type) == [
        WorkoutRecord(DAY, "endurance", 25, "manual"),
        yoga,
        lift,
    ]


def test_clearing_workouts_removes_them(db: Database) -> None:
    _save(db, DayRow(DAY, endurance_min=60))
    _save(db, DayRow(DAY, endurance_min=None))
    assert db.workouts.list_range(USER, DAY, DAY) == []


def test_a_zero_typed_over_a_synced_workout_is_replaced_by_the_next_sync_that_has_it(
    db: Database,
) -> None:
    db.workouts.merge_synced(USER, DAY, [WorkoutRecord(DAY, "endurance", 60, "suunto")])
    assert _save(db, DayRow(DAY, endurance_min=0, strength_min=0)) == 1
    assert load_rows(db, USER, DAY, DAY) == [
        DayRow(DAY, coffee=False, mood=3, warmup_min=0, endurance_min=0, strength_min=0)
    ]
    db.workouts.merge_synced(USER, DAY, [WorkoutRecord(DAY, "endurance", 60, "suunto")])
    # Suunto wins for endurance; the strength 0 stays: Suunto had no strength workout
    assert load_rows(db, USER, DAY, DAY) == [
        DayRow(DAY, coffee=False, mood=3, warmup_min=0, endurance_min=60, strength_min=0)
    ]


def test_a_zero_survives_a_sync_that_has_no_workout_of_that_type(db: Database) -> None:
    _save(db, DayRow(DAY, endurance_min=0, strength_min=0))
    db.workouts.merge_synced(USER, DAY, [WorkoutRecord(DAY, "strength", 30, "suunto")])
    assert load_rows(db, USER, DAY, DAY) == [
        DayRow(DAY, coffee=False, mood=3, warmup_min=0, endurance_min=0, strength_min=30)
    ]


def test_a_very_long_synced_workout_does_not_block_saving_the_other_total(db: Database) -> None:
    db.workouts.merge_synced(USER, DAY, [WorkoutRecord(DAY, "endurance", 800, "suunto")])
    before = load_rows(db, USER, DAY, DAY)
    assert save_rows(db, USER, before, [DayRow(DAY, endurance_min=800, strength_min=30)]) == 1
    assert load_rows(db, USER, DAY, DAY) == [
        DayRow(DAY, coffee=False, mood=3, warmup_min=0, endurance_min=800, strength_min=30)
    ]


def test_saving_a_row_stores_the_defaults_of_its_empty_fields(db: Database) -> None:
    _save(db, DayRow(DAY, time(23, 0), time(7, 0)))
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.coffee, stored.mood, stored.warmup_min) == (False, 3, 0)


def test_a_filled_field_keeps_its_value_when_the_row_is_saved(db: Database) -> None:
    _save(db, DayRow(DAY, coffee=True, mood=5, warmup_min=20))
    before = load_rows(db, USER, DAY, DAY)[0]
    assert _save(db, DayRow(DAY, time(23, 0), time(7, 0), True, 5, 20)) == 1
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.coffee, stored.mood, stored.warmup_min) == (True, 5, 20)
    assert before.coffee is True


def test_a_field_cleared_in_the_same_save_stays_cleared(db: Database) -> None:
    _save(db, DayRow(DAY, coffee=True, mood=5, warmup_min=20))
    before = load_rows(db, USER, DAY, DAY)
    assert save_rows(db, USER, before, [DayRow(DAY, coffee=True, mood=None, warmup_min=20)]) == 1
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert stored.mood is None
