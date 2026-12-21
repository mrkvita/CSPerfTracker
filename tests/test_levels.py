import pytest

from analysis.levels import THRESHOLDS, level
from core.theme import card_key


@pytest.mark.parametrize(
    ("metric", "value", "expected"),
    [
        ("sleep_h", 7.0, "good"),
        ("sleep_h", 6.5, "ok"),
        ("sleep_h", 5.9, "bad"),
        ("adr", 80.0, "good"),
        ("adr", 69.9, "bad"),
        ("mood", 3, "ok"),
    ],
)
def test_level_by_threshold(metric: str, value: float, expected: str) -> None:
    assert level(metric, value) == expected


def test_no_value_or_unknown_metric_has_no_level() -> None:
    assert level("sleep_h", None) is None
    assert level("elo", 2400.0) is None


def test_good_threshold_is_above_ok_threshold() -> None:
    assert all(good > ok for good, ok in THRESHOLDS.values())


def test_card_key_adds_the_level() -> None:
    assert card_key("adr", "bad") == "card-adr-lvl-bad"
    assert card_key("adr", None) == "card-adr"
