"""Per-process shared objects for the Streamlit app (settings and the one database)."""

from __future__ import annotations

import streamlit as st

from core.config import Settings, load_settings
from core.db import Database


# (no spinner: these run before st.set_page_config, which must be the first Streamlit command)
@st.cache_resource(show_spinner=False)
def get_settings() -> Settings:
    return load_settings()


@st.cache_resource(show_spinner=False)
def get_database() -> Database:
    """The one Database (and so the one SQLite connection) for the whole process."""
    return Database(get_settings().db_path)
