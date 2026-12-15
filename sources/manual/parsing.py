"""Reading a clock time typed into the Health table."""

from __future__ import annotations

import re
from datetime import time

# 8, 08, 8:30, 08:30, 8.30, 8h30, 830, 0830 (and 08:30:00, as a stored time is written)
_TIME = re.compile(r"^(\d{1,2})(?:[:.h]?(\d{2}))?(?::\d{2})?$")


def parse_clock_time(text: str) -> time | None:
    """The time typed in `text`; None for blank text, ValueError if it isn't a time."""
    cleaned = text.strip().lower()
    if not cleaned:
        return None
    match = _TIME.match(cleaned)
    if match is None:
        raise ValueError(f"{text.strip()!r} is not a time (try 8:30 or 23:15)")
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if hour > 23 or minute > 59:
        raise ValueError(f"{text.strip()!r} is not a time (try 8:30 or 23:15)")
    return time(hour, minute)
