"""Suunto (unofficial, own account only) -> DayRecord / WorkoutRecord. Private opt-in."""

from sources.suunto.client import SuuntoClient, SuuntoError

__all__ = ["SuuntoClient", "SuuntoError"]
