"""AI pricing: a reviewable discount / quantity recommendation that is not published."""
from __future__ import annotations

import streamlit as st

import ai_recommendations
import db
import llm
import state
import ui_components as ui


def render_recommendation(result: dict) -> None:
    if result["source"] == "AI":
        st.success(f"AI recommendation ({result.get('provider', 'AI')})", icon=":material/auto_awesome:")
    elif llm.status()["ready"]:
        st.info("Rules-based estimate: the AI service could not be used this time.", icon=":material/rule:")
    else:
        st.info("Rules-based estimate. Add a Gemini, Claude or OpenAI key to `.streamlit/secrets.toml` "
                "for AI pricing.", icon=":material/rule:")
    ui.metrics([
        ("Discount", f"{result['recommended_discount_percent']:.0f}%"),
        ("Price / unit", ui.rs(result["recommended_selling_price"])),
    ])
    ui.metrics([
        ("List now", result["quantity_to_list"]),
        ("Hold back", result["quantity_to_hold"]),
    ])
    color = {"Low": "green", "Medium": "orange", "High": "red"}[result["urgency"]]
    with st.container(horizontal=True, gap="small"):
        st.badge(f"{result['urgency']} urgency", color=color, icon=":material/timer:")
        st.badge(result["suggested_target_area"], color="blue", icon=":material/location_on:")
    st.markdown(result["explanation"])


def render() -> None:
    user = state.current_user()
    ui.page_header("AI pricing", "Get a suggested discount and quantity before you list. Nothing is published from this page.")
    left, right = st.columns([3, 2], gap="large")
    with left:
        with st.form("standalone_ai_recommendation"):
            c1, c2 = st.columns(2)
            product = c1.text_input("Product", key="ai_page_product", placeholder="e.g. Milk Pack 1L (carton of 12)")
            category = c2.selectbox("Category", db.CATEGORIES, key="ai_page_category")
            c3, c4, c5 = st.columns(3)
            quantity = c3.number_input("Available quantity", min_value=1, value=10, step=1, key="ai_page_quantity")
            days = c4.number_input("Days until expiry", min_value=0, max_value=730, value=30, step=1, key="ai_page_days")
            city = c5.selectbox("Your city", db.CITIES, index=db.CITIES.index(user["city"]) if user["city"] in db.CITIES else 0,
                                key="ai_page_city")
            original = st.number_input("Shelf price per unit (Rs)", min_value=0.01, value=100.0, step=1.0, key="ai_page_original")
            target_areas = st.multiselect("Cities you can deliver to", db.CITIES, key="ai_page_targets")
            generate = st.form_submit_button("Get recommendation", type="primary", icon=":material/auto_awesome:")
        if generate:
            if not product.strip():
                st.error("Please enter a product name.")
            else:
                with st.spinner("Working out a price…"):
                    st.session_state["standalone_ai_result"] = ai_recommendations.generate_recommendation({
                        "product_name": product,
                        "category": category,
                        "quantity": int(quantity),
                        "original_price": float(original),
                        "days_remaining": int(days),
                        "seller_city": city,
                        "target_areas": target_areas,
                    })
    with right:
        result = st.session_state.get("standalone_ai_result")
        if result:
            render_recommendation(result)
        else:
            st.info("Fill in the form and press **Get recommendation**. Shorter shelf life means a bigger "
                    "suggested discount.", icon=":material/lightbulb:")
