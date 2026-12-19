"""Business profile: one business's details, reviews and all of its live listings on one page.

Opened by clicking a business name anywhere in the app, or from a shared link: /business?b=<whatsapp>.
"""
from __future__ import annotations

from urllib.parse import quote, urlsplit

import streamlit as st

import db
import state
import ui_components as ui
from views import landing, marketplace, swaps


def profile_url(wa: str) -> str:
    """Full link to a business page, for sharing on WhatsApp."""
    parts = urlsplit(st.context.url or "")
    if not parts.netloc:
        return f"/business?b={wa}"
    base = parts.path.rsplit("/", 1)[0]  # keeps a base path if the app is not served at the root
    return f"{parts.scheme}://{parts.netloc}{base}/business?b={wa}"


def review_card(r: dict) -> None:
    with st.container(border=True):
        st.markdown(f"**{'★' * r['stars']}{'☆' * (5 - r['stars'])}** :gray[· {ui.time_ago(r['created_at'])}]")
        if r["comment"]:
            st.markdown(f"“{r['comment']}”")
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            ui.business_link(r["rater_name"], r["rater_whatsapp"], icon=":material/person:")
            st.caption(f"{r['rater_role']} · {r['product']}")


def own_page_banner(biz: dict) -> None:
    url = profile_url(biz["wa"])
    with st.container(border=True):
        st.markdown(":material/visibility: **This is your business page.** "
                    "Other businesses see it when they click your name anywhere on StockSwap.")
        st.caption("Share it with your regular buyers so they can see all your stock in one place:")
        st.code(url, language=None)
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.link_button("Share on WhatsApp", f"https://wa.me/?text={quote(f'See my stock on StockSwap: {url}')}",
                           icon=":material/share:")
            if state.role() == "Seller":
                st.page_link(state.PAGES["my_listings"], label="Manage my listings", icon=":material/inventory_2:")
            else:
                st.caption("Switch the mode to **Selling** to add or edit your listings.")


def sign_in_banner(biz: dict) -> None:
    """For a visitor who opened a shared link without signing in."""
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        st.markdown(f":material/login: **Sign in to make an offer or propose a swap to {biz['name']}.** "
                    ":gray[No password needed.]", width="stretch")
        with st.popover("Sign in", icon=":material/login:", type="primary"):
            landing.sign_in_form()
        st.button("Try as demo buyer", icon=":material/shopping_cart:", on_click=state.use_demo, args=("Buyer",))


def not_found(user: dict | None) -> None:
    ui.page_header("Business not found")
    st.info("We couldn't find that business. It may not have listed stock or made an offer yet.",
            icon=":material/search_off:")
    if user:
        st.page_link(state.PAGES["overview"], label="Back to overview", icon=":material/arrow_back:")
    else:
        with st.container(width=440):
            landing.sign_in_card()


def render() -> None:
    user = state.current_user()
    wa = db.normalize_phone(st.query_params.get("b", ""))
    if wa:
        # Always write it back: a link from one business page to another does not update the
        # browser's address bar, and the next click would then bring back the previous business.
        st.query_params["b"] = wa
    biz = db.get_business(wa) if wa else None
    if biz is None and user and wa == user["wa"]:
        biz = {"wa": wa, "name": user["name"], "city": user["city"], "since": None}  # new, nothing listed yet
    if biz is None:
        not_found(user)
        return

    own = user is not None and user["wa"] == biz["wa"]
    rep = db.get_reputation().get(biz["wa"]) or {"avg": None, "ratings": 0, "completed": 0}
    items = sorted(db.get_listings(seller_whatsapp=biz["wa"]), key=lambda l: l["days_left"])
    impact = db.impact_summary(biz["wa"])
    reviews = db.get_reviews(biz["wa"])

    st.title(f":material/storefront: {biz['name']}")
    since = f" · On StockSwap since {ui.fmt_date(biz['since'][:10])}" if biz["since"] else ""
    st.caption(f":material/location_on: {biz['city']} · :material/call: {ui.phone_display(biz['wa'])}{since}")
    if user is None:
        sign_in_banner(biz)
    if not own:
        hello = f"Hi {biz['name']}, " + (f"this is {user['name']} ({user['city']}). " if user else "")
        st.link_button("Message on WhatsApp", db.wa_link(biz["wa"], hello + "I found your shop on StockSwap."),
                       icon=":material/chat:")
    ui.metrics([
        ("Live listings", len(items)),
        ("Deals completed", rep["completed"], "As a buyer or a seller"),
        ("Rating", f"{rep['avg']:.1f} / 5" if rep["ratings"] else "–",
         ui.plural(rep["ratings"], "rating") if rep["ratings"] else "No ratings yet"),
        ("Stock saved", ui.rs_short(impact["value_saved"]),
         f"{ui.rs(impact['value_saved'])} of their near-expiry stock sold or swapped instead of binned"),
    ])

    if own:
        own_page_banner(biz)

    wants = sorted({l["swap_wanted"].strip() for l in items if (l["swap_wanted"] or "").strip()})
    if wants:
        st.markdown(":material/swap_horiz: **Open to swaps for:** " + " · ".join(wants))

    if user and not own:
        matches = [m for m in db.find_swap_matches(user["wa"]) if m["listing"]["seller_whatsapp"] == biz["wa"]]
        if matches:
            ui.section(f"Swap matches with your stock · {len(matches)}",
                       "They want something you have listed, or you said you'd swap for what they have.")
            offered = db.listings_with_my_offer(user["wa"])
            all_rep = db.get_reputation()
            for match in matches:
                swaps.match_card(match, all_rep, user, match["listing"]["id"] in offered, show_seller=False)

    ui.section(f"Live listings · {len(items)}", "Soonest expiry first.")
    if items:
        marketplace.listing_grid(items, key="biz", show_seller=False)
    else:
        st.info("You have no stock listed right now." if own else f"{biz['name']} has no stock listed right now.",
                icon=":material/inventory_2:")

    ui.section(f"Reviews · {len(reviews)}")
    if not reviews:
        st.caption("No reviews yet. Businesses rate each other after a deal is completed.")
    for start in range(0, len(reviews), 2):
        for col, r in zip(st.columns(2), reviews[start:start + 2]):
            with col:
                review_card(r)

    marketplace.show_open_listing()
