from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from analysis.correlate import Correlation, daily_adr, gaming_day, pearson, sleep_vs_adr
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


def test_daily_adr_groups_by_gaming_day_and_skips_missing_adr() -> None:
    result = daily_adr(
        [
            match(1, 23, 20, 70.0),
            match(2, 0, 20, 90.0),
            match(2, 1, 20, None),
            match(2, 9, 20, 50.0),
        ]
    )
    # the 00:00 match still belongs to Dec 1 (it follows Dec 1's sleep), the 09:00 one to Dec 2
    assert result == {date(2026, 12, 1): pytest.approx(80.0), date(2026, 12, 2): 50.0}


def test_gaming_day_cutoff_is_five_in_the_morning() -> None:
    assert gaming_day(datetime(2026, 12, 2, 4, 59, tzinfo=PRAGUE)) == date(2026, 12, 1)
    assert gaming_day(datetime(2026, 12, 2, 5, 0, tzinfo=PRAGUE)) == date(2026, 12, 2)
    assert gaming_day(datetime(2026, 1, 1, 0, 30, tzinfo=PRAGUE)) == date(2025, 12, 31)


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
    assert result.trusted  # a perfect line over 3 days is not luck


def test_pearson_negative_and_ignores_missing_pairs() -> None:
    result = pearson(pd.Series([1.0, 2.0, 3.0, None]), pd.Series([3.0, 2.0, 1.0, 5.0]))
    assert result is not None
    assert result.n == 3
    assert result.r == pytest.approx(-1.0)


@pytest.mark.parametrize(
    ("x", "y"),
    [([1.0], [2.0]), ([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]), ([], [])],
)
def test_pearson_undefined(x: list[float], y: list[float]) -> None:
    assert pearson(pd.Series(x, dtype=float), pd.Series(y, dtype=float)) is None


@pytest.mark.parametrize(
    ("r", "word"),
    [(0.05, "No link"), (-0.2, "Weak"), (0.4, "Moderate"), (-0.6, "Strong"), (0.97, "Very strong")],
)
def test_strength_words_ignore_sign(r: float, word: str) -> None:
    assert Correlation(r=r, n=20, p_value=0.5).strength == word


def test_sentence_is_plain_when_trusted() -> None:
    assert Correlation(0.5, 40, p_value=0.001).sentence("sleep", "ADR") == (
        "On days with more sleep, your ADR tends to be higher."
    )
    assert "lower" in Correlation(-0.5, 40, p_value=0.001).sentence("sleep", "ADR")


def test_sentence_is_weaker_below_the_trust_bar() -> None:
    text = Correlation(-0.6, 8, p_value=0.11).sentence("sleep", "ADR")
    assert text.startswith("Early sign only")
    assert "lower" in text
    assert "Not proven yet" in text


def test_sentence_without_link() -> None:
    assert Correlation(0.02, 40, p_value=0.9).sentence("sleep", "ADR") == (
        "No clear link between sleep and your ADR."
    )


def test_trust_is_one_minus_p_and_bar_is_95_percent() -> None:
    assert Correlation(0.5, 20, p_value=0.04).trust == pytest.approx(0.96)
    assert Correlation(0.5, 20, p_value=0.04).trusted
    assert not Correlation(0.5, 20, p_value=0.06).trusted


def test_pearson_p_value_matches_the_textbook_table() -> None:
    # n=14, |r| = 0.532 is the 5% point of the table (12 degrees of freedom)
    x = pd.Series(range(14), dtype=float)
    noise = [3, -2, 5, 1, -4, 6, -1, 2, -5, 4, 0, -3, 2, -2]
    y = x * 0.5 + pd.Series(noise, dtype=float) * 2
    result = pearson(x, y)
    assert result is not None
    assert (result.p_value < 0.05) == (abs(result.r) > 0.532)


def test_two_days_prove_nothing() -> None:
    result = pearson(pd.Series([1.0, 2.0]), pd.Series([5.0, 9.0]))
    assert result is not None
    assert result.r == pytest.approx(1.0)
    assert result.trust == 0.0


def test_three_days_example_from_real_data_is_not_trusted() -> None:
    # r = -0.97 over 3 days looks near-perfect, yet is only ~85% trust: below the 95% bar
    result = pearson(pd.Series([1.0, 2.0, 3.0]), pd.Series([3.0, 1.0, 0.2]))
    assert result is not None
    assert result.trust == pytest.approx(0.846, abs=0.01)
    assert not result.trusted
