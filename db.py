"""SQLite data layer for SwapNet. No ORM, no extras."""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

# NOTE: On Streamlit Community Cloud this file lives on EPHEMERAL disk.
# It is wiped whenever the app restarts / redeploys / wakes from sleep.
# seed.py re-populates it automatically, so the demo is never empty.
DB_PATH = Path(os.environ.get("SWAPNET_DB", Path(__file__).parent / "data" / "swapnet.db"))

DEFAULT_COUNTRY_CODE = "92"  # Pakistan; change for other markets
CATEGORIES = ["FMCG / Grocery", "Beverages", "Personal Care", "Household", "Pharmacy / OTC", "Other"]
CITIES = ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Faisalabad", "Multan", "Peshawar"]
DEAL_STATUSES = ["Open", "Offer Sent", "Agreed"]

DAYS_LEFT_SQL = "CAST(julianday(l.expiry_date) - julianday(date('now','localtime')) AS INTEGER)"

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_name     TEXT NOT NULL,
    seller_city     TEXT NOT NULL,
    seller_whatsapp TEXT NOT NULL,
    product         TEXT NOT NULL,
    category        TEXT NOT NULL,
    qty             INTEGER NOT NULL,
    expiry_date     TEXT NOT NULL,          -- ISO date; days_left is computed live
    original_price  REAL NOT NULL,
    offer_price     REAL NOT NULL,          -- swap / discount price per unit
    swap_wanted     TEXT DEFAULT '',        -- optional: what seller would take in swap
    status          TEXT NOT NULL DEFAULT 'active',   -- active | sold
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS deals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id      INTEGER NOT NULL REFERENCES listings(id),
    buyer_name      TEXT NOT NULL,
    buyer_city      TEXT NOT NULL,
    buyer_whatsapp  TEXT NOT NULL,
    offer_type      TEXT NOT NULL,          -- Cash | Swap
    offered_price   REAL NOT NULL DEFAULT 0,
    swap_item       TEXT DEFAULT '',
    note            TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Open',     -- Open | Offer Sent | Agreed
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as c:
        c.executescript(SCHEMA)


def reset_all() -> None:
    with get_conn() as c:
        c.executescript("DROP TABLE IF EXISTS deals; DROP TABLE IF EXISTS listings;")
    init_db()


# ---------- WhatsApp helpers (links only; we never read chats) ----------
def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = DEFAULT_COUNTRY_CODE + digits[1:]
    return digits


def wa_link(phone: str, text: str) -> str:
    return f"https://wa.me/{normalize_phone(phone)}?text={quote(text)}"


# ---------- Listings ----------
def add_listing(seller_name, seller_city, seller_whatsapp, product, category, qty,
                days_until_expiry, original_price, offer_price, swap_wanted="") -> int:
    expiry = (date.today() + timedelta(days=int(days_until_expiry))).isoformat()
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO listings (seller_name, seller_city, seller_whatsapp, product, category,
                                     qty, expiry_date, original_price, offer_price, swap_wanted)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (seller_name, seller_city, normalize_phone(seller_whatsapp), product.strip(), category,
             int(qty), expiry, float(original_price), float(offer_price), swap_wanted.strip()),
        )
        return cur.lastrowid


def count_listings() -> int:
    with get_conn() as c:
        return c.execute("SELECT COUNT(*) FROM listings").fetchone()[0]


def get_listings(city=None, min_days=0, category=None, exclude_whatsapp=None) -> list[dict]:
    sql = f"""SELECT l.*, {DAYS_LEFT_SQL} AS days_left FROM listings l
              WHERE l.status='active' AND {DAYS_LEFT_SQL} >= ?"""
    params: list = [max(int(min_days), 0)]
    if city and city != "All":
        sql += " AND l.seller_city = ?"; params.append(city)
    if category and category != "All":
        sql += " AND l.category = ?"; params.append(category)
    if exclude_whatsapp:
        sql += " AND l.seller_whatsapp != ?"; params.append(normalize_phone(exclude_whatsapp))
    sql += " ORDER BY days_left ASC, l.id DESC"
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def get_my_listings(whatsapp: str) -> list[dict]:
    sql = f"""SELECT l.*, {DAYS_LEFT_SQL} AS days_left FROM listings l
              WHERE l.seller_whatsapp = ? ORDER BY l.id DESC"""
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, (normalize_phone(whatsapp),)).fetchall()]


# ---------- Deals ----------
def create_deal(listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type,
                offered_price=0, swap_item="", note="") -> int | None:
    """Returns new deal id, or None if this buyer already has a live deal on the listing."""
    wa = normalize_phone(buyer_whatsapp)
    with get_conn() as c:
        dup = c.execute("SELECT id FROM deals WHERE listing_id=? AND buyer_whatsapp=?",
                        (listing_id, wa)).fetchone()
        if dup:
            return None
        cur = c.execute(
            """INSERT INTO deals (listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type,
                                  offered_price, swap_item, note) VALUES (?,?,?,?,?,?,?,?)""",
            (listing_id, buyer_name, buyer_city, wa, offer_type, float(offered_price),
             swap_item.strip(), note.strip()),
        )
        return cur.lastrowid


def get_deals(whatsapp: str, role: str) -> list[dict]:
    col = "d.buyer_whatsapp" if role == "Buyer" else "l.seller_whatsapp"
    sql = f"""SELECT d.*, l.product, l.qty, l.category, l.seller_name, l.seller_city,
                     l.seller_whatsapp, l.offer_price AS list_price, l.original_price
              FROM deals d JOIN listings l ON l.id = d.listing_id
              WHERE {col} = ? ORDER BY d.id DESC"""
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, (normalize_phone(whatsapp),)).fetchall()]


def set_deal_status(deal_id: int, new_status: str) -> None:
    assert new_status in DEAL_STATUSES
    with get_conn() as c:
        c.execute("UPDATE deals SET status=?, updated_at=datetime('now') WHERE id=?",
                  (new_status, deal_id))
        if new_status == "Agreed":  # take it off the buyer feed
            c.execute("""UPDATE listings SET status='sold'
                         WHERE id=(SELECT listing_id FROM deals WHERE id=?)""", (deal_id,))
