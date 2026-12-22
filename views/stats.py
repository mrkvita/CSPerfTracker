"""Stats page (wireframe p.2): FACEIT-style stat cards + correlation graphs.

Top: stat cards over a date range. Below: one graph of a factor (what the day was like) against a
performance stat, as a line over time or a scatter with an OLS trendline, with the link described
in plain words (strength, direction, a trust score for the number of days compared).
Clicking a day in the chart opens its day detail (F6): that day's performance and health
numbers and a small per-match graph.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from analysis.correlate import (
    FACTORS,
    MIN_POINTS_FOR_TREND,
    TRUST_THRESHOLD,
    Correlation,
    Factor,
    factor_vs_stat,
    gaming_day,
    pearson,
)
from analysis.daily_stats import ELO_CHANGE, daily_stats
from analysis.day_detail import day_from_points, health_cards, matches_on
from analysis.levels import LINK_LEVELS, Level, level
from analysis.lifestyle import SCORE_LABEL, lifestyle_scores
from analysis.summary import summarize, summary_cards
from core.config import LOCAL_TIMEZONE
from core.db.facades.elo_facade import EloSnapshot
from core.models import MatchRecord
from core.runtime import get_database, get_settings
from core.theme import card_key, get_palette, level_color

LINE_MODE = "Line over time"
SCATTER_MODE = "Scatter"
CHART_KEY = "graph-chart"
DETAIL_DAY_KEY = "detail-day"  # session state: the day whose detail is open (a date)
SCROLL_KEY = "scroll-to-detail"  # session state: a day was just clicked, so scroll to its detail
# Number format of each stat on the day detail cards; any other stat gets one decimal.
# daily stat label -> the metric whose thresholds color its card (see analysis/levels.py)
STAT_LEVELS = {
    "ADR": "adr",
    "K/D": "kd",
    "K/R": "kr",
    "HS %": "hs_pct",
    "Win rate %": "win_rate_pct",
}
STAT_FORMATS = {"K/D": ".2f", "K/R": ".2f", "HS %": ".0f", "Win rate %": ".0f", ELO_CHANGE: "+.0f"}
CARDS_PER_ROW = 4
CARDS_IN_ROW = 8  # the stat cards, all the same width
# dragmode=False: dragging does nothing (no zoom, pan or box select), so a click is the only
# thing the chart reacts to; box-selecting several days would also leave "which day?" open.
MARKER_SIZE = 12  # big enough to click a day (plotly's default of 6 is hard to hit)
HOVER_DISTANCE = 40  # px: a click selects the nearest point within this distance


def pick_range(label: str, key: str, low: date, high: date) -> tuple[date, date] | None:
    """A date range picker; None while only the first day is picked (it returns 1 date then).

    The bounds are part of the widget key: a keyed date_input keeps its stored value when the
    bounds move, so after a refresh with newer matches it would still end on the old last day.
    New bounds make a new widget with the full range as default.
    """
    picked = st.date_input(
        label,
        value=(low, high),
        min_value=low,
        max_value=high,
        key=f"{key}-{low}-{high}",
        format="YYYY-MM-DD",
    )
    if len(picked) != 2:
        st.caption("Pick the last day of the range.")
        return None
    return picked[0], picked[1]


def show_cards(
    matches: list[MatchRecord], snapshots: list[EloSnapshot], first: date, last: date
) -> None:
    """One panel (wireframe): title on top, one row of cards for the picked dates below."""
    with st.container(border=True, key="stats-panel"):
        st.subheader("Your stats")
        _card_row(matches, snapshots, first, last)


def _card_row(
    matches: list[MatchRecord], snapshots: list[EloSnapshot], first: date, last: date
) -> None:
    summary = summarize([m for m in matches if first <= gaming_day(m.played_at) <= last])
    if summary is None:
        st.info("No matches on these dates.")
        return
    # Elo as of the end of the range (the last reading taken by then)
    elo = next((s for s in reversed(snapshots) if gaming_day(s.taken_at) <= last), None)
    cards = summary_cards(summary, elo.elo if elo else None)
    for column, card in zip(st.columns(CARDS_IN_ROW), cards, strict=True):
        with column, st.container(border=True, key=card_key(card.name, card.level)):
            st.metric(card.label, card.value, border=False)


def _clock_text(hours: float) -> str:
    minutes = round(hours * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _value_text(value: float, clock: bool) -> str:
    """A factor value for hover text: a clock time, a whole number (mood 3) or one decimal."""
    if clock:
        return _clock_text(value)
    return f"{value:.0f}" if value == round(value) else f"{value:.1f}"


def _clock_ticks(values: pd.Series) -> tuple[list[int], list[str]]:
    """Axis ticks on whole hours (every 2 h when the span is wide), labelled as clock times."""
    first, last = math.floor(values.min()), math.ceil(values.max())
    step = 1 if last - first <= 8 else 2
    ticks = list(range(first, last + 1, step))
    return ticks, [_clock_text(t) for t in ticks]


def scatter_figure(points: pd.DataFrame, factor: Factor, stat: str, trend: bool) -> go.Figure:
    figure = px.scatter(
        points,
        x="factor",
        y="stat",
        trendline="ols" if trend else None,
        custom_data=["iso"],  # first customdata entry = the day, read back on a click
        hover_data={"day": True, "shown": True, "factor": False, "stat": ":.1f"},
        labels={"factor": factor.label, "stat": stat, "shown": factor.label},
    )
    # the trendline's own hover would show its internal formula and column names
    figure.update_traces(hoverinfo="skip", selector={"mode": "lines"})
    figure.update_traces(marker_size=MARKER_SIZE, selector={"mode": "markers"})
    figure.update_layout(hoverdistance=HOVER_DISTANCE, dragmode=False)
    if factor.clock:
        ticks, text = _clock_ticks(points["factor"])
        figure.update_xaxes(tickvals=ticks, ticktext=text)
    return figure


def line_figure(points: pd.DataFrame, factor: Factor, stat: str) -> go.Figure:
    """Both over time: the stat on the left axis, the factor on the right one."""
    figure = make_subplots(specs=[[{"secondary_y": True}]])
    figure.add_trace(
        go.Scatter(
            x=points["day"],
            y=points["stat"],
            name=stat,
            mode="lines+markers",
            line={"color": get_palette().brand},
            marker={"size": MARKER_SIZE},
            customdata=points[["iso"]],
            hovertemplate="%{x}<br>" + stat + ": %{y:.1f}<extra></extra>",
        ),
        secondary_y=False,
    )
    figure.add_trace(
        go.Scatter(
            x=points["day"],
            y=points["factor"],
            name=factor.label,
            mode="lines+markers",
            line={"color": get_palette().brand_2},
            marker={"size": MARKER_SIZE},
            customdata=points[["iso", "shown"]],
            hovertemplate="%{x}<br>" + factor.label + ": %{customdata[1]}<extra></extra>",
        ),
        secondary_y=True,
    )
    figure.update_yaxes(title_text=stat, color=get_palette().brand, secondary_y=False)
    figure.update_yaxes(
        title_text=factor.label, color=get_palette().brand_2, showgrid=False, secondary_y=True
    )
    if factor.clock:
        ticks, text = _clock_ticks(points["factor"])
        figure.update_yaxes(tickvals=ticks, ticktext=text, secondary_y=True)
    figure.update_layout(
        legend={"orientation": "h", "y": 1.1}, hoverdistance=HOVER_DISTANCE, dragmode=False
    )
    return figure


def show_graph(by_stat: dict[str, dict[date, float]], first: date, last: date) -> None:
    """The title above a panel: first how the two chosen metrics are linked (days compared, link,
    trust, the plain-words sentence), then the health-metric and performance-metric dropdowns,
    then the chart switch and the chart (the switch is drawn before the early returns so it keeps
    its state). The dates are the page's one picker.
    """
    with st.container(border=True, key="graph-panel"):
        st.subheader("Correlation graphs")
        if not by_stat:
            st.info("No match has the numbers needed for a graph yet.")
            return
        summary = st.container()  # sits above the controls, filled once they have been read
        factor_col, stat_col = st.columns(2)
        factor_label = factor_col.selectbox(
            "Health metric", [SCORE_LABEL, *(f.label for f in FACTORS)]
        )
        stat_label = str(stat_col.selectbox("Performance metric", list(by_stat)))
        # drawn before any early return: a keyed widget that is skipped in a run loses its state
        mode = st.radio("Chart", [LINE_MODE, SCATTER_MODE], horizontal=True, key="chart-mode")
        stat = {day: v for day, v in by_stat[stat_label].items() if first <= day <= last}
        user_id = get_settings().user_id
        if factor_label == SCORE_LABEL:
            # the score needs the whole history up to today (usual times, min-max), as on the Health
            # page, so a day has the same score on both pages
            today = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()
            scores = lifestyle_scores(get_database().days.list_range(user_id, date.min, today))
            factor = Factor(SCORE_LABEL, "a higher lifestyle score", lambda d: scores.get(d.day))
        else:
            factor = next(f for f in FACTORS if f.label == factor_label)
        days = get_database().days.list_range(user_id, first, last)
        points = factor_vs_stat(days, stat, factor)
        with summary:
            if points.empty:
                st.info(f"No day has both {factor.label} and {stat_label} in these dates yet.")
                return
            points["shown"] = [_value_text(v, factor.clock) for v in points["factor"]]
            points["iso"] = [d.isoformat() for d in points["day"]]
            correlation = pearson(points["factor"], points["stat"])
            _show_link(points, correlation, factor, stat_label)
        if mode == LINE_MODE:
            figure = line_figure(points, factor, stat_label)
        else:
            figure = scatter_figure(points, factor, stat_label, correlation is not None)
        st.plotly_chart(
            figure, width="stretch", key=CHART_KEY, on_select=_open_day, selection_mode="points"
        )
        st.caption("Click a day in the chart to see its details below.")
        # only the scatter has a trendline
        if mode == SCATTER_MODE and len(points) < MIN_POINTS_FOR_TREND:
            st.caption(f"Need at least {MIN_POINTS_FOR_TREND} days for a trendline.")


def _open_day() -> None:
    """Chart click callback: remember the clicked day and ask for a scroll to its detail.

    Clicking the only selected point clears the selection (an empty one): that is a click on the
    day that is already open, so the detail stays and only the scroll is repeated.
    """
    day = day_from_points(st.session_state[CHART_KEY]["selection"]["points"])
    if day is not None:
        st.session_state[DETAIL_DAY_KEY] = day
    if day is not None or DETAIL_DAY_KEY in st.session_state:
        st.session_state[SCROLL_KEY] = True


def _show_link(
    points: pd.DataFrame, correlation: Correlation | None, factor: Factor, stat_label: str
) -> None:
    """Days compared, link and trust cards, and the link in plain words."""
    days_col, link_col, trust_col = st.columns(3)
    days_col.metric("Days compared", len(points))
    if correlation is None:
        link_col.metric("Link", "Can't tell yet")
        trust_col.metric("Trust", "n/a")
        if len(points) >= MIN_POINTS_FOR_TREND:
            st.caption(
                f"{factor.label} or {stat_label} is the same on every day, so nothing to compare."
            )
        return
    with link_col.container(key=f"sig-link-lvl-{LINK_LEVELS[correlation.strength]}"):
        st.metric(
            "Link",
            correlation.strength,
            help=f"Pearson correlation r = {correlation.r:+.2f} (from -1 to +1; 0 means no link).",
        )
    with trust_col.container(key=f"sig-trust-lvl-{level('trust', correlation.trust)}"):
        st.metric(
            "Trust",
            f"{correlation.trust:.0%}",
            help=(
                "How sure we can be that this link is not just luck, for this number of days "
                f"(1 minus the p-value). {TRUST_THRESHOLD:.0%} or more is the usual bar in "
                "statistics for calling a link real."
            ),
        )
    st.write(correlation.sentence(factor.condition, stat_label))


def _card_rows(prefix: str, cards: list[tuple[str, str, Level | None]]) -> None:
    """Metric cards (label, value, level) in rows of `CARDS_PER_ROW`; the card color is the
    `prefix` color, or its level's color when it has one (see `card_key`)."""
    columns = []
    for n, (label, value, card_level) in enumerate(cards):
        if n % CARDS_PER_ROW == 0:
            columns = st.columns(CARDS_PER_ROW)
        key = card_key(f"{prefix}-{n}", card_level)
        with columns[n % CARDS_PER_ROW], st.container(border=True, key=key):
            st.metric(label, value, border=False)


def _score_text(m: MatchRecord) -> str:
    """ "19:17" (my team first), or "?" when the score isn't stored."""
    if m.rounds_won is None:
        return "?"
    return f"{m.rounds_won}:{m.rounds - m.rounds_won}"


def day_figure(day_matches: list[MatchRecord]) -> go.Figure | None:
    """ADR of each match of the day, earliest on the left; green won, red lost. Under each bar
    the score and the map. None without any ADR.
    """
    played = [m for m in day_matches if m.adr is not None]
    if not played:
        return None
    win_color, loss_color = level_color("good"), level_color("bad")
    figure = go.Figure(
        go.Bar(
            # a position per match, not the label: two matches can share score and map
            x=list(range(len(played))),
            y=[m.adr for m in played],
            marker_color=[win_color if m.won else loss_color for m in played],
            customdata=[
                [
                    _score_text(m),
                    m.map.removeprefix("de_"),
                    f"{m.played_at:%H:%M}",
                    m.kills,
                    m.deaths,
                ]
                for m in played
            ],
            hovertemplate=(
                "%{customdata[0]} %{customdata[1]} (%{customdata[2]})<br>ADR: %{y:.1f}"
                "<br>K/D: %{customdata[3]}/%{customdata[4]}<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        height=260,
        margin={"t": 10, "b": 10},
        yaxis_title="ADR",
        xaxis={
            "tickmode": "array",
            "tickvals": list(range(len(played))),
            "ticktext": [f"{_score_text(m)}<br>{m.map.removeprefix('de_')}" for m in played],
            "title": "Match score and map, in the order played",
        },
    )
    return figure


def _scroll_to_detail() -> None:
    """Bring the detail panel into view (once per click). Streamlit has no scroll command, so a
    small fixed script does it; the changing comment makes the browser run it again each time.
    """
    st.html(
        f"<script>/* {time.monotonic_ns()} */ setTimeout(() => document"
        ".querySelector('.st-key-detail-panel')?.scrollIntoView({behavior: 'smooth', "
        "block: 'start'}), 150);</script>",
        unsafe_allow_javascript=True,
    )


def show_day_detail(by_stat: dict[str, dict[date, float]], all_matches: list[MatchRecord]) -> None:
    """Wireframe p.2 bottom: the clicked day's performance and health metrics and a small graph."""
    day: date | None = st.session_state.get(DETAIL_DAY_KEY)
    if day is None:
        return
    day_matches = matches_on(all_matches, day)
    wins = sum(m.won for m in day_matches)
    with st.container(border=True, key="detail-panel"):
        st.subheader("Day detail")
        st.markdown(f"**{day:%A, %Y-%m-%d}**")
        st.caption("Performance metrics")
        performance: list[tuple[str, str, Level | None]] = [
            ("Matches", f"{len(day_matches)} ({wins} W / {len(day_matches) - wins} L)", None)
        ]
        for label, by_day in by_stat.items():
            value = by_day.get(day)
            text = "-" if value is None else format(value, _stat_format(label))
            performance.append((label, text, level(STAT_LEVELS.get(label, ""), value)))
        _card_rows("day-perf", performance)
        st.caption("Health metrics")
        record = db.days.get(user_id, day)
        health_levels: dict[str, Level | None] = {
            "Sleep": level("sleep_h", record.sleep_hours if record else None),
            "Mood": level("mood", record.mood if record else None),
        }
        _card_rows(
            "day-health",
            [(label, text, health_levels.get(label)) for label, text in health_cards(record)],
        )
        figure = day_figure(day_matches)
        if figure is None:
            st.caption("No ADR for this day's matches, so no per-match graph.")
        else:
            st.plotly_chart(figure, width="stretch")
    if st.session_state.pop(SCROLL_KEY, False):
        _scroll_to_detail()


def _stat_format(label: str) -> str:
    return STAT_FORMATS.get(label, ".1f")


db = get_database()
user_id = get_settings().user_id

matches = db.matches.list_all(user_id)
if not matches:
    st.title("Analysis")
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar.")
    st.stop()

snapshots = db.elo.list_all(user_id)
match_days = [gaming_day(m.played_at) for m in matches]
low = min(match_days)
high = max([*match_days, *(gaming_day(s.taken_at) for s in snapshots[-1:])])

title_col, range_col = st.columns([3, 1], vertical_alignment="center")
title_col.title("Analysis")
with range_col:  # the one date picker: the cards and the graph both follow it
    picked = pick_range("Dates", "stats-range", low, high)
first, last = picked or (low, high)  # (the full range while only the first day is picked)

show_cards(matches, snapshots, first, last)
stats_by_day = daily_stats(matches, snapshots)
show_graph(stats_by_day, first, last)
show_day_detail(stats_by_day, matches)
