from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from analysis.correlate import Correlation, daily_adr, pearson, sleep_vs_adr
from core.models import DayRecord, MatchRecord

PRAGUE = timezone(timedelta(hours=1))


def match(day: int, hour: int, rounds: int, adr: float | None) -> MatchRecord:
    return MatchRecord(
        match_id=f"{day}-{hour}",
        played_at=datetime(2026, 12, day, hour, 0, tzinfo=PRAGUE),
        map="de_mirage",
        rounds=rounds,
        kills=10,
        deaths=10,
        assists=0,
        adr=adr,
        hs_pct=None,
        won=True,
        rating=None,
        kast=None,
        source="faceit",
    )


def test_daily_adr_is_weighted_by_rounds() -> None:
    result = daily_adr([match(1, 10, 10, 60.0), match(1, 12, 30, 100.0)])
    assert result == {date(2026, 12, 1): pytest.approx(90.0)}


def test_daily_adr_groups_by_local_day_and_skips_missing_adr() -> None:
    result = daily_adr([match(1, 23, 20, 70.0), match(2, 0, 20, 90.0), match(2, 1, 20, None)])
    assert result == {date(2026, 12, 1): 70.0, date(2026, 12, 2): 90.0}


def test_daily_adr_empty() -> None:
    assert daily_adr([]) == {}


def test_sleep_vs_adr_keeps_only_days_with_both() -> None:
    days = [
        DayRecord(day=date(2026, 12, 1), sleep_hours=7.5),
        DayRecord(day=date(2026, 12, 2), sleep_hours=None),
        DayRecord(day=date(2026, 12, 3), sleep_hours=6.0),  # no matches that day
    ]
    adr = {date(2026, 12, 1): 80.0, date(2026, 12, 2): 70.0}
    table = sleep_vs_adr(days, adr)
    assert table.to_dict("records") == [{"day": date(2026, 12, 1), "sleep_hours": 7.5, "adr": 80.0}]


def test_sleep_vs_adr_empty_keeps_columns() -> None:
    assert list(sleep_vs_adr([], {}).columns) == ["day", "sleep_hours", "adr"]


def test_pearson_perfect_line() -> None:
    result = pearson(pd.Series([1.0, 2.0, 3.0]), pd.Series([2.0, 4.0, 6.0]))
    assert result is not None
    assert result.n == 3
    assert result.r == pytest.approx(1.0)


def test_pearson_negative_and_ignores_missing_pairs() -> None:
    result = pearson(pd.Series([1.0, 2.0, 3.0, None]), pd.Series([3.0, 2.0, 1.0, 5.0]))
    assert result == Correlation(r=pytest.approx(-1.0), n=3)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("x", "y"),
    [([1.0], [2.0]), ([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]), ([], [])],
)
def test_pearson_undefined(x: list[float], y: list[float]) -> None:
    assert pearson(pd.Series(x, dtype=float), pd.Series(y, dtype=float)) is None


@pytest.mark.parametrize(
    ("r", "word"),
    [(0.05, "None"), (-0.2, "Weak"), (0.4, "Moderate"), (-0.6, "Strong"), (0.97, "Very strong")],
)
def test_strength_words_ignore_sign(r: float, word: str) -> None:
    assert Correlation(r=r, n=20).strength == word


def test_sentence_reads_direction() -> None:
    assert Correlation(0.5, 20).sentence("sleep", "ADR") == (
        "On days with more sleep, your ADR tends to be higher."
    )
    assert "lower" in Correlation(-0.5, 20).sentence("sleep", "ADR")
    assert Correlation(0.02, 20).sentence("sleep", "ADR") == (
        "No clear link between sleep and your ADR."
    )


def test_reliable_needs_enough_days() -> None:
    assert not Correlation(0.5, 13).reliable
    assert Correlation(0.5, 14).reliable
