"""Input validation for the Health table (ranges and plausibility)."""

from __future__ import annotations

from datetime import UTC

from sources.manual.mapper import exists_locally, sleep_times
from sources.manual.row import SLEEP_FIELDS, WORKOUT_FIELDS, DayRow

MOOD_RANGE = (1, 5)
MAX_WARMUP_MIN = 240  # minutes of deathmatch before playing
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


def _minimum_error(name: str, value: int | None, low: int) -> str | None:
    if value is not None and value < low:
        return f"{name} must be at least {low}"
    return None


def _sleep_errors(row: DayRow) -> list[str | None]:
    bedtime, wake = sleep_times(row)
    errors: list[str | None] = []
    for label, value in (("Fall asleep", bedtime), ("Wake up", wake)):
        if value is not None and not exists_locally(value):
            errors.append(
                f"{label} {value:%H:%M} does not exist on {value.date().isoformat()} "
                "(the clocks go forward)"
            )
    if errors or bedtime is None or wake is None:
        return errors
    # real elapsed time: a plain difference of two same-zone datetimes is off by an hour at DST
    hours = (wake.astimezone(UTC) - bedtime.astimezone(UTC)).total_seconds() / 3600
    if hours > MAX_SLEEP_HOURS:
        errors.append(
            f"Sleep of {hours:.1f} h is not plausible: check fall asleep and wake-up time"
        )
    return errors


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
    if changed & set(WORKOUT_FIELDS):
        # both totals: saving replaces the day's workouts, so the unchanged one is saved too
        # (no upper limit: a long day on foot is real, and Suunto's workouts have none either)
        errors.append(_minimum_error("Endurance minutes", row.endurance_min, 0))
        errors.append(_minimum_error("Strength minutes", row.strength_min, 0))
    if changed & set(SLEEP_FIELDS):
        errors.extend(_sleep_errors(row))
    return [f"{row.day.isoformat()}: {e}" for e in errors if e is not None]
