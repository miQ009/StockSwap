"""StockSwap – B2B near-expiry & dead-stock marketplace (hackathon MVP).

Run:  streamlit run app.py

This file sets up the page, the sidebar and navigation. Each page lives in views/.
"""
from pathlib import Path

import streamlit as st

import db
import seed
import state
import ui_components as ui
from views import (ai_pricing, assistant, business, clearance, deals, landing, listings, marketplace,
                   overview, swaps)

ASSETS = Path(__file__).parent / "assets"

st.set_page_config(page_title="StockSwap", page_icon=":material/swap_horiz:", layout="wide")


# Cheap (CREATE IF NOT EXISTS + a COUNT), so it runs every time: if the SQLite file
# is wiped (Streamlit Cloud restart) or deleted, the tables and demo data come back.
seed.seed_if_empty()
state.init()
if st.session_state["dark_mode"]:
    ui.apply_dark_theme()
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
ui.show_flash()


def sidebar_footer() -> None:
    st.divider()
    st.toggle("Dark theme", key="dark_mode", persist_state="session")
    with st.expander("Admin", icon=":material/admin_panel_settings:"):
        st.caption("Demo storage is temporary: SQLite on Streamlit Cloud is wiped on restart, "
                   "and the sample data is loaded again automatically.")
        if st.button("Reset demo data", icon=":material/restart_alt:"):
            db.reset_all()
            seed.seed_data()
            ui.flash("Demo data reset.")
            st.rerun()


def business_page() -> st.Page:
    # Hidden from the menu: reached by clicking a business name, or from a shared /business?b=<number> link.
    return st.Page(business.render, title="Business profile", icon=":material/storefront:",
                   url_path="business", visibility="hidden")


def profile_sidebar(user: dict) -> None:
    rep = db.get_reputation().get(user["wa"])
    with st.container(border=True):
        st.markdown(f"**{user['name']}**")
        st.caption(f":material/location_on: {user['city']} · :material/call: {user['wa_display']}  \n"
                   f"{ui.rating_text(rep)}")
        # A button, not st.page_link: a page link would look "current" on every business page.
        if st.button("My business page", icon=":material/storefront:", type="tertiary"):
            st.switch_page(state.PAGES["business"], query_params={"b": user["wa"]})
    st.segmented_control(
        # persist_state="session": otherwise st.switch_page resets the mode to its default
        "Mode", ["Buyer", "Seller"], key="role", required=True, width="stretch", persist_state="session",
        format_func=lambda r: ":material/shopping_cart: Buying" if r == "Buyer" else ":material/sell: Selling",
    )
    with st.popover("Edit profile", icon=":material/edit:", width="stretch"):
        with st.form("edit_profile", border=False):
            name = st.text_input("Business name", value=user["name"])
            city = st.selectbox("City", db.CITIES,
                                index=db.CITIES.index(user["city"]) if user["city"] in db.CITIES else 0)
            whatsapp = st.text_input("WhatsApp number", value=user["wa_display"])
            if st.form_submit_button("Save", type="primary"):
                error = state.validate_profile(name, whatsapp)
                if error:
                    st.error(error)
                else:
                    state.update_profile(name, city, whatsapp)
                    ui.flash("Profile updated.")
                    st.rerun()
    with st.expander("Switch demo account", icon=":material/group:"):
        st.button("Bilal Wholesale (seller)", on_click=state.use_demo, args=("Seller",), width="stretch")
        st.button("Ali General Store (buyer)", on_click=state.use_demo, args=("Buyer",), width="stretch")
    st.button("Sign out", icon=":material/logout:", on_click=state.sign_out, width="stretch")


user = state.current_user()
if user is None:
    state.PAGES.clear()
    state.PAGES["business"] = business_page()
    page = st.navigation(
        [st.Page(landing.render, title="Welcome", icon=":material/waving_hand:", url_path="welcome", default=True),
         state.PAGES["business"]],
        position="hidden",
    )
    with st.sidebar:
        st.caption("A B2B marketplace for near-expiry and slow-moving stock.")
        sidebar_footer()
else:
    waiting = db.action_counts(user["wa"])["total"]
    pages = {
        "overview": st.Page(overview.render, title="Overview", icon=":material/dashboard:",
                            url_path="overview", default=True),
        "market": st.Page(marketplace.render, title="Marketplace", icon=":material/storefront:",
                          url_path="marketplace"),
        "my_listings": st.Page(listings.render_my_listings, title="My listings", icon=":material/inventory_2:",
                               url_path="my-listings"),
        "add": st.Page(listings.render_add_listing, title="Add listing", icon=":material/add_box:",
                       url_path="add-listing"),
        "ai": st.Page(ai_pricing.render, title="AI pricing", icon=":material/auto_awesome:", url_path="ai-pricing"),
        "clearance": st.Page(clearance.render, title="Clearance agent", icon=":material/smart_toy:",
                             url_path="clearance-agent"),
        "assistant": st.Page(assistant.render, title="Buying assistant", icon=":material/support_agent:",
                             url_path="buying-assistant"),
        "swaps": st.Page(swaps.render, title="Swap matches", icon=":material/swap_horiz:", url_path="swap-matches"),
        "deals": st.Page(deals.render, title=f"Deals ({waiting})" if waiting else "Deals",
                         icon=":material/handshake:", url_path="deals"),
        "business": business_page(),
    }
    state.PAGES.clear()
    state.PAGES.update(pages)
    if state.role() == "Seller":
        nav = {"": [pages["overview"]],
               "Sell": [pages["my_listings"], pages["add"], pages["clearance"], pages["ai"]],
               "Trade": [pages["swaps"], pages["deals"], pages["business"]]}
    else:
        nav = {"": [pages["overview"]],
               "Buy": [pages["market"], pages["assistant"]],
               "Trade": [pages["swaps"], pages["deals"], pages["business"]]}
    page = st.navigation(nav)
    with st.sidebar:
        profile_sidebar(user)
        sidebar_footer()

# A popup left open on one page (e.g. a listing, then a click on its seller's name)
# must not pop up again on the next page.
here = f"{page.url_path}?{db.normalize_phone(st.query_params.get('b', ''))}"
if st.session_state.get("current_page") != here:
    st.session_state["current_page"] = here
    st.session_state["open_listing"] = None
    st.session_state["edit_listing"] = None

page.run()
