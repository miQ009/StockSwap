"""Buying assistant: a chat that searches the marketplace and drafts offers for the buyer to approve."""
from __future__ import annotations

import streamlit as st

import agents
import db
import state
import ui_components as ui
from views import agent_ui, marketplace

EXAMPLES = [
    "Juice or soft drinks in Karachi under Rs 1,000",
    "Biscuits I can swap for my soft drinks",
    "Pharmacy stock with at least 30 days left",
    "Cheapest cooking oil",
]
AVATAR = {"user": ":material/person:", "assistant": ":material/support_agent:"}


def _ask(text: str) -> None:
    st.session_state["assistant_pending"] = text


def _assistant_extras(message: dict, user: dict, index: int) -> None:
    if message.get("notice"):
        st.warning(message["notice"], icon=":material/warning:")
    for p in message.get("proposals", []):
        agent_ui.proposal_card(p, user, key=f"as_{index}_{p['id']}")
    if message.get("listings"):
        listings = [db.get_listing(i) for i in message["listings"]]
        listings = [l for l in listings if l and db.listing_state(l) == "Active"]
        if listings:
            marketplace.listing_grid(listings, key=f"as_{index}")
    agent_ui.steps_expander(message.get("steps", []))


def render() -> None:
    user = state.current_user()
    ui.page_header("Buying assistant",
                   "Say what you need. It searches the marketplace, compares sellers and drafts offers for you.")
    agent_ui.ai_status_caption("It drafts offers: nothing is sent until you approve.")

    chat = st.session_state.setdefault("assistant_chat", {}).setdefault(user["wa"], [])
    if not chat:
        st.markdown("**Try asking**")
        with st.container(horizontal=True, gap="small"):
            for i, example in enumerate(EXAMPLES):
                st.button(example, key=f"assistant_example_{i}", on_click=_ask, args=(example,))

    for index, message in enumerate(chat):
        with st.chat_message(message["role"], avatar=AVATAR[message["role"]]):
            st.markdown(message["content"])
            if message["role"] == "assistant":
                _assistant_extras(message, user, index)

    prompt = st.chat_input("What do you need? e.g. 20 cartons of juice in Karachi under Rs 900")
    prompt = prompt or st.session_state.pop("assistant_pending", None)
    if prompt:
        chat.append({"role": "user", "content": prompt})
        with st.chat_message("user", avatar=AVATAR["user"]):
            st.markdown(prompt)
        with st.chat_message("assistant", avatar=AVATAR["assistant"]):
            with st.status("Looking through the marketplace…", expanded=True) as box:
                reply = agents.run_buying_assistant(
                    user, chat, on_step=lambda text: box.write(f":material/arrow_right: {text}"))
                box.update(label="Done", state="complete", expanded=False)
        chat.append(reply)
        st.rerun()

    if chat:
        st.button("Start a new chat", icon=":material/restart_alt:", on_click=chat.clear)
    marketplace.show_open_listing()
