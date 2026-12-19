"""Marketplace: browse listings and make cash or swap offers."""
from __future__ import annotations

import streamlit as st

import db
import state
import ui_components as ui

SHELF_LIFE = {"Any": 0, "7+ days": 7, "30+ days": 30, "90+ days": 90}
SORTS = {
    "Expiring soonest": (lambda l: l["days_left"], False),
    "Biggest discount": (lambda l: ui.discount_pct(l), True),
    "Lowest price": (lambda l: l["offer_price"], False),
    "Newest": (lambda l: l["id"], True),
}


# ---------- listing popup (used by Marketplace, Overview and Swap matches) ----------
def open_listing(listing_id: int, swap_item: str | None = None) -> None:
    """Button callback: open the listing popup, optionally pre-filled as a swap offer."""
    st.session_state["open_listing"] = listing_id
    if swap_item is not None:
        st.session_state[f"offer_kind_{listing_id}"] = "Swap"
        st.session_state[f"offer_swap_{listing_id}"] = swap_item


def _close_listing() -> None:
    st.session_state["open_listing"] = None


def show_open_listing() -> None:
    """Call at the end of a page that has 'View' buttons."""
    listing_id = st.session_state.get("open_listing")
    if listing_id is None:
        return
    listing = db.get_listing(listing_id)
    if listing is None or db.listing_state(listing) != "Active":
        _close_listing()
        st.toast("That listing is no longer available.", icon=ui.FLASH_ICONS["warning"])
        return
    listing_dialog(listing)


@st.dialog("Listing details", width="large", on_dismiss=_close_listing)
def listing_dialog(listing: dict) -> None:
    user = state.current_user()
    lid = listing["id"]
    rep = db.get_reputation().get(listing["seller_whatsapp"])

    st.subheader(listing["product"])
    with st.container(horizontal=True, gap="small"):
        ui.urgency_badge(listing["days_left"])
        st.badge(f"{ui.discount_pct(listing)}% off", color="green", icon=":material/sell:")
        st.badge(listing["category"], color="gray")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("**Seller**")
        ui.business_link(listing["seller_name"], listing["seller_whatsapp"])
        st.caption(f"{listing['seller_city']} · {ui.rating_text(rep)}")
    c2.markdown(f"**Asking price**  \n{ui.rs(listing['offer_price'])} / unit  \n:gray[~~{ui.rs(listing['original_price'])}~~ shelf price]")
    c3.markdown(f"**Available**  \n{listing['qty']} units  \n:gray[Expires {ui.fmt_date(listing['expiry_date'])}]")
    if listing["swap_wanted"]:
        st.info(f"Open to swaps for: **{listing['swap_wanted']}**", icon=":material/swap_horiz:")

    if user is None:
        st.info("Sign in on this page to make an offer.", icon=":material/login:")
        return
    if listing["seller_whatsapp"] == user["wa"]:
        st.caption("This is your own listing.")
        return

    st.divider()
    st.markdown("**Make an offer**")
    kind_key, qty_key, price_key = f"offer_kind_{lid}", f"offer_qty_{lid}", f"offer_price_{lid}"
    st.session_state.setdefault(kind_key, "Cash")
    st.session_state.setdefault(qty_key, int(listing["qty"]))
    st.session_state.setdefault(price_key, float(listing["offer_price"]))
    st.session_state[qty_key] = min(max(int(st.session_state[qty_key]), 1), int(listing["qty"]))

    kind = st.segmented_control(
        "Offer type", ["Cash", "Swap"], key=kind_key, required=True,
        format_func=lambda k: ":material/payments: Pay cash" if k == "Cash" else ":material/swap_horiz: Offer a swap",
    )
    left, right = st.columns(2)
    qty = left.number_input("Quantity (units)", min_value=1, max_value=int(listing["qty"]), step=1, key=qty_key)
    swap_item, price = "", 0.0
    if kind == "Cash":
        price = right.number_input("Your price per unit (Rs)", min_value=1.0, step=5.0, key=price_key)
        diff = 100 * (1 - price / float(listing["offer_price"]))
        compare = ("matches the asking price" if abs(diff) < 0.5
                   else f"{abs(diff):.0f}% {'below' if diff > 0 else 'above'} the asking price")
        st.markdown(f"Your offer: **{qty} × {ui.rs(price)} = {ui.rs(qty * price)}** :gray[({compare})]")
    else:
        swap_item = right.text_input("Goods you offer in exchange", key=f"offer_swap_{lid}",
                                     placeholder="e.g. 10 cartons of juice")
    note = st.text_area("Message to the seller (optional)", key=f"offer_note_{lid}", height=80,
                        placeholder="Pickup time, delivery, payment terms…")

    if st.button("Send offer", type="primary", icon=":material/send:", width="stretch"):
        if kind == "Swap" and not swap_item.strip():
            st.error("Describe the goods you are offering in exchange.")
            return
        try:
            deal_id = db.create_deal(lid, user["name"], user["city"], user["wa"], kind, price,
                                     swap_item, note, requested_qty=qty)
        except ValueError as exc:
            st.error(str(exc))
            return
        if deal_id is None:
            st.warning("You already have a live offer on this listing. You can find it under Deals.")
            return
        ui.flash(f"Offer sent to {listing['seller_name']}. Track it under Deals.")
        _close_listing()
        st.rerun()


# ---------- cards ----------
def listing_card(listing: dict, rep: dict | None, key: str, offered: bool = False,
                 show_seller: bool = True) -> None:
    with st.container(border=True):
        with st.container(horizontal=True, gap="small"):
            ui.urgency_badge(listing["days_left"])
            st.badge(f"{ui.discount_pct(listing)}% off", color="green")
            if offered:
                st.badge("Offer sent", color="blue", icon=":material/send:")
        st.markdown(f"**{listing['product']}**")
        if show_seller:
            ui.business_link(listing["seller_name"], listing["seller_whatsapp"])
            st.caption(f"{listing['seller_city']} · {ui.rating_text(rep)}")
        st.markdown(f"#### {ui.rs(listing['offer_price'])} :gray[/ unit]")
        st.caption(f"~~{ui.rs(listing['original_price'])}~~ · {listing['qty']} units · {listing['category']}")
        if listing["swap_wanted"]:
            st.caption(f":material/swap_horiz: Swaps for: {listing['swap_wanted']}")
        else:
            st.caption(":material/payments: Cash offers only")
        st.button("View & make offer", key=f"{key}_{listing['id']}", on_click=open_listing,
                  args=(listing["id"],), width="stretch")


def listing_grid(listings: list[dict], key: str, per_row: int = 3, show_seller: bool = True) -> None:
    rep = db.get_reputation()
    user = state.current_user()
    offered = db.listings_with_my_offer(user["wa"]) if user else set()
    for start in range(0, len(listings), per_row):
        for col, listing in zip(st.columns(per_row), listings[start:start + per_row]):
            with col:
                listing_card(listing, rep.get(listing["seller_whatsapp"]), key, listing["id"] in offered,
                             show_seller)


# ---------- page ----------
def render() -> None:
    user = state.current_user()
    ui.page_header("Marketplace", "Near-expiry and slow-moving stock from other businesses. Offer cash or propose a swap.")

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2.2, 1.2, 1.1, 1.3])
        search = c1.text_input("Search", placeholder="Product or seller", icon=":material/search:", key="mk_search")
        city = c2.selectbox("City", ["All cities"] + db.CITIES, key="mk_city")
        shelf = c3.selectbox("Shelf life", list(SHELF_LIFE), key="mk_shelf")
        sort = c4.selectbox("Sort by", list(SORTS), key="mk_sort")
        left, right = st.columns([4, 1.3], vertical_alignment="center")
        with left:
            category = st.pills("Category", ["All"] + db.CATEGORIES, default="All", required=True,
                                key="mk_category", label_visibility="collapsed")
        swaps_only = right.toggle("Open to swaps only", key="mk_swaps")

    items = db.get_listings(
        city if city != "All cities" else None,
        SHELF_LIFE[shelf],
        category if category != "All" else None,
        exclude_whatsapp=user["wa"],
    )
    needle = search.strip().lower()
    if needle:
        items = [l for l in items if needle in f"{l['product']} {l['seller_name']}".lower()]
    if swaps_only:
        items = [l for l in items if l["swap_wanted"]]
    sort_key, reverse = SORTS[sort]
    items.sort(key=sort_key, reverse=reverse)

    st.caption(f"{ui.plural(len(items), 'listing')} found")
    if not items:
        st.info("No listings match these filters. Try another city or a shorter shelf life.", icon=":material/search_off:")
    else:
        listing_grid(items, key="mk")
    show_open_listing()
