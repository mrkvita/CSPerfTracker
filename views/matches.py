"""Matches page: plain tables of FACEIT stats and FACEIT matches."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from analysis.summary import summarize
from core.runtime import get_database, get_settings

db = get_database()
user_id = get_settings().user_id
matches = db.matches.list_all(user_id)

st.title("Matches")

summary = summarize(matches)
if summary is None:
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar.")
    st.stop()

st.subheader("Stats")
elo = db.elo.latest(user_id)
stats = pd.DataFrame(
    [
        {
            "Matches": summary.matches,
            "Win rate %": summary.win_rate,
            "K/D": summary.kd,
            "K/R": summary.kr,
            "ADR": summary.adr,
            "HS %": summary.hs_pct,
            "Elo": elo.elo if elo else None,
        }
    ]
)
st.dataframe(
    stats,
    hide_index=True,
    column_config={
        "Win rate %": st.column_config.NumberColumn(format="%.0f"),
        "K/D": st.column_config.NumberColumn(format="%.2f"),
        "K/R": st.column_config.NumberColumn(format="%.2f"),
        "ADR": st.column_config.NumberColumn(format="%.1f"),
        "HS %": st.column_config.NumberColumn(format="%.0f"),
        "Elo": st.column_config.NumberColumn(format="%d"),
    },
)

st.subheader("Match list")
table = pd.DataFrame(
    {
        "Played": [m.played_at.replace(tzinfo=None) for m in matches],  # local wall-clock time
        "Map": [m.map for m in matches],
        "Result": ["Win" if m.won else "Loss" for m in matches],
        "K": [m.kills for m in matches],
        "D": [m.deaths for m in matches],
        "A": [m.assists for m in matches],
        "K/D": [m.kills / m.deaths if m.deaths else None for m in matches],
        "ADR": [m.adr for m in matches],
        "HS %": [m.hs_pct for m in matches],
        "Rounds": [m.rounds for m in matches],
    }
).iloc[::-1]  # newest first
st.dataframe(
    table,
    hide_index=True,
    column_config={
        "Played": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm"),
        "K/D": st.column_config.NumberColumn(format="%.2f"),
        "ADR": st.column_config.NumberColumn(format="%.1f"),
        "HS %": st.column_config.NumberColumn(format="%.0f"),
    },
)
