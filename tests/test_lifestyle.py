from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest

from analysis.lifestyle import (
    WEIGHTS,
    lifestyle_scores,
    min_max,
    mood_score,
    regularity_score,
    sleep_score,
)
from core.models import DayRecord

PRAGUE = timezone(timedelta(hours=1))
START = date(2026, 11, 1)


def test_weights_add_up_to_one() -> None:
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (4, 0.0),
        (3, 0.0),
        (5.5, 0.5),
        (7, 1.0),
        (8, 1.0),
        (9, 1.0),
        (10.5, 0.75),
        (12, 0.5),
        (15, 0.5),
    ],
)
def test_sleep_score(hours: float, expected: float) -> None:
    assert sleep_score(hours) == pytest.approx(expected)


def test_mood_score_maps_one_to_five_onto_zero_to_one() -> None:
    assert [mood_score(m) for m in range(1, 6)] == [0.0, 0.25, 0.5, 0.75, 1.0]


@pytest.mark.parametrize(("distance", "expected"), [(0, 1.0), (1, 0.5), (2, 0.0), (5, 0.0)])
def test_regularity_score(distance: float, expected: float) -> None:
    assert regularity_score(distance) == expected


def test_min_max_and_single_value() -> None:
    assert min_max(10, 0, 20) == 0.5
    assert min_max(0, 0, 20) == 0.0
    assert min_max(20, 0, 20) == 1.0
    assert min_max(5, 5, 5) == 0.5


def full_day(offset: int, **fields: Any) -> DayRecord:
    """A day with every required input: asleep 23:00, up 07:00 (so 8 h), mood 5, coffee yes."""
    d = START + timedelta(days=offset)
    base = DayRecord(
        day=d,
        bedtime=datetime(d.year, d.month, d.day, 23, 0, tzinfo=PRAGUE) - timedelta(days=1),
        wake_time=datetime(d.year, d.month, d.day, 7, 0, tzinfo=PRAGUE),
        sleep_hours=8.0,
        coffee=True,
        mood=5,
    )
    return replace(base, **fields)


def week(count: int = 9) -> list[DayRecord]:
    return [full_day(i) for i in range(count)]


def test_needs_enough_earlier_days_for_the_usual_times() -> None:
    scores = lifestyle_scores(week(9))
    # Day 7 is the first with 7 earlier logged days.
    assert sorted(scores) == [START + timedelta(days=7), START + timedelta(days=8)]


def test_score_of_a_perfect_regular_day_without_workouts() -> None:
    # sleep, bedtime, wake, mood, coffee = 1; warm-up all 0 so min-max is neutral (0.5).
    # Weights without workouts: 0.17*4 + 0.07 + 0.17*0.5 over 0.92 in total.
    score = lifestyle_scores(week())[START + timedelta(days=8)]
    assert score == pytest.approx((0.17 * 4 + 0.07 + 0.17 * 0.5) / 0.92)


def test_missing_required_input_means_no_score() -> None:
    for field in ("sleep_hours", "bedtime", "wake_time"):
        days = week()
        cleared: dict[str, Any] = {field: None}
        days[8] = replace(days[8], **cleared)
        assert START + timedelta(days=8) not in lifestyle_scores(days)


def test_unlogged_coffee_and_mood_count_as_no_and_normal() -> None:
    days = week()
    day = START + timedelta(days=8)
    days[8] = replace(days[8], coffee=False, mood=3)
    expected = lifestyle_scores(days)[day]
    days[8] = replace(days[8], coffee=None, mood=None)
    assert lifestyle_scores(days)[day] == pytest.approx(expected)


def test_rest_days_are_left_out_not_scored_zero() -> None:
    days = week()
    base = lifestyle_scores(days)[START + timedelta(days=8)]
    days[8] = replace(days[8], endurance_min=0, strength_min=0)
    assert lifestyle_scores(days)[START + timedelta(days=8)] == pytest.approx(base)


def test_workout_is_scaled_over_days_with_training() -> None:
    days = week()
    days[6] = replace(days[6], endurance_min=30)
    days[7] = replace(days[7], endurance_min=90)
    days[8] = replace(days[8], endurance_min=90)  # the longest: scores 1
    without = lifestyle_scores(week())[START + timedelta(days=8)]
    score = lifestyle_scores(days)[START + timedelta(days=8)]
    expected = (without * 0.92 + 0.04 * 1.0) / 0.96
    assert score == pytest.approx(expected)


def test_warmup_scales_between_shortest_and_longest() -> None:
    days = week()
    days[3] = replace(days[3], warmup_min=20)
    days[8] = replace(days[8], warmup_min=20)  # the longest: scores 1
    score = lifestyle_scores(days)[START + timedelta(days=8)]
    assert score == pytest.approx((0.17 * 5 + 0.07) / 0.92)


def test_irregular_bedtime_lowers_the_score() -> None:
    days = week()
    late = days[8].bedtime
    assert late is not None
    days[8] = replace(days[8], bedtime=late + timedelta(hours=1))  # an hour past the usual
    regular = lifestyle_scores(week())[START + timedelta(days=8)]
    assert lifestyle_scores(days)[START + timedelta(days=8)] == pytest.approx(
        regular - 0.17 * 0.5 / 0.92
    )
