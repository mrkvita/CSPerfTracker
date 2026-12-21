"""Daily stat aggregation and per-factor correlation (the lifestyle score comes later, F7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from core.models import DayRecord, MatchRecord

MIN_POINTS_FOR_TREND = 3  # fewer days can't say anything about a trend


@dataclass(frozen=True)
class Correlation:
    r: float  # Pearson, -1..1
    n: int  # number of days it is based on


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
