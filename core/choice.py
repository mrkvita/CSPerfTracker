"""A segmented control that always keeps one option selected."""

import streamlit as st


def _keep_selection(key: str) -> None:
    """Callback: pressing the selected option again clears the widget; put the old option back."""
    if st.session_state.get(key) is None:
        st.session_state[key] = st.session_state[f"{key}_last"]


def single_choice(label: str, options: list[str], default: str, key: str) -> str:
    """`st.segmented_control` where the selected option can't be un-picked (the plain one returns
    None when the selected option is pressed again, which leaves nothing selected)."""
    if st.session_state.get(key) not in options:
        st.session_state[key] = default
    st.session_state.setdefault(f"{key}_last", st.session_state[key])
    choice = st.segmented_control(
        label,
        options,
        key=key,
        on_change=_keep_selection,
        args=(key,),
        label_visibility="collapsed",
    )
    value = choice if choice is not None else st.session_state[f"{key}_last"]
    st.session_state[f"{key}_last"] = value
    return str(value)
