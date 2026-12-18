"""SwapNet – B2B Near-Expiry & Dead-Stock Swap Network (hackathon MVP)."""
import pandas as pd
import streamlit as st

import db
import seed

st.set_page_config(page_title="SwapNet – Near-Expiry Swap Network", page_icon="🔁", layout="wide")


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


def use_demo(persona: dict, role: str) -> None:
    st.session_state.update(role=role, p_name=persona["name"],
                            p_city=persona["city"], p_wa=persona["whatsapp"])


def rs(x: float) -> str:
    return f"Rs {x:,.0f}"


def urgency(days: int) -> str:
    return "🔴" if days <= 7 else "🟠" if days <= 30 else "🟢"


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.title("🔁 SwapNet")
    st.caption("Move near-expiry & dead stock before it's written off.")
    st.radio("I am a…", ["Seller", "Buyer"], key="role", horizontal=True)
    st.text_input("Business name", key="p_name", placeholder="e.g. Ali General Store")
    st.selectbox("City", db.CITIES, key="p_city")
    st.text_input("WhatsApp number", key="p_wa", placeholder="03001234567")
    c1, c2 = st.columns(2)
    c1.button("Demo seller", on_click=use_demo, args=(seed.DEMO_SELLER, "Seller"), width="stretch")
    c2.button("Demo buyer", on_click=use_demo, args=(seed.DEMO_BUYER, "Buyer"), width="stretch")
    st.divider()
    st.caption("⚠️ Demo storage is temporary (SQLite on Streamlit Cloud is wiped on restart). "
               "Sample data is re-seeded automatically.")
    with st.expander("Admin"):
        if st.button("Reset demo data"):
            db.reset_all()
            seed.seed_data()
            st.rerun()

role = st.session_state["role"]
me = {"name": st.session_state["p_name"].strip(), "city": st.session_state["p_city"],
      "wa": db.normalize_phone(st.session_state["p_wa"])}

st.title("Near-Expiry & Dead-Stock Swap Network")
if not me["name"] or len(me["wa"]) < 10:
    st.info("👈 Enter your business name and WhatsApp number, or tap **Demo seller / Demo buyer**.")
    st.stop()
st.caption(f"Signed in as **{me['name']}** · {me['city']} · {role}")


# ---------------------------------------------------------------- deals
def offer_text(d: dict) -> str:
    if d["offer_type"] == "Swap":
        return f"swap for {d['swap_item']}"
    return f"{rs(d['offered_price'])}/unit (total {rs(d['offered_price'] * d['qty'])})"


def build_message(d: dict, as_role: str) -> tuple[str, str]:
    """Returns (phone, prefilled WhatsApp text). We only build links; never read chats."""
    ref = f"{d['qty']} x {d['product']} (listing #{d['listing_id']})"
    if as_role == "Buyer":
        phone = d["seller_whatsapp"]
        if d["status"] == "Agreed":
            text = (f"Hi {d['seller_name']}, confirming our SwapNet deal for {ref} – {offer_text(d)}. "
                    "When can we arrange pickup/delivery?")
        else:
            text = (f"Hi {d['seller_name']}, this is {d['buyer_name']} ({d['buyer_city']}) from SwapNet. "
                    f"I'd like your {ref}. My offer: {offer_text(d)}. "
                    f"{d['note']} Can we agree?").strip()
    else:
        phone = d["buyer_whatsapp"]
        if d["status"] == "Agreed":
            text = (f"Hi {d['buyer_name']}, happy to confirm our SwapNet deal for {ref} – {offer_text(d)}. "
                    "Let's arrange pickup/delivery.")
        else:
            text = (f"Hi {d['buyer_name']}, thanks for your offer on {ref} ({offer_text(d)}). "
                    "Let's finalize.")
    return phone, text


def stepper(status: str) -> str:
    idx = db.DEAL_STATUSES.index(status)
    return "  →  ".join(("✅ " if i <= idx else "⚪ ") + s for i, s in enumerate(db.DEAL_STATUSES))


def deals_view(as_role: str) -> None:
    deals = db.get_deals(me["wa"], as_role)
    if not deals:
        st.info("No deals yet." + (" Make an offer from the Feed tab." if as_role == "Buyer"
                                   else " Offers on your listings will appear here."))
        return
    for d in deals:
        other = d["seller_name"] if as_role == "Buyer" else d["buyer_name"]
        with st.container(border=True):
            st.markdown(f"**{d['product']}** · {d['qty']} units  \n"
                        f"{'Seller' if as_role == 'Buyer' else 'Buyer'}: {other} · Offer: {offer_text(d)}")
            st.markdown(stepper(d["status"]))
            phone, text = build_message(d, as_role)
            a, b = st.columns([1, 1])
            a.link_button("💬 Open in WhatsApp", db.wa_link(phone, text), width="stretch")
            if as_role == "Buyer" and d["status"] == "Open":
                if b.button("✅ I've sent the offer", key=f"sent_{d['id']}", width="stretch"):
                    db.set_deal_status(d["id"], "Offer Sent"); st.rerun()
            elif as_role == "Seller" and d["status"] == "Offer Sent":
                if b.button("🤝 Mark Agreed", key=f"agree_{d['id']}", width="stretch"):
                    db.set_deal_status(d["id"], "Agreed"); st.rerun()
            elif d["status"] == "Open":
                b.caption("Waiting for buyer to send the offer.")
            elif d["status"] == "Offer Sent":
                b.caption("Waiting for seller to accept.")
            else:
                b.success("Deal agreed!")
            with st.expander("Copy message"):
                st.code(text, language=None, wrap_lines=True)


# ---------------------------------------------------------------- seller
def seller_post_form() -> None:
    with st.form("post_stock", clear_on_submit=True):
        c1, c2 = st.columns(2)
        product = c1.text_input("Product", placeholder="e.g. Milk Pack 1L (carton of 12)")
        category = c2.selectbox("Category", db.CATEGORIES)
        c3, c4, c5 = st.columns(3)
        qty = c3.number_input("Quantity (units)", min_value=1, value=10, step=1)
        days = c4.number_input("Days until expiry", min_value=1, max_value=730, value=30, step=1)
        city = c5.selectbox("City", db.CITIES, index=db.CITIES.index(me["city"]))
        c6, c7 = st.columns(2)
        orig = c6.number_input("Original price / unit (Rs)", min_value=1.0, value=100.0, step=1.0)
        offer = c7.number_input("Swap / discount price / unit (Rs)", min_value=1.0, value=70.0, step=1.0)
        swap_wanted = st.text_input("Would swap for (optional)", placeholder="e.g. cooking oil, biscuits")
        if st.form_submit_button("📦 Post stock", type="primary"):
            if not product.strip():
                st.error("Please enter a product name.")
            elif offer > orig:
                st.error("Swap/discount price should not exceed the original price.")
            else:
                db.add_listing(me["name"], city, me["wa"], product, category, qty, days, orig, offer, swap_wanted)
                st.success(f"Posted: {product}. Buyers in {city} can now see it.")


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
def offer_popover(l: dict) -> None:
    with st.popover("🤝 Make Offer / Swap"):
        with st.form(f"offer_{l['id']}"):
            kind = st.radio("Offer type", ["Cash", "Swap"], horizontal=True)
            price = st.number_input("Cash price / unit (Rs)", min_value=0.0,
                                    value=float(l["offer_price"]), step=1.0)
            swap_item = st.text_input("Swap: what can you give?", placeholder="e.g. 10 cartons of juice")
            note = st.text_area("Note (optional)", height=70)
            if st.form_submit_button("Send offer", type="primary"):
                if kind == "Swap" and not swap_item.strip():
                    st.error("Describe what you'd swap.")
                else:
                    did = db.create_deal(l["id"], me["name"], me["city"], me["wa"], kind,
                                         price if kind == "Cash" else 0, swap_item, note)
                    if did is None:
                        st.warning("You already have an offer on this listing – see My Deals.")
                    else:
                        st.success("Offer saved! Go to **My Deals** to send it on WhatsApp.")


def buyer_feed() -> None:
    f1, f2, f3 = st.columns(3)
    city = f1.selectbox("City", ["All"] + db.CITIES)
    min_days = f2.slider("Minimum days until expiry", 0, 180, 0)
    category = f3.selectbox("Category", ["All"] + db.CATEGORIES)
    items = db.get_listings(city, min_days, category, exclude_whatsapp=me["wa"])
    st.caption(f"{len(items)} listing(s)")
    if not items:
        st.info("Nothing matches – loosen the filters.")
    for l in items:
        disc = round(100 * (1 - l["offer_price"] / l["original_price"])) if l["original_price"] else 0
        with st.container(border=True):
            left, right = st.columns([3, 2])
            left.markdown(f"**{l['product']}**  \n{l['category']} · {l['qty']} units · 📍 {l['seller_city']}")
            left.caption(f"Seller: {l['seller_name']}"
                         + (f" · Would swap for: {l['swap_wanted']}" if l["swap_wanted"] else ""))
            right.markdown(f"{urgency(l['days_left'])} **{l['days_left']} days left**")
            right.markdown(f"~~{rs(l['original_price'])}~~ → **{rs(l['offer_price'])}**/unit (-{disc}%)")
            offer_popover(l)


# ---------------------------------------------------------------- router
if role == "Seller":
    t1, t2, t3 = st.tabs(["📦 Post Stock", "🗂 My Listings", "🤝 Deals"])
    with t1: seller_post_form()
    with t2: seller_listings_view()
    with t3: deals_view("Seller")
else:
    t1, t2 = st.tabs(["🛒 Feed", "🤝 My Deals"])
    with t1: buyer_feed()
    with t2: deals_view("Buyer")
