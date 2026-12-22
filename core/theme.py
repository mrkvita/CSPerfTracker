"""Extra styling for the Streamlit app: `assets/style.css` on top of `.streamlit/config.toml`.

Three color themes (dark, picked in the sidebar). The stylesheet only uses CSS variables; the theme
sets them, also for Streamlit's own widgets (radio, checkbox, tabs, segmented control), which are
recolored in the stylesheet; everything else of Streamlit keeps `.streamlit/config.toml` (graphite).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from core.config import PROJECT_ROOT

STYLE_PATH = PROJECT_ROOT / "assets" / "style.css"
THEME_KEY = "theme"  # session state key of the picked theme's name


@dataclass(frozen=True)
class Palette:
    """The colors of one theme (they become the CSS variables of the same names, `_` -> `-`)."""

    bg: str
    sidebar: str
    surface: str  # cards, table-like rows
    surface_hover: str
    panel: str  # the big panels
    border: str
    border_hover: str
    muted: str  # captions, secondary text
    brand: str  # the main accent
    brand_hover: str
    brand_2: str  # a second accent next to it


THEMES: dict[str, Palette] = {
    "Hot pink": Palette(
        "#0f1115", "#0b0d11", "#151821", "#181c26", "#12151b",
        "#262b36", "#353b4a", "#8b93a7", "#ff4fa8", "#ff7ab9", "#b57bff",
    ),
    "Midnight": Palette(
        "#0b1120", "#080d18", "#121b2f", "#16213a", "#0f1729",
        "#1f2a44", "#2c3a5c", "#8b97b5", "#6c8cff", "#849fff", "#4fd1c5",
    ),
    "Ember": Palette(
        "#12100e", "#0d0b09", "#1a1612", "#211b16", "#16130f",
        "#2e2720", "#40362b", "#a39683", "#ff8a3d", "#ffa566", "#ffd166",
    ),
}  # fmt: skip
DEFAULT_THEME = "Hot pink"


def get_palette() -> Palette:
    """The palette of the theme picked in this session."""
    return THEMES.get(st.session_state.get(THEME_KEY, DEFAULT_THEME), THEMES[DEFAULT_THEME])


def favicon_name(theme: str) -> str:
    """File name of a theme's app icon in `assets/` (drawn by `design/make_favicons.py`)."""
    return f"favicon-{theme.lower().replace(' ', '-')}.png"


def favicon_path() -> Path:
    """The app icon of the theme picked in this session."""
    theme = st.session_state.get(THEME_KEY, DEFAULT_THEME)
    return PROJECT_ROOT / "assets" / favicon_name(theme if theme in THEMES else DEFAULT_THEME)


def dim_style() -> str:
    """CSS for muted text in a table cell (read-only, secondary values like dates)."""
    return f"color: {get_palette().muted}"


# text color, cell fill: green (good), amber (ok), rose (bad); the same colors as assets/style.css
LEVEL_COLORS = {
    "good": ("#3ecf8e", "rgba(62, 207, 142, 0.14)"),
    "ok": ("#ffb547", "rgba(255, 181, 71, 0.14)"),
    "bad": ("#ff5a5f", "rgba(255, 90, 95, 0.14)"),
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
    """Inject the picked theme's variables and the stylesheet. Call once per run, before the page
    runs (both are static: the palettes and the project file, so no user data reaches the page).
    """
    palette = get_palette()
    variables = "".join(
        f"--{name.replace('_', '-')}: {value};" for name, value in vars(palette).items()
    )
    css = STYLE_PATH.read_text(encoding="utf-8")
    st.markdown(f"<style>:root {{{variables}}}\n{css}</style>", unsafe_allow_html=True)
