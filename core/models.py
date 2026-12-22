"""Our record shapes. Every data source converts its own response into these."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

# What a day counts as when coffee, mood or warm-up was not logged (the Health table shows them,
# the day score and the graphs use them). A save or a sync of a day also stores them (see
# `DayFacade.fill_defaults` and `core.daily_log.save_rows`).
DEFAULT_COFFEE = False
DEFAULT_MOOD = 3  # Normal
DEFAULT_WARMUP_MIN = 0
MANUAL_DEFAULTS: dict[str, bool | int] = {
    "coffee": DEFAULT_COFFEE,
    "mood": DEFAULT_MOOD,
    "warmup_min": DEFAULT_WARMUP_MIN,
}


@dataclass
class MatchRecord:
    """One row per match I played."""

    match_id: str  # FACEIT match id (also the key for Leetify lookups)
    played_at: datetime  # match finish time, local tz (Europe/Prague)
    map: str
    rounds: int
    kills: int
    deaths: int
    assists: int
    adr: float | None
    hs_pct: float | None
    won: bool
    rating: float | None  # Leetify rating, or own from demos later; None from FACEIT
    kast: float | None  # demos only (later)
    source: str  # "faceit" | "leetify" | "demos"
    rounds_won: int | None = None  # rounds my team won (the other team's: rounds - rounds_won)


@dataclass
class DayRecord:
    """One row per calendar day."""

    day: date
    # manual inputs
    bedtime: datetime | None = None  # fall asleep, night BEFORE this day; manual or Suunto
    wake_time: datetime | None = None  # manual or Suunto
    coffee: bool | None = None  # manual only, yes/no
    mood: int | None = None  # manual only, 1..5, one per day
    warmup_min: int | None = None  # manual only, minutes of deathmatch before playing
    endurance_min: int | None = None  # sum of that day's endurance workouts; manual or Suunto
    strength_min: int | None = None  # sum of that day's strength workouts; manual or Suunto
    # derived / Suunto-only extras
    sleep_hours: float | None = None  # derived from bedtime -> wake_time
    deep_sleep_min: float | None = None
    rem_sleep_min: float | None = None
    sleep_hr_avg: float | None = None
    hrv_avg: float | None = None
    sleep_quality: float | None = None  # Suunto only, 0..1 (formula not published)
    recovery: float | None = None  # 0..1
    steps: int | None = None
    source: str = "manual"  # "manual" | "suunto" | "merged"


@dataclass
class WorkoutRecord:
    """One row per workout (a day can have several)."""

    day: date
    type: str  # "endurance" | "strength" count; "other" is stored but not counted (extend later)
    minutes: int
    source: str  # "manual" | "suunto"
    activity: str | None = None  # the source's own activity name ("RUNNING"); None for manual
