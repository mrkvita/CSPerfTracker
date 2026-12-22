"""Good / ok / bad for a number, so the pages can color it by what it means.

One table of thresholds (higher is better); a metric not listed has no good or bad and keeps a
neutral color. The thresholds are rules of thumb, not science: sleep follows the 7 h guideline, the
rest are typical FACEIT values. Change them here and every page follows.
"""

from __future__ import annotations

from typing import Literal

Level = Literal["good", "ok", "bad"]

# metric: (good from, ok from); anything lower is bad
THRESHOLDS: dict[str, tuple[float, float]] = {
    "sleep_h": (7.0, 6.0),
    "sleep_quality_pct": (70.0, 50.0),
    "day_score": (0.55, 0.4),
    "workout_min_per_day": (21.0, 10.0),  # WHO: 150 min a week is about 21 a day
    "win_rate_pct": (55.0, 48.0),
    "kd": (1.1, 0.95),
    "kr": (0.75, 0.65),
    "adr": (80.0, 70.0),
    "hs_pct": (55.0, 45.0),
    "mood": (4.0, 3.0),  # 1..5
    "trust": (0.95, 0.8),  # 0..1; 0.95 is the usual statistics bar
}

# Link strength words (analysis/correlate.py) and their level: no link is bad, weak is ok, a
# moderate or stronger link is good.
LINK_LEVELS: dict[str, Level] = {
    "No link": "bad",
    "Weak": "ok",
    "Moderate": "good",
    "Strong": "good",
    "Very strong": "good",
}


def level(metric: str, value: float | None) -> Level | None:
    """The level of `value` for `metric`; None if there is no value or no thresholds for it."""
    if value is None or metric not in THRESHOLDS:
        return None
    good, ok = THRESHOLDS[metric]
    return "good" if value >= good else "ok" if value >= ok else "bad"
