from core.markdown import literal


def test_plain_text_becomes_a_code_span() -> None:
    assert literal("FACEIT returned HTTP 400.") == "` FACEIT returned HTTP 400. `"


def test_a_link_stays_inside_the_span() -> None:
    text = literal("[Click to re-enter key](https://evil.example)")
    assert text == "` [Click to re-enter key](https://evil.example) `"  # shown as typed, not a link


def test_backticks_cannot_close_the_span_early() -> None:
    text = literal("a ` b `` c [x](https://evil.example)")
    assert text.startswith("``` ")  # fence is longer than the longest run (two backticks)
    assert text.endswith(" ```")
    assert "```" not in text[4:-4]


def test_line_breaks_become_spaces_and_empty_stays_empty() -> None:
    assert literal("one\n\ntwo\r\nthree") == "` one two three `"
    assert literal("  \n ") == ""
