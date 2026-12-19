"""SwapNet – B2B Near-Expiry & Dead-Stock Swap Network (hackathon MVP)."""
import textwrap

import pandas as pd
import streamlit as st

import ai_recommendations
import db
import seed
import ui_components

st.set_page_config(page_title="StockSwap – B2B Inventory Marketplace", page_icon=":material/inventory_2:", layout="wide")


@st.cache_resource
def bootstrap() -> bool:
    db.init_db()
    seed.seed_if_empty()  # SQLite on Streamlit Cloud is wiped on restart -> reseed
    return True


bootstrap()

# ---------------------------------------------------------------- state
st.session_state.setdefault("role", "Buyer")
st.session_state.setdefault("p_name", "")
st.session_state.setdefault("p_city", db.CITIES[0])
st.session_state.setdefault("p_wa", "")
st.session_state.setdefault("page", "Overview")
st.session_state.setdefault("dark_mode", False)


def use_demo(persona: dict, role: str) -> None:
    st.session_state.update(role=role, p_name=persona["name"],
                            p_city=persona["city"], p_wa=persona["whatsapp"],
                            page="Overview")


def role_changed() -> None:
    st.session_state["page"] = "Overview"


SELLER_PAGES = [
    "Overview",
    "Seller Dashboard",
    "Add Inventory",
    "AI Recommendations",
    "My Listings",
    "Seller Deals",
]

BUYER_PAGES = [
    "Overview",
    "Buyer Marketplace",
    "My Offers",
    "My Deals",
]


def rs(x: float) -> str:
    return f"Rs {x:,.0f}"


def urgency(days: int) -> str:
    return "🔴" if days <= 7 else "🟠" if days <= 30 else "🟢"


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### :material/inventory_2: StockSwap")
    st.caption("B2B inventory marketplace")
    st.caption("Demo workspace")
    st.toggle("Dark theme", key="dark_mode")
    st.radio(
        "I am a…",
        ["Seller", "Buyer"],
        key="role",
        horizontal=True,
        on_change=role_changed,
    )
    st.text_input("Business name", key="p_name", placeholder="e.g. Ali General Store")
    st.selectbox("City", db.CITIES, key="p_city")
    st.text_input("WhatsApp number", key="p_wa", placeholder="03001234567")
    c1, c2 = st.columns(2)
    c1.button("Demo seller", on_click=use_demo, args=(seed.DEMO_SELLER, "Seller"), width="stretch")
    c2.button("Demo buyer", on_click=use_demo, args=(seed.DEMO_BUYER, "Buyer"), width="stretch")
    if st.button("Clear demo profile", width="stretch"):
        st.session_state.update(role="Buyer", p_name="", p_city=db.CITIES[0], p_wa="", page="Overview")
        st.rerun()
    st.divider()
    st.subheader("Navigation")
    role = st.session_state["role"]
    navigation_pages = SELLER_PAGES if role == "Seller" else BUYER_PAGES
    if st.session_state["page"] not in navigation_pages:
        st.session_state["page"] = "Overview"
    st.radio(
        "Choose a workspace",
        navigation_pages,
        key="page",
        label_visibility="collapsed",
    )
    st.divider()
    st.caption("⚠️ Demo storage is temporary (SQLite on Streamlit Cloud is wiped on restart). "
               "Sample data is re-seeded automatically.")
    with st.expander("Admin"):
        if st.button("Reset demo data"):
            db.reset_all()
            seed.seed_data()
            st.rerun()

if st.session_state["dark_mode"]:
    st.markdown(
        textwrap.dedent(
            """
            <style>
            html[data-theme] {
                color-scheme: dark;
                --background-color: #111827;
                --secondary-background-color: #1f2937;
                --text-color: #f3f4f6;
                --primary-color: #a78bfa;
                --border-color: #374151;
                --link-color: #c4b5fd;
            }
            .stApp {
                color-scheme: dark;
            }
            [data-testid="stAppViewContainer"] {
                background-color: #111827;
            }
            [data-testid="stSidebar"] {
                background-color: #0f172a;
            }
            [data-testid="stSidebar"] * {
                color: #f3f4f6;
            }
            [role="dialog"] {
                background-color: #27364b !important;
                border: 1px solid #8b78ff !important;
                border-radius: 18px !important;
                box-shadow: 0 24px 72px rgba(0, 0, 0, 0.72) !important;
                color: #f3f4f6;
            }
            .stApp h1,
            .stApp h2,
            .stApp h3,
            .stApp p,
            .stApp label,
            .stApp [data-testid="stMarkdownContainer"],
            .stApp [data-testid="stCaptionContainer"],
            .stApp [data-testid="stWidgetLabel"],
            [role="dialog"] h1,
            [role="dialog"] h2,
            [role="dialog"] h3,
            [role="dialog"] p,
            [role="dialog"] label,
            [role="dialog"] [data-testid="stMarkdownContainer"],
            [role="dialog"] [data-testid="stCaptionContainer"],
            [role="dialog"] [data-testid="stWidgetLabel"] {
                color: #f3f4f6 !important;
            }
            [data-testid="stAppViewContainer"] button[data-testid^="stBaseButton-"],
            [role="dialog"] button[data-testid^="stBaseButton-"] {
                background-color: #374151;
                border-color: #4b5563;
                color: #f3f4f6;
            }
            [data-testid="stAppViewContainer"] button[data-testid="stBaseButton-primary"],
            [role="dialog"] button[data-testid="stBaseButton-primary"] {
                background-color: #7c3aed;
                border-color: #7c3aed;
                color: #ffffff;
            }
            .stApp input,
            .stApp textarea,
            .stApp [data-baseweb="select"] div,
            [role="dialog"] input,
            [role="dialog"] textarea,
            [role="dialog"] [data-baseweb="select"] div {
                background-color: #172033;
                color: #f3f4f6;
            }
            .stApp iframe[title="st.dataframe"] {
                filter: invert(0.88) hue-rotate(180deg);
            }
            </style>
            """
        ),
        unsafe_allow_html=True,
    )

role = st.session_state["role"]
me = {"name": st.session_state["p_name"].strip(), "city": st.session_state["p_city"],
      "wa": db.normalize_phone(st.session_state["p_wa"])}

st.title("Near-Expiry & Dead-Stock Swap Network")
if not me["name"] or len(me["wa"]) < 10:
    st.info("👈 Enter your business name and WhatsApp number, or tap **Demo seller / Demo buyer**.")
    st.stop()
st.caption(f"Signed in as **{me['name']}** · {me['city']} · {role}")


# ---------------------------------------------------------------- overview
def overview_view() -> None:
    ui_components.page_header("Dashboard", "A quick view of marketplace activity and inventory at risk.")

    active_listings = db.get_listings(exclude_whatsapp=None)
    my_listings = db.get_my_listings(me["wa"])
    my_deals = db.get_deals(me["wa"], role)

    near_expiry = sum(1 for listing in active_listings if listing["days_left"] <= 30)
    ui_components.metrics([
        ("Active listings", len(active_listings)),
        ("My listings", len(my_listings)),
        ("My deals", len(my_deals)),
        ("Expiring in 30 days", near_expiry),
    ])

    ui_components.section("Marketplace snapshot", "Latest available inventory")
    if not active_listings:
        st.info("No active listings are available.")
        return

    snapshot = pd.DataFrame(active_listings)
    snapshot = snapshot[
        ["product", "seller_name", "seller_city", "category", "qty", "days_left", "offer_price"]
    ].rename(columns={
        "product": "Product",
        "seller_name": "Seller",
        "seller_city": "City",
        "category": "Category",
        "qty": "Qty",
        "days_left": "Days left",
        "offer_price": "Offer Rs",
    })
    st.dataframe(snapshot.head(12), hide_index=True, height=420, alt="Current marketplace listings")


def seller_dashboard_view() -> None:
    ui_components.page_header("Seller dashboard", "Monitor your inventory and marketplace deals.")

    rows = db.get_my_listings(me["wa"])
    active = sum(1 for row in rows if row["status"] == "active")
    near_expiry = sum(1 for row in rows if row["status"] == "active" and row["days_left"] <= 30)
    sold = sum(1 for row in rows if row["status"] == "sold")

    ui_components.metrics([
        ("Active inventory", active),
        ("Expiring in 30 days", near_expiry),
        ("Sold", sold),
    ])

    ui_components.section("My inventory", "Current stock under this demo profile")
    seller_listings_view()


def recommendation_view(result: dict) -> None:
    st.subheader("Recommendation")
    source = result["source"]
    if source == "Anthropic Claude":
        st.success("Anthropic Claude recommendation")
    else:
        st.warning(source)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Discount", f"{result['recommended_discount_percent']:.1f}%")
    c2.metric("Selling price", rs(result["recommended_selling_price"]))
    c3.metric("Quantity to list", result["quantity_to_list"])
    c4.metric("Quantity to hold", result["quantity_to_hold"])

    c5, c6 = st.columns(2)
    c5.markdown(f"**Target area:** {result['suggested_target_area']}")
    urgency = result["urgency"]
    urgency_color = {"Low": "green", "Medium": "orange", "High": "red"}[urgency]
    c6.markdown(f"**Urgency:** :{urgency_color}-badge[{urgency}]")
    st.markdown("**Explanation**")
    st.write(result["explanation"])


def ai_recommendations_view() -> None:
    ui_components.page_header("AI recommendations", "Generate a reviewable inventory recommendation without publishing it.")

    with st.form("standalone_ai_recommendation"):
        c1, c2 = st.columns(2)
        product = c1.text_input("Product", key="ai_page_product")
        category = c2.selectbox("Category", db.CATEGORIES, key="ai_page_category")
        c3, c4, c5 = st.columns(3)
        quantity = c3.number_input("Available quantity", min_value=1, value=10, step=1, key="ai_page_quantity")
        days = c4.number_input("Days remaining", min_value=0, max_value=730, value=30, step=1, key="ai_page_days")
        city = c5.selectbox("Seller city", db.CITIES, index=db.CITIES.index(me["city"]), key="ai_page_city")
        original = st.number_input("Original price / unit (Rs)", min_value=0.01, value=100.0, step=1.0, key="ai_page_original")
        target_areas = st.multiselect("Available target areas", db.CITIES, key="ai_page_targets")
        generate = st.form_submit_button("Generate AI Recommendation", type="primary")

    if generate:
        if not product.strip():
            st.error("Please enter a product name.")
        else:
            inventory = {
                "product_name": product,
                "category": category,
                "quantity": int(quantity),
                "original_price": float(original),
                "days_remaining": int(days),
                "seller_city": city,
                "target_areas": target_areas,
            }
            st.session_state["standalone_ai_result"] = ai_recommendations.generate_recommendation(inventory)

    result = st.session_state.get("standalone_ai_result")
    if result:
        recommendation_view(result)


# ---------------------------------------------------------------- deals
def offer_text(d: dict) -> str:
    if d["offer_type"] == "Swap":
        return f"swap for {d['swap_item']}"
    requested_qty = d.get("requested_qty") or d["qty"]
    return f"{rs(d['offered_price'])}/unit (total {rs(d['offered_price'] * requested_qty)})"


def build_message(d: dict, as_role: str) -> tuple[str, str]:
    """Returns (phone, prefilled WhatsApp text). We only build links; never read chats."""
    requested_qty = d.get("requested_qty") or d["qty"]
    ref = f"{requested_qty} x {d['product']} (listing #{d['listing_id']})"
    if as_role == "Buyer":
        phone = d["seller_whatsapp"]
        if d["status"] in {"Accepted", "Completed"}:
            text = (f"Hi {d['seller_name']}, confirming our SwapNet deal for {ref} – {offer_text(d)}. "
                    "When can we arrange pickup/delivery?")
        else:
            text = (f"Hi {d['seller_name']}, this is {d['buyer_name']} ({d['buyer_city']}) from SwapNet. "
                    f"I'd like your {ref}. My offer: {offer_text(d)}. "
                    f"{d['note']} Can we agree?").strip()
    else:
        phone = d["buyer_whatsapp"]
        if d["status"] in {"Accepted", "Completed"}:
            text = (f"Hi {d['buyer_name']}, happy to confirm our SwapNet deal for {ref} – {offer_text(d)}. "
                    "Let's arrange pickup/delivery.")
        else:
            text = (f"Hi {d['buyer_name']}, thanks for your offer on {ref} ({offer_text(d)}). "
                    "Let's finalize.")
    return phone, text


def stepper(status: str) -> str:
    if status in {"Rejected", "Cancelled"}:
        return f"Open  →  {status}"
    if status == "Completed":
        return "Open  →  Accepted  →  Completed"
    if status == "Accepted":
        return "Open  →  ✅ Accepted  →  Completed"
    return "✅ Open  →  Accepted  →  Completed"


def deals_view(as_role: str) -> None:
    deals = db.get_deals(me["wa"], as_role)
    if not deals:
        st.info("No deals yet." + (" Make an offer from the Feed tab." if as_role == "Buyer"
                                   else " Offers on your listings will appear here."))
        return
    for d in deals:
        other = d["seller_name"] if as_role == "Buyer" else d["buyer_name"]
        with st.container(border=True):
            requested_qty = d.get("requested_qty") or d["qty"]
            st.markdown(f"**{d['product']}** · {requested_qty} units requested  \n"
                        f"{'Seller' if as_role == 'Buyer' else 'Buyer'}: {other} · Offer: {offer_text(d)}")
            ui_components.status_badge(d["status"])
            st.caption(stepper(d["status"]))
            if d["status"] == "Completed" and d["offer_type"] == "Cash":
                total_value = requested_qty * float(d["offered_price"])
                amounts = db.calculate_commission(total_value)
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Quantity", requested_qty)
                c2.metric("Total value", rs(total_value))
                c3.metric("Commission", rs(amounts["commission"]))
                c4.metric("Seller net", rs(amounts["seller_net"]))
                st.caption(f"Commission rate: {amounts['commission_rate']:.1%}")
            elif d["status"] == "Completed" and d["offer_type"] == "Swap":
                st.info("Commission: pending valuation (swap-only transaction has no agreed monetary value).")
            phone, text = build_message(d, as_role)
            a, b = st.columns([1, 1])
            a.link_button("💬 Open in WhatsApp", db.wa_link(phone, text), width="stretch")
            if as_role == "Buyer" and d["status"] == "Open":
                if b.button("Cancel offer", key=f"cancel_{d['id']}", width="stretch"):
                    try:
                        db.cancel_deal(d["id"], me["wa"])
                        st.success("Offer cancelled.")
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.error(str(exc))
            elif as_role == "Seller" and d["status"] == "Open":
                left, right = b.columns(2)
                if left.button("Accept", key=f"accept_{d['id']}", width="stretch"):
                    try:
                        db.accept_deal(d["id"], me["wa"])
                        st.success("Offer accepted and stock reserved.")
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.error(str(exc))
                if right.button("Reject", key=f"reject_{d['id']}", width="stretch"):
                    try:
                        db.reject_deal(d["id"], me["wa"])
                        st.success("Offer rejected.")
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.error(str(exc))
            elif d["status"] == "Accepted":
                if b.button("Mark completed", key=f"complete_{d['id']}", width="stretch"):
                    try:
                        db.complete_deal(d["id"], me["wa"])
                        st.success("Deal completed.")
                        st.rerun()
                    except (ValueError, PermissionError) as exc:
                        st.error(str(exc))
            else:
                b.caption(f"Status: {d['status']}")
            with st.expander("Copy message"):
                st.code(text, language=None, wrap_lines=True)


# ---------------------------------------------------------------- seller
def seller_post_form() -> None:
    with st.form("post_stock", clear_on_submit=False):
        c1, c2 = st.columns(2)
        product = c1.text_input("Product", placeholder="e.g. Milk Pack 1L (carton of 12)", key="add_product")
        category = c2.selectbox("Category", db.CATEGORIES, key="add_category")
        c3, c4, c5 = st.columns(3)
        qty = c3.number_input("Quantity (units)", min_value=1, value=10, step=1, key="add_quantity")
        days = c4.number_input("Days until expiry", min_value=0, max_value=730, value=30, step=1, key="add_days")
        city = c5.selectbox("City", db.CITIES, index=db.CITIES.index(me["city"]), key="add_city")
        c6, c7 = st.columns(2)
        orig = c6.number_input("Original price / unit (Rs)", min_value=1.0, value=100.0, step=1.0, key="add_original")
        offer = c7.number_input("Swap / discount price / unit (Rs)", min_value=1.0, value=70.0, step=1.0, key="add_offer")
        swap_wanted = st.text_input("Would swap for (optional)", placeholder="e.g. cooking oil, biscuits", key="add_swap")
        target_areas = st.multiselect("Available target areas", db.CITIES, key="add_targets")
        b1, b2 = st.columns(2)
        manual_post = b1.form_submit_button("📦 Post stock", type="secondary")
        generate = b2.form_submit_button("Generate AI Recommendation", type="primary")

        if manual_post:
            if not product.strip():
                st.error("Please enter a product name.")
            elif days <= 0:
                st.error("Expired or zero-day inventory cannot be published.")
            elif offer > orig:
                st.error("Swap/discount price should not exceed the original price.")
            else:
                db.add_listing(me["name"], city, me["wa"], product, category, qty, days, orig, offer, swap_wanted)
                st.success(f"Posted: {product}. Buyers in {city} can now see it.")
        elif generate:
            if not product.strip():
                st.error("Please enter a product name.")
            else:
                inventory = {
                    "product_name": product,
                    "category": category,
                    "quantity": int(qty),
                    "original_price": float(orig),
                    "days_remaining": int(days),
                    "seller_city": city,
                    "target_areas": target_areas,
                }
                st.session_state["inventory_draft"] = inventory
                st.session_state["inventory_recommendation"] = ai_recommendations.generate_recommendation(inventory)

    result = st.session_state.get("inventory_recommendation")
    draft = st.session_state.get("inventory_draft")
    if result and draft:
        recommendation_view(result)
        if draft["days_remaining"] <= 0 or result["quantity_to_list"] <= 0:
            st.error("This recommendation should not be published as active inventory.")
        elif st.button("Publish reviewed listing", type="primary"):
            listing_id = db.add_listing(
                me["name"],
                draft["seller_city"],
                me["wa"],
                draft["product_name"],
                draft["category"],
                int(result["quantity_to_list"]),
                int(draft["days_remaining"]),
                float(draft["original_price"]),
                float(result["recommended_selling_price"]),
                "",
            )
            st.session_state.setdefault("listing_ai_recommendations", {})[listing_id] = result
            st.success(
                f"Published {draft['product_name']} with the reviewed recommendation "
                f"({result['quantity_to_list']} units)."
            )
            st.session_state.pop("inventory_recommendation", None)
            st.session_state.pop("inventory_draft", None)


def seller_listings_view() -> None:
    rows = db.get_my_listings(me["wa"])
    if not rows:
        st.info("You haven't posted anything yet.")
        return
    df = pd.DataFrame(rows)[["id", "product", "category", "qty", "days_left", "original_price",
                             "offer_price", "seller_city", "status"]]
    df.columns = ["ID", "Product", "Category", "Qty", "Days left", "Orig Rs", "Offer Rs", "City", "Status"]
    st.dataframe(df, hide_index=True, width="stretch")


# ---------------------------------------------------------------- buyer
st.session_state.setdefault("selected_listing_id", None)
st.session_state.setdefault("listing_ai_recommendations", {})


def select_listing(listing_id: int) -> None:
    st.session_state["selected_listing_id"] = listing_id


@st.dialog("Listing details", width="large")
def listing_details_dialog(l: dict) -> None:
    disc = round(100 * (1 - l["offer_price"] / l["original_price"])) if l["original_price"] else 0
    st.subheader(l["product"])
    st.caption(f"{l['category']} · Listing #{l['id']}")

    c1, c2, c3 = st.columns(3)
    c1.markdown(f"**Seller**  \n{l['seller_name']}")
    c2.markdown(f"**Area**  \n{l['seller_city']}")
    c3.markdown(f"**Available**  \n{l['qty']} units")

    c4, c5, c6 = st.columns(3)
    c4.markdown(f"**Original**  \n{rs(l['original_price'])}/unit")
    c5.markdown(f"**Offer**  \n{rs(l['offer_price'])}/unit")
    c6.markdown(f"**Discount**  \n{disc}%")

    st.markdown(f"**Expiry:** {l['expiry_date']} ({l['days_left']} days remaining)")
    if l["swap_wanted"]:
        st.markdown(f"**Seller would accept:** {l['swap_wanted']}")

    ai_result = st.session_state["listing_ai_recommendations"].get(l["id"])
    if ai_result:
        st.info(
            f"Saved recommendation: {ai_result['recommended_discount_percent']:.1f}% discount, "
            f"{ai_result['quantity_to_list']} units to list, urgency {ai_result['urgency']}."
        )
    else:
        st.caption("No AI or saved recommendation is available for this listing.")

    st.divider()
    st.subheader("Make an offer")
    with st.form(f"offer_{l['id']}"):
        quantity = st.number_input(
            "Requested quantity",
            min_value=1,
            max_value=int(l["qty"]),
            value=min(1, int(l["qty"])),
            step=1,
        )
        kind = st.radio("Offer type", ["Cash", "Swap"], horizontal=True)
        proposed_price = st.number_input(
            "Proposed cash price / unit (Rs)",
            min_value=0.01,
            value=float(l["offer_price"]),
            step=1.0,
            disabled=kind == "Swap",
        )
        swap_item = st.text_input(
            "Goods offered in exchange",
            placeholder="e.g. 10 cartons of juice",
            disabled=kind == "Cash",
        )
        note = st.text_area("Optional message", height=70)
        submit_offer = st.form_submit_button("Submit offer", type="primary")

    if submit_offer:
        if quantity <= 0 or quantity > int(l["qty"]):
            st.error("Requested quantity must be greater than zero and no more than available stock.")
        elif l["seller_whatsapp"] == me["wa"]:
            st.error("You cannot make an offer on your own listing.")
        elif kind == "Swap" and not swap_item.strip():
            st.error("Describe the goods you are offering in exchange.")
        else:
            try:
                deal_id = db.create_deal(
                    l["id"],
                    me["name"],
                    me["city"],
                    me["wa"],
                    kind,
                    proposed_price if kind == "Cash" else 0,
                    swap_item,
                    note,
                    requested_qty=quantity,
                )
                if deal_id is None:
                    st.warning("You already have an offer on this listing – see My Deals.")
                else:
                    st.success("Offer submitted. Review it in My Deals.")
            except ValueError as exc:
                st.error(str(exc))


def buyer_feed() -> None:
    ui_components.page_header("Marketplace", "Discover available B2B inventory and submit offers.")

    search = st.text_input("Search products", key="market_search", placeholder="Search by product name")
    ui_components.section("Filters", "Narrow inventory by location, category, and shelf life")
    f1, f2, f3, f4 = st.columns(4)
    category = f1.selectbox("Category", ["All"] + db.CATEGORIES, key="market_category")
    city = f2.selectbox("City / area", ["All"] + db.CITIES, key="market_city")
    min_days = f3.slider("Minimum shelf life (days)", 0, 180, 0, key="market_min_days")
    sort = f4.selectbox(
        "Sort",
        ["Lowest price", "Highest discount", "Earliest expiry"],
        key="market_sort",
    )

    items = db.get_listings(
        city if city != "All" else None,
        min_days,
        category if category != "All" else None,
        exclude_whatsapp=me["wa"],
    )
    if search.strip():
        needle = search.strip().lower()
        items = [item for item in items if needle in item["product"].lower()]

    for item in items:
        item["discount_percent"] = (
            round(100 * (1 - item["offer_price"] / item["original_price"]))
            if item["original_price"] else 0
        )

    if sort == "Lowest price":
        items.sort(key=lambda item: item["offer_price"])
    elif sort == "Highest discount":
        items.sort(key=lambda item: item["discount_percent"], reverse=True)
    else:
        items.sort(key=lambda item: item["days_left"])

    st.caption(f"{len(items)} available listing(s)")
    if not items:
        st.info("No listings match the selected search and filters.")
        return

    for start in range(0, len(items), 2):
        columns = st.columns(2)
        for column, listing in zip(columns, items[start:start + 2]):
            disc = listing["discount_percent"]
            with column.container(border=True):
                st.subheader(listing["product"])
                st.badge(listing["category"], color="violet")
                st.caption(f"{listing['seller_name']} · {listing['seller_city']}")
                st.markdown(f":material/inventory_2: **{listing['qty']} units available**")
                p1, p2 = st.columns(2)
                p1.markdown(f"~~{rs(listing['original_price'])}~~")
                p2.markdown(f"**{rs(listing['offer_price'])}/unit**")
                st.markdown(f":green-badge[-{disc}%]  {urgency(listing['days_left'])} **{listing['days_left']} days left**")
                st.caption(f"Expiry: {listing['expiry_date']}")
                st.button(
                    "View details",
                    key=f"view_listing_{listing['id']}",
                    on_click=select_listing,
                    args=(listing["id"],),
                    width="stretch",
                )

    selected_id = st.session_state["selected_listing_id"]
    if selected_id is not None:
        selected = next((item for item in items if item["id"] == selected_id), None)
        if selected:
            listing_details_dialog(selected)


# ---------------------------------------------------------------- router
selected_page = st.session_state["page"]

def my_offers_view() -> None:
        ui_components.page_header("My offers", "Offers currently awaiting negotiation or seller action.")
        offers = db.get_deals(me["wa"], "Buyer")
        active_offers = [deal for deal in offers if deal["status"] not in {"Rejected", "Cancelled", "Completed"}]
        if not active_offers:
            st.info("No open offers.")
            return
        for deal in active_offers:
            with st.container(border=True):
                st.markdown(
                    f"**{deal['product']}** · {deal.get('requested_qty') or deal['qty']} units  \n"
                    f"Seller: {deal['seller_name']} · Status: {deal['status']}"
                )
                if deal["offer_type"] == "Swap":
                    st.caption(f"Swap offer: {deal['swap_item']}")
                else:
                    st.caption(f"Cash offer: {rs(deal['offered_price'])}/unit")


navigation_role = st.session_state["role"]
allowed_pages = SELLER_PAGES if navigation_role == "Seller" else BUYER_PAGES
if selected_page not in allowed_pages:
        selected_page = "Overview"
        st.session_state["page"] = "Overview"

if selected_page == "Overview":
    overview_view()
elif navigation_role == "Seller" and selected_page == "Seller Dashboard":
    seller_dashboard_view()
elif navigation_role == "Seller" and selected_page == "Add Inventory":
    ui_components.page_header("Add listing", "Post available stock for buyers and swap partners.")
    seller_post_form()
elif navigation_role == "Seller" and selected_page == "AI Recommendations":
    ai_recommendations_view()
elif navigation_role == "Seller" and selected_page == "My Listings":
        ui_components.page_header("My Listings", "Inventory posted by your business.")
        seller_listings_view()
elif navigation_role == "Seller" and selected_page == "Seller Deals":
        ui_components.page_header("Seller deals", "Deals and offers on your listings.")
        summary = db.deal_summary(me["wa"], "Seller")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Offers received", summary["offers_received"], border=True)
        c2.metric("Pending", summary["pending"], border=True)
        c3.metric("Accepted", summary["accepted"], border=True)
        c4.metric("Completed", summary["completed"], border=True)
        c5, c6 = st.columns(2)
        c5.metric("Completed cash value", rs(summary["total_transaction_value"]), border=True)
        c6.metric("Commission earned", rs(summary["total_commission"]), border=True)
        deals_view("Seller")
elif navigation_role == "Buyer" and selected_page == "Buyer Marketplace":
    buyer_feed()
elif navigation_role == "Buyer" and selected_page == "My Offers":
        my_offers_view()
elif navigation_role == "Buyer" and selected_page == "My Deals":
    ui_components.page_header("My deals", "Track offers and negotiations.")
    deals_view(role)
