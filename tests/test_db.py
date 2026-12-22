import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.db import Database, schema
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
        first.days.save_manual(USER, DayRecord(day=date(2026, 12, 1), mood=3), ["mood"])
    with Database(path) as second:  # reopening must not wipe or fail
        assert second.days.get(USER, date(2026, 12, 1)) is not None


def _user_version(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    return version


def _columns(path: Path, table: str) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    finally:
        conn.close()


def test_new_database_gets_the_current_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite"
    Database(path).close()
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_database_from_a_newer_schema_is_refused_and_untouched(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    with pytest.raises(schema.SchemaVersionError, match="newer"):
        Database(path)
    assert _user_version(path) == 99  # not quietly downgraded to 1
    assert _columns(path, "matches") == []  # and no tables were created


def test_older_database_is_migrated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "test.sqlite"
    with Database(path) as old:
        old.matches.upsert_many(USER, [make_match()])
    current = schema.SCHEMA_VERSION
    monkeypatch.setattr(schema, "SCHEMA_VERSION", current + 1)
    monkeypatch.setitem(schema._MIGRATIONS, current, "ALTER TABLE matches ADD COLUMN note TEXT;")
    with Database(path) as migrated:
        assert len(migrated.matches.list_all(USER)) == 1  # data kept
    assert _user_version(path) == current + 1
    assert "note" in _columns(path, "matches")
    Database(path).close()  # already current: nothing is applied twice


def test_v3_database_gets_the_match_score_column(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite"
    conn = sqlite3.connect(path)  # a v3 database: the matches table without rounds_won
    conn.executescript(
        schema._SCHEMA.replace("rounds_won INTEGER CHECK (rounds_won >= 0),", "")
        .replace("sleep_quality  REAL CHECK (sleep_quality BETWEEN 0 AND 1),", "")
        .replace("ALTER TABLE workouts ADD COLUMN activity TEXT;", "")
        + "PRAGMA user_version = 3;"
    )
    conn.execute(
        "INSERT INTO sync_state VALUES ('local', 'faceit', '2026-12-01T10:00:00Z'),"
        " ('local', 'suunto', '2026-12-01T10:00:00Z')"
    )
    conn.execute(
        "INSERT INTO matches VALUES ('local', 'a', '2026-12-01T10:00:00Z', 'de_mirage', 20, 20, 10,"
        " 2, 80.0, 50.0, 1, NULL, NULL, 'faceit')"
    )
    conn.commit()
    conn.close()
    assert "rounds_won" not in _columns(path, "matches")
    with Database(path) as migrated:
        (stored,) = migrated.matches.list_all(USER)
        assert stored.rounds_won is None  # old rows wait for the next refresh...
        # ...which happens because FACEIT counts as never synced (other sources are left alone)
        assert migrated.sync_state.get_last_sync(USER, "faceit") is None
        assert migrated.sync_state.get_last_sync(USER, "suunto") is None  # (v6 forgets it too)
        migrated.matches.upsert_many(USER, [make_match(rounds_won=13)])
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_v4_database_gets_the_sleep_quality_column(tmp_path: Path) -> None:
    path = tmp_path / "v4.sqlite"
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.executescript(
        "ALTER TABLE days DROP COLUMN sleep_quality; ALTER TABLE workouts DROP COLUMN activity;"
        " INSERT INTO days (user_id, day, source) VALUES ('local', '2026-12-01', 'suunto');"
        " PRAGMA user_version = 4;"
    )
    conn.close()
    assert "sleep_quality" not in _columns(path, "days")
    with Database(path) as migrated:
        assert migrated.days.get(USER, date(2026, 12, 1)) == DayRecord(
            day=date(2026, 12, 1), source="suunto"
        )
        migrated.days.merge_synced(USER, [DayRecord(day=DAY, sleep_quality=0.62, hrv_avg=60.0)])
        stored = migrated.days.get(USER, DAY)
        assert stored is not None and stored.sleep_quality == 0.62
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_v5_database_loses_the_wrong_heart_rates_and_forgets_the_suunto_sync(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v5.sqlite"
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.executescript(  # what F8 stored: beats per second, and 0.0 HRV for "not measured"
        "ALTER TABLE workouts DROP COLUMN activity;"
        "INSERT INTO days (user_id, day, source, sleep_hr_avg, hrv_avg, sleep_quality) VALUES"
        " ('local', '2026-12-01', 'suunto', 1.1, 0.0, 0.5),"
        " ('local', '2026-12-02', 'suunto', 1.0, 61.0, 0.6);"
        " INSERT INTO sync_state VALUES ('local', 'suunto', '2026-12-02T10:00:00Z'),"
        " ('local', 'faceit', '2026-12-02T10:00:00Z');"
        " PRAGMA user_version = 5;"
    )
    conn.close()
    with Database(path) as migrated:
        first = migrated.days.get(USER, date(2026, 12, 1))
        second = migrated.days.get(USER, date(2026, 12, 2))
        assert first is not None and second is not None
        assert (first.sleep_hr_avg, first.hrv_avg, first.sleep_quality) == (None, None, 0.5)
        assert (second.sleep_hr_avg, second.hrv_avg) == (None, 61.0)  # a real HRV stays
        assert migrated.sync_state.get_last_sync(USER, "suunto") is None  # re-read in full
        assert migrated.sync_state.get_last_sync(USER, "faceit") is not None
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_v6_database_gets_the_workout_activity_column_and_forgets_the_suunto_sync(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v6.sqlite"
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.executescript(
        "ALTER TABLE workouts DROP COLUMN activity;"
        " INSERT INTO workouts (user_id, day, type, minutes, source)"
        " VALUES ('local', '2026-12-01', 'endurance', 40, 'suunto');"
        " INSERT INTO sync_state VALUES ('local', 'suunto', '2026-12-02T10:00:00Z'),"
        " ('local', 'faceit', '2026-12-02T10:00:00Z');"
        " PRAGMA user_version = 6;"
    )
    conn.close()
    assert "activity" not in _columns(path, "workouts")
    with Database(path) as migrated:
        day = date(2026, 12, 1)
        (old,) = migrated.workouts.list_range(USER, day, day)
        assert (old.minutes, old.activity) == (40, None)  # kept, until the re-read replaces it
        assert migrated.sync_state.get_last_sync(USER, "suunto") is None
        assert migrated.sync_state.get_last_sync(USER, "faceit") is not None
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_sleep_quality_out_of_range_is_refused(db: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.days.merge_synced(USER, [DayRecord(day=DAY, sleep_quality=1.5)])


def test_sync_keeps_sleep_quality_when_a_later_sync_has_none(db: Database) -> None:
    db.days.merge_synced(USER, [DayRecord(day=DAY, sleep_quality=0.5)])
    db.days.merge_synced(USER, [DayRecord(day=DAY, hrv_avg=55.0)])
    stored = db.days.get(USER, DAY)
    assert stored is not None and (stored.sleep_quality, stored.hrv_avg) == (0.5, 55.0)


def test_missing_migration_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "test.sqlite"
    Database(path).close()
    current = schema.SCHEMA_VERSION
    monkeypatch.setattr(schema, "SCHEMA_VERSION", current + 1)
    with pytest.raises(schema.SchemaVersionError, match="No migration"):
        Database(path)
    assert _user_version(path) == current


def test_failed_migration_changes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "test.sqlite"
    Database(path).close()
    current = schema.SCHEMA_VERSION
    monkeypatch.setattr(schema, "SCHEMA_VERSION", current + 1)
    broken = "ALTER TABLE matches ADD COLUMN note TEXT; ALTER TABLE missing ADD COLUMN x TEXT;"
    monkeypatch.setitem(schema._MIGRATIONS, current, broken)
    with pytest.raises(sqlite3.OperationalError):
        Database(path)
    assert _user_version(path) == current
    assert "note" not in _columns(path, "matches")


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
    db.days.save_manual("alice", DayRecord(day=date(2026, 12, 1), mood=3), ["mood"])
    assert db.matches.list_all("bob") == []
    assert db.days.get("bob", date(2026, 12, 1)) is None
    assert db.matches.list_all("alice") != []


DAY = date(2026, 12, 1)


def test_day_round_trip_with_nulls_and_booleans(db: Database) -> None:
    synced = DayRecord(
        day=DAY,
        bedtime=datetime(2026, 11, 30, 23, 15, tzinfo=PRAGUE),
        wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
        sleep_hours=7.75,
        recovery=0.6,
        steps=8000,
    )
    db.days.merge_synced(USER, [synced, DayRecord(day=date(2026, 12, 2))])
    stored = db.days.get(USER, DAY)
    assert stored == DayRecord(**{**synced.__dict__, "source": "suunto"})
    assert db.days.get(USER, date(2026, 12, 2)) == DayRecord(day=date(2026, 12, 2), source="suunto")
    assert [d.day for d in db.days.list_range(USER, DAY, date(2026, 12, 2))] == [
        DAY,
        date(2026, 12, 2),
    ]
    assert [d.day for d in db.days.list_range(USER, DAY, DAY)] == [DAY]


def _sleep_hours(db: Database) -> float | None:
    stored = db.days.get(USER, DAY)
    assert stored is not None
    return stored.sleep_hours


def test_manual_values_round_trip(db: Database) -> None:
    record = DayRecord(day=DAY, coffee=False, mood=4, warmup_min=15)
    db.days.save_manual(USER, record, ["coffee", "mood", "warmup_min"])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.coffee, stored.mood, stored.warmup_min, stored.source) == (
        False,
        4,
        15,
        "manual",
    )
    assert db.days.manual_fields(USER, DAY) == {"coffee", "mood", "warmup_min"}


def test_sync_replaces_manual_times_but_never_manual_only_fields(db: Database) -> None:
    manual_bedtime = datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)
    db.days.save_manual(
        USER,
        DayRecord(day=DAY, mood=4, coffee=True, bedtime=manual_bedtime),
        ["mood", "coffee", "bedtime"],
    )
    db.days.merge_synced(
        USER,
        [
            DayRecord(
                day=DAY,
                bedtime=datetime(2026, 11, 30, 23, 30, tzinfo=PRAGUE),
                wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
                hrv_avg=55.0,
                mood=1,  # must be ignored
            )
        ],
    )
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.mood, stored.coffee) == (4, True)  # manual-only: Suunto has nothing for them
    assert stored.bedtime == datetime(2026, 11, 30, 23, 30, tzinfo=PRAGUE)  # Suunto wins
    assert stored.wake_time == datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
    assert stored.hrv_avg == 55.0
    assert stored.source == "merged"  # mood and coffee are still manual
    assert db.days.manual_fields(USER, DAY) == {"mood", "coffee"}  # bedtime now comes from Suunto


def test_sleep_hours_follows_the_synced_times_over_manual_ones(db: Database) -> None:
    bed = datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)
    wake = datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
    db.days.save_manual(
        USER, DayRecord(day=DAY, bedtime=bed, wake_time=wake), ["bedtime", "wake_time"]
    )
    assert _sleep_hours(db) == 9.0
    db.days.merge_synced(
        USER,
        [
            DayRecord(
                day=DAY,
                bedtime=datetime(2026, 11, 30, 23, 30, tzinfo=PRAGUE),
                wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
                sleep_hours=7.5,
            )
        ],
    )
    assert _sleep_hours(db) == 7.5  # 23:30 -> 07:00 from the sync, never its own `sleep_hours`


def test_sleep_hours_mixes_manual_and_synced_times(db: Database) -> None:
    db.days.save_manual(
        USER,
        DayRecord(day=DAY, bedtime=datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)),
        ["bedtime"],
    )
    assert _sleep_hours(db) is None  # no wake time yet
    db.days.merge_synced(
        USER,
        [
            DayRecord(
                day=DAY,
                wake_time=datetime(2026, 12, 1, 6, 0, tzinfo=PRAGUE),
                sleep_hours=6.5,
            )
        ],
    )
    assert _sleep_hours(db) == 8.0  # manual bedtime 22:00 kept (Suunto sent none) -> wake 06:00


def test_sleep_hours_is_recomputed_when_a_time_is_cleared(db: Database) -> None:
    bed = datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)
    wake = datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
    db.days.save_manual(
        USER, DayRecord(day=DAY, bedtime=bed, wake_time=wake), ["bedtime", "wake_time"]
    )
    db.days.save_manual(USER, DayRecord(day=DAY, wake_time=None), ["wake_time"])
    assert _sleep_hours(db) is None


def test_manual_wake_time_must_be_after_bedtime(db: Database) -> None:
    bed = datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
    wake = datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)
    with pytest.raises(ValueError, match="after bedtime"):
        db.days.save_manual(
            USER, DayRecord(day=DAY, bedtime=bed, wake_time=wake), ["bedtime", "wake_time"]
        )
    assert db.days.get(USER, DAY) is None


def test_sync_with_inverted_times_stores_no_sleep_hours(db: Database) -> None:
    bad = DayRecord(
        day=DAY,
        bedtime=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
        wake_time=datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE),
        steps=100,
    )
    db.days.merge_synced(USER, [bad])  # untrusted data must not abort the sync
    assert _sleep_hours(db) is None


def test_sync_does_not_blank_stored_values(db: Database) -> None:
    db.days.merge_synced(USER, [DayRecord(day=DAY, steps=9000, hrv_avg=50.0)])
    db.days.merge_synced(USER, [DayRecord(day=DAY, hrv_avg=60.0)])  # no steps this time
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.steps, stored.hrv_avg) == (9000, 60.0)


def test_manual_save_keeps_synced_values_and_other_manual_fields(db: Database) -> None:
    db.days.merge_synced(USER, [DayRecord(day=DAY, steps=9000)])
    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    db.days.save_manual(USER, DayRecord(day=DAY, coffee=True), ["coffee"])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.steps, stored.mood, stored.coffee, stored.source) == (9000, 3, True, "merged")


def test_clearing_a_manual_field_hands_it_back_to_the_sync(db: Database) -> None:
    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    db.days.save_manual(USER, DayRecord(day=DAY, mood=None), ["mood"])
    assert db.days.manual_fields(USER, DAY) == frozenset()
    db.days.merge_synced(USER, [DayRecord(day=DAY, mood=2)])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert stored.mood == 2


def test_source_label_follows_what_the_row_holds(db: Database) -> None:
    def source() -> str:
        stored = db.days.get(USER, DAY)
        assert stored is not None
        return stored.source

    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    assert source() == "manual"
    db.days.merge_synced(USER, [DayRecord(day=DAY, steps=9000)])
    assert source() == "merged"
    db.days.save_manual(USER, DayRecord(day=DAY, mood=None), ["mood"])  # last manual field cleared
    assert source() == "suunto"
    db.days.save_manual(USER, DayRecord(day=DAY, coffee=True), ["coffee"])
    assert source() == "merged"


def test_clearing_every_field_of_a_manual_row_keeps_a_sensible_label(db: Database) -> None:
    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    db.days.save_manual(USER, DayRecord(day=DAY, mood=None), ["mood"])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.mood, stored.source) == (None, "manual")  # nothing held: the form's default
    db.days.merge_synced(USER, [DayRecord(day=DAY, steps=1000)])
    assert db.days.get(USER, DAY) == DayRecord(day=DAY, steps=1000, source="suunto")


def test_manual_times_over_synced_data_are_merged_then_suunto_when_cleared(db: Database) -> None:
    bed = datetime(2026, 11, 30, 22, 0, tzinfo=PRAGUE)
    wake = datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
    db.days.merge_synced(USER, [DayRecord(day=DAY, hrv_avg=50.0)])
    db.days.save_manual(
        USER, DayRecord(day=DAY, bedtime=bed, wake_time=wake), ["bedtime", "wake_time"]
    )
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert stored.source == "merged"
    db.days.save_manual(USER, DayRecord(day=DAY), ["bedtime", "wake_time"])  # clear both
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.bedtime, stored.sleep_hours, stored.source) == (None, None, "suunto")


def test_save_manual_rejects_fields_that_are_not_manual(db: Database) -> None:
    with pytest.raises(ValueError, match="Not manually editable"):
        db.days.save_manual(USER, DayRecord(day=DAY, hrv_avg=50.0), ["hrv_avg"])
    for derived in ("sleep_hours", "endurance_min", "strength_min"):
        with pytest.raises(ValueError, match="Not manually editable"):
            db.days.save_manual(USER, DayRecord(day=DAY), [derived])


def test_day_totals_come_from_the_workouts(db: Database) -> None:
    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (None, None)  # nothing logged
    db.workouts.merge_synced(
        USER, DAY, [_suunto(DAY, "endurance", 40), _suunto(DAY, "endurance", 20)]
    )
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (60, 0)


def test_manual_workouts_replace_synced_totals_for_good(db: Database) -> None:
    db.workouts.merge_synced(USER, DAY, [_suunto(DAY, "endurance", 40)])
    db.days.merge_synced(USER, [DayRecord(day=DAY, endurance_min=40, steps=5000)])
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "strength", 25)])
    db.days.merge_synced(USER, [DayRecord(day=DAY, endurance_min=40, steps=6000)])  # later sync
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min, stored.steps) == (0, 25, 6000)


def test_days_with_workouts_but_no_row_are_listed(db: Database) -> None:
    other = date(2026, 12, 3)
    db.days.save_manual(USER, DayRecord(day=DAY, mood=3), ["mood"])
    db.workouts.save_manual(USER, other, [_manual(other, "strength", 30)])
    days = db.days.list_range(USER, DAY, date(2026, 12, 5))
    assert [d.day for d in days] == [DAY, other]
    assert (days[1].strength_min, days[1].source) == (30, "manual")
    assert db.days.get(USER, other) == days[1]
    assert db.days.get(USER, date(2026, 12, 4)) is None


def test_workout_totals_are_scoped_by_user(db: Database) -> None:
    db.workouts.save_manual("alice", DAY, [_manual(DAY, "strength", 30)])
    assert db.days.get("bob", DAY) is None
    assert db.days.list_range("bob", DAY, DAY) == []


def test_invalid_day_values_are_rejected(db: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.days.save_manual(USER, DayRecord(day=DAY, mood=6), ["mood"])


def _suunto(day: date, type_: str, minutes: int) -> WorkoutRecord:
    return WorkoutRecord(day, type_, minutes, "suunto")


def _manual(day: date, type_: str, minutes: int) -> WorkoutRecord:
    return WorkoutRecord(day, type_, minutes, "manual")


def test_manual_workouts_replace_the_days_suunto_workouts(db: Database) -> None:
    other = date(2026, 12, 2)
    db.workouts.merge_synced(
        USER, DAY, [_suunto(DAY, "endurance", 40), _suunto(DAY, "strength", 30)]
    )
    db.workouts.save_manual(USER, other, [_manual(other, "strength", 20)])
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "endurance", 25)])
    assert db.workouts.list_range(USER, DAY, other) == [
        _manual(DAY, "endurance", 25),
        _manual(other, "strength", 20),
    ]
    db.workouts.save_manual(USER, DAY, [])
    assert db.workouts.list_range(USER, DAY, DAY) == []


def test_sync_keeps_manual_workouts_of_a_type_suunto_has_none_of(db: Database) -> None:
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "strength", 45)])
    db.workouts.merge_synced(USER, DAY, [_suunto(DAY, "endurance", 60)])
    assert sorted(db.workouts.list_range(USER, DAY, DAY), key=lambda w: w.type) == [
        _suunto(DAY, "endurance", 60),
        _manual(DAY, "strength", 45),
    ]


def test_sync_replaces_manual_workouts_of_the_same_type(db: Database) -> None:
    db.workouts.save_manual(
        USER, DAY, [_manual(DAY, "endurance", 30), _manual(DAY, "endurance", 15)]
    )
    db.workouts.merge_synced(USER, DAY, [_suunto(DAY, "endurance", 60)])
    assert db.workouts.list_range(USER, DAY, DAY) == [_suunto(DAY, "endurance", 60)]


def test_sync_replaces_older_synced_workouts(db: Database) -> None:
    db.workouts.merge_synced(
        USER, DAY, [_suunto(DAY, "endurance", 40), _suunto(DAY, "strength", 20)]
    )
    db.workouts.merge_synced(USER, DAY, [_suunto(DAY, "endurance", 55)])
    assert db.workouts.list_range(USER, DAY, DAY) == [_suunto(DAY, "endurance", 55)]


def test_save_manual_replaces_only_the_given_types(db: Database) -> None:
    run = _activity(DAY, "endurance", "RUNNING", 40)
    lift = _activity(DAY, "strength", "GYM", 30)
    yoga = _activity(DAY, "other", "YOGA", 60)
    db.workouts.merge_synced(USER, DAY, [run, lift, yoga])
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "strength", 10)], ["strength"])
    assert sorted(db.workouts.list_range(USER, DAY, DAY), key=lambda w: w.type) == [
        run,
        yoga,
        _manual(DAY, "strength", 10),
    ]
    db.workouts.save_manual(USER, DAY, [], ["strength"])  # cleared: back to the sync
    assert sorted(w.type for w in db.workouts.list_range(USER, DAY, DAY)) == ["endurance", "other"]


def test_save_manual_refuses_workouts_of_another_type(db: Database) -> None:
    with pytest.raises(ValueError, match="types"):
        db.workouts.save_manual(USER, DAY, [_manual(DAY, "endurance", 10)], ["strength"])


def test_syncing_one_day_leaves_other_days_alone(db: Database) -> None:
    other = date(2026, 12, 2)
    db.workouts.save_manual(USER, other, [_manual(other, "endurance", 30)])
    db.workouts.merge_synced(USER, DAY, [_suunto(DAY, "endurance", 55)])
    assert db.workouts.list_range(USER, other, other) == [_manual(other, "endurance", 30)]


def test_latest_match_is_chosen_by_instant_not_by_text(db: Database) -> None:
    # Around the autumn DST change: 02:30+02:00 is 00:30Z, 02:15+01:00 is 01:15Z (later).
    earlier = make_match(
        "earlier", played_at=datetime(2026, 10, 25, 2, 30, tzinfo=timezone(timedelta(hours=2)))
    )
    later = make_match(
        "later", played_at=datetime(2026, 10, 25, 2, 15, tzinfo=timezone(timedelta(hours=1)))
    )
    db.matches.upsert_many(USER, [later, earlier])
    assert [m.match_id for m in db.matches.list_all(USER)] == ["earlier", "later"]
    latest = db.matches.latest_played_at(USER)
    assert latest is not None
    # Compare in UTC: Python never treats a datetime in a repeated DST hour as equal to one
    # with a different tzinfo (PEP 495).
    assert latest.astimezone(UTC) == later.played_at.astimezone(UTC)


def test_match_day_range_uses_local_days_and_includes_the_last_day(db: Database) -> None:
    prague = ZoneInfo("Europe/Prague")
    day = date(2026, 7, 1)  # summer time: Prague is UTC+2
    matches = [
        make_match("prev_evening", played_at=datetime(2026, 6, 30, 23, 59, tzinfo=prague)),
        make_match("just_after_midnight", played_at=datetime(2026, 7, 1, 0, 30, tzinfo=prague)),
        make_match("evening", played_at=datetime(2026, 7, 1, 20, 30, tzinfo=prague)),
        make_match("next_midnight", played_at=datetime(2026, 7, 2, 0, 0, tzinfo=prague)),
    ]
    db.matches.upsert_many(USER, matches)
    on_day = [m.match_id for m in db.matches.list_range(USER, day, day)]
    assert on_day == ["just_after_midnight", "evening"]  # 00:30+02:00 is 22:30Z on June 30
    both = db.matches.list_range(USER, date(2026, 6, 30), day)
    assert [m.match_id for m in both] == ["prev_evening", "just_after_midnight", "evening"]


def test_match_day_range_on_dst_change_days(db: Database) -> None:
    prague = ZoneInfo("Europe/Prague")
    day = date(2026, 10, 25)  # 25 hours long: 02:00-03:00 happens twice
    db.matches.upsert_many(
        USER,
        [
            make_match(
                "first_pass", played_at=datetime(2026, 10, 25, 2, 30, tzinfo=prague, fold=0)
            ),
            make_match(
                "second_pass", played_at=datetime(2026, 10, 25, 2, 15, tzinfo=prague, fold=1)
            ),
            make_match("late", played_at=datetime(2026, 10, 25, 23, 59, tzinfo=prague)),
            make_match("next_day", played_at=datetime(2026, 10, 26, 0, 1, tzinfo=prague)),
        ],
    )
    ids = [m.match_id for m in db.matches.list_range(USER, day, day)]
    assert ids == ["first_pass", "second_pass", "late"]


def test_matches_from_different_zones_sort_together(db: Database) -> None:
    utc_match = make_match("utc", played_at=datetime(2026, 7, 1, 18, 0, tzinfo=UTC))
    prague_match = make_match(
        "prague", played_at=datetime(2026, 7, 1, 19, 30, tzinfo=ZoneInfo("Europe/Prague"))
    )
    db.matches.upsert_many(USER, [prague_match, utc_match])  # 17:30Z and 18:00Z
    assert [m.match_id for m in db.matches.list_all(USER)] == ["prague", "utc"]


def test_times_are_returned_in_local_time_zone(db: Database) -> None:
    db.matches.upsert_many(USER, [make_match(played_at=datetime(2026, 7, 1, 18, 0, tzinfo=UTC))])
    played_at = db.matches.list_all(USER)[0].played_at
    assert played_at.tzinfo == ZoneInfo("Europe/Prague")
    assert (played_at.hour, played_at.utcoffset()) == (20, timedelta(hours=2))  # summer time
    db.days.save_manual(
        USER,
        DayRecord(day=DAY, bedtime=datetime(2026, 7, 1, 21, 0, tzinfo=UTC)),
        ["bedtime"],
    )
    bedtime = db.days.get(USER, DAY)
    assert bedtime is not None
    assert bedtime.bedtime is not None
    assert bedtime.bedtime.tzinfo == ZoneInfo("Europe/Prague")
    assert bedtime.bedtime.hour == 23


def test_naive_datetimes_are_rejected(db: Database) -> None:
    naive = datetime(2026, 12, 1, 20, 0)
    with pytest.raises(ValueError, match="Naive"):
        db.matches.upsert_many(USER, [make_match(played_at=naive)])
    with pytest.raises(ValueError, match="Naive"):
        db.days.save_manual(USER, DayRecord(day=DAY, bedtime=naive), ["bedtime"])
    with pytest.raises(ValueError, match="Naive"):  # not a TypeError from mixing with aware
        db.days.merge_synced(
            USER,
            [
                DayRecord(
                    day=DAY, bedtime=naive, wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE)
                )
            ],
        )
    with pytest.raises(ValueError, match="Naive"):
        db.sync_state.set_last_sync(USER, "suunto", naive)
    assert db.matches.list_all(USER) == []
    assert db.days.get(USER, DAY) is None


def test_sync_state(db: Database) -> None:
    assert db.sync_state.get_last_sync(USER, "suunto") is None
    first = datetime(2026, 12, 1, 8, 0, tzinfo=PRAGUE)
    second = first + timedelta(days=1)
    db.sync_state.set_last_sync(USER, "suunto", first)
    db.sync_state.set_last_sync(USER, "suunto", second)
    assert db.sync_state.get_last_sync(USER, "suunto") == second
    assert db.sync_state.get_last_sync(USER, "faceit") is None


def test_save_manual_workouts_is_atomic(db: Database) -> None:
    original = [_suunto(DAY, "endurance", 40)]
    db.workouts.merge_synced(USER, DAY, original)
    invalid = [_manual(DAY, "strength", 30), _manual(DAY, "strength", -1)]
    with pytest.raises(sqlite3.IntegrityError):
        db.workouts.save_manual(USER, DAY, invalid)
    assert db.workouts.list_range(USER, DAY, DAY) == original  # delete was rolled back


def test_workouts_must_match_day_and_path(db: Database) -> None:
    with pytest.raises(ValueError, match="must be on"):
        db.workouts.save_manual(USER, DAY, [_manual(date(2026, 12, 2), "endurance", 10)])
    with pytest.raises(ValueError, match="not be manual"):
        db.workouts.merge_synced(USER, DAY, [_manual(DAY, "endurance", 10)])
    with pytest.raises(ValueError, match="be manual"):
        db.workouts.save_manual(USER, DAY, [_suunto(DAY, "endurance", 10)])


def test_a_workouts_activity_is_stored_and_returned(db: Database) -> None:
    run = WorkoutRecord(DAY, "endurance", 40, "suunto", "RUNNING")
    db.workouts.merge_synced(USER, DAY, [run])
    assert db.workouts.list_range(USER, DAY, DAY) == [run]
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "strength", 20)])
    assert db.workouts.list_range(USER, DAY, DAY)[0].activity is None


def _activity(day: date, type_: str, activity: str, minutes: int = 30) -> WorkoutRecord:
    return WorkoutRecord(day, type_, minutes, "suunto", activity)


def test_workouts_that_do_not_count_are_stored_but_not_totalled(db: Database) -> None:
    db.workouts.merge_synced(
        USER, DAY, [_activity(DAY, "endurance", "RUNNING", 40), _activity(DAY, "other", "OTHER_1")]
    )
    assert len(db.workouts.list_range(USER, DAY, DAY)) == 2  # both are stored
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (40, 0)


def test_a_day_with_only_uncounted_workouts_does_not_appear(db: Database) -> None:
    db.workouts.merge_synced(USER, DAY, [_activity(DAY, "other", "BALLGAMES")])
    assert db.days.get(USER, DAY) is None
    assert db.days.list_range(USER, DAY, DAY) == []


def test_reclassify_makes_stored_workouts_count_without_a_sync(db: Database) -> None:
    db.workouts.merge_synced(USER, DAY, [_activity(DAY, "other", "INDOOR", 53)])
    db.workouts.save_manual("bob", DAY, [_manual(DAY, "strength", 10)])
    changed = db.workouts.reclassify(USER, lambda name: "strength" if name == "INDOOR" else "other")
    assert changed == 1
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (0, 53)
    assert db.workouts.reclassify(USER, lambda name: "strength") == 0  # already so


def test_a_synced_workout_that_starts_to_count_replaces_the_manual_one_of_its_type(
    db: Database,
) -> None:
    other_day = date(2026, 12, 2)
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "endurance", 30)])
    db.workouts.merge_synced(USER, DAY, [_activity(DAY, "other", "YOGA", 60)])  # manual is kept
    db.workouts.save_manual(USER, other_day, [_manual(other_day, "strength", 15)])
    db.workouts.merge_synced(USER, other_day, [_activity(other_day, "other", "YOGA", 20)])
    assert db.workouts.reclassify(USER, lambda name: "endurance") == 2
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (60, 0)  # not 90
    assert db.workouts.list_range(USER, DAY, DAY) == [_activity(DAY, "endurance", "YOGA", 60)]
    # the other day's manual strength is a different type: it stays
    kept = db.days.get(USER, other_day)
    assert kept is not None
    assert (kept.endurance_min, kept.strength_min) == (20, 15)


def test_reclassify_can_stop_counting_an_activity_and_skips_manual_and_other_users(
    db: Database,
) -> None:
    db.workouts.merge_synced(USER, DAY, [_activity(DAY, "endurance", "WALKING", 30)])
    db.workouts.merge_synced("bob", DAY, [_activity(DAY, "endurance", "WALKING", 30)])
    db.workouts.save_manual(USER, date(2026, 12, 2), [_manual(date(2026, 12, 2), "endurance", 20)])
    assert db.workouts.reclassify(USER, lambda name: "other") == 1
    assert db.days.get(USER, DAY) is None
    assert db.days.get("bob", DAY) is not None
    other = db.days.get(USER, date(2026, 12, 2))
    assert other is not None and other.endurance_min == 20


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


def test_earliest_match_is_read_without_loading_all(db: Database) -> None:
    assert db.matches.earliest_played_at(USER) is None
    early, late = make_match("m1", hour=9), make_match("m2", hour=21)
    db.matches.upsert_many(USER, [late, early])
    assert db.matches.earliest_played_at(USER) == early.played_at


def test_sleep_hours_is_real_elapsed_time_across_dst(db: Database) -> None:
    prague = ZoneInfo("Europe/Prague")
    spring, autumn = date(2026, 3, 29), date(2026, 10, 25)  # the nights the clocks change
    for day, hours in ((spring, 7.0), (autumn, 9.0)):
        record = DayRecord(
            day=day,
            bedtime=datetime.combine(day - timedelta(days=1), time(23, 0), tzinfo=prague),
            wake_time=datetime.combine(day, time(7, 0), tzinfo=prague),
        )
        db.days.save_manual(USER, record, ["bedtime", "wake_time"])
        stored = db.days.get(USER, day)
        assert stored is not None
        assert stored.sleep_hours == hours


def test_wake_before_bedtime_in_real_time_is_refused_across_dst(db: Database) -> None:
    prague = ZoneInfo("Europe/Prague")
    day = date(2026, 3, 29)
    record = DayRecord(  # 03:10 (CEST) is 01:10 UTC, before 02:50 CET = 01:50 UTC
        day=day,
        bedtime=datetime(2026, 3, 29, 2, 50, tzinfo=prague),
        wake_time=datetime(2026, 3, 29, 3, 10, tzinfo=prague),
    )
    with pytest.raises(ValueError, match="after bedtime"):
        db.days.save_manual(USER, record, ["bedtime", "wake_time"])


def test_zero_minute_workout_is_stored_and_counts_as_logged(db: Database) -> None:
    db.workouts.save_manual(USER, DAY, [_manual(DAY, "endurance", 0)])
    stored = db.days.get(USER, DAY)
    assert stored is not None
    assert (stored.endurance_min, stored.strength_min) == (0, 0)


def test_v2_database_is_migrated_to_allow_zero_minute_workouts(tmp_path: Path) -> None:
    path = tmp_path / "v2.sqlite"
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.executescript(  # turn it back into a version 2 database: the old workouts table
        """
        DROP INDEX idx_workouts_user_day;
        DROP TABLE workouts;
        ALTER TABLE matches DROP COLUMN rounds_won;
        ALTER TABLE days DROP COLUMN sleep_quality;
        CREATE TABLE workouts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, day TEXT NOT NULL,
            type TEXT NOT NULL, minutes INTEGER NOT NULL CHECK (minutes > 0),
            source TEXT NOT NULL
        );
        CREATE INDEX idx_workouts_user_day ON workouts (user_id, day);
        INSERT INTO workouts (user_id, day, type, minutes, source)
            VALUES ('local', '2026-12-01', 'endurance', 45, 'suunto');
        PRAGMA user_version = 2;
        """
    )
    conn.close()
    with Database(path) as migrated:
        assert [(w.type, w.minutes) for w in migrated.workouts.list_range(USER, DAY, DAY)] == [
            ("endurance", 45)
        ]
        migrated.workouts.save_manual(USER, DAY, [_manual(DAY, "strength", 0)])  # now allowed
    assert _user_version(path) == schema.SCHEMA_VERSION


def test_settings_are_stored_per_user_and_overwritten(db: Database) -> None:
    assert db.settings.get(USER, "theme") is None
    db.settings.set(USER, "theme", "Midnight")
    db.settings.set(USER, "theme", "Ember")
    db.settings.set("someone-else", "theme", "Gruvbox")
    assert db.settings.get(USER, "theme") == "Ember"
    assert db.settings.get("someone-else", "theme") == "Gruvbox"


def test_a_version_7_database_gets_the_settings_table(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE sync_state (user_id TEXT NOT NULL, source TEXT NOT NULL,"
        " last_synced_at TEXT NOT NULL, PRIMARY KEY (user_id, source));"
        " PRAGMA user_version = 7;"
    )
    conn.close()
    with Database(path) as migrated:
        migrated.settings.set(USER, "theme", "Ember")
        assert migrated.settings.get(USER, "theme") == "Ember"
    assert _user_version(path) == schema.SCHEMA_VERSION
