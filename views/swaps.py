"""Swap matches: other sellers who want what I have, or have what I want."""
from __future__ import annotations

import streamlit as st

import db
import state
import ui_components as ui
from views import marketplace


def _names(listings: list[dict]) -> str:
    return ", ".join(f"**{l['product']}**" for l in listings)


def match_card(match: dict, rep: dict, user: dict, offered: bool, show_seller: bool = True) -> None:
    theirs = match["listing"]
    give = (match["they_want"] or match["i_want_for"])[0]  # what I'd offer in exchange
    with st.container(border=True):
        info, actions = st.columns([3, 1.2], vertical_alignment="center")
        with info:
            with st.container(horizontal=True, gap="small"):
                if match["mutual"]:
                    st.badge("Two-way match", color="green", icon=":material/sync_alt:")
                elif match["they_want"]:
                    st.badge("They want your stock", color="violet", icon=":material/call_received:")
                else:
                    st.badge("You want this", color="blue", icon=":material/call_made:")
                ui.urgency_badge(theirs["days_left"])
            st.markdown(f"**{theirs['product']}** · {theirs['qty']} units at {ui.rs(theirs['offer_price'])} / unit")
            if show_seller:
                ui.business_link(theirs["seller_name"], theirs["seller_whatsapp"])
                st.caption(f"{theirs['seller_city']} · {ui.rating_text(rep.get(theirs['seller_whatsapp']))}")
            if match["they_want"]:
                st.markdown(f":material/arrow_forward: They would swap for *{theirs['swap_wanted']}*. "
                            f"You have {_names(match['they_want'])}.")
            if match["i_want_for"]:
                st.markdown(f":material/arrow_back: You said you'd swap your {_names(match['i_want_for'])} for this.")
        with actions:
            swap_text = f"{give['product']} (I have {give['qty']} units)"
            st.button("Offer sent" if offered else "Propose swap", key=f"swap_{theirs['id']}", type="primary",
                      icon=":material/send:" if offered else ":material/swap_horiz:", disabled=offered,
                      on_click=marketplace.open_listing, args=(theirs["id"],), kwargs={"swap_item": swap_text},
                      width="stretch", help="You already have an offer on this listing. See Deals." if offered else None)
            if match["they_want"]:
                pitch = (f"You listed {theirs['product']} on StockSwap and said you'd swap for "
                         f"{theirs['swap_wanted']}. I have {give['product']} ({give['qty']} units).")
            else:
                pitch = f"I'd like to swap my {give['product']} ({give['qty']} units) for your {theirs['product']}."
            text = f"Hi {theirs['seller_name']}, this is {user['name']} ({user['city']}). {pitch} Interested?"
            st.link_button("WhatsApp", db.wa_link(theirs["seller_whatsapp"], text), icon=":material/chat:",
                           width="stretch")


def render() -> None:
    user = state.current_user()
    ui.page_header("Swap matches", "Trade stock you can't sell for stock you can. Matches come from your listings "
                                   "and what other sellers said they would swap for.")
    mine = [l for l in db.get_my_listings(user["wa"]) if db.listing_state(l) == "Active"]
    if not mine:
        st.info("Swap matches are based on the stock you have listed. Switch to **Selling** and add a listing "
                "to see who wants it.", icon=":material/info:")
        return

    matches = db.find_swap_matches(user["wa"])
    ui.metrics([
        ("Your active listings", len(mine)),
        ("Matches", len(matches)),
        ("Two-way matches", sum(m["mutual"] for m in matches),
         "They want something you have, and you said you'd swap for what they have"),
    ])
    if not matches:
        st.info("No matches yet. Tip: fill in **Would swap for** on your listings to find more.",
                icon=":material/search_off:")
    else:
        rep = db.get_reputation()
        offered = db.listings_with_my_offer(user["wa"])
        for match in matches:
            match_card(match, rep, user, match["listing"]["id"] in offered)
    marketplace.show_open_listing()
