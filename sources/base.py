"""Adapter interfaces. The rest of the app only ever sees our record shapes."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from core.models import DayRecord, MatchRecord, WorkoutRecord


class MatchSource(Protocol):
    def fetch_matches(self, since: datetime | None) -> list[MatchRecord]:
        """Matches finished after `since` (None = everything)."""
        ...


class DaySource(Protocol):
    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        """Daily records and workouts from `since` onwards."""
        ...
