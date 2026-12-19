"""Seller pages: My listings (edit / remove) and Add listing (with optional AI pricing)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import ai_recommendations
import db
import state
import ui_components as ui
from views.ai_pricing import render_recommendation

FILTERS = ["Active", "Expiring soon", "Sold", "Expired", "All"]


# ---------- edit / remove ----------
def _start_edit(listing_id: int) -> None:
    st.session_state["edit_listing"] = listing_id


def _close_edit() -> None:
    st.session_state["edit_listing"] = None


@st.dialog("Edit listing", width="large", on_dismiss=_close_edit)
def edit_dialog(listing: dict) -> None:
    user = state.current_user()
    lid = listing["id"]
    with st.form(f"edit_{lid}", border=False):
        c1, c2 = st.columns(2)
        product = c1.text_input("Product", value=listing["product"])
        category = c2.selectbox("Category", db.CATEGORIES,
                                index=db.CATEGORIES.index(listing["category"]) if listing["category"] in db.CATEGORIES else 0)
        c3, c4, c5 = st.columns(3)
        qty = c3.number_input("Units available", min_value=0, value=int(listing["qty"]), step=1,
                              help="Set to 0 to mark it sold out. Raise it again to restock.")
        days = c4.number_input("Days until expiry", min_value=1, max_value=730,
                               value=max(int(listing["days_left"]), 1), step=1)
        city = c5.selectbox("City", db.CITIES,
                            index=db.CITIES.index(listing["seller_city"]) if listing["seller_city"] in db.CITIES else 0)
        c6, c7 = st.columns(2)
        original = c6.number_input("Shelf price / unit (Rs)", min_value=1.0, value=float(listing["original_price"]), step=1.0)
        offer = c7.number_input("Your price / unit (Rs)", min_value=1.0, value=float(listing["offer_price"]), step=1.0)
        swap_wanted = st.text_input("Would swap for (optional)", value=listing["swap_wanted"] or "",
                                    placeholder="e.g. cooking oil, biscuits")
        if listing["live_offers"]:
            st.caption(f"{ui.plural(listing['live_offers'], 'open offer')} on this listing. Offers asking for "
                       "more units than you now have are closed automatically.")
        saved = st.form_submit_button("Save changes", type="primary", icon=":material/save:")
    if saved:
        try:
            closed = db.update_listing(
                lid, user["wa"], product=product, category=category, qty=qty, days_until_expiry=days,
                original_price=original, offer_price=offer, swap_wanted=swap_wanted, seller_city=city,
            )
        except (ValueError, PermissionError) as exc:
            st.error(str(exc))
            return
        message = f"Saved {product.strip()}."
        if closed:
            message += f" {ui.plural(closed, 'offer')} closed: not enough stock."
        ui.flash(message)
        _close_edit()
        st.rerun()


def remove_button(listing: dict, wa: str) -> None:
    with st.popover("Remove", icon=":material/delete:"):
        st.markdown("**Take this listing off the marketplace?**")
        if listing["live_offers"]:
            st.caption(f"{ui.plural(listing['live_offers'], 'open offer')} will be closed and the buyers told why.")
        st.caption("Deals you already accepted are not affected.")
        if st.button("Yes, remove it", key=f"remove_{listing['id']}", type="primary"):
            try:
                closed = db.remove_listing(listing["id"], wa)
            except (ValueError, PermissionError) as exc:
                ui.flash(str(exc), "error")
            else:
                ui.flash(f"Removed {listing['product']}." + (f" {ui.plural(closed, 'offer')} closed." if closed else ""))
            st.rerun()


def listing_row(listing: dict, wa: str) -> None:
    status = db.listing_state(listing)
    with st.container(border=True):
        info, stock, offers, actions = st.columns([3.2, 1.5, 1.4, 1.6], vertical_alignment="center")
        with info:
            st.markdown(f"**{listing['product']}**")
            with st.container(horizontal=True, gap="small"):
                ui.status_badge(status)
                if status == "Active":
                    ui.urgency_badge(listing["days_left"])
                st.badge(listing["category"], color="gray")
            details = f":material/location_on: {listing['seller_city']}"
            if listing["swap_wanted"]:
                details += f" · :material/swap_horiz: Swaps for: {listing['swap_wanted']}"
            st.caption(details)
        stock.markdown(f"**{listing['qty']}** units  \n{ui.rs(listing['offer_price'])} / unit  \n"
                       f":gray[~~{ui.rs(listing['original_price'])}~~ · {ui.discount_pct(listing)}% off]")
        offers.markdown(f"**{ui.plural(listing['live_offers'], 'open offer')}**  \n"
                        f":gray[Expires {ui.fmt_date(listing['expiry_date'])}]")
        with actions:
            with st.container(horizontal=True, gap="small", horizontal_alignment="right"):
                st.button("Edit", key=f"edit_{listing['id']}", icon=":material/edit:",
                          on_click=_start_edit, args=(listing["id"],))
                remove_button(listing, wa)


def render_my_listings() -> None:
    user = state.current_user()
    head, button = st.columns([4, 1], vertical_alignment="bottom")
    with head:
        ui.page_header("My listings", "Change prices and stock, or take items down. Buyers see changes straight away.")
    if button.button("Add listing", type="primary", icon=":material/add:", width="stretch"):
        st.switch_page(state.PAGES["add"])

    rows = db.get_my_listings(user["wa"])
    states = {r["id"]: db.listing_state(r) for r in rows}
    active = [r for r in rows if states[r["id"]] == "Active"]
    expiring = [r for r in active if r["days_left"] <= 7]
    ui.metrics([
        ("Active", len(active)),
        ("Expiring in 7 days", len(expiring)),
        ("Open offers", sum(r["live_offers"] for r in rows)),
        ("Stock value listed", ui.rs(sum(r["qty"] * r["original_price"] for r in active)),
         "Shelf value of the units still available on active listings"),
    ])

    if not rows:
        st.info("You haven't listed anything yet. Add your first near-expiry item to start getting offers.",
                icon=":material/inventory_2:")
        return

    view = st.segmented_control("Show", FILTERS, default="Active", key="ml_filter", required=True,
                                label_visibility="collapsed")
    shown = {
        "Active": active,
        "Expiring soon": sorted(expiring, key=lambda r: r["days_left"]),
        "Sold": [r for r in rows if states[r["id"]] == "Sold"],
        "Expired": [r for r in rows if states[r["id"]] == "Expired"],
        "All": rows,
    }[view]
    if not shown:
        st.caption(f"Nothing under “{view}”.")
    for row in shown:
        listing_row(row, user["wa"])

    edit_id = st.session_state.get("edit_listing")
    if edit_id is not None:
        listing = next((r for r in rows if r["id"] == edit_id), None)
        if listing is None:
            _close_edit()
        else:
            edit_dialog(listing)


# ---------- add ----------
def render_add_listing() -> None:
    user = state.current_user()
    ui.page_header("Add listing", "Post stock that is close to expiry or not selling. Buyers can offer cash or a swap.")
    left, right = st.columns([3, 2], gap="large")
    with left:
        with st.form("post_stock"):
            c1, c2 = st.columns(2)
            product = c1.text_input("Product", placeholder="e.g. Milk Pack 1L (carton of 12)", key="add_product")
            category = c2.selectbox("Category", db.CATEGORIES, key="add_category")
            c3, c4, c5 = st.columns(3)
            qty = c3.number_input("Quantity (units)", min_value=1, value=10, step=1, key="add_quantity")
            days = c4.number_input("Days until expiry", min_value=0, max_value=730, value=30, step=1, key="add_days")
            city = c5.selectbox("City", db.CITIES, key="add_city",
                                index=db.CITIES.index(user["city"]) if user["city"] in db.CITIES else 0)
            c6, c7 = st.columns(2)
            orig = c6.number_input("Shelf price / unit (Rs)", min_value=1.0, value=100.0, step=1.0, key="add_original")
            offer = c7.number_input("Your price / unit (Rs)", min_value=1.0, value=70.0, step=1.0, key="add_offer")
            swap_wanted = st.text_input("Would swap for (optional)", placeholder="e.g. cooking oil, biscuits",
                                        key="add_swap", help="Fill this in to appear in other sellers' Swap matches.")
            target_areas = st.multiselect("Cities you can deliver to (used by AI pricing)", db.CITIES, key="add_targets")
            b1, b2 = st.columns(2)
            post = b1.form_submit_button("Post listing", type="primary", icon=":material/publish:", width="stretch")
            generate = b2.form_submit_button("Suggest a price with AI", icon=":material/auto_awesome:", width="stretch")

        if post:
            try:
                db.add_listing(user["name"], city, user["wa"], product, category, qty, days, orig, offer, swap_wanted)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.success(f"Posted **{product.strip()}**. Buyers can see it now.", icon=":material/check_circle:")
                st.page_link(state.PAGES["my_listings"], label="Go to My listings", icon=":material/arrow_forward:")
        elif generate:
            if not product.strip():
                st.error("Please enter a product name.")
            else:
                draft = {
                    "product_name": product, "category": category, "quantity": int(qty),
                    "original_price": float(orig), "days_remaining": int(days),
                    "seller_city": city, "target_areas": target_areas, "swap_wanted": swap_wanted,
                }
                with st.spinner("Working out a price…"):
                    st.session_state["inventory_recommendation"] = ai_recommendations.generate_recommendation(draft)
                st.session_state["inventory_draft"] = draft

    with right:
        result = st.session_state.get("inventory_recommendation")
        draft = st.session_state.get("inventory_draft")
        if result and draft:
            st.markdown(f"**Suggested pricing for {draft['product_name']}**")
            render_recommendation(result)
            if draft["days_remaining"] <= 0 or result["quantity_to_list"] <= 0:
                st.error("This stock should not be published.")
            elif st.button("Publish with this price", type="primary", icon=":material/publish:", width="stretch"):
                try:
                    db.add_listing(
                        user["name"], draft["seller_city"], user["wa"], draft["product_name"], draft["category"],
                        int(result["quantity_to_list"]), int(draft["days_remaining"]),
                        float(draft["original_price"]), float(result["recommended_selling_price"]),
                        draft.get("swap_wanted", ""),
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    ui.flash(f"Published {draft['product_name']} ({result['quantity_to_list']} units).")
                    st.session_state.pop("inventory_recommendation", None)
                    st.session_state.pop("inventory_draft", None)
                    st.switch_page(state.PAGES["my_listings"])
        else:
            with st.container(border=True):
                st.markdown("**Tips for a fast sale**")
                st.markdown(
                    "- Price **20–40% below** shelf price when expiry is under a month away.\n"
                    "- Fill in **Would swap for** so you show up in other sellers' swap matches.\n"
                    "- List the **full quantity**. Buyers can offer for part of it.\n"
                    "- Not sure about the price? Press **Suggest a price with AI**."
                )


def expiring_table(rows: list[dict]) -> None:
    """Compact table of a seller's listings (used on the Overview)."""
    df = pd.DataFrame([{
        "Product": r["product"],
        "Units": r["qty"],
        "Days left": r["days_left"],
        "Your price": r["offer_price"],
        "Open offers": r["live_offers"],
    } for r in rows])
    table = df
    if st.session_state.get("dark_mode"):
        table = df.style.set_properties(
            **{"background-color": "#111827", "color": "#f3f4f6", "border-color": "#374151"}
        ).set_table_styles([{
            "selector": "th",
            "props": [
                ("background-color", "#1f2937"),
                ("color", "#f3f4f6"),
                ("border-color", "#374151"),
            ],
        }])
    st.dataframe(
        table, hide_index=True, width="stretch",
        column_config={
            "Days left": st.column_config.ProgressColumn("Days left", min_value=0, max_value=60, format="%d days"),
            "Your price": st.column_config.NumberColumn("Your price", format="Rs %d"),
        },
    )
