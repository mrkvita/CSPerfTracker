"""Home (landing) page: what the app is, a snapshot of the latest form, and the way to each page."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from analysis.levels import level
from analysis.maps import map_name
from analysis.summary import summarize
from core.config import LOCAL_TIMEZONE
from core.runtime import get_database, get_settings
from core.theme import card_key, favicon_path
from sources.manual import DayRow, row_from_record

FORM_MATCHES = 10  # "recent form" = the last this many matches
TILES = (  # (page file, icon, title, what it is for)
    (
        "views/stats.py",
        ":material/query_stats:",
        "Analysis",
        "How sleep, coffee, mood and training link to your results.",
    ),
    (
        "views/health.py",
        ":material/monitor_heart:",
        "Health",
        "Log your day: sleep, coffee, mood, warm-up and workouts.",
    ),
    (
        "views/matches.py",
        ":material/sports_esports:",
        "Matches",
        "Your FACEIT history as a feed, a table or per map.",
    ),
)

db = get_database()
user_id = get_settings().user_id
matches = db.matches.list_all(user_id)
today = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()

with st.container(key="hero"):
    logo, text = st.columns([1, 9], vertical_alignment="center")
    logo.image(str(favicon_path()), width=88)
    text.title("CS2 performance tracker")
    text.caption(
        "Your FACEIT results next to your sleep, coffee, mood and training: "
        "find out what actually makes you play better."
    )

st.subheader("Right now")
if not matches:
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar to load your history.")
else:
    last = matches[-1]
    form = summarize(matches[-FORM_MATCHES:])
    record = db.days.get(user_id, today)
    logged = record is not None and row_from_record(record) != DayRow(day=today)
    last_score = (
        "" if last.rounds_won is None else f" {last.rounds_won}:{last.rounds - last.rounds_won}"
    )
    recent = matches[-FORM_MATCHES:]
    win_text = f"{form.win_rate:.0f}%" if form else "-"
    adr_text = f"{form.adr:.0f}" if form and form.adr is not None else "-"
    cards = [  # (card key, label, value, small note under it)
        (
            card_key("last", "good" if last.won else "bad"),
            "Last match",
            f"{'Win' if last.won else 'Loss'}{last_score}",
            f"{map_name(last.map)} · {last.played_at:%a %d %b, %H:%M}",
        ),
        (
            card_key("form", level("win_rate_pct", form.win_rate) if form else None),
            f"Win rate, last {FORM_MATCHES}",
            win_text,
            f"{len(recent)} matches",
        ),
        (
            card_key("formadr", level("adr", form.adr) if form else None),
            f"ADR, last {FORM_MATCHES}",
            adr_text,
            "average damage per round",
        ),
        (
            card_key("today", "good" if logged else "ok"),
            "Today",
            "Logged" if logged else "Not yet",
            f"{today:%A %d %b}",
        ),
    ]
    for column, (key, label, value, note) in zip(st.columns(len(cards)), cards, strict=True):
        with column, st.container(border=True, key=key):
            st.metric(label, value, border=False)
            st.caption(note)

st.subheader("Where to")
for column, (page, icon, title, about) in zip(st.columns(len(TILES)), TILES, strict=True):
    with column, st.container(border=True, key=f"tile-{title.lower()}"):
        st.markdown(f"**{title}**")
        st.caption(about)
        st.page_link(page, label=f"Open {title}", icon=icon, width="stretch")
