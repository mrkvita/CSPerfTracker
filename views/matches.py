"""Matches page: stat cards and the match history in three layouts to pick from.

Feed (one card per match, newest first), Table (a colored table) and Maps (one card per map).
Green is a win or a good number, rose a loss or a bad one (thresholds in `analysis/levels.py`).
"""

from __future__ import annotations

from collections import defaultdict
from math import ceil

import pandas as pd
import streamlit as st

from analysis.levels import Level, level
from analysis.maps import map_icon_url, map_name
from analysis.summary import summarize, summary_cards
from core.choice import single_choice
from core.models import MatchRecord
from core.pager import clamp_page, reset_page_callback, show_pager
from core.runtime import get_database, get_settings
from core.theme import card_key, cell_style, dim_style

FEED, TABLE, MAPS = "Feed", "Table", "Maps"
LAYOUTS = (FEED, TABLE, MAPS)
TABLE_SIZES = (25, 50, 100)  # rows per page of the table
FEED_STEP = 25  # matches added by each "Show more"
CARDS_PER_ROW = 4
CARD_WIDTHS = [1, 1, 1, 1.7, 1, 1, 1, 1]  # the K / D / A card holds three numbers: wider
LEVEL_MARKDOWN_COLOR = {"good": "green", "ok": "orange", "bad": "red"}  # st.markdown :color[..]


def _kd(m: MatchRecord) -> float | None:
    return m.kills / m.deaths if m.deaths else None


def _score(m: MatchRecord) -> str:
    """ "19:17" (my team first), "-" when the score isn't stored."""
    return "-" if m.rounds_won is None else f"{m.rounds_won}:{m.rounds - m.rounds_won}"


def _colored(text: str, metric: str, value: float | None) -> str:
    """Markdown text colored by the level of `value` (plain when it has none)."""
    color = LEVEL_MARKDOWN_COLOR.get(level(metric, value) or "")
    return text if color is None else f":{color}[{text}]"


def _show_feed(matches: list[MatchRecord]) -> None:
    """One bordered card per match, newest first; its left edge is green (win) or rose (loss)."""
    shown = st.session_state.setdefault("matches_shown", FEED_STEP)
    for m in matches[:shown]:
        result = "win" if m.won else "loss"
        with st.container(border=True, key=f"match-{result}-{m.match_id}"):
            when, icon, name, outcome, kda, kd, adr, hs = st.columns(
                [1.5, 0.55, 1.2, 1.3, 1.5, 0.9, 0.9, 0.9], vertical_alignment="center"
            )
            when.caption(f"{m.played_at:%a %d %b}  \n{m.played_at:%H:%M}")
            if url := map_icon_url(m.map):
                icon.image(url, width=40)
            name.markdown(f"**{map_name(m.map)}**")
            outcome.markdown(f"**{':green[Win]' if m.won else ':red[Loss]'}** {_score(m)}")
            kda.markdown(f"{m.kills} / {m.deaths} / {m.assists}")
            kd.markdown(_colored(f"{_kd(m):.2f} K/D" if m.deaths else "-", "kd", _kd(m)))
            adr.markdown(_colored(f"{m.adr:.0f} ADR" if m.adr is not None else "-", "adr", m.adr))
            hs.markdown(
                _colored(f"{m.hs_pct:.0f}% HS" if m.hs_pct is not None else "-", "hs_pct", m.hs_pct)
            )
    more = min(FEED_STEP, len(matches) - shown)
    if more > 0 and st.button(f"Show {more} more", width="stretch"):
        st.session_state["matches_shown"] = shown + FEED_STEP
        st.rerun()
    st.caption(f"Showing {min(shown, len(matches))} of {len(matches)} matches.")


def _result_style(result: object) -> str:
    return cell_style({"Win": "good", "Loss": "bad"}.get(str(result)))


def _level_style(metric: str, value: object) -> str:
    return cell_style(level(metric, value) if isinstance(value, float) else None)


def _show_table(all_matches: list[MatchRecord]) -> None:
    """The colored table, one page at a time (the history can be thousands of matches)."""
    size_label, size_column = st.columns([6, 1.5], vertical_alignment="center")
    size = size_column.selectbox(
        "Rows per page",
        TABLE_SIZES,
        key="matches_size",
        label_visibility="collapsed",
        on_change=reset_page_callback("matches"),
    )
    pages = max(1, ceil(len(all_matches) / size))
    page = clamp_page("matches", pages)
    size_label.caption(f"{len(all_matches)} matches, newest first")
    matches = all_matches[(page - 1) * size : page * size]
    table = pd.DataFrame(
        {
            "Played": [m.played_at.replace(tzinfo=None) for m in matches],  # local wall-clock time
            "": [map_icon_url(m.map) for m in matches],  # the map's icon
            "Map": [map_name(m.map) for m in matches],
            "Result": ["Win" if m.won else "Loss" for m in matches],
            "Score": [_score(m) for m in matches],
            "K": [m.kills for m in matches],
            "D": [m.deaths for m in matches],
            "A": [m.assists for m in matches],
            "K/D": [_kd(m) for m in matches],
            "ADR": [m.adr for m in matches],
            "HS %": [m.hs_pct for m in matches],
            "Rounds": [m.rounds for m in matches],
        }
    )
    styled = (
        table.style.map(_result_style, subset=["Result"])
        .map(lambda _: dim_style(), subset=["Played"])
        .map(lambda v: _level_style("kd", v), subset=["K/D"])
        .map(lambda v: _level_style("adr", v), subset=["ADR"])
        .map(lambda v: _level_style("hs_pct", v), subset=["HS %"])
    )
    st.dataframe(
        styled,
        hide_index=True,
        column_config={
            "Played": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm"),
            "": st.column_config.ImageColumn(width="small"),
            "K/D": st.column_config.NumberColumn(format="%.2f"),
            "ADR": st.column_config.NumberColumn(format="%.1f"),
            "HS %": st.column_config.NumberColumn(format="%.0f"),
        },
    )
    show_pager("matches", page, pages)


def _show_maps(matches: list[MatchRecord]) -> None:
    """One card per map, most played first; its color is the win rate's level."""
    by_map: dict[str, list[MatchRecord]] = defaultdict(list)
    for m in matches:
        by_map[m.map].append(m)
    ordered = sorted(by_map.items(), key=lambda item: len(item[1]), reverse=True)
    columns = []
    for n, (name, played) in enumerate(ordered):
        if n % CARDS_PER_ROW == 0:
            columns = st.columns(CARDS_PER_ROW)
        summary = summarize(played)
        if summary is None:  # (never: a map has at least one match)
            continue
        card_level: Level | None = level("win_rate_pct", summary.win_rate)
        with (
            columns[n % CARDS_PER_ROW],
            st.container(border=True, key=card_key(f"map-{n}", card_level)),
        ):
            if url := map_icon_url(name):
                st.image(url, width=56)
            st.metric(map_name(name), f"{summary.win_rate:.0f}% wins", border=False)
            adr = "-" if summary.adr is None else f"{summary.adr:.0f}"
            kd = "-" if summary.kd is None else f"{summary.kd:.2f}"
            st.caption(f"{summary.matches} matches  \nADR {adr} · K/D {kd}")


db = get_database()
user_id = get_settings().user_id
matches = db.matches.list_all(user_id)

st.title(":material/sports_esports: Matches")

summary = summarize(matches)
if summary is None:
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar.")
    st.stop()

elo = db.elo.latest(user_id)
with st.container(border=True, key="stats-panel"):
    cards = summary_cards(summary, elo.elo if elo else None)
    for column, card in zip(st.columns(CARD_WIDTHS), cards, strict=True):
        with column, st.container(border=True, key=card_key(card.name, card.level)):
            st.metric(card.label, card.value, border=False)

layout = single_choice("Layout", list(LAYOUTS), default=FEED, key="matches_layout")
newest_first = matches[::-1]
if layout == TABLE:
    _show_table(newest_first)
elif layout == MAPS:
    _show_maps(newest_first)
else:
    _show_feed(newest_first)
