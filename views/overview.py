"""Overview: what needs my attention, and the stock StockSwap has saved so far."""
from __future__ import annotations

import streamlit as st

import db
import state
import ui_components as ui
from views import listings as listings_view
from views import marketplace


def attention_items(user: dict, role: str) -> list[tuple[str, str, str]]:
    """(icon, text, page key) for things waiting on this user."""
    counts = db.action_counts(user["wa"])
    items = []
    if counts["seller_reply"]:
        items.append((":material/mark_email_unread:",
                      f"{ui.plural(counts['seller_reply'], 'offer')} on your stock waiting for your reply", "deals"))
    if counts["buyer_reply"]:
        items.append((":material/swap_vert:",
                      f"{ui.plural(counts['buyer_reply'], 'counter-offer')} waiting for your answer", "deals"))
    agreed = counts["seller_complete"] + counts["buyer_complete"]
    if agreed:
        items.append((":material/local_shipping:",
                      f"{ui.plural(agreed, 'agreed deal')} to hand over and mark completed", "deals"))
    if role == "Seller":
        expiring = [l for l in db.get_my_listings(user["wa"])
                    if db.listing_state(l) == "Active" and l["days_left"] <= 7]
        if expiring:
            verb = "expires" if len(expiring) == 1 else "expire"
            items.append((":material/timer:",
                          f"{ui.plural(len(expiring), 'listing')} {verb} within 7 days. A lower price may help.",
                          "my_listings"))
    matches = db.find_swap_matches(user["wa"])
    if matches:
        mutual = sum(m["mutual"] for m in matches)
        text = (f"{ui.plural(len(matches), 'swap match', 'swap matches')} for your stock"
                + (f" ({mutual} two-way)" if mutual else ""))
        items.append((":material/swap_horiz:", text, "swaps"))
    return items


def render() -> None:
    user = state.current_user()
    role = state.role()
    ui.page_header(f"Welcome, {user['name']}",
                   "What needs your attention, and how much stock has been saved from the bin so far.")

    items = attention_items(user, role)
    with st.container(border=True):
        st.markdown("**Needs your attention**")
        if not items:
            st.caption(":material/check_circle: You're all caught up.")
        for icon, text, page_key in items:
            left, right = st.columns([5, 1], vertical_alignment="center")
            left.markdown(f"{icon} {text}")
            with right:
                st.page_link(state.PAGES[page_key], label="Open", icon=":material/arrow_forward:")

    impact = db.impact_summary()
    ui.section("Impact so far", "Stock that changed hands on StockSwap instead of being written off.")
    ui.metrics([
        ("Saved from write-off", ui.rs(impact["value_saved"]),
         "Shelf value of near-expiry stock moved through completed deals"),
        ("Units moved", f"{impact['units_saved']:,}"),
        ("Deals completed", impact["deals_completed"],
         f"{impact['swaps_completed']} of them were swaps"),
        ("At risk in the next 30 days", ui.rs(impact["value_at_risk"]),
         f"Shelf value of {impact['listings_at_risk']} active listings expiring within 30 days"),
    ])

    if role == "Seller":
        mine = db.impact_summary(user["wa"])
        rows = [r for r in db.get_my_listings(user["wa"]) if db.listing_state(r) == "Active"]
        ui.section("Your results")
        ui.metrics([
            ("Your stock saved", ui.rs(mine["value_saved"])),
            ("Cash recovered", ui.rs(mine["cash_recovered"]), "From your completed cash deals"),
            ("Your stock at risk", ui.rs(mine["value_at_risk"]), "Expiring within 30 days"),
            ("Active listings", len(rows)),
        ])
        ui.section("Your stock, soonest expiry first")
        if rows:
            listings_view.expiring_table(sorted(rows, key=lambda r: r["days_left"])[:8])
        else:
            st.caption("No active listings.")
            st.page_link(state.PAGES["add"], label="Add your first listing", icon=":material/add_box:")
    else:
        ui.section("Expiring soon, priced to go", "Sellers want these gone within two weeks.")
        soon = [l for l in db.get_listings(exclude_whatsapp=user["wa"]) if l["days_left"] <= 14][:6]
        if soon:
            marketplace.listing_grid(soon, key="ov")
            st.page_link(state.PAGES["market"], label="See the whole marketplace", icon=":material/storefront:")
        else:
            st.caption("Nothing expiring in the next two weeks.")
        marketplace.show_open_listing()
