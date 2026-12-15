import sqlite3
import threading
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.db import Database
from core.db.connection import Connector
from core.db.facades.workout_facade import WORKOUT_SPEC
from core.db.repository import Repository, TableSpec
from core.models import DayRecord, MatchRecord, WorkoutRecord

PRAGUE = timezone(timedelta(hours=1))
USER = "local"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    with Database(tmp_path / "nested" / "test.sqlite") as database:
        yield database


def make_match(match_id: str = "m1", hour: int = 20, **overrides: object) -> MatchRecord:
    fields: dict[str, object] = {
        "match_id": match_id,
        "played_at": datetime(2026, 12, 1, hour, 30, tzinfo=PRAGUE),
        "map": "de_mirage",
        "rounds": 24,
        "kills": 20,
        "deaths": 15,
        "assists": 4,
        "adr": 85.5,
        "hs_pct": 48.0,
        "won": True,
        "rating": None,
        "kast": None,
        "source": "faceit",
    }
    fields.update(overrides)
    return MatchRecord(**fields)  # type: ignore[arg-type]


def test_schema_init_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite"
    with Database(path) as first:
        first.days.upsert_many(USER, [DayRecord(day=date(2026, 12, 1), mood=3)])
    with Database(path) as second:  # reopening must not wipe or fail
        assert second.days.get(USER, date(2026, 12, 1)) is not None


def test_only_one_connection_is_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[object] = []
    real_connect = sqlite3.connect

    def counting_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
        opened.append(args)
        return real_connect(*args, **kwargs)  # type: ignore[call-overload,no-any-return]

    monkeypatch.setattr(sqlite3, "connect", counting_connect)
    with Database(tmp_path / "test.sqlite") as database:
        database.matches.upsert_many(USER, [make_match()])
        database.matches.list_all(USER)
        database.days.get(USER, date(2026, 12, 1))
        database.workouts.list_range(USER, date(2026, 12, 1), date(2026, 12, 2))
        database.sync_state.get_last_sync(USER, "faceit")
    assert len(opened) == 1


def test_connection_is_usable_from_other_threads(db: Database) -> None:
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            db.matches.upsert_many(USER, [make_match(f"m{i}")])
            db.matches.list_all(USER)
        except BaseException as exc:  # noqa: BLE001 (collected and asserted below)
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(db.matches.list_all(USER)) == 8


def test_use_after_close_fails(tmp_path: Path) -> None:
    database = Database(tmp_path / "test.sqlite")
    database.close()
    with pytest.raises(RuntimeError):
        database.matches.list_all(USER)


def test_match_round_trip(db: Database) -> None:
    match = make_match()
    db.matches.upsert_many(USER, [match])
    assert db.matches.list_all(USER) == [match]


def test_match_upsert_updates_instead_of_duplicating(db: Database) -> None:
    db.matches.upsert_many(USER, [make_match()])
    db.matches.upsert_many(USER, [make_match(rating=1.25, source="leetify")])
    stored = db.matches.list_all(USER)
    assert len(stored) == 1
    assert stored[0].rating == 1.25
    assert stored[0].source == "leetify"


def test_matches_ordered_and_latest(db: Database) -> None:
    assert db.matches.latest_played_at(USER) is None
    late, early = make_match("late", hour=22), make_match("early", hour=10)
    db.matches.upsert_many(USER, [late, early])
    assert [m.match_id for m in db.matches.list_all(USER)] == ["early", "late"]
    assert db.matches.latest_played_at(USER) == late.played_at


def test_data_is_scoped_by_user(db: Database) -> None:
    db.matches.upsert_many("alice", [make_match()])
    db.days.upsert_many("alice", [DayRecord(day=date(2026, 12, 1), mood=3)])
    assert db.matches.list_all("bob") == []
    assert db.days.get("bob", date(2026, 12, 1)) is None
    assert db.matches.list_all("alice") != []


def test_day_round_trip_with_nulls_and_booleans(db: Database) -> None:
    full = DayRecord(
        day=date(2026, 12, 1),
        bedtime=datetime(2026, 11, 30, 23, 15, tzinfo=PRAGUE),
        wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
        coffee=False,
        mood=4,
        warmup_min=15,
        endurance_min=30,
        strength_min=0,
        sleep_hours=7.75,
        recovery=0.6,
        steps=8000,
        source="merged",
    )
    sparse = DayRecord(day=date(2026, 12, 2))
    db.days.upsert_many(USER, [full, sparse])
    assert db.days.get(USER, full.day) == full
    assert db.days.get(USER, sparse.day) == sparse
    assert db.days.list_range(USER, date(2026, 12, 1), date(2026, 12, 1)) == [full]
    assert db.days.list_range(USER, date(2026, 12, 1), date(2026, 12, 2)) == [full, sparse]


def test_day_upsert_overwrites(db: Database) -> None:
    db.days.upsert_many(USER, [DayRecord(day=date(2026, 12, 1), mood=2, coffee=True)])
    db.days.upsert_many(USER, [DayRecord(day=date(2026, 12, 1), mood=5)])
    stored = db.days.get(USER, date(2026, 12, 1))
    assert stored is not None
    assert stored.mood == 5
    assert stored.coffee is None


def test_invalid_day_values_are_rejected(db: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.days.upsert_many(USER, [DayRecord(day=date(2026, 12, 1), mood=6)])


def test_workouts_replace_for_day(db: Database) -> None:
    day = date(2026, 12, 1)
    other = date(2026, 12, 2)
    db.workouts.replace_for_day(
        USER,
        day,
        [
            WorkoutRecord(day, "endurance", 40, "suunto"),
            WorkoutRecord(day, "strength", 30, "suunto"),
        ],
    )
    db.workouts.replace_for_day(USER, other, [WorkoutRecord(other, "strength", 20, "manual")])
    db.workouts.replace_for_day(USER, day, [WorkoutRecord(day, "endurance", 25, "manual")])
    assert db.workouts.list_range(USER, day, other) == [
        WorkoutRecord(day, "endurance", 25, "manual"),
        WorkoutRecord(other, "strength", 20, "manual"),
    ]
    db.workouts.replace_for_day(USER, day, [])
    assert db.workouts.list_range(USER, day, day) == []


def test_sync_state(db: Database) -> None:
    assert db.sync_state.get_last_sync(USER, "suunto") is None
    first = datetime(2026, 12, 1, 8, 0, tzinfo=PRAGUE)
    second = first + timedelta(days=1)
    db.sync_state.set_last_sync(USER, "suunto", first)
    db.sync_state.set_last_sync(USER, "suunto", second)
    assert db.sync_state.get_last_sync(USER, "suunto") == second
    assert db.sync_state.get_last_sync(USER, "faceit") is None


def test_replace_workouts_is_atomic(db: Database) -> None:
    day = date(2026, 12, 1)
    original = [WorkoutRecord(day, "endurance", 40, "suunto")]
    db.workouts.replace_for_day(USER, day, original)
    invalid = [WorkoutRecord(day, "strength", 30, "manual"), WorkoutRecord(day, "strength", 0, "x")]
    with pytest.raises(sqlite3.IntegrityError):
        db.workouts.replace_for_day(USER, day, invalid)
    assert db.workouts.list_range(USER, day, day) == original  # delete was rolled back


def test_replace_workouts_rejects_other_days(db: Database) -> None:
    day = date(2026, 12, 1)
    with pytest.raises(ValueError, match="must be on"):
        db.workouts.replace_for_day(
            USER, day, [WorkoutRecord(date(2026, 12, 2), "endurance", 10, "manual")]
        )


def test_table_spec_rejects_unsafe_identifiers() -> None:
    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        TableSpec[int](
            table="matches; DROP TABLE days",
            columns=("a",),
            to_row=lambda x: (x,),
            from_row=lambda row: 0,
        )


def test_upsert_requires_a_key() -> None:
    repo = Repository(Connector(Path(":memory:")), WORKOUT_SPEC)
    with pytest.raises(RuntimeError, match="no key"):
        repo.upsert_many(USER, [])
