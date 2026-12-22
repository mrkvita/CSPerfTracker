"""Extra styling for the Streamlit app: `assets/style.css` on top of `.streamlit/config.toml`.

Color themes (dark, picked in the sidebar), defined in `assets/themes.toml`. The stylesheet only
uses CSS variables; the theme sets them, also for Streamlit's own widgets (radio, checkbox, tabs,
segmented control), which are recolored in the stylesheet; tables and the rest of Streamlit get the
palette through its `theme.*` options (the base look is `.streamlit/config.toml`, graphite).
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import MISSING, dataclass, fields
from pathlib import Path

import streamlit as st
from streamlit import config as st_config

from core.config import PROJECT_ROOT

STYLE_PATH = PROJECT_ROOT / "assets" / "style.css"
THEMES_PATH = PROJECT_ROOT / "assets" / "themes.toml"  # the color themes (one table each)
THEME_KEY = "theme"  # session state key of the picked theme's name
THEME_SETTING = "theme"  # name of the saved pick in the per-user settings (core/db)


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
    # optional in the file: the dark-theme defaults
    text: str = "#e6e8ee"  # main text
    on_brand: str = "#ffffff"  # text on a solid accent (primary button)
    good: str = "#3ecf8e"  # levels: good / ok / bad (also win / loss)
    ok: str = "#ffb547"
    bad: str = "#ff5a5f"
    mode: str = "dark"  # "dark" or "light": Streamlit's base theme for its own widgets


HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def load_themes(path: Path = THEMES_PATH) -> dict[str, Palette]:
    """The themes of `assets/themes.toml`, in file order; a missing key, an unknown key or a bad
    color is an error."""
    with path.open("rb") as file:
        raw = tomllib.load(file)
    every = [f.name for f in fields(Palette)]
    required = {f.name for f in fields(Palette) if f.default is MISSING}
    themes: dict[str, Palette] = {}
    for name, colors in raw.items():
        if not isinstance(colors, dict) or not required <= set(colors) <= set(every):
            raise ValueError(
                f"theme {name!r} in {path.name} needs {sorted(required)} and may also have "
                f"{sorted(set(every) - required)}"
            )
        for key, value in colors.items():
            if key == "mode":
                if value not in ("dark", "light"):
                    raise ValueError(f'theme {name!r}: mode must be "dark" or "light"')
            elif not isinstance(value, str) or not HEX_COLOR.fullmatch(value):
                raise ValueError(f"theme {name!r}: {key} = {value!r} is not a #rrggbb color")
        themes[name] = Palette(**colors)
    if not themes:
        raise ValueError(f"{path.name} has no themes")
    return themes


THEMES: dict[str, Palette] = load_themes()
DEFAULT_THEME = next(iter(THEMES))  # the first one in the file


def get_palette() -> Palette:
    """The palette of the theme picked in this session."""
    return THEMES.get(st.session_state.get(THEME_KEY, DEFAULT_THEME), THEMES[DEFAULT_THEME])


def streamlit_theme_options(palette: Palette) -> dict[str, str]:
    """Streamlit's own theme options for a palette: the colors its widgets and tables draw with
    (a table is a canvas, so the stylesheet can't reach it)."""
    return {
        "theme.base": palette.mode,
        "theme.textColor": palette.text,
        "theme.greenColor": palette.good,
        "theme.yellowColor": palette.ok,
        "theme.redColor": palette.bad,
        "theme.primaryColor": palette.brand,
        "theme.linkColor": palette.brand,
        "theme.violetColor": palette.brand_2,
        "theme.blueColor": palette.brand_2,
        "theme.backgroundColor": palette.bg,
        "theme.secondaryBackgroundColor": palette.surface,
        "theme.borderColor": palette.border,
        "theme.dataframeBorderColor": palette.border,
        "theme.dataframeHeaderBackgroundColor": palette.surface,
        "theme.dataframeHeaderTextColor": palette.muted,
        "theme.sidebar.backgroundColor": palette.sidebar,
    }


def apply_streamlit_theme(palette: Palette) -> bool:
    """Set Streamlit's theme options to the palette; True if any of them changed.

    The browser gets the theme at the start of each run, so after a change the run that made it
    is one behind: the caller reruns once (or, for a picker, the change happens in its callback,
    which runs before the next run starts). The options are process-wide: fine for one user.
    """
    changed = False
    for name, value in streamlit_theme_options(palette).items():
        if st_config.get_option(name) != value:
            st_config.set_option(name, value)
            changed = True
    return changed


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


def level_color(level: str) -> str:
    """The theme's color of a level: "good", "ok" or "bad"."""
    palette = get_palette()
    return {"good": palette.good, "ok": palette.ok, "bad": palette.bad}[level]


def with_alpha(hex_color: str, alpha: float) -> str:
    """`#rrggbb` as an rgba() string."""
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha})"


def cell_style(level: str | None) -> str:
    """CSS for a table cell (pandas Styler) colored by its level; "" when it has none."""
    if level is None:
        return ""
    color = level_color(level)
    return f"color: {color}; background-color: {with_alpha(color, 0.16)}; font-weight: 600"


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
