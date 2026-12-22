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
    icon: str  # Streamlit icon shown before the label (":violet[:material/bedtime:]")
    level_metric: str | None = None  # name in `analysis.levels`, None = no good or bad
    lower_is_better: bool = False  # for the color of the change


def _percent(d: DayRecord) -> float | None:
    return None if d.sleep_quality is None else d.sleep_quality * 100


BODY_METRICS: tuple[BodyMetric, ...] = (
    BodyMetric(
        "sleep",
        "Sleep",
        lambda d: d.sleep_hours,
        ".1f",
        " h",
        ":violet[:material/bedtime:]",
        "sleep_h",
    ),
    BodyMetric(
        "quality",
        "Sleep quality",
        _percent,
        ".0f",
        "%",
        ":yellow[:material/star:]",
        "sleep_quality_pct",
    ),
    BodyMetric(
        "deep",
        "Deep sleep",
        lambda d: d.deep_sleep_min,
        ".0f",
        " min",
        ":blue[:material/dark_mode:]",
    ),
    BodyMetric(
        "rem",
        "REM sleep",
        lambda d: d.rem_sleep_min,
        ".0f",
        " min",
        ":green[:material/visibility:]",
    ),
    BodyMetric(
        "hr",
        "Sleep heart rate",
        lambda d: d.sleep_hr_avg,
        ".0f",
        " bpm",
        ":red[:material/favorite:]",
        None,
        True,
    ),
    BodyMetric(
        "hrv", "HRV in sleep", lambda d: d.hrv_avg, ".0f", " ms", ":green[:material/monitor_heart:]"
    ),
    BodyMetric(
        "steps", "Steps", lambda d: d.steps, ",.0f", "", ":orange[:material/directions_walk:]"
    ),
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
    icon: str
    days: list[date]  # the day of each value in `series`


def _average(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _points(
    days: Sequence[DayRecord], metric: BodyMetric, first: date, last: date
) -> list[tuple[date, float]]:
    """The metric's (day, value) pairs from `first` to `last` (inclusive), oldest first."""
    return sorted(
        (d.day, v) for d in days if first <= d.day <= last and (v := metric.value(d)) is not None
    )


def body_cards(days: Sequence[DayRecord], today: date, length: int | None) -> list[BodyCard]:
    """One card per metric over the last `length` days (None = every day on record)."""
    cards: list[BodyCard] = []
    for metric in BODY_METRICS:
        if length is None:
            current = _points(days, metric, date.min, today)
            before: list[tuple[date, float]] = []
        else:
            start = today - timedelta(days=length - 1)
            current = _points(days, metric, start, today)
            before = _points(
                days, metric, start - timedelta(days=length), start - timedelta(days=1)
            )
        values = [v for _, v in current]
        average = _average(values)
        previous = _average([v for _, v in before])
        change = (
            None
            if average is None or previous is None
            else f"{format(average - previous, '+' + metric.spec)}{metric.unit}"
        )
        value = "-" if average is None else f"{format(average, metric.spec)}{metric.unit}"
        card_level = level(metric.level_metric, average) if metric.level_metric else None
        cards.append(
            BodyCard(
                metric.key,
                metric.label,
                value,
                change,
                values,
                card_level,
                metric.lower_is_better,
                metric.icon,
                [d for d, _ in current],
            )
        )
    return cards
