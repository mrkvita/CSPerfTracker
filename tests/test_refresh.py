import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from analysis.summary import summarize
from core.db import Database
from core.models import MatchRecord
from core.refresh import refresh_matches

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
