"""Welcome page shown before a business has entered its details."""
from __future__ import annotations

import streamlit as st

import db
import state
import ui_components as ui

STEPS = [
    (":material/add_box:", "List it", "Post near-expiry or slow-moving stock in under a minute."),
    (":material/handshake:", "Get offers", "Buyers offer cash or a swap. Counter until the price is right."),
    (":material/chat:", "Close on WhatsApp", "Agree, hand over the goods, and rate each other."),
]


def render() -> None:
    impact = db.impact_summary()
    left, right = st.columns([1.35, 1], gap="large")
    with left:
        st.badge("For distributors, kiryana stores and pharmacies", icon=":material/storefront:", color="violet")
        st.title("Sell near-expiry stock before it becomes a write-off")
        st.markdown("StockSwap lets businesses post stock that is close to expiry or not moving, "
                    "get **cash or swap offers** from other businesses, and close the deal on WhatsApp.")
        ui.metrics([
            ("Stock saved", ui.rs_short(impact["value_saved"]),
             f"{ui.rs(impact['value_saved'])} of near-expiry stock sold or swapped instead of binned"),
            ("Units moved", f"{impact['units_saved']:,}"),
            ("At risk this month", ui.rs_short(impact["value_at_risk"]),
             f"{ui.rs(impact['value_at_risk'])} of listed stock expires within 30 days"),
        ])
        for col, (icon, title, text) in zip(st.columns(3), STEPS):
            with col:
                st.markdown(f"{icon} **{title}**")
                st.caption(text)

    with right:
        sign_in_card()


def sign_in_form() -> None:
    with st.form("sign_in", border=False):
        name = st.text_input("Business name", placeholder="e.g. Ali General Store")
        city = st.selectbox("City", db.CITIES)
        whatsapp = st.text_input("WhatsApp number", placeholder="0300 1234567")
        as_role = st.radio("I want to", ["Buyer", "Seller"], horizontal=True,
                           format_func=lambda r: "Buy stock" if r == "Buyer" else "Sell stock")
        go = st.form_submit_button("Continue", type="primary", icon=":material/arrow_forward:",
                                   width="stretch")
    if go:
        error = state.validate_profile(name, whatsapp)
        if error:
            st.error(error)
        else:
            state.sign_in(name, city, whatsapp, as_role)
            st.rerun()
    st.caption("No password needed. In this demo your WhatsApp number is your ID.")


def sign_in_card() -> None:
    """Sign-in form plus demo accounts."""
    with st.container(border=True):
        st.subheader("Get started")
        sign_in_form()
        st.divider()
        st.markdown("**Just looking? Try a demo account**")
        c1, c2 = st.columns(2)
        c1.button("Demo seller", icon=":material/sell:", on_click=state.use_demo, args=("Seller",),
                  width="stretch", help="Bilal Wholesale, Karachi")
        c2.button("Demo buyer", icon=":material/shopping_cart:", on_click=state.use_demo, args=("Buyer",),
                  width="stretch", help="Ali General Store, Karachi")
