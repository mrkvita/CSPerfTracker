"""Storing instants (match finish, bedtime, ...) in SQLite.

Instants are stored as UTC ISO-8601 text with a fixed layout (always microseconds, always
`+00:00`). Text order then equals time order, so `ORDER BY` and `MAX` are correct across DST
changes and sources that use different offsets. They are converted to the local time zone on read.
Naive datetimes are rejected: without an offset they are ambiguous (and mixing them with aware
ones can't be compared).
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE

_LOCAL_TZ = ZoneInfo(LOCAL_TIMEZONE)


def require_aware(value: datetime) -> datetime:
    """`value` unchanged if it has a UTC offset, else ValueError."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Naive datetime: a time zone is required")
    return value


def to_db(value: datetime) -> str:
    """UTC text for storage; the same instant always gives the same, sortable text."""
    return require_aware(value).astimezone(UTC).isoformat(timespec="microseconds")


def from_db(text: str) -> datetime:
    """The stored instant, in the local time zone."""
    return require_aware(datetime.fromisoformat(text)).astimezone(_LOCAL_TZ)
