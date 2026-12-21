"""What the Stats page's day detail section shows for one gaming day (F6).

Pure helpers, no Streamlit: which matches belong to the day, how its health numbers read as card
text, and which day a click in the chart meant.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from analysis.correlate import gaming_day
from core.models import DayRecord, MatchRecord


def matches_on(matches: Sequence[MatchRecord], day: date) -> list[MatchRecord]:
    """The matches of gaming `day` (see `gaming_day`), earliest first."""
    return sorted((m for m in matches if gaming_day(m.played_at) == day), key=lambda m: m.played_at)


def _clock(moment: datetime | None) -> str:
    return "-" if moment is None else moment.strftime("%H:%M")


def _minutes(value: int | None) -> str:
    return "-" if value is None else f"{value} min"


def health_cards(record: DayRecord | None) -> list[tuple[str, str]]:
    """(label, value text) for each manual health input of a day; "-" where nothing is logged."""
    if record is None:
        record = DayRecord(day=date.min, source="manual")
    return [
        ("Sleep", "-" if record.sleep_hours is None else f"{record.sleep_hours:.1f} h"),
        ("Fall asleep", _clock(record.bedtime)),
        ("Wake-up", _clock(record.wake_time)),
        ("Coffee", "-" if record.coffee is None else ("Yes" if record.coffee else "No")),
        ("Mood", "-" if record.mood is None else f"{record.mood} / 5"),
        ("Warm-up", _minutes(record.warmup_min)),
        ("Endurance", _minutes(record.endurance_min)),
        ("Strength", _minutes(record.strength_min)),
    ]


def day_from_points(points: Sequence[dict[str, Any]]) -> date | None:
    """The day of the first clicked chart point.

    Every selectable point carries its day as `customdata[0]` (ISO text). The browser's answer is
    treated as untrusted: anything that isn't a valid date is skipped.
    """
    for point in points:
        custom = point.get("customdata")
        if isinstance(custom, list) and custom and isinstance(custom[0], str):
            try:
                return date.fromisoformat(custom[0])
            except ValueError:
                continue
    return None
