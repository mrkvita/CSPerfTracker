import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from analysis.summary import summarize
from core.db import Database
from core.models import DayRecord, MatchRecord, WorkoutRecord
from core.refresh import DAY_SYNC_OVERLAP, refresh_matches, sync_days

USER = "local"
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
PRAGUE = timezone(timedelta(hours=1))


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    with Database(tmp_path / "test.sqlite") as database:
        yield database


def match(match_id: str, hour: int, **overrides: object) -> MatchRecord:
    fields: dict[str, object] = {
        "match_id": match_id,
        "played_at": datetime(2026, 12, 1, hour, 0, tzinfo=PRAGUE),
        "map": "de_mirage",
        "rounds": 20,
        "kills": 20,
        "deaths": 10,
        "assists": 2,
        "adr": 80.0,
        "hs_pct": 50.0,
        "won": True,
        "rating": None,
        "kast": None,
        "source": "faceit",
        "rounds_won": 13,
    }
    fields.update(overrides)
    return MatchRecord(**fields)  # type: ignore[arg-type]


class PlainSource:
    """A match source without Elo."""

    def __init__(self, matches: list[MatchRecord]) -> None:
        self.matches = matches
        self.since: list[datetime | None] = []

    def fetch_matches(self, since: datetime | None) -> list[MatchRecord]:
        self.since.append(since)
        return [m for m in self.matches if since is None or m.played_at >= since]


class EloAwareSource(PlainSource):
    def __init__(self, matches: list[MatchRecord], elo: int | None) -> None:
        super().__init__(matches)
        self.elo = elo

    def fetch_elo(self) -> int | None:
        return self.elo


def test_first_refresh_stores_matches_elo_and_sync_time(db: Database) -> None:
    source = EloAwareSource([match("a", 10), match("b", 11)], elo=2100)
    result = refresh_matches(db, source, "faceit", USER, NOW)
    assert (result.new_matches, result.elo) == (2, 2100)
    assert source.since == [None]
    assert [m.match_id for m in db.matches.list_all(USER)] == ["a", "b"]
    latest = db.elo.latest(USER)
    assert latest is not None
    assert (latest.elo, latest.taken_at) == (2100, NOW)
    assert db.sync_state.get_last_sync(USER, "faceit") == NOW


def test_second_refresh_is_incremental_and_counts_only_new(db: Database) -> None:
    source = PlainSource([match("a", 10), match("b", 11)])
    refresh_matches(db, source, "faceit", USER, NOW)
    source.matches.append(match("c", 12))
    result = refresh_matches(db, source, "faceit", USER, NOW + timedelta(hours=1))
    assert result.new_matches == 1  # "b" came back at the boundary but was already stored
    assert source.since[1] == match("b", 11).played_at  # asked from the newest stored match
    assert len(db.matches.list_all(USER)) == 3


def test_a_source_that_was_never_synced_is_read_in_full_even_with_stored_matches(
    db: Database,
) -> None:
    # as after a migration that cleared the sync time: matches stored, without a score
    db.matches.upsert_many(USER, [match("a", 10, rounds_won=None), match("b", 11, rounds_won=None)])
    source = PlainSource([match("a", 10), match("b", 11)])
    result = refresh_matches(db, source, "faceit", USER, NOW)
    assert source.since == [None]  # the whole history, not only what is newer
    assert result.new_matches == 0
    assert [m.rounds_won for m in db.matches.list_all(USER)] == [13, 13]
    refresh_matches(db, source, "faceit", USER, NOW)
    assert source.since[1] == match("b", 11).played_at  # synced now: incremental again


def test_a_match_without_a_score_does_not_force_full_reads(db: Database) -> None:
    source = PlainSource([match("a", 10), match("b", 11, rounds_won=None)])
    for _ in range(3):
        refresh_matches(db, source, "faceit", USER, NOW)
    assert source.since == [None, match("b", 11).played_at, match("b", 11).played_at]


def test_a_duplicate_in_the_fetched_list_counts_once(db: Database) -> None:
    source = PlainSource([match("a", 10), match("a", 10), match("b", 11)])
    assert refresh_matches(db, source, "faceit", USER, NOW).new_matches == 2


def test_failed_write_rolls_back_the_whole_refresh(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db.sync_state, "set_last_sync", broken)  # the last of the three writes
    with pytest.raises(sqlite3.OperationalError):
        refresh_matches(db, EloAwareSource([match("a", 10)], elo=2100), "faceit", USER, NOW)
    assert db.matches.list_all(USER) == []  # matches and Elo snapshot were not kept
    assert db.elo.list_all(USER) == []
    monkeypatch.undo()  # the database is healthy again
    # ...so repeating the refresh works and counts the match as new
    result = refresh_matches(db, EloAwareSource([match("a", 10)], elo=2100), "faceit", USER, NOW)
    assert result.new_matches == 1


def test_source_without_elo_stores_no_snapshot(db: Database) -> None:
    result = refresh_matches(db, PlainSource([match("a", 10)]), "faceit", USER, NOW)
    assert result.elo is None
    assert db.elo.list_all(USER) == []


def test_no_elo_from_source_stores_no_snapshot(db: Database) -> None:
    refresh_matches(db, EloAwareSource([], elo=None), "faceit", USER, NOW)
    assert db.elo.list_all(USER) == []


def test_failed_fetch_writes_nothing(db: Database) -> None:
    class Failing(PlainSource):
        def fetch_matches(self, since: datetime | None) -> list[MatchRecord]:
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        refresh_matches(db, Failing([]), "faceit", USER, NOW)
    assert db.sync_state.get_last_sync(USER, "faceit") is None


def test_elo_snapshots_accumulate_in_order(db: Database) -> None:
    db.elo.add(USER, NOW + timedelta(days=1), 2150)
    db.elo.add(USER, NOW, 2100)
    assert [s.elo for s in db.elo.list_all(USER)] == [2100, 2150]
    latest = db.elo.latest(USER)
    assert latest is not None
    assert latest.elo == 2150
    assert db.elo.list_all("someone-else") == []


def test_summary_is_totals_based() -> None:
    assert summarize([]) is None
    summary = summarize(
        [
            match("a", 10, rounds=10, kills=10, deaths=10, adr=100.0, hs_pct=50.0),
            match("b", 11, rounds=30, kills=30, deaths=10, adr=60.0, hs_pct=10.0, won=False),
        ]
    )
    assert summary is not None
    assert summary.matches == 2
    assert summary.win_rate == 50
    assert summary.kd == 2.0
    assert summary.kr == 1.0
    assert summary.adr == pytest.approx(70.0)  # (100*10 + 60*30) / 40
    assert summary.hs_pct == pytest.approx(20.0)  # (50*10 + 10*30) / 40


def test_summary_handles_matches_with_zero_rounds() -> None:
    summary = summarize([match("a", 10, rounds=0, kills=0, deaths=0, assists=0, adr=50.0)])
    assert summary is not None
    assert summary.kr is None
    assert summary.adr is None  # no rounds to weight by
    assert summary.kd is None


def test_summary_handles_missing_values_and_no_deaths() -> None:
    summary = summarize([match("a", 10, deaths=0, adr=None, hs_pct=None)])
    assert summary is not None
    assert (summary.kd, summary.adr, summary.hs_pct) == (None, None, None)


class FakeDaySource:
    def __init__(self, days: list[DayRecord], workouts: list[WorkoutRecord] | None = None) -> None:
        self.days = days
        self.workouts = workouts or []
        self.since: list[datetime | None] = []

    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        self.since.append(since)
        return self.days, self.workouts


SLEEP_DAY = date(2026, 12, 14)


def night(**overrides: object) -> DayRecord:
    fields: dict[str, object] = {
        "day": SLEEP_DAY,
        "bedtime": datetime(2026, 12, 13, 23, 0, tzinfo=PRAGUE),
        "wake_time": datetime(2026, 12, 14, 7, 0, tzinfo=PRAGUE),
        "sleep_quality": 0.6,
        "source": "suunto",
    }
    fields.update(overrides)
    return DayRecord(**fields)  # type: ignore[arg-type]


def test_first_day_sync_reads_everything_and_stores_it(db: Database) -> None:
    source = FakeDaySource([night()])
    result = sync_days(db, source, "suunto", USER, NOW)
    assert (result.days, result.skipped_until) == (1, None)
    assert source.since == [None]
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None
    assert (stored.sleep_quality, stored.sleep_hours, stored.source) == (
        0.6,
        8.0,
        "merged",
    )  # + defaults
    assert db.sync_state.get_last_sync(USER, "suunto") == NOW


def test_a_second_sync_within_a_day_does_nothing(db: Database) -> None:
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    source = FakeDaySource([night(sleep_quality=0.9)])
    result = sync_days(db, source, "suunto", USER, NOW + timedelta(hours=23))
    assert result.skipped_until == NOW + timedelta(days=1)
    assert source.since == []  # the source was not even asked
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None and stored.sleep_quality == 0.6


def test_a_later_sync_asks_for_a_little_before_the_last_one(db: Database) -> None:
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    later = NOW + timedelta(days=1)
    source = FakeDaySource([night(sleep_quality=0.9)])
    result = sync_days(db, source, "suunto", USER, later)
    assert (result.skipped_until, result.days) == (None, 1)
    assert source.since == [NOW - DAY_SYNC_OVERLAP]
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None and stored.sleep_quality == 0.9
    assert db.sync_state.get_last_sync(USER, "suunto") == later


def test_synced_times_replace_manual_ones(db: Database) -> None:
    manual_wake = datetime(2026, 12, 14, 9, 30, tzinfo=PRAGUE)
    db.days.save_manual(USER, DayRecord(day=SLEEP_DAY, wake_time=manual_wake), {"wake_time"})
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None
    assert (stored.wake_time, stored.sleep_quality, stored.source) == (
        night().wake_time,
        0.6,
        "merged",  # Suunto's values plus the stored defaults of coffee, mood and warm-up
    )
    # the manual wake time is no longer manual; only the stored defaults are
    assert db.days.manual_fields(USER, SLEEP_DAY) == {"coffee", "mood", "warmup_min"}


def test_failed_fetch_changes_nothing_and_can_be_repeated(db: Database) -> None:
    class Failing:
        def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
            raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        sync_days(db, Failing(), "suunto", USER, NOW)
    assert db.sync_state.get_last_sync(USER, "suunto") is None
    assert sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW).days == 1


def test_synced_workouts_are_stored_per_day(db: Database) -> None:
    workout = WorkoutRecord(SLEEP_DAY, "endurance", 40, "suunto")
    result = sync_days(db, FakeDaySource([night()], [workout]), "suunto", USER, NOW)
    assert db.workouts.list_range(USER, SLEEP_DAY, SLEEP_DAY) == [workout]
    assert result.workouts == 1


def test_synced_workouts_replace_manual_ones_of_the_same_type_only(db: Database) -> None:
    db.workouts.save_manual(
        USER,
        SLEEP_DAY,
        [
            WorkoutRecord(SLEEP_DAY, "endurance", 10, "manual"),
            WorkoutRecord(SLEEP_DAY, "strength", 25, "manual"),
        ],
    )
    synced = WorkoutRecord(SLEEP_DAY, "endurance", 40, "suunto")
    sync_days(db, FakeDaySource([night()], [synced]), "suunto", USER, NOW)
    assert db.workouts.list_range(USER, SLEEP_DAY, SLEEP_DAY) == [
        WorkoutRecord(SLEEP_DAY, "strength", 25, "manual"),
        synced,
    ]


class WindowedDaySource(FakeDaySource):
    """Like the real source: only days from the day of `since` onwards."""

    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        self.since.append(since)
        return [d for d in self.days if since is None or d.day >= since.date()], []


def test_a_cleared_day_is_refilled_even_when_it_is_older_than_the_window(db: Database) -> None:
    old = date(2026, 12, 2)
    source = WindowedDaySource([night(day=old, sleep_quality=0.7), night()])
    sync_days(db, source, "suunto", USER, NOW)
    db.days.save_manual(USER, DayRecord(day=old), {"bedtime", "wake_time"})  # cleared by hand
    cleared = db.days.get(USER, old)
    assert cleared is not None and cleared.bedtime is None
    sync_days(db, source, "suunto", USER, NOW + timedelta(days=1))
    refilled = db.days.get(USER, old)
    assert refilled is not None and refilled.bedtime is not None
    assert source.since[-1] is not None and source.since[-1].date() == old


def test_days_with_steps_but_no_sleep_do_not_widen_the_window(db: Database) -> None:
    steps_only = DayRecord(day=date(2026, 11, 2), steps=4000, source="suunto")
    source = WindowedDaySource([steps_only, night()])
    sync_days(db, source, "suunto", USER, NOW)
    sync_days(db, source, "suunto", USER, NOW + timedelta(days=1))
    assert source.since[-1] == NOW - DAY_SYNC_OVERLAP  # not reaching back to Nov 2


def test_days_before_the_first_suunto_day_do_not_widen_the_window(db: Database) -> None:
    db.days.save_manual(USER, DayRecord(day=date(2025, 1, 5), mood=3), {"mood"})  # no watch yet
    source = WindowedDaySource([night()])
    sync_days(db, source, "suunto", USER, NOW)
    sync_days(db, source, "suunto", USER, NOW + timedelta(days=1))
    assert source.since[-1] == NOW + timedelta(days=1) - DAY_SYNC_OVERLAP - timedelta(days=1)


def test_the_window_reaches_a_week_back() -> None:
    assert timedelta(days=7) == DAY_SYNC_OVERLAP


def test_sync_everything_reads_all_history_and_ignores_the_daily_limit(db: Database) -> None:
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    source = FakeDaySource([night(sleep_quality=0.8)])
    result = sync_days(db, source, "suunto", USER, NOW + timedelta(hours=1), full=True)
    assert (result.skipped_until, result.days) == (None, 1)
    assert source.since == [None]
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None and stored.sleep_quality == 0.8


def test_a_sync_stores_the_defaults_of_the_days_it_brings(db: Database) -> None:
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None
    assert (stored.coffee, stored.mood, stored.warmup_min) == (False, 3, 0)
    assert db.days.manual_fields(USER, SLEEP_DAY) == {"coffee", "mood", "warmup_min"}


def test_a_sync_keeps_coffee_mood_and_warm_up_entered_by_hand(db: Database) -> None:
    db.days.save_manual(
        USER,
        DayRecord(day=SLEEP_DAY, coffee=True, mood=5, warmup_min=15),
        {"coffee", "mood", "warmup_min"},
    )
    sync_days(db, FakeDaySource([night()]), "suunto", USER, NOW)
    stored = db.days.get(USER, SLEEP_DAY)
    assert stored is not None
    assert (stored.coffee, stored.mood, stored.warmup_min) == (True, 5, 15)
