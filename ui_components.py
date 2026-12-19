"""Reusable native Streamlit presentation helpers."""

import streamlit as st


def page_header(title: str, caption: str) -> None:
    st.title(title)
    st.caption(caption)


def metrics(columns: list[tuple[str, object]]) -> None:
    if not columns:
        return
    cells = st.columns(len(columns))
    for cell, (label, value) in zip(cells, columns):
        cell.metric(label, value, border=True)


def section(title: str, caption: str | None = None) -> None:
    st.subheader(title)
    if caption:
        st.caption(caption)


def status_badge(status: str) -> None:
    colors = {
        "Open": "blue",
        "Accepted": "green",
        "Rejected": "red",
        "Cancelled": "gray",
        "Completed": "violet",
    }
    st.badge(status, color=colors.get(status, "gray"))
