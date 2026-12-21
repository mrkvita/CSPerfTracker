"""Duration text for the Health cards."""

from __future__ import annotations

import pytest

from analysis.format import duration_text


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (0, "0 min"),
        (45, "45 min"),
        (59, "59 min"),
        (60, "1.0 h"),
        (90, "1.5 h"),
        (100, "1.7 h"),
        (740, "12.3 h"),
    ],
)
def test_minutes_up_to_an_hour_then_hours_with_a_decimal(minutes: int, expected: str) -> None:
    assert duration_text(minutes) == expected
