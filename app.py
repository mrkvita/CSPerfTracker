"""Entry point / router only. No page content here.

Run: streamlit run app.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import streamlit as st

from core.markdown import literal
from core.refresh import refresh_matches, sync_days
from core.runtime import get_database, get_settings
from core.theme import (
    DEFAULT_THEME,
    THEME_KEY,
    THEME_SETTING,
    THEMES,
    apply_streamlit_theme,
    apply_theme,
    favicon_path,
    get_palette,
)
from sources.faceit import FaceitClient, FaceitError, FaceitSource
from sources.suunto import SuuntoClient, SuuntoError, SuuntoSource
from sources.suunto.activities import classify
from sources.suunto.totp import TotpConstants

FACEIT = "faceit"
SUUNTO = "suunto"


def refresh_faceit() -> None:
    """Sidebar button action: fetch new FACEIT matches and an Elo snapshot."""
    settings = get_settings()
    try:
        with (
            st.spinner("Fetching FACEIT matches..."),
            FaceitClient(settings.faceit_api_key) as client,
        ):
            source = FaceitSource(client, settings.faceit_nickname)
            result = refresh_matches(
                get_database(), source, FACEIT, settings.user_id, datetime.now(UTC)
            )
    except FaceitError as exc:  # no secrets in it, but part of it comes from FACEIT: not Markdown
        st.sidebar.error(literal(str(exc)))
    else:
        st.sidebar.success(f"{result.new_matches} new matches.")


def sync_suunto(full: bool = False) -> None:
    """Sidebar button action: pull sleep, steps and workouts from Suunto (at most once a day).

    `full` re-reads the whole history and ignores the daily limit.
    """
    settings = get_settings()
    constants = TotpConstants(
        settings.suunto_totp_part1, settings.suunto_totp_part2, settings.suunto_totp_xor_key
    )
    try:
        with (
            st.spinner("Fetching Suunto data..."),
            SuuntoClient(
                settings.suunto_email,
                settings.suunto_password,
                constants,
                session_file=settings.db_path.parent / "suunto_session.json",
            ) as client,
        ):
            source = SuuntoSource(client)
            result = sync_days(
                get_database(),
                source,
                SUUNTO,
                settings.user_id,
                datetime.now(UTC),
                full=full,
            )
    except SuuntoError as exc:  # no secrets in it, but part of it comes from Suunto: not Markdown
        st.sidebar.error(literal(str(exc)))
    else:
        if result.skipped_until is not None:
            until = result.skipped_until.astimezone()
            st.sidebar.info(
                f"Suunto was synced recently. Next sync possible {until:%Y-%m-%d %H:%M}."
            )
        else:
            st.sidebar.success(f"{result.days} days and {result.workouts} workouts from Suunto.")
            if source.uncounted_workouts:
                skipped = ", ".join(f"{n}× {name}" for name, n in source.uncounted_workouts.items())
                # names are ours (the activity enum), not text from Suunto
                st.sidebar.info(f"Saved, but not counted as endurance or strength: {skipped}.")


if THEME_KEY not in st.session_state:
    # the address wins (a link, a refresh), then the theme picked last time, then the default
    wanted = st.query_params.get("theme") or get_database().settings.get(
        get_settings().user_id, THEME_SETTING
    )
    st.session_state[THEME_KEY] = wanted if wanted in THEMES else DEFAULT_THEME
st.set_page_config(
    page_title="CS2 performance tracker", page_icon=str(favicon_path()), layout="wide"
)
pages = [
    st.Page("views/home.py", title="Home", icon=":material/home:", default=True),
    st.Page("views/stats.py", title="Analysis", icon=":material/query_stats:"),
    st.Page("views/health.py", title="Health", icon=":material/monitor_heart:"),
    st.Page("views/matches.py", title="Matches", icon=":material/sports_esports:"),
]
page = st.navigation(pages)
# A new session on another theme: once more, now themed. After st.navigation, or the rerun would
# forget which page was open and land on Home.
if apply_streamlit_theme(get_palette()):
    st.rerun()
st.logo(str(favicon_path()), size="large")
get_database()  # shared setup: DB is ready before any page runs
# which synced activities count is decided in code: stored workouts are re-sorted on every run
get_database().workouts.reclassify(get_settings().user_id, classify)
apply_theme()

with st.sidebar:
    if st.button("Refresh FACEIT", width="stretch"):
        refresh_faceit()
    last_sync = get_database().sync_state.get_last_sync(get_settings().user_id, FACEIT)
    if last_sync:
        st.caption(f"Last refresh: {last_sync:%Y-%m-%d %H:%M}")
    if get_settings().suunto_enabled:
        if st.button("Sync Suunto", width="stretch"):
            sync_suunto()
        if st.button(
            "Sync everything",
            width="stretch",
            help="Re-reads the whole Suunto history. Ignores the once-a-day limit: use sparingly.",
        ):
            sync_suunto(full=True)
        last_suunto = get_database().sync_state.get_last_sync(get_settings().user_id, SUUNTO)
        if last_suunto:
            st.caption(f"Last Suunto sync: {last_suunto.astimezone():%Y-%m-%d %H:%M}")


def _remember_theme() -> None:
    st.query_params["theme"] = st.session_state[THEME_KEY]
    get_database().settings.set(get_settings().user_id, THEME_SETTING, st.session_state[THEME_KEY])
    apply_streamlit_theme(get_palette())  # (before the rerun starts, so the browser gets it)


with st.sidebar:
    st.divider()
    st.selectbox(
        "Color theme",
        list(THEMES),
        key=THEME_KEY,
        on_change=_remember_theme,
    )

page.run()
