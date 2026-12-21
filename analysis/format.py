"""Text formats shared by the pages."""

from __future__ import annotations

MINUTES_PER_HOUR = 60


def duration_text(minutes: int) -> str:
    """A length of time for a card: whole minutes up to an hour ("45 min"), after that hours with
    one decimal ("1.5 h", "12.3 h").
    """
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} min"
    return f"{minutes / MINUTES_PER_HOUR:.1f} h"
