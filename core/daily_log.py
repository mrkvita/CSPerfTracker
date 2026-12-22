"""Daily log use case: load Health-table rows from the database and save the user's edits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from core.db import Database
from core.models import MANUAL_DEFAULTS, DayRecord
from sources.manual import (
    SLEEP_FIELDS,
    WORKOUT_FIELDS,
    DayRow,
    ManualInputError,
    changed_fields,
    day_record,
    row_from_record,
    validate,
    workouts,
)

WORKOUT_TYPE = {"endurance_min": "endurance", "strength_min": "strength"}  # field -> workout type


def build_rows(records: Sequence[DayRecord], start: date, end: date) -> list[DayRow]:
    """One row for every day from `start` to `end` inclusive, newest first (empty days too).

    `records` are the stored days (already read by the caller, so one read can serve several uses).
    """
    stored = {r.day: row_from_record(r) for r in records}
    days = (end - timedelta(days=i) for i in range((end - start).days + 1))
    return [stored.get(day, DayRow(day=day)) for day in days]


def load_rows(db: Database, user_id: str, start: date, end: date) -> list[DayRow]:
    """`build_rows` for the days stored in the database."""
    return build_rows(db.days.list_range(user_id, start, end), start, end)


def save_rows(db: Database, user_id: str, before: Sequence[DayRow], after: Sequence[DayRow]) -> int:
    """Save the rows of `after` that differ from `before` (same days); returns how many.

    Only the fields the user actually changed are written, so a value filled by a sync stays
    unprotected until it is edited; coffee, mood and warm-up (manual-only) are the exception: a row
    that is saved also stores them, as their defaults where they are empty. Everything is validated
    first: if any row is invalid nothing
    is saved and `ManualInputError` lists all problems.
    """
    old = {row.day: row for row in before}
    changes = [(row, changed_fields(old[row.day], row)) for row in after if row.day in old]
    changes = [(row, changed) for row, changed in changes if changed]
    errors = [e for row, changed in changes for e in validate(row, changed)]
    if errors:
        raise ManualInputError(errors)
    with db.transaction():  # all rows or none
        for row, changed in changes:
            # (a field the user cleared is in `changed` and stays cleared)
            fills: dict[str, Any] = {
                n: d
                for n, d in MANUAL_DEFAULTS.items()
                if n not in changed and getattr(row, n) is None
            }
            row = replace(row, **fills)
            names = {n for n in changed if n not in WORKOUT_FIELDS} | {
                n for n in MANUAL_DEFAULTS if n not in changed
            }
            if names & set(SLEEP_FIELDS):
                names |= set(SLEEP_FIELDS)  # the times are one unit: a night's sleep
            if names:
                db.days.save_manual(user_id, day_record(row), names)
            if changed & set(WORKOUT_FIELDS):
                # only the types the user edited: the other total stays as it is (Suunto's, say)
                kinds = {WORKOUT_TYPE[name] for name in changed & set(WORKOUT_FIELDS)}
                mine = [w for w in workouts(row, changed) if w.type in kinds]
                db.workouts.save_manual(user_id, row.day, mine, kinds)
    return len(changes)
