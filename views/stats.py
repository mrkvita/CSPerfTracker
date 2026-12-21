"""Stats page (wireframe p.2): FACEIT-style stat cards + correlation graphs.

Top: stat cards over a date range. Below: one graph of a factor (what the day was like) against a
performance stat, as a line over time or a scatter with an OLS trendline, with the link described
in plain words (strength, direction, a trust score for the number of days compared).
Still to come: F6 day detail when a day in the chart is clicked.
"""

from __future__ import annotations

import math
from datetime import date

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
from analysis.daily_stats import daily_stats
from analysis.summary import summarize
from core.db.facades.elo_facade import EloSnapshot
from core.models import MatchRecord
from core.runtime import get_database, get_settings

STAT_COLOR = "#22e5ff"  # same cyan / pink as the page theme (assets/style.css)
FACTOR_COLOR = "#ff3d9a"
LINE_MODE = "Line over time"
SCATTER_MODE = "Scatter"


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


def _number(value: float | None, spec: str) -> str:
    return "-" if value is None else format(value, spec)


# Column widths of the card row: the K / D / A card holds three numbers, so it is wider.
CARD_WIDTHS = [1, 1, 1, 1.7, 1, 1, 1, 1]


def show_cards(
    matches: list[MatchRecord], snapshots: list[EloSnapshot], low: date, high: date
) -> None:
    """One panel (wireframe): title and date control on top, one row of cards below."""
    with st.container(border=True, key="stats-panel"):
        title, range_col = st.columns([3, 1], vertical_alignment="center")
        title.subheader("Your stats")
        with range_col:
            picked = pick_range("Dates", "cards-range", low, high)
        if picked is not None:
            _card_row(matches, snapshots, *picked)


def _card_row(
    matches: list[MatchRecord], snapshots: list[EloSnapshot], first: date, last: date
) -> None:
    summary = summarize([m for m in matches if first <= gaming_day(m.played_at) <= last])
    if summary is None:
        st.info("No matches on these dates.")
        return
    # Elo as of the end of the range (the last reading taken by then)
    elo = next((s for s in reversed(snapshots) if gaming_day(s.taken_at) <= last), None)
    cards = [  # (key: CSS class `st-key-card-<key>` that colors it, label, value)
        ("matches", "Matches", str(summary.matches)),
        ("winrate", "Win rate", f"{summary.win_rate:.0f}%"),
        ("kd", "K/D", _number(summary.kd, ".2f")),
        (
            "kda",
            "K / D / A per match",
            f"{summary.avg_kills:.0f} / {summary.avg_deaths:.0f} / {summary.avg_assists:.0f}",
        ),
        ("kr", "K/R", _number(summary.kr, ".2f")),
        ("adr", "ADR", _number(summary.adr, ".1f")),
        ("hs", "HS %", _number(summary.hs_pct, ".0f")),
        ("elo", "Elo", str(elo.elo) if elo else "-"),
    ]
    for column, (key, label, value) in zip(st.columns(CARD_WIDTHS), cards, strict=True):
        with column, st.container(border=True, key=f"card-{key}"):
            st.metric(label, value, border=False)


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
        hover_data={"day": True, "shown": True, "factor": False, "stat": ":.1f"},
        labels={"factor": factor.label, "stat": stat, "shown": factor.label},
    )
    # the trendline's own hover would show its internal formula and column names
    figure.update_traces(hoverinfo="skip", selector={"mode": "lines"})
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
            line={"color": STAT_COLOR},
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
            line={"color": FACTOR_COLOR},
            customdata=points["shown"],
            hovertemplate="%{x}<br>" + factor.label + ": %{customdata}<extra></extra>",
        ),
        secondary_y=True,
    )
    figure.update_yaxes(title_text=stat, color=STAT_COLOR, secondary_y=False)
    figure.update_yaxes(
        title_text=factor.label, color=FACTOR_COLOR, showgrid=False, secondary_y=True
    )
    if factor.clock:
        ticks, text = _clock_ticks(points["factor"])
        figure.update_yaxes(tickvals=ticks, ticktext=text, secondary_y=True)
    figure.update_layout(legend={"orientation": "h", "y": 1.1})
    return figure


def show_graph(by_stat: dict[str, dict[date, float]], low: date, high: date) -> None:
    """The title above a panel: first how the two chosen metrics are linked (days compared, link,
    trust, the plain-words sentence), then health-metric dropdown, performance-metric dropdown
    and date range in one row, then the chart switch and the chart (the switch is drawn
    before the early returns so it keeps its state).
    """
    st.subheader("Correlation graphs")
    with st.container(border=True, key="graph-panel"):
        if not by_stat:
            st.info("No match has the numbers needed for a graph yet.")
            return
        summary = st.container()  # sits above the controls, filled once they have been read
        factor_col, stat_col, range_col = st.columns(3)
        factor_label = factor_col.selectbox("Health metric", [f.label for f in FACTORS])
        stat_label = str(stat_col.selectbox("Performance metric", list(by_stat)))
        with range_col:
            picked = pick_range("Dates", "graph-range", low, high)
        # drawn before any early return: a keyed widget that is skipped in a run loses its state
        mode = st.radio("Chart", [LINE_MODE, SCATTER_MODE], horizontal=True, key="chart-mode")
        if picked is None:
            return
        factor = next(f for f in FACTORS if f.label == factor_label)
        first, last = picked
        stat = {day: v for day, v in by_stat[stat_label].items() if first <= day <= last}
        days = get_database().days.list_range(get_settings().user_id, first, last)
        points = factor_vs_stat(days, stat, factor)
        with summary:
            if points.empty:
                st.info(f"No day has both {factor.label} and {stat_label} in these dates yet.")
                return
            points["shown"] = [_value_text(v, factor.clock) for v in points["factor"]]
            correlation = pearson(points["factor"], points["stat"])
            _show_link(points, correlation, factor, stat_label)
        if mode == LINE_MODE:
            st.plotly_chart(line_figure(points, factor, stat_label), width="stretch")
        else:
            figure = scatter_figure(points, factor, stat_label, correlation is not None)
            st.plotly_chart(figure, width="stretch")
            if len(points) < MIN_POINTS_FOR_TREND:  # only the scatter has a trendline
                st.caption(f"Need at least {MIN_POINTS_FOR_TREND} days for a trendline.")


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
    link_col.metric(
        "Link",
        correlation.strength,
        help=f"Pearson correlation r = {correlation.r:+.2f} (from -1 to +1; 0 means no link).",
    )
    trust_col.metric(
        "Trust",
        f"{correlation.trust:.0%}",
        help=(
            "How sure we can be that this link is not just luck, for this number of days "
            f"(1 minus the p-value). {TRUST_THRESHOLD:.0%} or more is the usual bar in "
            "statistics for calling a link real."
        ),
    )
    st.write(correlation.sentence(factor.condition, stat_label))


db = get_database()
user_id = get_settings().user_id

st.title("Stats")

matches = db.matches.list_all(user_id)
if not matches:
    st.info("No matches yet. Press **Refresh FACEIT** in the sidebar.")
    st.stop()

snapshots = db.elo.list_all(user_id)
match_days = [gaming_day(m.played_at) for m in matches]
low = min(match_days)
high = max([*match_days, *(gaming_day(s.taken_at) for s in snapshots[-1:])])

show_cards(matches, snapshots, low, high)
show_graph(daily_stats(matches, snapshots), low, high)
