"""Daily stat aggregation and per-factor correlation (the lifestyle score comes later, F7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from core.models import DayRecord, MatchRecord

MIN_POINTS_FOR_TREND = 3  # fewer days can't say anything about a trend
RELIABLE_DAYS = 14  # below this, a link is mostly chance
# Upper bounds of |r| and the word for them (the usual rule-of-thumb bands).
_STRENGTH_BANDS = ((0.1, "None"), (0.3, "Weak"), (0.5, "Moderate"), (0.7, "Strong"))


@dataclass(frozen=True)
class Correlation:
    r: float  # Pearson, -1..1
    n: int  # number of days it is based on

    @property
    def strength(self) -> str:
        """How strong the link is: None, Weak, Moderate, Strong or Very strong (from |r|)."""
        for upper, word in _STRENGTH_BANDS:
            if abs(self.r) < upper:
                return word
        return "Very strong"

    @property
    def reliable(self) -> bool:
        """Whether there are enough days for the result to mean something."""
        return self.n >= RELIABLE_DAYS

    def sentence(self, factor: str, stat: str) -> str:
        """Plain-language reading, e.g. "On days with more sleep, your ADR tends to be higher."

        `factor` / `stat` are the lowercase names to show (e.g. "sleep", "ADR").
        """
        if self.strength == "None":
            return f"No clear link between {factor} and your {stat}."
        direction = "higher" if self.r > 0 else "lower"
        return f"On days with more {factor}, your {stat} tends to be {direction}."


def daily_adr(matches: list[MatchRecord]) -> dict[date, float]:
    """Average ADR per local calendar day, weighted by rounds played.

    Matches without ADR (or without rounds) are left out; a day with none left is not in the
    result, so days without matches never reach the graphs.
    """
    weighted: dict[date, float] = {}
    rounds: dict[date, int] = {}
    for m in matches:
        if m.adr is None or m.rounds <= 0:
            continue
        day = m.played_at.date()  # played_at is already local (Europe/Prague)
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
    """Pearson r and n over the pairs where both values exist; None if it is undefined
    (fewer than 2 pairs, or one side never changes).
    """
    pairs = pd.concat([x, y], axis=1).dropna()
    n = len(pairs)
    if n < 2 or pairs.iloc[:, 0].nunique() < 2 or pairs.iloc[:, 1].nunique() < 2:
        return None
    return Correlation(r=float(pairs.iloc[:, 0].corr(pairs.iloc[:, 1])), n=n)
