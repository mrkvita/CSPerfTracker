"""Extra styling for the Streamlit app: `assets/style.css` on top of `.streamlit/config.toml`."""

from __future__ import annotations

import streamlit as st

from core.config import PROJECT_ROOT

STYLE_PATH = PROJECT_ROOT / "assets" / "style.css"


# text color, cell fill: green (good), amber (ok), rose (bad); the same colors as assets/style.css
LEVEL_COLORS = {
    "good": ("#3ecf8e", "rgba(62, 207, 142, 0.14)"),
    "ok": ("#e8b04b", "rgba(232, 176, 75, 0.14)"),
    "bad": ("#f06a85", "rgba(240, 106, 133, 0.14)"),
}


def cell_style(level: str | None) -> str:
    """CSS for a table cell (pandas Styler) colored by its level; "" when it has none."""
    if level is None:
        return ""
    color, fill = LEVEL_COLORS[level]
    return f"color: {color}; background-color: {fill}; font-weight: 600"


def card_key(name: str, level: str | None) -> str:
    """Key of a metric card (`st.container(key=...)`): the CSS class `st-key-card-<name>` gives its
    base color, and `-lvl-good|ok|bad` (assets/style.css) recolors it by the value's level."""
    return f"card-{name}" if level is None else f"card-{name}-lvl-{level}"


def apply_theme() -> None:
    """Inject the stylesheet. Call once per run, before the page runs (the stylesheet is a
    static project file, so allowing HTML here doesn't let any data into the page).
    """
    st.markdown(f"<style>{STYLE_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
