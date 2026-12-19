"""Session helpers: who is signed in, and whether they are buying or selling.

There is no real login in this demo: a business name + WhatsApp number is the
identity, and the WhatsApp number ties listings and deals together.
"""
from __future__ import annotations

import streamlit as st

import db
import seed

# Filled by app.py on every run so pages can link to each other: key -> st.Page
PAGES: dict = {}


def init() -> None:
    ss = st.session_state
    ss.setdefault("profile", None)
    ss.setdefault("dark_mode", False)
    ss.setdefault("open_listing", None)
    ss.setdefault("edit_listing", None)
    if ss["profile"] and ss.get("role") not in ("Buyer", "Seller"):
        ss["role"] = "Buyer"


def current_user() -> dict | None:
    profile = st.session_state.get("profile")
    if not profile:
        return None
    return {
        "name": profile["name"],
        "city": profile["city"],
        "wa": db.normalize_phone(profile["wa"]),
        "wa_display": profile["wa"],
    }


def role() -> str:
    return st.session_state.get("role") or "Buyer"


def validate_profile(name: str, whatsapp: str) -> str | None:
    if not (name or "").strip():
        return "Enter your business name."
    if len(db.normalize_phone(whatsapp)) < 10:
        return "Enter a valid WhatsApp number, for example 0300 1234567."
    return None


def update_profile(name: str, city: str, whatsapp: str) -> None:
    st.session_state["profile"] = {"name": name.strip(), "city": city, "wa": whatsapp.strip()}
    st.session_state["open_listing"] = None
    st.session_state["edit_listing"] = None


def sign_in(name: str, city: str, whatsapp: str, as_role: str = "Buyer") -> None:
    """Only call where the mode switch is not on screen (landing page or a callback)."""
    update_profile(name, city, whatsapp)
    st.session_state["role"] = as_role


def use_demo(as_role: str) -> None:
    persona = seed.DEMO_SELLER if as_role == "Seller" else seed.DEMO_BUYER
    sign_in(persona["name"], persona["city"], persona["whatsapp"], as_role)


def sign_out() -> None:
    st.session_state["profile"] = None
    st.session_state["open_listing"] = None
    st.session_state["edit_listing"] = None
