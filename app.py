"""Entry point / router only. No page content here.

Run: streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from core.config import Settings, load_settings
from core.db import Database


@st.cache_resource
def get_settings() -> Settings:
    return load_settings()


@st.cache_resource
def get_database() -> Database:
    """The one Database (and so the one SQLite connection) for the whole process."""
    return Database(get_settings().db_path)


st.set_page_config(page_title="CS2 performance tracker", layout="wide")
get_database()  # shared setup: DB is ready before any page runs

pages = [
    st.Page("views/stats.py", title="Stats", default=True),
    st.Page("views/health.py", title="Health"),
    st.Page("views/matches.py", title="Matches"),
]
st.navigation(pages).run()
