"""Stats page (wireframe p.2): FACEIT stats + correlation graphs.

Built so far (F4): one graph, hours slept vs. ADR, with an OLS trendline, Pearson r and n.
Still to come: F5 stat cards, stat and factor dropdowns, date range, line/scatter switch;
F6 day detail when a day in the chart is clicked.
"""

from __future__ import annotations

import plotly.express as px
import streamlit as st

from analysis.correlate import MIN_POINTS_FOR_TREND, daily_adr, pearson, sleep_vs_adr
from core.runtime import get_database, get_settings

db = get_database()
user_id = get_settings().user_id

st.title("Stats")

matches = db.matches.list_all(user_id)
adr = daily_adr(matches)
if not adr:
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar.")
    st.stop()

first, last = min(adr), max(adr)
days = db.days.list_range(user_id, first, last)
points = sleep_vs_adr(days, adr)

st.subheader("Hours slept vs. ADR")
if points.empty:
    st.info("No day has both sleep and matches yet. Log sleep on the **Health** page.")
    st.stop()

correlation = pearson(points["sleep_hours"], points["adr"])
left, middle, right = st.columns(3)
left.metric("Days", len(points))
middle.metric("Pearson r", "n/a" if correlation is None else f"{correlation.r:+.2f}")
right.metric("n", "n/a" if correlation is None else correlation.n)

figure = px.scatter(
    points,
    x="sleep_hours",
    y="adr",
    trendline="ols" if len(points) >= MIN_POINTS_FOR_TREND and correlation else None,
    hover_data={"day": True, "sleep_hours": ":.1f", "adr": ":.1f"},
    labels={"sleep_hours": "Sleep (h)", "adr": "ADR (round-weighted daily average)"},
)
st.plotly_chart(figure, width="stretch")
if len(points) < MIN_POINTS_FOR_TREND:
    st.caption(f"Need at least {MIN_POINTS_FOR_TREND} days for a trendline.")
