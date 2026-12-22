from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pandas as pd
import pytest

from analysis.correlate import (
    FACTORS,
    Correlation,
    Factor,
    factor_vs_stat,
    gaming_day,
    pearson,
)
from core.models import DayRecord

PRAGUE = timezone(timedelta(hours=1))


def test_gaming_day_cutoff_is_five_in_the_morning() -> None:
    assert gaming_day(datetime(2026, 12, 2, 4, 59, tzinfo=PRAGUE)) == date(2026, 12, 1)
    assert gaming_day(datetime(2026, 12, 2, 5, 0, tzinfo=PRAGUE)) == date(2026, 12, 2)
    assert gaming_day(datetime(2026, 1, 1, 0, 30, tzinfo=PRAGUE)) == date(2025, 12, 31)


def day(d: int, **fields: Any) -> DayRecord:
    return replace(DayRecord(day=date(2026, 12, d)), **fields)


def factor(label: str) -> Factor:
    return next(f for f in FACTORS if f.label == label)


def test_factor_vs_stat_keeps_only_days_with_both() -> None:
    days = [
        day(1, sleep_hours=7.5),
        day(2, sleep_hours=None),
        day(3, sleep_hours=6.0),  # no matches that day
    ]
    stat = {date(2026, 12, 1): 80.0, date(2026, 12, 2): 70.0}
    table = factor_vs_stat(days, stat, factor("Sleep (h)"))
    assert table.to_dict("records") == [{"day": date(2026, 12, 1), "factor": 7.5, "stat": 80.0}]


def test_factor_vs_stat_empty_keeps_columns() -> None:
    assert list(factor_vs_stat([], {}, FACTORS[0]).columns) == ["day", "factor", "stat"]


def test_factor_vs_stat_is_sorted_by_day() -> None:
    days = [day(3, mood=4), day(1, mood=2)]
    stat = {date(2026, 12, 1): 1.0, date(2026, 12, 3): 2.0}
    table = factor_vs_stat(days, stat, factor("Mood (1-5)"))
    assert list(table["day"]) == [date(2026, 12, 1), date(2026, 12, 3)]


def test_missing_values_are_left_out() -> None:
    stat = {date(2026, 12, 1): 80.0}
    for label in (
        "Sleep (h)",
        "Fall asleep time",
        "Wake-up time",
        "Steps",
        "Sleep quality (Suunto, 0-1)",
    ):
        assert factor_vs_stat([day(1)], stat, factor(label)).empty


def test_not_logged_counts_as_the_default() -> None:
    """Coffee, mood, warm-up and workouts that were not logged count as No, Normal and 0 minutes."""
    stat = {date(2026, 12, 1): 80.0}
    expected = {
        "Coffee (0 = no, 1 = yes)": 0.0,
        "Mood (1-5)": 3.0,
        "Warm-up (min)": 0.0,
        "Endurance (min)": 0.0,
        "Strength (min)": 0.0,
    }
    for label, value in expected.items():
        assert list(factor_vs_stat([day(1)], stat, factor(label))["factor"]) == [value]


def test_every_factor_reads_its_day_field() -> None:
    record = DayRecord(
        day=date(2026, 12, 1),
        bedtime=datetime(2026, 11, 30, 23, 30, tzinfo=PRAGUE),
        wake_time=datetime(2026, 12, 1, 7, 15, tzinfo=PRAGUE),
        sleep_hours=7.75,
        coffee=True,
        mood=4,
        warmup_min=20,
        endurance_min=45,
        strength_min=0,
        sleep_quality=0.62,
        deep_sleep_min=95.0,
        rem_sleep_min=110.5,
        sleep_hr_avg=52.0,
        hrv_avg=61.3,
        steps=8400,
    )
    values = {f.label: f.value(record) for f in FACTORS}
    assert values == {
        "Sleep (h)": 7.75,
        "Fall asleep time": pytest.approx(-0.5),
        "Wake-up time": pytest.approx(7.25),
        "Coffee (0 = no, 1 = yes)": 1.0,
        "Mood (1-5)": 4,
        "Warm-up (min)": 20,
        "Endurance (min)": 45,
        "Strength (min)": 0,
        "Sleep quality (Suunto, 0-1)": 0.62,
        "Deep sleep (min)": 95.0,
        "REM sleep (min)": 110.5,
        "Sleep heart rate (bpm)": 52.0,
        "HRV in sleep (ms)": 61.3,
        "Steps": 8400,
    }


@pytest.mark.parametrize(("hour", "minute", "expected"), [(23, 0, -1.0), (0, 30, 0.5), (3, 0, 3.0)])
def test_fall_asleep_time_is_smooth_across_midnight(
    hour: int, minute: int, expected: float
) -> None:
    moment = datetime(2026, 12, 1, hour, minute, tzinfo=PRAGUE)
    assert factor("Fall asleep time").value(day(1, bedtime=moment)) == expected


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
    assert Correlation(0.5, 40, p_value=0.001).sentence("more sleep", "ADR") == (
        "On days with more sleep, your ADR tends to be higher."
    )
    assert "lower" in Correlation(-0.5, 40, p_value=0.001).sentence("more sleep", "ADR")


def test_sentence_is_weaker_below_the_trust_bar() -> None:
    text = Correlation(-0.6, 8, p_value=0.11).sentence("more sleep", "ADR")
    assert text.startswith("Early sign only")
    assert "lower" in text
    assert "Not proven yet" in text


def test_sentence_for_a_yes_no_factor() -> None:
    assert Correlation(0.5, 40, p_value=0.001).sentence("coffee", "K/D") == (
        "On days with coffee, your K/D tends to be higher."
    )


def test_sentence_without_link() -> None:
    assert Correlation(0.02, 40, p_value=0.9).sentence("more sleep", "ADR") == (
        "No clear link between sleep and your ADR."
    )
    assert "between coffee and" in Correlation(0.02, 40, p_value=0.9).sentence("coffee", "ADR")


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
