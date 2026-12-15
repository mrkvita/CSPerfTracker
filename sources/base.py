"""Adapter interfaces. The rest of the app only ever sees our record shapes."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from core.models import DayRecord, MatchRecord, WorkoutRecord


class MatchSource(Protocol):
    def fetch_matches(self, since: datetime | None) -> list[MatchRecord]:
        """Matches finished at or after `since` (None = everything)."""
        ...


@runtime_checkable
class EloSource(Protocol):
    """Optional extra of a match source: its current Elo, stored as a snapshot on each refresh."""

    def fetch_elo(self) -> int | None:
        """Current Elo, or None if unavailable."""
        ...


class DaySource(Protocol):
    def fetch_days(self, since: datetime | None) -> tuple[list[DayRecord], list[WorkoutRecord]]:
        """Daily records and workouts from `since` onwards."""
        ...
