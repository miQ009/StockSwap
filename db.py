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
DEAL_STATUSES = ["Open", "Accepted", "Rejected", "Cancelled", "Completed"]

try:
    DEFAULT_COMMISSION_RATE = min(0.08, max(0.03, float(os.environ.get("STOCKSWAP_COMMISSION_RATE", "0.05"))))
except (TypeError, ValueError):
    DEFAULT_COMMISSION_RATE = 0.05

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
    requested_qty   INTEGER NOT NULL DEFAULT 1,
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
        columns = {row["name"] for row in c.execute("PRAGMA table_info(deals)").fetchall()}
        if "requested_qty" not in columns:
            c.execute("ALTER TABLE deals ADD COLUMN requested_qty INTEGER NOT NULL DEFAULT 1")
            c.execute(
                """UPDATE deals
                   SET requested_qty = (
                       SELECT listings.qty FROM listings WHERE listings.id = deals.listing_id
                   )
                   WHERE requested_qty IS NULL OR requested_qty < 1"""
            )
        c.execute("UPDATE deals SET status='Open' WHERE status='Offer Sent'")
        c.execute("UPDATE deals SET status='Accepted' WHERE status='Agreed'")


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
                offered_price=0, swap_item="", note="", requested_qty=None) -> int | None:
    """Create a validated offer, or return None if this buyer already offered on the listing."""
    wa = normalize_phone(buyer_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        listing = c.execute(
            """SELECT id, seller_whatsapp, qty, status, expiry_date
               FROM listings WHERE id=?""",
            (listing_id,),
        ).fetchone()
        if listing is None:
            raise ValueError("Listing not found.")
        if listing["seller_whatsapp"] == wa:
            raise ValueError("You cannot make an offer on your own listing.")
        if listing["status"] != "active":
            raise ValueError("This listing is no longer available.")
        if listing["expiry_date"] <= date.today().isoformat():
            raise ValueError("Expired listings cannot receive offers.")

        try:
            quantity = int(listing["qty"] if requested_qty is None else requested_qty)
        except (TypeError, ValueError):
            raise ValueError("Requested quantity must be a whole number.")
        if quantity <= 0:
            raise ValueError("Requested quantity must be greater than zero.")
        if quantity > int(listing["qty"]):
            raise ValueError("Requested quantity cannot exceed available stock.")

        if offer_type not in {"Cash", "Swap"}:
            raise ValueError("Offer type must be Cash or Swap.")
        try:
            proposed_price = float(offered_price)
        except (TypeError, ValueError):
            raise ValueError("Proposed price must be numeric.")
        if offer_type == "Cash" and proposed_price <= 0:
            raise ValueError("Cash offer price must be greater than zero.")
        if offer_type == "Swap" and not swap_item.strip():
            raise ValueError("Describe the goods you are offering in exchange.")

        dup = c.execute(
            """SELECT id FROM deals
               WHERE listing_id=? AND buyer_whatsapp=? AND status IN ('Open','Accepted')""",
            (listing_id, wa),
        ).fetchone()
        if dup:
            return None
        cur = c.execute(
            """INSERT INTO deals (listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type,
                                  offered_price, swap_item, note, requested_qty)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (listing_id, buyer_name, buyer_city, wa, offer_type, proposed_price,
             swap_item.strip(), note.strip(), quantity),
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


def accept_deal(deal_id: int, seller_whatsapp: str) -> None:
    seller_whatsapp = normalize_phone(seller_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = c.execute(
            """SELECT d.*, l.seller_whatsapp, l.qty AS available_qty
               FROM deals d JOIN listings l ON l.id=d.listing_id
               WHERE d.id=?""",
            (deal_id,),
        ).fetchone()
        if deal is None:
            raise ValueError("Deal not found.")
        if deal["seller_whatsapp"] != seller_whatsapp:
            raise PermissionError("Only the listing seller can accept this offer.")
        if deal["status"] != "Open":
            raise ValueError("Only open offers can be accepted.")
        if int(deal["requested_qty"]) > int(deal["available_qty"]):
            raise ValueError("There is not enough available stock.")

        remaining = int(deal["available_qty"]) - int(deal["requested_qty"])
        c.execute(
            "UPDATE listings SET qty=?, status=? WHERE id=?",
            (remaining, "sold" if remaining == 0 else "active", deal["listing_id"]),
        )
        c.execute(
            "UPDATE deals SET status='Accepted', updated_at=datetime('now') WHERE id=?",
            (deal_id,),
        )


def reject_deal(deal_id: int, seller_whatsapp: str) -> None:
    seller_whatsapp = normalize_phone(seller_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = c.execute(
            """SELECT d.status, l.seller_whatsapp FROM deals d
               JOIN listings l ON l.id=d.listing_id WHERE d.id=?""",
            (deal_id,),
        ).fetchone()
        if deal is None:
            raise ValueError("Deal not found.")
        if deal["seller_whatsapp"] != seller_whatsapp:
            raise PermissionError("Only the listing seller can reject this offer.")
        if deal["status"] != "Open":
            raise ValueError("Only open offers can be rejected.")
        c.execute(
            "UPDATE deals SET status='Rejected', updated_at=datetime('now') WHERE id=?",
            (deal_id,),
        )


def cancel_deal(deal_id: int, buyer_whatsapp: str) -> None:
    buyer_whatsapp = normalize_phone(buyer_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = c.execute(
            "SELECT status, buyer_whatsapp FROM deals WHERE id=?",
            (deal_id,),
        ).fetchone()
        if deal is None:
            raise ValueError("Deal not found.")
        if deal["buyer_whatsapp"] != buyer_whatsapp:
            raise PermissionError("Only the buyer who submitted the offer can cancel it.")
        if deal["status"] != "Open":
            raise ValueError("Only open offers can be cancelled.")
        c.execute(
            "UPDATE deals SET status='Cancelled', updated_at=datetime('now') WHERE id=?",
            (deal_id,),
        )


def complete_deal(deal_id: int, actor_whatsapp: str) -> None:
    actor_whatsapp = normalize_phone(actor_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = c.execute(
            """SELECT d.status, d.buyer_whatsapp, l.seller_whatsapp
               FROM deals d JOIN listings l ON l.id=d.listing_id WHERE d.id=?""",
            (deal_id,),
        ).fetchone()
        if deal is None:
            raise ValueError("Deal not found.")
        if actor_whatsapp not in {deal["buyer_whatsapp"], deal["seller_whatsapp"]}:
            raise PermissionError("Only parties to this deal can complete it.")
        if deal["status"] != "Accepted":
            raise ValueError("Only accepted deals can be completed.")
        c.execute(
            "UPDATE deals SET status='Completed', updated_at=datetime('now') WHERE id=?",
            (deal_id,),
        )


def set_deal_status(deal_id: int, new_status: str) -> None:
    """Backward-compatible shim for existing demo/code callers."""
    with get_conn() as c:
        deal = c.execute(
            """SELECT d.buyer_whatsapp, l.seller_whatsapp FROM deals d
               JOIN listings l ON l.id=d.listing_id WHERE d.id=?""",
            (deal_id,),
        ).fetchone()
    if new_status == "Offer Sent":
        return
    if new_status == "Agreed":
        accept_deal(deal_id, deal["seller_whatsapp"])
        return
    raise ValueError(f"Unsupported legacy status: {new_status}")


def calculate_commission(total_deal_value: float, commission_rate: float = DEFAULT_COMMISSION_RATE) -> dict:
    rate = min(0.08, max(0.03, float(commission_rate)))
    commission = float(total_deal_value) * rate
    return {
        "commission_rate": rate,
        "commission": round(commission, 2),
        "seller_net": round(float(total_deal_value) - commission, 2),
    }


def deal_summary(whatsapp: str, role: str) -> dict:
    deals = get_deals(whatsapp, role)
    completed_cash = [
        deal for deal in deals
        if deal["status"] == "Completed" and deal["offer_type"] == "Cash"
    ]
    total_value = sum(
        int(deal["requested_qty"]) * float(deal["offered_price"])
        for deal in completed_cash
    )
    commission = calculate_commission(total_value)
    return {
        "offers_received": len(deals) if role == "Seller" else None,
        "pending": sum(deal["status"] == "Open" for deal in deals),
        "accepted": sum(deal["status"] == "Accepted" for deal in deals),
        "completed": sum(deal["status"] == "Completed" for deal in deals),
        "total_transaction_value": round(total_value, 2),
        "total_commission": commission["commission"],
    }
