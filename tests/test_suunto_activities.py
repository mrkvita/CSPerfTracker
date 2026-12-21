"""Which Suunto activities count as endurance or strength; everything else is "other"."""

from __future__ import annotations

import pytest

from sources.suunto.activities import (
    ENDURANCE,
    STRENGTH,
    Activity,
    activity_label,
    classify,
    readable,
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
        (4, "other"),  # other 1
        (19, "other"),  # ball games
        (999, "other"),  # not a Suunto id we know
        (-1, "other"),
    ],
)
def test_ids_seen_in_my_export(activity_id: int, expected: str) -> None:
    assert classify(activity_label(activity_id)) == expected


def test_no_activity_is_both() -> None:
    assert not ENDURANCE & STRENGTH


def test_labels_are_suuntos_names_and_readable() -> None:
    assert activity_label(4) == "OTHER_1"
    assert activity_label(Activity.OPENWATER_SWIMMING) == "OPENWATER_SWIMMING"
    assert activity_label(999) == "ACTIVITY_999"
    assert readable("OTHER_1") == "Other 1"
    assert readable("ACTIVITY_999") == "Activity 999"


def test_a_label_that_is_not_an_activity_is_other() -> None:
    assert classify("ACTIVITY_999") == "other"
    assert classify("") == "other"
