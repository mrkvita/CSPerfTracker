"""Lifestyle score: one number per day (0..1) that combines the daily factors.

Built from the logged inputs only, never from performance data, so a day has the same score for
every stat. The rules and weights are in `CLAUDE.md` (Analysis) and `README.md`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from statistics import median

from analysis.correlate import DEFAULT_COFFEE, DEFAULT_MOOD, _clock_hours, _wake_hours
from core.models import DayRecord

SCORE_LABEL = "Lifestyle score (0-1)"  # dropdown entry and axis title

# Weights add up to 1. Workouts matter least, then coffee, the rest equally.
WEIGHTS: Mapping[str, float] = {
    "sleep": 0.17,
    "bedtime": 0.17,  # regularity of the fall asleep time
    "wake": 0.17,  # regularity of the wake-up time
    "mood": 0.17,
    "warmup": 0.17,
    "coffee": 0.07,
    "endurance": 0.04,
    "strength": 0.04,
}

# Sleep: full score for 7-9 h (AASM/SRS: 7 h or more, no upper limit); 0 at 4 h, 0.5 from 12 h on.
SLEEP_IDEAL_MIN_H = 7.0
SLEEP_IDEAL_MAX_H = 9.0
SLEEP_ZERO_H = 4.0
SLEEP_LONG_H = 12.0
SLEEP_LONG_SCORE = 0.5

# Timing: distance from the usual time (median of the previous days) -> 1 at 0 h, 0 at the limit.
BASELINE_DAYS = 14
BASELINE_MIN_LOGGED = 7  # logged days needed in that window, otherwise the day has no score
REGULARITY_LIMIT_H = 2.0

# Defaults for what was not logged: a day counts as if these were entered (no coffee, a normal mood,
# no warm-up, no workouts). Fall asleep / wake-up time have none: a night can't be guessed.
# (DEFAULT_COFFEE and DEFAULT_MOOD live in analysis/correlate.py, shared with the factor graphs.)

NEUTRAL = 0.5  # a min-max factor that has only one distinct value so far


def sleep_score(hours: float) -> float:
    """1.0 for 7-9 h, falling linearly to 0 at 4 h and gently to 0.5 at 12 h."""
    if hours < SLEEP_IDEAL_MIN_H:
        return max(0.0, (hours - SLEEP_ZERO_H) / (SLEEP_IDEAL_MIN_H - SLEEP_ZERO_H))
    if hours <= SLEEP_IDEAL_MAX_H:
        return 1.0
    fall = (hours - SLEEP_IDEAL_MAX_H) / (SLEEP_LONG_H - SLEEP_IDEAL_MAX_H)
    return 1.0 - (1.0 - SLEEP_LONG_SCORE) * min(1.0, fall)


def mood_score(mood: int) -> float:
    """Mood 1..5 straight to 0..1."""
    return (mood - 1) / 4


def regularity_score(distance_h: float) -> float:
    """1 on the usual time, falling linearly to 0 at `REGULARITY_LIMIT_H` away."""
    return max(0.0, 1.0 - distance_h / REGULARITY_LIMIT_H)


def min_max(value: float, low: float, high: float) -> float:
    """Position of `value` between the lowest and highest seen; `NEUTRAL` if they are the same."""
    if high == low:
        return NEUTRAL
    return (value - low) / (high - low)


def _usual(
    values: Mapping[date, float], day: date
) -> float | None:  # median of the previous days, if enough
    window = [
        values[d]
        for offset in range(1, BASELINE_DAYS + 1)
        if (d := day - timedelta(days=offset)) in values
    ]
    return median(window) if len(window) >= BASELINE_MIN_LOGGED else None


def _timing(
    values: Mapping[date, float], day: date, moment: float | None
) -> float | None:  # regularity score of one day's time, None if it can't be judged
    if moment is None:
        return None
    usual = _usual(values, day)
    return None if usual is None else regularity_score(abs(moment - usual))


def lifestyle_scores(days: list[DayRecord]) -> dict[date, float]:
    """Score of every day that has one. A day needs sleep, fall asleep time, wake-up time, coffee,
    mood and warm-up, plus enough earlier days to know its usual times; otherwise it has no score.

    Coffee, mood and warm-up are required but default when empty: no coffee, normal mood (3), 0 min.
    A workout type with 0 min is left out of that day's average, and the weights of the factors
    that remain are rescaled to add up to 1 again.
    """
    warmups = [d.warmup_min or 0 for d in days]
    workouts = {
        "endurance": [d.endurance_min for d in days if d.endurance_min],
        "strength": [d.strength_min for d in days if d.strength_min],
    }
    bedtimes = {d.day: h for d in days if (h := _clock_hours(d.bedtime)) is not None}
    wakes = {d.day: h for d in days if (h := _wake_hours(d.wake_time)) is not None}

    scores: dict[date, float] = {}
    for d in days:
        if d.sleep_hours is None:
            continue
        bedtime = _timing(bedtimes, d.day, bedtimes.get(d.day))
        wake = _timing(wakes, d.day, wakes.get(d.day))
        if bedtime is None or wake is None:
            continue
        parts = {
            "sleep": sleep_score(d.sleep_hours),
            "bedtime": bedtime,
            "wake": wake,
            "mood": mood_score(DEFAULT_MOOD if d.mood is None else d.mood),
            "coffee": float(DEFAULT_COFFEE if d.coffee is None else d.coffee),
            "warmup": min_max(d.warmup_min or 0, min(warmups), max(warmups)),
        }
        for name, minutes in (("endurance", d.endurance_min), ("strength", d.strength_min)):
            if minutes:  # None and 0 are rest: left out
                parts[name] = min_max(minutes, min(workouts[name]), max(workouts[name]))
        total = sum(WEIGHTS[name] for name in parts)
        scores[d.day] = sum(WEIGHTS[name] * score for name, score in parts.items()) / total
    return scores
