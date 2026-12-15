"""Entry point / router only. No page content here.

Run: streamlit run app.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import streamlit as st

from core.markdown import literal
from core.refresh import refresh_matches
from core.runtime import get_database, get_settings
from core.theme import apply_theme
from sources.faceit import FaceitClient, FaceitError, FaceitSource

FACEIT = "faceit"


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


st.set_page_config(page_title="CS2 performance tracker", layout="wide")
get_database()  # shared setup: DB is ready before any page runs
apply_theme()

with st.sidebar:
    if st.button("Refresh FACEIT", width="stretch"):
        refresh_faceit()
    last_sync = get_database().sync_state.get_last_sync(get_settings().user_id, FACEIT)
    if last_sync:
        st.caption(f"Last refresh: {last_sync:%Y-%m-%d %H:%M}")

pages = [
    st.Page("views/stats.py", title="Stats", icon=":material/query_stats:", default=True),
    st.Page("views/health.py", title="Health", icon=":material/monitor_heart:"),
    st.Page("views/matches.py", title="Matches", icon=":material/sports_esports:"),
]
st.navigation(pages).run()
