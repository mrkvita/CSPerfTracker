from datetime import time

import pytest

from sources.manual import parse_clock_time


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8:30", time(8, 30)),
        ("08:30", time(8, 30)),
        ("8.30", time(8, 30)),
        ("8h30", time(8, 30)),
        ("830", time(8, 30)),
        ("0830", time(8, 30)),
        ("8", time(8, 0)),
        ("23:15", time(23, 15)),
        ("07:00:00", time(7, 0)),
        ("  8:30 ", time(8, 30)),
        ("0:05", time(0, 5)),
    ],
)
def test_times_are_read_leniently(text: str, expected: time) -> None:
    assert parse_clock_time(text) == expected


@pytest.mark.parametrize("text", ["", "   "])
def test_blank_means_no_time(text: str) -> None:
    assert parse_clock_time(text) is None


@pytest.mark.parametrize("text", ["24:00", "8:60", "abc", "8:3", "8:30pm", "12345", "-1"])
def test_bad_text_is_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="not a time"):
        parse_clock_time(text)
