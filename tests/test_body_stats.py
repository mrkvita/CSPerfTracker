from datetime import date, timedelta

import pytest

from analysis.body_stats import BodyCard, body_cards
from core.models import DayRecord

TODAY = date(2026, 12, 20)


def day(offset: int, **fields: float) -> DayRecord:
    return DayRecord(day=TODAY - timedelta(days=offset), source="suunto", **fields)  # type: ignore[arg-type]


def card(cards: list[BodyCard], key: str) -> BodyCard:
    return next(c for c in cards if c.key == key)


def test_average_change_and_series_over_the_period() -> None:
    days = [day(0, hrv_avg=50.0), day(2, hrv_avg=70.0), day(8, hrv_avg=40.0)]
    hrv = card(body_cards(days, TODAY, 7), "hrv")
    assert hrv.value == "60 ms"
    assert hrv.series == [70.0, 50.0]  # oldest first; the day 8 days back is the period before
    assert hrv.change == "+20 ms"  # against the 40 of the 7 days before


def test_no_value_in_the_period_shows_a_dash() -> None:
    steps = card(body_cards([day(0, hrv_avg=50.0)], TODAY, 7), "steps")
    assert steps.value == "-"
    assert steps.change is None
    assert steps.series == []


def test_quality_is_a_percentage_with_a_level() -> None:
    quality = card(body_cards([day(1, sleep_quality=0.8)], TODAY, 7), "quality")
    assert quality.value == "80%"
    assert quality.level == "good"


def test_all_days_has_no_change() -> None:
    cards = body_cards([day(0, sleep_hr_avg=55.0), day(400, sleep_hr_avg=60.0)], TODAY, None)
    hr = card(cards, "hr")
    assert hr.value == "58 bpm"
    assert hr.change is None
    assert hr.lower_is_better


@pytest.mark.parametrize("length", [7, 30])
def test_days_after_today_are_left_out(length: int) -> None:
    future = DayRecord(day=TODAY + timedelta(days=1), steps=9999, source="suunto")
    assert card(body_cards([future], TODAY, length), "steps").value == "-"
