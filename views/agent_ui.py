"""Shared pieces for the AI agent pages: the AI status line and proposal cards with Approve / Skip."""
from __future__ import annotations

import streamlit as st

import agents
import llm
import ui_components as ui

KIND_ICON = {
    "accept": ":material/check_circle:",
    "counter": ":material/reply:",
    "reject": ":material/block:",
    "reprice": ":material/sell:",
    "swap": ":material/swap_horiz:",
    "offer": ":material/send:",
}
APPROVE_LABEL = {
    "accept": "Accept offer",
    "counter": "Send counter-offer",
    "reject": "Reject offer",
    "reprice": "Change price",
    "swap": "Send swap offer",
    "offer": "Send offer",
}
STATUS_BADGE = {
    "done": ("Done", "green", ":material/check:"),
    "failed": ("Could not do this", "red", ":material/error:"),
    "skipped": ("Skipped", "gray", ":material/do_not_disturb_on:"),
}


def ai_status_caption(what: str) -> None:
    status = llm.status()
    if status["ready"]:
        st.caption(f":material/auto_awesome: Uses {status['provider']}. {what}")
    else:
        st.caption(":material/rule: No AI key is set up, so this uses simple rules. Add a Gemini, Claude or "
                   "OpenAI key to `.streamlit/secrets.toml` to turn on the AI agent.")


def _approve(proposal: dict, user: dict) -> None:
    ok, message = agents.approve(proposal, user)
    ui.flash(message, "success" if ok else "error")


def proposal_card(proposal: dict, user: dict, key: str) -> None:
    with st.container(border=True):
        head, badge = st.columns([5, 1.4], vertical_alignment="center")
        head.markdown(f"{KIND_ICON.get(proposal['kind'], '')} **{proposal['title']}**")
        if proposal["status"] in STATUS_BADGE:
            label, color, icon = STATUS_BADGE[proposal["status"]]
            with badge, st.container(horizontal=True, horizontal_alignment="right"):
                st.badge(label, color=color, icon=icon)
        st.markdown(proposal["detail"])
        if proposal["reason"]:
            st.caption(f"Why: {proposal['reason']}")
        if proposal["status"] == "pending":
            with st.container(horizontal=True, gap="small"):
                st.button(APPROVE_LABEL.get(proposal["kind"], "Approve"), key=f"{key}_ok", type="primary",
                          icon=":material/check:", on_click=_approve, args=(proposal, user))
                st.button("Skip", key=f"{key}_skip", on_click=agents.skip, args=(proposal,))
        elif proposal["status"] in ("done", "failed"):
            st.caption(proposal["result"])


def steps_expander(steps: list[str]) -> None:
    if not steps:
        return
    with st.expander(f"How the agent worked · {ui.plural(len(steps), 'step')}", icon=":material/route:"):
        for number, text in enumerate(steps, 1):
            st.markdown(f"{number}. {text}")
