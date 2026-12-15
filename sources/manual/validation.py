"""Input validation for the Health table (ranges and plausibility)."""

from __future__ import annotations

from sources.manual.mapper import sleep_times
from sources.manual.row import SLEEP_FIELDS, DayRow

MOOD_RANGE = (1, 5)
MAX_WARMUP_MIN = 240  # minutes of deathmatch before playing
MAX_WORKOUT_MIN = 600  # per workout type and day
MAX_SLEEP_HOURS = 16.0  # longer is almost certainly a typo (e.g. 07:00 typed instead of 19:00)


class ManualInputError(ValueError):
    """The form holds values that can't be stored; `errors` says which and why."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def _range_error(name: str, value: int | None, low: int, high: int) -> str | None:
    if value is not None and not low <= value <= high:
        return f"{name} must be between {low} and {high}"
    return None


def validate(row: DayRow, changed: frozenset[str]) -> list[str]:
    """Problems with the `changed` fields of the row (empty = fine).

    Unchanged fields are not checked, so an odd value that came from a sync can't block saving
    something else.
    """
    errors: list[str | None] = []
    if "mood" in changed:
        errors.append(_range_error("Mood", row.mood, *MOOD_RANGE))
    if "warmup_min" in changed:
        errors.append(_range_error("Warm-up minutes", row.warmup_min, 0, MAX_WARMUP_MIN))
    if "endurance_min" in changed:
        errors.append(_range_error("Endurance minutes", row.endurance_min, 0, MAX_WORKOUT_MIN))
    if "strength_min" in changed:
        errors.append(_range_error("Strength minutes", row.strength_min, 0, MAX_WORKOUT_MIN))
    if changed & set(SLEEP_FIELDS):
        bedtime, wake = sleep_times(row)
        if bedtime is not None and wake is not None:
            hours = (wake - bedtime).total_seconds() / 3600
            if hours > MAX_SLEEP_HOURS:
                errors.append(
                    f"Sleep of {hours:.1f} h is not plausible: check fall asleep and wake-up time"
                )
    return [f"{row.day.isoformat()}: {e}" for e in errors if e is not None]
