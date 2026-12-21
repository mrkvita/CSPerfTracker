"""Which Suunto activities count as endurance or strength."""

from __future__ import annotations

import pytest

from sources.suunto.activities import (
    ENDURANCE,
    STRENGTH,
    Activity,
    activity_name,
    has_duration_limit,
    workout_type,
)


@pytest.mark.parametrize(
    ("activity_id", "expected"),
    [
        (0, "endurance"),  # walking
        (1, "endurance"),  # running
        (2, "endurance"),  # cycling
        (11, "endurance"),  # hiking
        (21, "endurance"),  # swimming
        (70, "endurance"),  # trekking
        (85, "endurance"),  # open water swimming
        (23, "strength"),  # gym
        (17, "strength"),  # indoor
        (4, None),  # other 1
        (999, None),  # not a Suunto id we know
        (-1, None),
    ],
)
def test_ids_seen_in_my_export(activity_id: int, expected: str | None) -> None:
    assert workout_type(activity_id) == expected


def test_only_hikes_are_exempt_from_the_duration_limit() -> None:
    assert not has_duration_limit(Activity.HIKING)
    assert not has_duration_limit(Activity.TREKKING)
    assert has_duration_limit(Activity.RUNNING)
    assert has_duration_limit(999)


def test_no_activity_is_both() -> None:
    assert not ENDURANCE & STRENGTH


def test_names_are_readable() -> None:
    assert activity_name(4) == "Other 1"
    assert activity_name(Activity.OPENWATER_SWIMMING) == "Openwater swimming"
    assert activity_name(999) == "activity 999"
