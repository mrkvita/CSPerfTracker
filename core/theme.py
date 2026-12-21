"""Extra styling for the Streamlit app: `assets/style.css` on top of `.streamlit/config.toml`."""

from __future__ import annotations

import streamlit as st

from core.config import PROJECT_ROOT

STYLE_PATH = PROJECT_ROOT / "assets" / "style.css"


def card_key(name: str, level: str | None) -> str:
    """Key of a metric card (`st.container(key=...)`): the CSS class `st-key-card-<name>` gives its
    base color, and `-lvl-good|ok|bad` (assets/style.css) recolors it by the value's level."""
    return f"card-{name}" if level is None else f"card-{name}-lvl-{level}"


def apply_theme() -> None:
    """Inject the stylesheet. Call once per run, before the page runs (the stylesheet is a
    static project file, so allowing HTML here doesn't let any data into the page).
    """
    st.markdown(f"<style>{STYLE_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
