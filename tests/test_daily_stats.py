from datetime import date, datetime, timedelta, timezone

import pytest

from analysis.daily_stats import (
    ELO_CHANGE,
    MATCH_STATS,
    MatchStat,
    daily_elo_change,
    daily_match_stat,
    daily_stats,
)
from core.db.facades.elo_facade import EloSnapshot
from core.models import MatchRecord

PRAGUE = timezone(timedelta(hours=1))
DEC1 = date(2026, 12, 1)
DEC2 = date(2026, 12, 2)


def stat(label: str) -> MatchStat:
    return next(s for s in MATCH_STATS if s.label == label)


def match(
    day: int,
    hour: int,
    rounds: int = 20,
    adr: float | None = 80.0,
    kills: int = 10,
    deaths: int = 10,
    won: bool = True,
) -> MatchRecord:
    return MatchRecord(
        match_id=f"{day}-{hour}",
        played_at=datetime(2026, 12, day, hour, 0, tzinfo=PRAGUE),
        map="de_mirage",
        rounds=rounds,
        kills=kills,
        deaths=deaths,
        assists=0,
        adr=adr,
        hs_pct=None,
        won=won,
        rating=None,
        kast=None,
        source="faceit",
    )


def snap(day: int, hour: int, elo: int) -> EloSnapshot:
    return EloSnapshot(datetime(2026, 12, day, hour, 0, tzinfo=PRAGUE), elo)


def test_adr_is_weighted_by_rounds() -> None:
    result = daily_match_stat([match(1, 10, 10, 60.0), match(1, 12, 30, 100.0)], stat("ADR"))
    assert result == {DEC1: pytest.approx(90.0)}


def test_adr_groups_by_gaming_day_and_skips_missing_adr() -> None:
    result = daily_match_stat(
        [
            match(1, 23, 20, 70.0),
            match(2, 0, 20, 90.0),
            match(2, 1, 20, None),
            match(2, 9, 20, 50.0),
        ],
        stat("ADR"),
    )
    # the 00:00 match still belongs to Dec 1 (it follows Dec 1's sleep), the 09:00 one to Dec 2
    assert result == {DEC1: pytest.approx(80.0), DEC2: 50.0}


def test_empty() -> None:
    assert daily_match_stat([], stat("ADR")) == {}


def test_kd_and_kr_per_match_then_weighted() -> None:
    matches = [
        match(1, 10, rounds=10, kills=20, deaths=10),
        match(1, 12, rounds=30, kills=15, deaths=30),
    ]
    assert daily_match_stat(matches, stat("K/D"))[DEC1] == pytest.approx((2.0 * 10 + 0.5 * 30) / 40)
    assert daily_match_stat(matches, stat("K/R"))[DEC1] == pytest.approx((2.0 * 10 + 0.5 * 30) / 40)


def test_kd_skips_a_match_without_deaths() -> None:
    result = daily_match_stat(
        [match(1, 10, kills=5, deaths=0), match(1, 12, kills=10, deaths=5)], stat("K/D")
    )
    assert result == {DEC1: 2.0}


def test_win_rate_counts_matches_not_rounds() -> None:
    matches = [match(1, 10, rounds=16, won=True), match(1, 12, rounds=40, won=False)]
    assert daily_match_stat(matches, stat("Win rate %")) == {DEC1: 50.0}


def test_stats_without_any_data_are_not_offered() -> None:
    result = daily_stats([match(1, 10)], [])
    assert "ADR" in result
    assert "Leetify rating" not in result  # FACEIT matches have no rating
    assert "HS %" not in result  # the helper's matches have no HS%
    assert ELO_CHANGE not in result


def test_elo_change_of_a_day_between_two_snapshots() -> None:
    matches = [match(2, 10), match(2, 12)]
    assert daily_elo_change(matches, [snap(1, 20, 1000), snap(2, 22, 1030)]) == {DEC2: 30.0}


def test_elo_change_needs_a_snapshot_on_both_sides() -> None:
    assert daily_elo_change([match(2, 10)], [snap(2, 22, 1030)]) == {}
    assert daily_elo_change([match(2, 10)], [snap(1, 20, 1000)]) == {}


def test_elo_change_is_left_out_when_another_day_is_in_between() -> None:
    # one refresh after two days of play: the 30 points can't be split between the days
    matches = [match(1, 10), match(2, 10)]
    snapshots = [snap(1, 8, 1000), snap(2, 22, 1030)]
    assert daily_elo_change(matches, snapshots) == {}


def test_elo_change_with_a_refresh_after_each_day() -> None:
    matches = [match(1, 10), match(2, 10)]
    snapshots = [snap(1, 8, 1000), snap(1, 22, 1020), snap(2, 22, 1010)]
    assert daily_elo_change(matches, snapshots) == {DEC1: 20.0, DEC2: -10.0}
