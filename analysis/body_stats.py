"""Body stats for the Health page's cards: the averages of the Suunto numbers over a period.

The period is the last N days up to today; the change compares it with the N days before. A metric
with no value in the period shows "-". Which numbers are good or bad is in `analysis/levels.py`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from analysis.levels import Level, level
from core.models import DayRecord


@dataclass(frozen=True)
class BodyMetric:
    key: str  # short name (card key)
    label: str
    value: Callable[[DayRecord], float | None]
    spec: str  # format of the numbers ("0.1f")
    unit: str  # shown after the number, with its space (" h")
    level_metric: str | None = None  # name in `analysis.levels`, None = no good or bad
    lower_is_better: bool = False  # for the color of the change


def _percent(d: DayRecord) -> float | None:
    return None if d.sleep_quality is None else d.sleep_quality * 100


BODY_METRICS: tuple[BodyMetric, ...] = (
    BodyMetric("sleep", "Sleep", lambda d: d.sleep_hours, ".1f", " h", "sleep_h"),
    BodyMetric("quality", "Sleep quality", _percent, ".0f", "%", "sleep_quality_pct"),
    BodyMetric("deep", "Deep sleep", lambda d: d.deep_sleep_min, ".0f", " min"),
    BodyMetric("rem", "REM sleep", lambda d: d.rem_sleep_min, ".0f", " min"),
    BodyMetric("hr", "Sleep heart rate", lambda d: d.sleep_hr_avg, ".0f", " bpm", None, True),
    BodyMetric("hrv", "HRV in sleep", lambda d: d.hrv_avg, ".0f", " ms"),
    BodyMetric("steps", "Steps", lambda d: d.steps, ",.0f", ""),
)


@dataclass(frozen=True)
class BodyCard:
    key: str
    label: str
    value: str  # the average, as text
    change: str | None  # "+0.4 h" against the period before, None when it can't be told
    series: list[float]  # the daily values of the period, oldest first
    level: Level | None
    lower_is_better: bool


def _average(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _values(days: Sequence[DayRecord], metric: BodyMetric, first: date, last: date) -> list[float]:
    """The metric's daily values from `first` to `last` (inclusive), oldest first."""
    found = [
        (d.day, v) for d in days if first <= d.day <= last and (v := metric.value(d)) is not None
    ]
    return [v for _, v in sorted(found)]


def body_cards(days: Sequence[DayRecord], today: date, length: int | None) -> list[BodyCard]:
    """One card per metric over the last `length` days (None = every day on record)."""
    cards: list[BodyCard] = []
    for metric in BODY_METRICS:
        if length is None:
            current = _values(days, metric, date.min, today)
            before: list[float] = []
        else:
            start = today - timedelta(days=length - 1)
            current = _values(days, metric, start, today)
            before = _values(
                days, metric, start - timedelta(days=length), start - timedelta(days=1)
            )
        average = _average(current)
        previous = _average(before)
        change = (
            None
            if average is None or previous is None
            else f"{format(average - previous, '+' + metric.spec)}{metric.unit}"
        )
        value = "-" if average is None else f"{format(average, metric.spec)}{metric.unit}"
        card_level = level(metric.level_metric, average) if metric.level_metric else None
        cards.append(
            BodyCard(
                metric.key, metric.label, value, change, current, card_level, metric.lower_is_better
            )
        )
    return cards
