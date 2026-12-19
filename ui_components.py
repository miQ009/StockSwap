"""Shared UI building blocks for StockSwap pages (native Streamlit only)."""
from __future__ import annotations

import textwrap
from datetime import datetime, timezone

import streamlit as st

import state


def rs(x: float) -> str:
    return f"Rs {float(x):,.0f}"


def rs_short(x: float) -> str:
    """Compact money for narrow spots: Rs 52K, Rs 1.2M."""
    x = float(x)
    if x >= 1_000_000:
        return f"Rs {x / 1_000_000:.1f}M"
    if x >= 10_000:
        return f"Rs {x / 1000:.0f}K"
    return rs(x)


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {many or word + 's'}"


def page_header(title: str, caption: str | None = None) -> None:
    st.title(title)
    if caption:
        st.caption(caption)


def section(title: str, caption: str | None = None) -> None:
    st.subheader(title)
    if caption:
        st.caption(caption)


def metrics(columns: list[tuple]) -> None:
    """Row of bordered metrics. Each item is (label, value) or (label, value, help)."""
    if not columns:
        return
    cells = st.columns(len(columns))
    for cell, (label, value, *rest) in zip(cells, columns):
        cell.metric(label, value, help=rest[0] if rest else None, border=True)


STATUS_STYLE = {
    # deals
    "Open": ("blue", ":material/schedule:"),
    "Countered": ("orange", ":material/swap_vert:"),
    "Accepted": ("green", ":material/handshake:"),
    "Completed": ("violet", ":material/task_alt:"),
    "Rejected": ("red", ":material/block:"),
    "Cancelled": ("gray", ":material/cancel:"),
    "Closed": ("gray", ":material/lock:"),
    # listings
    "Active": ("green", ":material/storefront:"),
    "Sold": ("violet", ":material/sell:"),
    "Expired": ("red", ":material/event_busy:"),
    "Removed": ("gray", ":material/delete:"),
}


def status_badge(status: str) -> None:
    color, icon = STATUS_STYLE.get(status, ("gray", None))
    st.badge(status, color=color, icon=icon)


def urgency_badge(days_left: int) -> None:
    days = int(days_left)
    label = "Expires today" if days <= 0 else ("1 day left" if days == 1 else f"{days} days left")
    color = "red" if days <= 7 else "orange" if days <= 30 else "green"
    st.badge(label, color=color, icon=":material/timer:")


def discount_pct(listing: dict) -> int:
    original = float(listing["original_price"] or 0)
    return round(100 * (1 - float(listing["offer_price"]) / original)) if original else 0


def rating_text(rep: dict | None) -> str:
    """'★ 4.8 (12 ratings) · 15 deals' or 'New on StockSwap'."""
    if not rep or (not rep.get("ratings") and not rep.get("completed")):
        return "New on StockSwap"
    parts = []
    if rep.get("ratings"):
        parts.append(f"★ {rep['avg']:.1f} ({plural(rep['ratings'], 'rating')})")
    if rep.get("completed"):
        parts.append(f"{plural(rep['completed'], 'deal')} completed")
    return " · ".join(parts)


def phone_display(wa: str) -> str:
    """'923111234567' -> '0311-1234567' (other formats are shown as given)."""
    if wa and wa.startswith("92") and len(wa) == 12:
        return f"0{wa[2:5]}-{wa[5:]}"
    return f"+{wa}" if wa else ""


def business_link(name: str, whatsapp: str, *, icon: str = ":material/storefront:") -> None:
    """A business name that opens its profile page (all its listings and reviews)."""
    page = state.PAGES.get("business")
    # No link to the page we are already on: it would only re-open any popup.
    if page is None or st.session_state.get("current_page") == f"business?{whatsapp}":
        st.markdown(f"**{name}**")
        return
    safe = "".join("\\" + ch if ch in "\\`*_[]" else ch for ch in name)
    st.page_link(page, label=f":violet[{safe}]", icon=icon, query_params={"b": whatsapp},
                 help=f"See all listings and reviews from {name}")


def fmt_date(iso: str) -> str:
    """'2027-01-28' -> '28 Jan 2027'."""
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso
    return f"{d.day} {d:%b %Y}"


def time_ago(timestamp: str) -> str:
    """SQLite datetime('now') strings are UTC."""
    try:
        then = datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return ""
    seconds = (datetime.now(timezone.utc) - then).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return plural(int(seconds // 86400), "day") + " ago"


# ---------- one-off messages that survive a rerun ----------
FLASH_ICONS = {
    "success": ":material/check_circle:",
    "error": ":material/error:",
    "warning": ":material/warning:",
    "info": ":material/info:",
}


def flash(message: str, kind: str = "success") -> None:
    st.session_state.setdefault("flash", []).append((kind, message))


def show_flash() -> None:
    for kind, message in st.session_state.pop("flash", []):
        st.toast(message, icon=FLASH_ICONS.get(kind))


# ---------- optional dark theme ----------
DARK_CSS = textwrap.dedent(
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
    .stApp [data-testid="stPopoverButton"],
    [role="dialog"] [data-testid="stPopoverButton"] {
        background-color: #374151 !important;
        border-color: #4b5563 !important;
        color: #f3f4f6 !important;
    }
    .stApp [data-testid="stPopoverButton"] *,
    [role="dialog"] [data-testid="stPopoverButton"] * {
        color: #f3f4f6 !important;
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
    [data-testid="stBottom"],
    [data-testid="stBottomBlockContainer"] {
        background-color: #111827 !important;
    }
    [data-testid="stBottomBlockContainer"] [data-testid="stChatInput"] {
        background-color: #1f2937 !important;
    }
    [data-testid="stBottomBlockContainer"] [data-testid="stChatInputTextArea"] {
        background-color: #172033 !important;
        color: #f3f4f6 !important;
    }
    .stApp [data-testid="stExpander"] summary,
    [role="dialog"] [data-testid="stExpander"] summary {
        background-color: #1f2937 !important;
        color: #f3f4f6 !important;
    }
    .stApp [data-testid="stExpander"] summary *,
    [role="dialog"] [data-testid="stExpander"] summary * {
        color: #f3f4f6 !important;
    }
    .stApp [data-testid="stCode"],
    .stApp [data-testid="stCode"] pre,
    .stApp [data-testid="stCode"] code,
    [role="dialog"] [data-testid="stCode"],
    [role="dialog"] [data-testid="stCode"] pre,
    [role="dialog"] [data-testid="stCode"] code {
        background-color: #172033 !important;
        color: #f3f4f6 !important;
    }
    .stApp iframe[title="st.dataframe"] {
        filter: invert(0.88) hue-rotate(180deg);
    }
    header[data-testid="stHeader"] {
        background-color: #111827 !important;
    }
    /* pills, segmented controls */
    .stApp [data-testid="stButtonGroup"] button,
    [role="dialog"] [data-testid="stButtonGroup"] button {
        background-color: #1f2937 !important;
        border-color: #4b5563 !important;
    }
    .stApp [data-testid="stButtonGroup"] button[aria-checked="true"],
    [role="dialog"] [data-testid="stButtonGroup"] button[aria-checked="true"] {
        background-color: rgba(167, 139, 250, 0.25) !important;
        border-color: #a78bfa !important;
    }
    .stApp [data-testid="stButtonGroup"] button *,
    [role="dialog"] [data-testid="stButtonGroup"] button * {
        color: #f3f4f6 !important;
    }
    /* info / warning / error boxes */
    .stApp [data-testid="stAlertContainer"],
    [role="dialog"] [data-testid="stAlertContainer"] {
        background-color: rgba(96, 165, 250, 0.16) !important;
    }
    /* badges and :gray[] text are drawn for a light background: flip their lightness, keep the hue */
    .stApp .stMarkdownBadge,
    [role="dialog"] .stMarkdownBadge,
    .stApp .stMarkdownColoredText,
    [role="dialog"] .stMarkdownColoredText {
        filter: invert(1) hue-rotate(180deg);
    }
    /* popovers and toasts render outside the app container */
    [data-testid="stPopoverBody"],
    [data-testid="stToast"] {
        background-color: #1f2937 !important;
        color: #f3f4f6 !important;
    }
    [data-testid="stPopoverBody"] p,
    [data-testid="stPopoverBody"] label,
    [data-testid="stToast"] p {
        color: #f3f4f6 !important;
    }
    /* link buttons (WhatsApp) and buttons inside popovers */
    .stApp a[data-testid^="stBaseLinkButton-"],
    [data-testid="stPopoverBody"] button[data-testid^="stBaseButton-"] {
        background-color: #374151 !important;
        border-color: #4b5563 !important;
    }
    .stApp a[data-testid^="stBaseLinkButton-"] *,
    [data-testid="stPopoverBody"] button[data-testid^="stBaseButton-"] * {
        color: #f3f4f6 !important;
    }
    [data-testid="stPopoverBody"] button[data-testid="stBaseButton-primary"],
    [data-testid="stPopoverBody"] button[data-testid="stBaseButton-primaryFormSubmit"] {
        background-color: #7c3aed !important;
        border-color: #7c3aed !important;
    }
    /* page links (business names, "Open") and link-style buttons */
    .stApp [data-testid="stPageLink"] [data-testid="stIconMaterial"],
    [role="dialog"] [data-testid="stPageLink"] [data-testid="stIconMaterial"] {
        color: #c4b5fd !important;
    }
    .stApp button[data-testid="stBaseButton-tertiary"] {
        background-color: transparent !important;
        border-color: transparent !important;
    }
    .stApp button[data-testid="stBaseButton-tertiary"] * {
        color: #c4b5fd !important;
    }
    </style>
    """
)


def apply_dark_theme() -> None:
    st.markdown(DARK_CSS, unsafe_allow_html=True)
