"""Facade for daily records: the operations the app needs, on top of the generic repository."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import date, datetime

from core.db.repository import Repository, TableSpec
from core.models import DayRecord


def _opt_iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _opt_datetime(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _to_row(d: DayRecord) -> tuple[object, ...]:
    return (
        d.day.isoformat(),
        _opt_iso(d.bedtime),
        _opt_iso(d.wake_time),
        None if d.coffee is None else int(d.coffee),
        d.mood,
        d.warmup_min,
        d.endurance_min,
        d.strength_min,
        d.sleep_hours,
        d.deep_sleep_min,
        d.rem_sleep_min,
        d.sleep_hr_avg,
        d.hrv_avg,
        d.recovery,
        d.steps,
        d.source,
    )


def _from_row(row: sqlite3.Row) -> DayRecord:
    coffee: int | None = row["coffee"]
    return DayRecord(
        day=date.fromisoformat(row["day"]),
        bedtime=_opt_datetime(row["bedtime"]),
        wake_time=_opt_datetime(row["wake_time"]),
        coffee=None if coffee is None else bool(coffee),
        mood=row["mood"],
        warmup_min=row["warmup_min"],
        endurance_min=row["endurance_min"],
        strength_min=row["strength_min"],
        sleep_hours=row["sleep_hours"],
        deep_sleep_min=row["deep_sleep_min"],
        rem_sleep_min=row["rem_sleep_min"],
        sleep_hr_avg=row["sleep_hr_avg"],
        hrv_avg=row["hrv_avg"],
        recovery=row["recovery"],
        steps=row["steps"],
        source=row["source"],
    )


DAY_SPEC = TableSpec[DayRecord](
    table="days",
    columns=(
        "day",
        "bedtime",
        "wake_time",
        "coffee",
        "mood",
        "warmup_min",
        "endurance_min",
        "strength_min",
        "sleep_hours",
        "deep_sleep_min",
        "rem_sleep_min",
        "sleep_hr_avg",
        "hrv_avg",
        "recovery",
        "steps",
        "source",
    ),
    key=("day",),
    order_by=("day",),
    range_column="day",
    to_row=_to_row,
    from_row=_from_row,
)


class DayFacade:
    def __init__(self, repository: Repository[DayRecord]) -> None:
        self._repo = repository

    def upsert_many(self, user_id: str, days: Iterable[DayRecord]) -> None:
        self._repo.upsert_many(user_id, days)

    def get(self, user_id: str, day: date) -> DayRecord | None:
        return self._repo.get(user_id, day.isoformat())

    def list_range(self, user_id: str, start: date, end: date) -> list[DayRecord]:
        """Days from `start` to `end` inclusive, oldest first."""
        return self._repo.select(user_id, date_range=(start.isoformat(), end.isoformat()))
