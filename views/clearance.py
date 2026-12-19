"""Clearance agent: reviews the seller's stock and proposes what to do with each listing."""
from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

import agents
import state
import ui_components as ui
from views import agent_ui


def _run(user: dict) -> dict:
    with st.status("Reviewing your stock…", expanded=True) as box:
        result = agents.run_clearance(user, on_step=lambda text: box.write(f":material/arrow_right: {text}"))
        box.update(label=f"Done · {ui.plural(len(result['proposals']), 'action')} proposed",
                   state="complete", expanded=False)
    result["ran_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    st.session_state.setdefault("clearance", {})[user["wa"]] = result
    return result


def render() -> None:
    user = state.current_user()
    ui.page_header("Clearance agent",
                   "Goes through your stock, soonest expiry first, and proposes what to do with each listing: "
                   "accept, counter or reject offers, cut a price, or offer a swap.")
    agent_ui.ai_status_caption("It only proposes: nothing changes until you approve each step.")

    result = st.session_state.get("clearance", {}).get(user["wa"])
    if st.button("Review my stock" if result is None else "Review again", type="primary",
                 icon=":material/auto_awesome:"):
        result = _run(user)
    if result is None:
        st.info("Press **Review my stock**. The agent reads your listings, live offers, similar listings' "
                "prices and swap matches, then drafts a plan for you to approve.", icon=":material/lightbulb:")
        return

    if result["notice"]:
        st.warning(result["notice"], icon=":material/warning:")
    with st.container(border=True):
        st.markdown(result["summary"])
        source = "Rules-based plan" if result["source"] == "rules" else "AI plan"
        st.caption(f"{source} · {ui.time_ago(result['ran_at'])}")

    proposals = result["proposals"]
    if proposals:
        pending = sum(p["status"] == "pending" for p in proposals)
        ui.section(f"Proposed actions · {pending} to review" if pending else "Proposed actions",
                   "Approving runs the action straight away, exactly as if you did it from Deals or My listings.")
        for p in proposals:
            agent_ui.proposal_card(p, user, key=f"cl_{p['id']}")
    else:
        st.info("Nothing needs doing right now.", icon=":material/task_alt:")
    agent_ui.steps_expander(result["steps"])
