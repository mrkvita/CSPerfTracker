"""Factors (what a day was like) and how they relate to a daily stat.

The lifestyle score that combines the factors is in `analysis/lifestyle.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import statsmodels.api as sm

from core.models import DayRecord

MIN_POINTS_FOR_TREND = 3  # fewer days can't say anything about a trend
TRUST_THRESHOLD = 0.95  # the usual statistics bar: a link counts as shown when p < 0.05
# A match that finishes before this local time still belongs to the previous day: it follows
# that day's sleep, not the sleep that comes after it.
GAMING_DAY_START = time(5, 0)
# Upper bounds of |r| and the word for them (the usual rule-of-thumb bands).
_STRENGTH_BANDS = ((0.1, "No link"), (0.3, "Weak"), (0.5, "Moderate"), (0.7, "Strong"))


@dataclass(frozen=True)
class Correlation:
    r: float  # Pearson, -1..1
    n: int  # number of days it is based on
    p_value: float  # chance that luck alone gives an r this large with this many days

    @property
    def strength(self) -> str:
        """How strong the link is: No link, Weak, Moderate, Strong or Very strong (from |r|)."""
        for upper, word in _STRENGTH_BANDS:
            if abs(self.r) < upper:
                return word
        return "Very strong"

    @property
    def trust(self) -> float:
        """0..1: how sure we can be that the link is not just luck (1 minus the p-value)."""
        return 1.0 - self.p_value

    @property
    def trusted(self) -> bool:
        """Whether the link passes the usual 95% bar."""
        return self.trust >= TRUST_THRESHOLD

    def sentence(self, condition: str, stat: str) -> str:
        """Plain-language reading, e.g. "On days with more sleep, your ADR tends to be higher."

        Below the trust bar the wording is weaker and says it is not proven yet.
        `condition` is what the day had (e.g. "more sleep", "coffee"), `stat` the stat's name.
        """
        if self.strength == "No link":
            return f"No clear link between {_subject(condition)} and your {stat}."
        direction = "higher" if self.r > 0 else "lower"
        if self.trusted:
            return f"On days with {condition}, your {stat} tends to be {direction}."
        return (
            f"Early sign only: on days with {condition}, your {stat} seems to be {direction}. "
            "Not proven yet, more days are needed."
        )


def gaming_day(played_at: datetime) -> date:
    """The day a match belongs to: its local calendar day, but before `GAMING_DAY_START` the
    previous one (`played_at` is already local, Europe/Prague).
    """
    local = played_at.replace(tzinfo=None)  # wall-clock time, so DST can't shift the cutoff
    return local.date() if local.time() >= GAMING_DAY_START else local.date() - timedelta(days=1)


@dataclass(frozen=True)
class Factor:
    """One thing about a day that may relate to performance (a "factor" in the dropdown)."""

    label: str  # dropdown entry and axis title
    condition: str  # "more sleep": completes "On days with ..." in the plain-words sentence
    value: Callable[[DayRecord], float | None]
    clock: bool = False  # a time of day (hours), so axes show 23:00 instead of -1


def _subject(condition: str) -> str:
    """The thing a condition talks about, for "No clear link between ... and your ADR"."""
    for prefix in ("more ", "a later ", "a better ", "a higher "):
        if condition.startswith(prefix):
            return condition.removeprefix(prefix)
    return condition


def _clock_hours(moment: datetime | None) -> float | None:
    """Wall-clock time of day in hours; times from noon on count as the evening before
    (23:30 -> -0.5, 01:00 -> 1.0), so going to bed around midnight is one smooth scale.
    """
    if moment is None:
        return None
    hours = moment.hour + moment.minute / 60
    return hours - 24 if hours >= 12 else hours


def _wake_hours(moment: datetime | None) -> float | None:
    return None if moment is None else moment.hour + moment.minute / 60


# What a day counts as when it was not logged (the Health table shows the same): no coffee, a normal
# mood, no warm-up, no workouts. The lifestyle score uses them too.
DEFAULT_COFFEE = False
DEFAULT_MOOD = 3


def _yes_no(value: bool | None) -> float:
    return float(DEFAULT_COFFEE if value is None else value)


# A day without a value for a factor is left out of that factor's graph, except those with a default
# above (coffee, mood, warm-up, workouts): not logged counts as the default.
FACTORS: tuple[Factor, ...] = (
    Factor("Sleep (h)", "more sleep", lambda d: d.sleep_hours),
    Factor("Fall asleep time", "a later fall asleep time", lambda d: _clock_hours(d.bedtime), True),
    Factor("Wake-up time", "a later wake-up time", lambda d: _wake_hours(d.wake_time), True),
    Factor("Coffee (0 = no, 1 = yes)", "coffee", lambda d: _yes_no(d.coffee)),
    Factor("Mood (1-5)", "a better mood", lambda d: DEFAULT_MOOD if d.mood is None else d.mood),
    Factor("Warm-up (min)", "more warm-up", lambda d: d.warmup_min or 0),
    Factor("Endurance (min)", "more endurance training", lambda d: d.endurance_min or 0),
    Factor("Strength (min)", "more strength training", lambda d: d.strength_min or 0),
    Factor("Sleep quality (Suunto, 0-1)", "better sleep quality", lambda d: d.sleep_quality),
    Factor("Deep sleep (min)", "more deep sleep", lambda d: d.deep_sleep_min),
    Factor("REM sleep (min)", "more REM sleep", lambda d: d.rem_sleep_min),
    Factor("Sleep heart rate (bpm)", "a higher heart rate in sleep", lambda d: d.sleep_hr_avg),
    Factor("HRV in sleep (ms)", "a higher HRV in sleep", lambda d: d.hrv_avg),
    Factor("Steps", "more steps", lambda d: d.steps),
)


def factor_vs_stat(days: list[DayRecord], stat: dict[date, float], factor: Factor) -> pd.DataFrame:
    """One row per day that has both a value for `factor` and a `stat`, oldest first:
    columns day, factor, stat.
    """
    rows = []
    for d in days:
        value = factor.value(d)
        if value is not None and d.day in stat:
            rows.append({"day": d.day, "factor": value, "stat": stat[d.day]})
    return pd.DataFrame(rows, columns=["day", "factor", "stat"]).sort_values(
        "day", ignore_index=True
    )


def pearson(x: pd.Series, y: pd.Series) -> Correlation | None:
    """Pearson r, n and p-value over the pairs where both values exist; None if r is undefined
    (fewer than 2 pairs, or one side never changes).
    """
    pairs = pd.concat([x, y], axis=1).dropna()
    n = len(pairs)
    if n < 2 or pairs.iloc[:, 0].nunique() < 2 or pairs.iloc[:, 1].nunique() < 2:
        return None
    r = float(pairs.iloc[:, 0].corr(pairs.iloc[:, 1]))
    return Correlation(r=r, n=n, p_value=_p_value(pairs))


def _p_value(pairs: pd.DataFrame) -> float:
    """Two-sided p-value of the Pearson r (the slope test of a straight-line fit is the same
    test). Two points always fit a line perfectly, so they prove nothing: p = 1.
    """
    if len(pairs) < MIN_POINTS_FOR_TREND:
        return 1.0
    model = sm.OLS(
        np.asarray(pairs.iloc[:, 1], dtype=float),
        sm.add_constant(np.asarray(pairs.iloc[:, 0], dtype=float)),
    )
    return float(model.fit().pvalues[1])
