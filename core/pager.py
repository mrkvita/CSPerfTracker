"""Page controls shared by the pages: first / previous / page number / next / last.

The current page lives in `st.session_state["<prefix>_page"]` (the number box is keyed with it).
Call `clamp_page` before reading it, `show_pager` where the controls go, and use
`reset_page_callback(prefix)` as `on_change` of a page-size or filter widget.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import streamlit as st


def _key(prefix: str) -> str:
    return f"{prefix}_page"


def clamp_page(prefix: str, pages: int) -> int:
    """The current page, kept within 1..`pages` (a new page size or filter may have shrunk it)."""
    page = min(max(1, st.session_state.get(_key(prefix), 1)), pages)
    st.session_state[_key(prefix)] = page
    return int(page)


def _go_to(prefix: str, page: int) -> None:
    st.session_state[_key(prefix)] = page


def reset_page_callback(prefix: str) -> Callable[[], None]:
    """An `on_change` callback that returns to the first page."""

    def reset() -> None:
        _go_to(prefix, 1)

    return reset


def show_pager(prefix: str, page: int, pages: int) -> None:
    """The controls, centered in one row (a horizontal container, as columns stack on a phone)."""
    with st.container(
        horizontal=True,
        horizontal_alignment="center",
        vertical_alignment="center",
        wrap=False,
        gap="xsmall",
        key=f"pager-{prefix}",
    ):
        for icon, name, target, disabled, help_text in (
            (":material/first_page:", "first", 1, page == 1, "First page"),
            (":material/chevron_left:", "prev", page - 1, page == 1, "Previous page"),
        ):
            st.button(
                "",
                icon=icon,
                key=f"{prefix}_{name}",
                disabled=disabled,
                on_click=_go_to,
                args=(prefix, target),
                width="content",
                help=help_text,
            )
        st.number_input(
            "Page",
            min_value=1,
            max_value=pages,
            step=1,
            key=_key(prefix),
            label_visibility="collapsed",
            width=84,
        )
        st.markdown(f"of **{pages}**", width="content")
        for icon, name, target, disabled, help_text in (
            (":material/chevron_right:", "next", page + 1, page == pages, "Next page"),
            (":material/last_page:", "last", pages, page == pages, "Last page"),
        ):
            st.button(
                "",
                icon=icon,
                key=f"{prefix}_{name}",
                disabled=disabled,
                on_click=_go_to,
                args=(prefix, target),
                width="content",
                help=help_text,
            )


def size_picker(label: str, options: Sequence[int], key: str, prefix: str, index: int = 0) -> int:
    """A "<label> [ 25 v ]" pair for a page size; call it inside a horizontal container (the
    caller decides where it sits). Changing it returns to the first page of `prefix`."""
    with st.container(key=f"size-label-{prefix}", width="content"):
        st.markdown(label)
    return int(
        st.selectbox(
            label,
            options,
            index=index,
            key=key,
            label_visibility="collapsed",
            on_change=reset_page_callback(prefix),
            width=96,
        )
    )
