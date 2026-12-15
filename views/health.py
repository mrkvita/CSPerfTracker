"""Health page (wireframe p.1): where health data is entered.

Editable table, one row per day (newest first), columns:
fall asleep | wake-up | sleep duration | coffee | workouts (endurance, strength) | mood | warm-up
Suunto fills sleep + workouts when synced; every cell stays editable by hand. Edits are saved
with the button below the table, all at once.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from core.config import LOCAL_TIMEZONE
from core.daily_log import load_rows, save_rows
from core.markdown import literal
from core.runtime import get_database, get_settings
from sources.manual import DayRow, ManualInputError

DEFAULT_DAYS = 30
COFFEE_OPTIONS = {True: "Yes", False: "No"}


def _none_if_missing(value: Any) -> Any:  # noqa: ANN401 (a cell of any type, as pandas gives it)
    return None if pd.isna(value) else value


def _to_frame(rows: list[DayRow], sleep_hours: dict[date, float | None]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Day": [r.day for r in rows],
            "Fall asleep": [r.bedtime for r in rows],
            "Wake up": [r.wake_time for r in rows],
            "Sleep (h)": [sleep_hours.get(r.day) for r in rows],
            "Coffee": [None if r.coffee is None else COFFEE_OPTIONS[r.coffee] for r in rows],
            "Endurance (min)": pd.array([r.endurance_min for r in rows], dtype="Int64"),
            "Strength (min)": pd.array([r.strength_min for r in rows], dtype="Int64"),
            "Mood": pd.array([r.mood for r in rows], dtype="Int64"),
            "Warm-up (min)": pd.array([r.warmup_min for r in rows], dtype="Int64"),
        }
    )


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
        rows.append(
            DayRow(
                day=day,
                bedtime=_none_if_missing(r["Fall asleep"]),
                wake_time=_none_if_missing(r["Wake up"]),
                coffee=None if coffee is None else coffee == COFFEE_OPTIONS[True],
                mood=_whole_number(r["Mood"], f"{label}: Mood", errors),
                warmup_min=_whole_number(r["Warm-up (min)"], f"{label}: Warm-up", errors),
                endurance_min=_whole_number(r["Endurance (min)"], f"{label}: Endurance", errors),
                strength_min=_whole_number(r["Strength (min)"], f"{label}: Strength", errors),
            )
        )
    if errors:
        raise ManualInputError(errors)
    return rows


db = get_database()
user_id = get_settings().user_id
today = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()

st.title("Health")
if message := st.session_state.pop(
    "health_saved", None
):  # set before the rerun that follows a save
    st.success(message)

picked = st.date_input(
    "Days shown",
    value=(today - timedelta(days=DEFAULT_DAYS - 1), today),
    max_value=today,
    format="YYYY-MM-DD",
)
if len(picked) != 2:  # a range is still being picked
    st.stop()
start, end = picked

original = load_rows(db, user_id, start, end)
sleep_hours = {d.day: d.sleep_hours for d in db.days.list_range(user_id, start, end)}
shown = _to_frame(original, sleep_hours)

with st.form("health"):
    edited = st.data_editor(
        shown,
        hide_index=True,
        num_rows="fixed",
        width="stretch",
        disabled=["Day", "Sleep (h)"],
        column_config={
            "Day": st.column_config.DateColumn(format="ddd YYYY-MM-DD"),
            "Fall asleep": st.column_config.TimeColumn(
                format="HH:mm", step=60, help="The night before: 23:30 is the evening before."
            ),
            "Wake up": st.column_config.TimeColumn(format="HH:mm", step=60),
            "Sleep (h)": st.column_config.NumberColumn(
                format="%.1f", help="Calculated from fall asleep and wake up, after saving."
            ),
            "Coffee": st.column_config.SelectboxColumn(options=list(COFFEE_OPTIONS.values())),
            "Endurance (min)": st.column_config.NumberColumn(min_value=0, max_value=600, step=1),
            "Strength (min)": st.column_config.NumberColumn(min_value=0, max_value=600, step=1),
            "Mood": st.column_config.NumberColumn(
                min_value=1, max_value=5, step=1, format="%d", help="1 (bad) to 5 (great)"
            ),
            "Warm-up (min)": st.column_config.NumberColumn(
                min_value=0, max_value=240, step=1, help="Minutes of deathmatch before playing"
            ),
        },
    )
    submitted = st.form_submit_button("Save", type="primary")

if submitted:
    try:
        saved = save_rows(db, user_id, original, _from_frame(edited))
    except ManualInputError as exc:
        for message in exc.errors:
            st.error(literal(message))
    else:
        if saved:
            st.session_state["health_saved"] = f"Saved {saved} day{'s' if saved != 1 else ''}."
            st.rerun()  # reload the table from the database (and reset the editor's edits)
        st.info("Nothing changed.")
