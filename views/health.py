"""Health page (wireframe p.1): where health data is entered.

Summary cards over the days on the page shown, then an editable table, one row per day
(newest first), columns:
fall asleep | wake-up | coffee | workouts (endurance, strength) | mood | warm-up | sleep duration
| day score (the last two are read-only)
Suunto fills sleep + workouts when synced; every cell stays editable by hand. The table is paged
(days per page picked above it, page controls below it) and empty days can be hidden. Edits are
saved with the button below the table, all at once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from math import ceil, floor
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from analysis.format import duration_text
from analysis.levels import level
from analysis.lifestyle import lifestyle_scores
from core.config import LOCAL_TIMEZONE
from core.daily_log import build_rows, save_rows
from core.markdown import literal
from core.models import DayRecord
from core.runtime import get_database, get_settings
from core.theme import card_key
from sources.manual import DayRow, ManualInputError, parse_clock_time

SLEEP_HELP = (
    "24-hour time, like 8:30 or 23:15. Put both on the day you woke up: 03:00 and 11:00 is "
    "sleeping from 03:00 to 11:00 that day; 23:30 and 07:00 is from 23:30 the evening before "
    "until 07:00."
)
ROW_HEIGHT = 42  # px, table rows (and header)
MAX_TABLE_HEIGHT = 720  # px; a longer page scrolls
TABLE_SLACK = 4  # px, borders
PAGE_SIZES = (7, 14, 30, 60, 90)  # days per page; the first page is the latest days
DEFAULT_PAGE_SIZE = 30
COFFEE_OPTIONS = {True: "Yes", False: "No"}
MOOD_OPTIONS = {
    1: "😞 Very bad",
    2: "🙁 Bad",
    3: "😐 Normal",
    4: "🙂 Good",
    5: "😄 Very good",
}
DEFAULT_MOOD = 3  # shown (and scored) for a day with no mood: Normal
REQUIRED_HELP = "Required for the day score."
_MOOD_BY_LABEL = {label: value for value, label in MOOD_OPTIONS.items()}


def _none_if_missing(value: Any) -> Any:  # noqa: ANN401 (a cell of any type, as pandas gives it)
    return None if pd.isna(value) else value


# text color, fill: the theme's green (good), amber (ok) and rose (bad)
_SLEEP_COLORS = {
    "good": ("#3ecf8e", "rgba(62, 207, 142, 0.14)"),
    "ok": ("#e8b04b", "rgba(232, 176, 75, 0.14)"),
    "bad": ("#f06a85", "rgba(240, 106, 133, 0.14)"),
}


def _level_style(metric: str, value: object) -> str:
    """Cell style for a number: green, amber or rose by its level (see `analysis.levels`)."""
    if not isinstance(value, float) or pd.isna(value):
        return ""
    cell_level = level(metric, value)
    if cell_level is None:
        return ""
    color, fill = _SLEEP_COLORS[cell_level]
    return f"color: {color}; background-color: {fill}; font-weight: 600"


def _sleep_style(hours: object) -> str:
    return _level_style("sleep_h", hours)


def _quality_style(percent: object) -> str:
    return _level_style("sleep_quality_pct", percent)


def _score_style(score: object) -> str:
    return _level_style("day_score", score)


def _mood_label(mood: int | None) -> str | None:
    """The dropdown text; a stored value outside 1..5 (old data, a DB edit) shows as its number."""
    return None if mood is None else MOOD_OPTIONS.get(mood, str(mood))


def _mood_value(label: str) -> int:
    return _MOOD_BY_LABEL[label] if label in _MOOD_BY_LABEL else int(label)


def _with_defaults(row: DayRow) -> DayRow:
    """The row as the table shows it: what was not logged reads as its default (coffee No, mood
    Normal, warm-up and workouts 0), the same values the day score uses."""
    return replace(
        row,
        coffee=False if row.coffee is None else row.coffee,
        mood=DEFAULT_MOOD if row.mood is None else row.mood,
        warmup_min=row.warmup_min or 0,
        endurance_min=row.endurance_min or 0,
        strength_min=row.strength_min or 0,
    )


def _clock_text(value: time | None) -> str | None:
    return None if value is None else f"{value:%H:%M}"


def _to_frame(
    rows: list[DayRow],
    hours: list[float | None],
    qualities: list[float | None],
    scores: list[float | None],
) -> pd.DataFrame:
    """The table; its read-only columns (Sleep (h), quality, Day score) are at the far right."""
    return pd.DataFrame(
        {
            "Day": [r.day for r in rows],
            "Fall asleep": [_clock_text(r.bedtime) for r in rows],
            "Wake up": [_clock_text(r.wake_time) for r in rows],
            "Coffee": [None if r.coffee is None else COFFEE_OPTIONS[r.coffee] for r in rows],
            "Endurance (min)": pd.array([r.endurance_min for r in rows], dtype="Int64"),
            "Strength (min)": pd.array([r.strength_min for r in rows], dtype="Int64"),
            "Mood": [_mood_label(r.mood) for r in rows],
            "Warm-up (min)": pd.array([r.warmup_min for r in rows], dtype="Int64"),
            "Sleep (h)": pd.array(hours, dtype="Float64"),
            "Sleep quality (%)": pd.array(
                [None if q is None else q * 100 for q in qualities], dtype="Float64"
            ),
            "Day score": pd.array(scores, dtype="Float64"),
        }
    )


def _clock_time(value: Any, label: str, errors: list[str]) -> time | None:  # noqa: ANN401
    """A table cell (text typed by the user) as a clock time; bad text is reported."""
    value = _none_if_missing(value)
    if value is None:
        return None
    try:
        return parse_clock_time(str(value))
    except ValueError as exc:
        errors.append(f"{label}: {exc}")
        return None


def _whole_number(value: Any, label: str, errors: list[str]) -> int | None:  # noqa: ANN401
    """A table cell as an int; a non-integer (the table lets you type 2.5) is reported."""
    value = _none_if_missing(value)
    if value is None:
        return None
    if value != int(value):
        errors.append(f"{label} must be a whole number, got {value}")
        return None
    return int(value)


def _from_frame(frame: pd.DataFrame) -> list[DayRow]:
    errors: list[str] = []
    rows: list[DayRow] = []
    for _, r in frame.iterrows():
        day: date = r["Day"]
        label = day.isoformat()
        coffee = _none_if_missing(r["Coffee"])
        mood = _none_if_missing(r["Mood"])
        rows.append(
            DayRow(
                day=day,
                bedtime=_clock_time(r["Fall asleep"], f"{label}: Fall asleep", errors),
                wake_time=_clock_time(r["Wake up"], f"{label}: Wake up", errors),
                coffee=None if coffee is None else coffee == COFFEE_OPTIONS[True],
                mood=None if mood is None else _mood_value(mood),
                warmup_min=_whole_number(r["Warm-up (min)"], f"{label}: Warm-up", errors),
                endurance_min=_whole_number(r["Endurance (min)"], f"{label}: Endurance", errors),
                strength_min=_whole_number(r["Strength (min)"], f"{label}: Strength", errors),
            )
        )
    if errors:
        raise ManualInputError(errors)
    return rows


CARDS_PER_ROW = 3


def _show_summary(
    rows: list[DayRow], stored_sleep: dict[date, float | None], day_scores: dict[date, float]
) -> None:
    """Metric cards over the given days (the page on screen)."""
    logged = sum(1 for r in rows if r != DayRow(day=r.day))
    sleeps = [h for h in stored_sleep.values() if h is not None]
    moods = [r.mood for r in rows if r.mood in MOOD_OPTIONS]  # (stray values stay out of the mean)
    coffee = [r.coffee for r in rows if r.coffee is not None]
    workout_min = sum((r.endurance_min or 0) + (r.strength_min or 0) for r in rows)
    avg_sleep = sum(sleeps) / len(sleeps) if sleeps else None
    avg_score = sum(day_scores.values()) / len(day_scores) if day_scores else None
    # (round() would round halves to the even number: 2.5 -> 2 but 3.5 -> 4)
    avg_mood = floor(sum(moods) / len(moods) + 0.5) if moods else None
    # (key, label, value): the key becomes the CSS class `st-key-card-<key>` that colors the card;
    # `card_key` adds the level (good / ok / bad) so the color follows the value; mood adds 1..5
    workout_per_day = workout_min / len(rows) if rows else None
    cards = [
        ("days", "Days logged", f"{logged} / {len(rows)}"),
        (
            card_key("sleep", level("sleep_h", avg_sleep)),
            "Avg sleep",
            "–" if avg_sleep is None else f"{avg_sleep:.1f} h",
        ),
        (
            "mood" if avg_mood is None else f"mood-{avg_mood}",
            "Avg mood",
            "–" if avg_mood is None else MOOD_OPTIONS[avg_mood],
        ),
        ("coffee", "Coffee days", f"{sum(coffee)} / {len(coffee)}" if coffee else "–"),
        (
            card_key("workout", level("workout_min_per_day", workout_per_day)),
            "Workout time",
            duration_text(workout_min),
        ),
        (
            card_key("score", level("day_score", avg_score)),
            "Avg day score",
            "–" if avg_score is None else f"{avg_score:.2f}",
        ),
    ]
    for start in range(0, len(cards), CARDS_PER_ROW):  # rows of three, so the cards don't squash
        row = cards[start : start + CARDS_PER_ROW]
        for column, (key, label, value) in zip(st.columns(CARDS_PER_ROW), row, strict=False):
            with column, st.container(border=True, key=f"card-{key}"):
                st.metric(label, value, border=False)


def _pin_today() -> None:
    """Save button callback (runs before the rerun it triggers): keep `today` as it was."""
    st.session_state["health_pin_today"] = True


def _current_day() -> date:
    """Today, except on the rerun of a Save press: then the day the table was drawn with.

    The table is matched to its edits by its data. If midnight passed while the user typed, a
    new "today" row would change that data and the edits would be lost (or land on other days).
    """
    pinned = st.session_state.pop("health_pin_today", False)
    if pinned and "health_today" in st.session_state:
        return st.session_state["health_today"]  # type: ignore[no-any-return]
    day = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()
    st.session_state["health_today"] = day
    return day


db = get_database()
user_id = get_settings().user_id
today = _current_day()


def _first_day(today: date, stored: list[DayRecord]) -> date:
    """The oldest day worth showing: the first stored day or match, at least a month back."""
    candidates = [today - timedelta(days=DEFAULT_PAGE_SIZE - 1)]
    candidates += [d.day for d in stored[:1]]
    earliest_match = db.matches.earliest_played_at(user_id)
    if earliest_match is not None:
        candidates.append(earliest_match.date())
    return min(candidates)


def _flash(show: Callable[..., object], text: str, icon: str) -> None:
    """Show a message that fades out by itself after a few seconds (see assets/style.css).

    Every message gets a new key, so its element is new and the fade-out starts afresh.
    """
    count = st.session_state["health_flash"] = st.session_state.get("health_flash", 0) + 1
    with st.container(key=f"flash-{count}"):
        show(text, icon=icon)


def _first_page() -> None:
    st.session_state["health_page"] = 1


def _go_to(page: int) -> None:
    st.session_state["health_page"] = page


st.title(":material/monitor_heart: Health")
st.caption("Fill in your day, then press **Save**. Suunto values (when synced) show up here too.")
stored_days = db.days.list_range(user_id, date.min, today)  # read once, used three times below
first_day = _first_day(today, stored_days)
all_rows = build_rows(stored_days, first_day, today)
stored_sleep = {d.day: d.sleep_hours for d in stored_days}
stored_quality = {d.day: d.sleep_quality for d in stored_days}
day_scores = lifestyle_scores(stored_days)
summary = st.container()  # filled below, once the page (and so the days it covers) is known

with st.container(border=True, key="daily-log"):
    title_column, size_label, size_column, hide_column = st.columns(
        [6, 1.6, 1.2, 2.2], vertical_alignment="center"
    )
    title_column.subheader(":material/edit_calendar: Daily log")
    with size_label.container(key="size-label"):
        st.markdown("Days per page")
    size = size_column.selectbox(
        "Days per page",
        PAGE_SIZES,
        label_visibility="collapsed",
        index=PAGE_SIZES.index(DEFAULT_PAGE_SIZE),
        key="health_size",
        on_change=_first_page,
        width="stretch",
    )
    hide_empty = hide_column.checkbox(
        "Hide empty days",
        key="health_hide_empty",
        on_change=_first_page,
        help="Days with nothing entered are left out of the table (today always stays).",
    )

    # Days to page through (newest first); an empty day has nothing in any editable column.
    visible = [
        r for r in all_rows if not (hide_empty and r.day != today and r == DayRow(day=r.day))
    ]
    pages = max(1, ceil(len(visible) / size))
    page = min(max(1, st.session_state.get("health_page", 1)), pages)
    st.session_state["health_page"] = page  # (clamped: the size or the filter may have shrunk it)
    original = visible[(page - 1) * size : page * size]
    with summary:  # the cards cover the days of this page, so they follow "Days per page"
        on_page = {r.day for r in original}
        _show_summary(
            original,
            {day: hours for day, hours in stored_sleep.items() if day in on_page},
            {day: score for day, score in day_scores.items() if day in on_page},
        )

    # The table shows defaults for what is empty; they are also the baseline the edits are compared
    # with, so an untouched default is not saved as a manual value.
    baseline = [_with_defaults(r) for r in original]
    shown = _to_frame(
        baseline,
        [stored_sleep.get(r.day) for r in original],
        [stored_quality.get(r.day) for r in original],
        [day_scores.get(r.day) for r in original],
    )
    stray_moods = sorted({r.mood for r in original if r.mood is not None} - MOOD_OPTIONS.keys())
    mood_options = [*MOOD_OPTIONS.values(), *map(str, stray_moods)]  # (the table needs them listed)
    # fit the table to its rows (plus the header), so few rows leave no empty space below
    table_height = min(MAX_TABLE_HEIGHT, (len(original) + 1) * ROW_HEIGHT + TABLE_SLACK)
    with st.form("health", border=False):
        edited = st.data_editor(
            shown.style.map(_sleep_style, subset=["Sleep (h)"])
            .map(_quality_style, subset=["Sleep quality (%)"])
            .map(_score_style, subset=["Day score"]),
            hide_index=True,
            num_rows="fixed",
            width="stretch",
            height=table_height,
            row_height=ROW_HEIGHT,
            disabled=["Day", "Sleep (h)", "Sleep quality (%)", "Day score"],
            column_config={
                "Day": st.column_config.DateColumn(format="ddd D MMM", pinned=True),
                "Fall asleep": st.column_config.TextColumn(
                    "Fall asleep *",
                    max_chars=8,
                    help=f"{REQUIRED_HELP} {SLEEP_HELP}",
                ),
                "Wake up": st.column_config.TextColumn(
                    "Wake up *", max_chars=8, help=f"{REQUIRED_HELP} {SLEEP_HELP}"
                ),
                "Sleep (h)": st.column_config.NumberColumn(
                    "Sleep (h)",
                    format="%.1f",
                    help="Calculated from fall asleep and wake up, after saving.",
                ),
                "Sleep quality (%)": st.column_config.NumberColumn(
                    "Sleep quality (%)",
                    format="%.0f",
                    help="From Suunto only (how well you regenerated); empty for days without it.",
                ),
                "Day score": st.column_config.NumberColumn(
                    "Day score",
                    format="%.2f",
                    help=(
                        "Lifestyle score of the day (0 to 1), after saving. Needs fall asleep, "
                        "wake up, coffee and mood (the last two default to No and Normal), and "
                        "a week of earlier days for your usual times."
                    ),
                ),
                "Coffee": st.column_config.SelectboxColumn(
                    "Coffee *",
                    help=f"{REQUIRED_HELP} Empty counts as No.",
                    options=list(COFFEE_OPTIONS.values()),
                    required=False,  # (True would stop the mouse from picking an option)
                    width="medium",
                ),
                "Endurance (min)": st.column_config.NumberColumn(
                    "Endurance (min)", min_value=0, step=1
                ),
                "Strength (min)": st.column_config.NumberColumn(
                    "Strength (min)", min_value=0, step=1
                ),
                "Mood": st.column_config.SelectboxColumn(
                    "Mood *",
                    help=f"{REQUIRED_HELP} Empty counts as Normal.",
                    options=mood_options,
                    required=False,  # (True would stop the mouse from picking an option)
                    width="medium",
                ),
                "Warm-up (min)": st.column_config.NumberColumn(
                    "Warm-up (min)",
                    min_value=0,
                    max_value=240,
                    step=1,
                    help="Minutes of deathmatch before playing",
                ),
            },
        )
        submitted = st.form_submit_button(
            "Save changes",
            type="primary",
            icon=":material/save:",
            width="stretch",
            on_click=_pin_today,
        )

    # Messages under the Save button. "Saved" comes from the rerun that follows a save.
    if saved_message := st.session_state.pop("health_saved", None):
        _flash(st.success, saved_message, ":material/check_circle:")
    if submitted:
        try:
            saved = save_rows(db, user_id, baseline, _from_frame(edited))
        except ManualInputError as exc:
            for message in exc.errors:  # stay until the next save: they need reading
                st.error(literal(message), icon=":material/error:")
        else:
            if saved:
                st.session_state["health_saved"] = f"Saved {saved} day{'s' if saved != 1 else ''}."
                st.rerun()  # reload the table from the database (and reset the editor's edits)
            _flash(st.info, "Nothing changed.", ":material/info:")

    # Page controls under the table. (Unsaved edits are lost when the page changes.)
    # A horizontal container, not columns: columns stack on a phone, this stays one row.
    with st.container(
        horizontal=True,
        horizontal_alignment="center",
        vertical_alignment="center",
        wrap=False,
        gap="xsmall",
        key="pager",
    ):
        st.button(
            "",
            icon=":material/first_page:",
            key="health_first",
            disabled=page == 1,
            on_click=_go_to,
            args=(1,),
            width="content",
            help="First page",
        )
        st.button(
            "",
            icon=":material/chevron_left:",
            key="health_prev",
            disabled=page == 1,
            on_click=_go_to,
            args=(page - 1,),
            width="content",
            help="Previous page",
        )
        st.number_input(
            "Page",
            min_value=1,
            max_value=pages,
            step=1,
            key="health_page",
            label_visibility="collapsed",
            width=84,
        )
        st.markdown(f"of **{pages}**", width="content")
        st.button(
            "",
            icon=":material/chevron_right:",
            key="health_next",
            disabled=page == pages,
            on_click=_go_to,
            args=(page + 1,),
            width="content",
            help="Next page",
        )
        st.button(
            "",
            icon=":material/last_page:",
            key="health_last",
            disabled=page == pages,
            on_click=_go_to,
            args=(pages,),
            width="content",
            help="Last page",
        )
    st.caption(
        f"Showing {len(original)} of {len(visible)} days"
        + (f" ({len(all_rows) - len(visible)} empty hidden)" if hide_empty else "")
        + ". Save before changing page. \\* Required for the day score (empty coffee and mood "
        "count as No and Normal). Empty warm-up and workouts count as 0."
    )
