"""Daily stat aggregation and per-factor correlation (the lifestyle score comes later, F7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import statsmodels.api as sm

from core.models import DayRecord, MatchRecord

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

    def sentence(self, factor: str, stat: str) -> str:
        """Plain-language reading, e.g. "On days with more sleep, your ADR tends to be higher."

        Below the trust bar the wording is weaker and says it is not proven yet.
        `factor` / `stat` are the names to show (e.g. "sleep", "ADR").
        """
        if self.strength == "No link":
            return f"No clear link between {factor} and your {stat}."
        direction = "higher" if self.r > 0 else "lower"
        if self.trusted:
            return f"On days with more {factor}, your {stat} tends to be {direction}."
        return (
            f"Early sign only: on days with more {factor}, your {stat} seems to be {direction}. "
            "Not proven yet, more days are needed."
        )


def gaming_day(played_at: datetime) -> date:
    """The day a match belongs to: its local calendar day, but before `GAMING_DAY_START` the
    previous one (`played_at` is already local, Europe/Prague).
    """
    local = played_at.replace(tzinfo=None)  # wall-clock time, so DST can't shift the cutoff
    return local.date() if local.time() >= GAMING_DAY_START else local.date() - timedelta(days=1)


def daily_adr(matches: list[MatchRecord]) -> dict[date, float]:
    """Average ADR per gaming day (see `gaming_day`), weighted by rounds played.

    Matches without ADR (or without rounds) are left out; a day with none left is not in the
    result, so days without matches never reach the graphs.
    """
    weighted: dict[date, float] = {}
    rounds: dict[date, int] = {}
    for m in matches:
        if m.adr is None or m.rounds <= 0:
            continue
        day = gaming_day(m.played_at)
        weighted[day] = weighted.get(day, 0.0) + m.adr * m.rounds
        rounds[day] = rounds.get(day, 0) + m.rounds
    return {day: weighted[day] / rounds[day] for day in weighted}


def sleep_vs_adr(days: list[DayRecord], adr: dict[date, float]) -> pd.DataFrame:
    """One row per day that has both sleep hours and an ADR: columns day, sleep_hours, adr."""
    rows = [
        {"day": d.day, "sleep_hours": d.sleep_hours, "adr": adr[d.day]}
        for d in days
        if d.sleep_hours is not None and d.day in adr
    ]
    return pd.DataFrame(rows, columns=["day", "sleep_hours", "adr"])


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
