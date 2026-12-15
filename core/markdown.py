"""Showing untrusted text (e.g. error messages from an API) safely in Streamlit's Markdown."""

from __future__ import annotations

import re

_BACKTICK_RUN = re.compile(r"`+")


def literal(text: str) -> str:
    """`text` as a Markdown code span: shown as typed, never parsed (no links, no formatting).

    The fence is one backtick longer than the longest run inside the text, so the text can't
    close the span early. Line breaks become spaces (a blank line would end the span).
    """
    flat = " ".join(text.split())
    if not flat:
        return ""
    fence = "`" * (max((len(run) for run in _BACKTICK_RUN.findall(flat)), default=0) + 1)
    return f"{fence} {flat} {fence}"
