"""StockSwap data layer: SQLite schema, queries and WhatsApp helpers.

Everything that touches the database lives in this file, so moving to a
hosted database later (Supabase / Neon / Turso) only changes this module.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import swap_matching

# NOTE: On Streamlit Community Cloud this file lives on EPHEMERAL disk.
# It is wiped whenever the app restarts / redeploys / wakes from sleep.
# seed.py re-populates it automatically, so the demo is never empty.
DB_PATH = Path(
    os.environ.get("STOCKSWAP_DB")
    or os.environ.get("SWAPNET_DB")  # old name, still honoured
    or Path(__file__).parent / "data" / "stockswap.db"
)

DEFAULT_COUNTRY_CODE = "92"  # Pakistan; change for other markets
CATEGORIES = ["FMCG / Grocery", "Beverages", "Personal Care", "Household", "Pharmacy / OTC", "Other"]
CITIES = ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Faisalabad", "Multan", "Peshawar"]

# Deal lifecycle:
#   Open       buyer has made / revised an offer   -> seller's move
#   Countered  seller has sent a counter-offer     -> buyer's move
#   Accepted   terms agreed, stock reserved        -> either side completes or calls it off
#   Completed  goods exchanged                     -> both sides can rate each other
#   Rejected   seller said no
#   Cancelled  buyer withdrew, or an accepted deal was called off (stock returned)
#   Closed     closed automatically (listing sold out, stock reduced, or listing removed)
DEAL_STATUSES = ["Open", "Countered", "Accepted", "Completed", "Rejected", "Cancelled", "Closed"]
LIVE_STATUSES = ("Open", "Countered")
FINISHED_STATUSES = ("Completed", "Rejected", "Cancelled", "Closed")
WAITING_ON = {"Open": "Seller", "Countered": "Buyer"}

try:
    DEFAULT_COMMISSION_RATE = min(0.08, max(0.03, float(os.environ.get("STOCKSWAP_COMMISSION_RATE", "0.05"))))
except (TypeError, ValueError):
    DEFAULT_COMMISSION_RATE = 0.05

DAYS_LEFT_SQL = "CAST(julianday(l.expiry_date) - julianday(date('now','localtime')) AS INTEGER)"
LIVE_SQL = "('Open','Countered')"

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_name     TEXT NOT NULL,
    seller_city     TEXT NOT NULL,
    seller_whatsapp TEXT NOT NULL,
    product         TEXT NOT NULL,
    category        TEXT NOT NULL,
    qty             INTEGER NOT NULL,       -- units still available (accepted deals are subtracted)
    expiry_date     TEXT NOT NULL,          -- ISO date; days_left is computed live
    original_price  REAL NOT NULL,
    offer_price     REAL NOT NULL,          -- swap / discount price per unit
    swap_wanted     TEXT DEFAULT '',        -- optional: what seller would take in swap
    status          TEXT NOT NULL DEFAULT 'active',   -- active | sold | removed
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS deals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id      INTEGER NOT NULL REFERENCES listings(id),
    buyer_name      TEXT NOT NULL,
    buyer_city      TEXT NOT NULL,
    buyer_whatsapp  TEXT NOT NULL,
    offer_type      TEXT NOT NULL,          -- Cash | Swap
    offered_price   REAL NOT NULL DEFAULT 0,   -- latest agreed / proposed price per unit
    swap_item       TEXT DEFAULT '',           -- latest proposed swap goods
    note            TEXT DEFAULT '',           -- buyer's first message
    requested_qty   INTEGER NOT NULL DEFAULT 1,
    status          TEXT NOT NULL DEFAULT 'Open',  -- see DEAL_STATUSES
    status_reason   TEXT DEFAULT '',           -- why it was closed / cancelled
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS deal_events (     -- negotiation history
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_id         INTEGER NOT NULL REFERENCES deals(id),
    actor           TEXT NOT NULL,          -- Buyer | Seller | System
    action          TEXT NOT NULL,          -- Offered | Countered | Accepted | Rejected | Cancelled | Completed | Closed
    offered_price   REAL,
    requested_qty   INTEGER,
    swap_item       TEXT DEFAULT '',
    note            TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ratings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_id         INTEGER NOT NULL REFERENCES deals(id),
    rater_whatsapp  TEXT NOT NULL,
    ratee_whatsapp  TEXT NOT NULL,
    stars           INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    comment         TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (deal_id, rater_whatsapp)
);
CREATE INDEX IF NOT EXISTS idx_deals_listing ON deals(listing_id);
CREATE INDEX IF NOT EXISTS idx_events_deal ON deal_events(deal_id);
CREATE INDEX IF NOT EXISTS idx_ratings_ratee ON ratings(ratee_whatsapp);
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
        if "status_reason" not in columns:
            c.execute("ALTER TABLE deals ADD COLUMN status_reason TEXT DEFAULT ''")
        # Statuses from the very first MVP
        c.execute("UPDATE deals SET status='Open' WHERE status='Offer Sent'")
        c.execute("UPDATE deals SET status='Accepted' WHERE status='Agreed'")


def reset_all() -> None:
    with get_conn() as c:
        c.executescript(
            "DROP TABLE IF EXISTS ratings; DROP TABLE IF EXISTS deal_events;"
            "DROP TABLE IF EXISTS deals; DROP TABLE IF EXISTS listings;"
        )
    init_db()


def _today() -> str:
    return date.today().isoformat()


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
def _validate_listing(product, qty, days_until_expiry, original_price, offer_price, min_qty=1) -> None:
    if not str(product or "").strip():
        raise ValueError("Please enter a product name.")
    if int(qty) < min_qty:
        raise ValueError(f"Quantity must be at least {min_qty}.")
    if int(days_until_expiry) < 1:
        raise ValueError("Expired or zero-day stock cannot be listed.")
    if float(original_price) <= 0 or float(offer_price) <= 0:
        raise ValueError("Prices must be greater than zero.")
    if float(offer_price) > float(original_price):
        raise ValueError("Swap/discount price should not exceed the original price.")


def add_listing(seller_name, seller_city, seller_whatsapp, product, category, qty,
                days_until_expiry, original_price, offer_price, swap_wanted="") -> int:
    _validate_listing(product, qty, days_until_expiry, original_price, offer_price)
    expiry = (date.today() + timedelta(days=int(days_until_expiry))).isoformat()
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO listings (seller_name, seller_city, seller_whatsapp, product, category,
                                     qty, expiry_date, original_price, offer_price, swap_wanted)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (seller_name, seller_city, normalize_phone(seller_whatsapp), product.strip(), category,
             int(qty), expiry, float(original_price), float(offer_price), (swap_wanted or "").strip()),
        )
        return cur.lastrowid


def update_listing(listing_id, seller_whatsapp, *, product, category, qty, days_until_expiry,
                   original_price, offer_price, swap_wanted="", seller_city=None) -> int:
    """Edit a listing. Setting qty to 0 marks it sold; raising it again re-activates it.

    Live offers asking for more than the new quantity are closed.
    Returns the number of offers that were closed.
    """
    _validate_listing(product, qty, days_until_expiry, original_price, offer_price, min_qty=0)
    wa = normalize_phone(seller_whatsapp)
    expiry = (date.today() + timedelta(days=int(days_until_expiry))).isoformat()
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        listing = c.execute("SELECT seller_whatsapp, seller_city, status FROM listings WHERE id=?",
                            (listing_id,)).fetchone()
        if listing is None:
            raise ValueError("Listing not found.")
        if listing["seller_whatsapp"] != wa:
            raise PermissionError("Only the seller can edit this listing.")
        if listing["status"] == "removed":
            raise ValueError("This listing was removed and can no longer be edited.")
        qty = int(qty)
        c.execute(
            """UPDATE listings SET product=?, category=?, qty=?, expiry_date=?, original_price=?,
                                   offer_price=?, swap_wanted=?, seller_city=?, status=?
               WHERE id=?""",
            (product.strip(), category, qty, expiry, float(original_price), float(offer_price),
             (swap_wanted or "").strip(), seller_city or listing["seller_city"],
             "sold" if qty == 0 else "active", listing_id),
        )
        return _close_unfillable(c, listing_id, qty)


def remove_listing(listing_id, seller_whatsapp) -> int:
    """Take a listing off the marketplace. Live offers on it are closed; accepted deals stay.

    Returns the number of offers that were closed.
    """
    wa = normalize_phone(seller_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        listing = c.execute("SELECT seller_whatsapp, status FROM listings WHERE id=?",
                            (listing_id,)).fetchone()
        if listing is None:
            raise ValueError("Listing not found.")
        if listing["seller_whatsapp"] != wa:
            raise PermissionError("Only the seller can remove this listing.")
        if listing["status"] == "removed":
            raise ValueError("This listing is already removed.")
        c.execute("UPDATE listings SET status='removed' WHERE id=?", (listing_id,))
        ids = [r["id"] for r in c.execute(
            f"SELECT id FROM deals WHERE listing_id=? AND status IN {LIVE_SQL}", (listing_id,))]
        return _close_deals(c, ids, "The seller removed this listing.")


def count_listings() -> int:
    with get_conn() as c:
        return c.execute("SELECT COUNT(*) FROM listings").fetchone()[0]


def get_listing(listing_id: int) -> dict | None:
    with get_conn() as c:
        row = c.execute(f"SELECT l.*, {DAYS_LEFT_SQL} AS days_left FROM listings l WHERE l.id=?",
                        (listing_id,)).fetchone()
    return dict(row) if row else None


def get_listings(city=None, min_days=0, category=None, exclude_whatsapp=None, seller_whatsapp=None) -> list[dict]:
    """Active marketplace listings. Stock expiring today or earlier is never shown."""
    sql = f"""SELECT l.*, {DAYS_LEFT_SQL} AS days_left FROM listings l
              WHERE l.status='active' AND l.qty > 0 AND {DAYS_LEFT_SQL} >= ?"""
    params: list = [max(int(min_days), 1)]
    if city and city != "All":
        sql += " AND l.seller_city = ?"; params.append(city)
    if category and category != "All":
        sql += " AND l.category = ?"; params.append(category)
    if exclude_whatsapp:
        sql += " AND l.seller_whatsapp != ?"; params.append(normalize_phone(exclude_whatsapp))
    if seller_whatsapp:
        sql += " AND l.seller_whatsapp = ?"; params.append(normalize_phone(seller_whatsapp))
    sql += " ORDER BY days_left ASC, l.id DESC"
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def get_my_listings(whatsapp: str, include_removed: bool = False) -> list[dict]:
    sql = f"""SELECT l.*, {DAYS_LEFT_SQL} AS days_left,
                     (SELECT COUNT(*) FROM deals d
                      WHERE d.listing_id = l.id AND d.status IN {LIVE_SQL}) AS live_offers
              FROM listings l WHERE l.seller_whatsapp = ?"""
    if not include_removed:
        sql += " AND l.status != 'removed'"
    sql += " ORDER BY l.id DESC"
    with get_conn() as c:
        return [dict(r) for r in c.execute(sql, (normalize_phone(whatsapp),)).fetchall()]


def listing_state(listing: dict) -> str:
    """Display state of a listing: Active | Expired | Sold | Removed."""
    if listing["status"] == "removed":
        return "Removed"
    if listing["status"] == "sold" or int(listing["qty"]) <= 0:
        return "Sold"
    if int(listing["days_left"]) < 1:
        return "Expired"
    return "Active"


# ---------- Deals: internal helpers ----------
def _log(c, deal_id, actor, action, price=None, qty=None, swap_item="", note="") -> None:
    c.execute(
        """INSERT INTO deal_events (deal_id, actor, action, offered_price, requested_qty, swap_item, note)
           VALUES (?,?,?,?,?,?,?)""",
        (deal_id, actor, action, price, qty, swap_item or "", (note or "").strip()),
    )


def _close_deals(c, deal_ids: list[int], reason: str) -> int:
    for deal_id in deal_ids:
        c.execute(
            """UPDATE deals SET status='Closed', status_reason=?, updated_at=datetime('now')
               WHERE id=?""",
            (reason, deal_id),
        )
        _log(c, deal_id, "System", "Closed", note=reason)
    return len(deal_ids)


def _close_unfillable(c, listing_id: int, available: int) -> int:
    """Close live offers on a listing that ask for more units than are left."""
    rows = c.execute(
        f"SELECT id FROM deals WHERE listing_id=? AND status IN {LIVE_SQL} AND requested_qty > ?",
        (listing_id, max(int(available), 0)),
    ).fetchall()
    if available <= 0:
        reason = "The listing sold out."
    else:
        reason = f"Only {available} units are left. Send a new offer for a smaller quantity."
    return _close_deals(c, [r["id"] for r in rows], reason)


def _fetch_deal(c, deal_id):
    deal = c.execute(
        """SELECT d.*, l.seller_whatsapp, l.qty AS available_qty, l.status AS listing_status,
                  l.expiry_date
           FROM deals d JOIN listings l ON l.id = d.listing_id WHERE d.id=?""",
        (deal_id,),
    ).fetchone()
    if deal is None:
        raise ValueError("Deal not found.")
    return deal


def _party(deal, whatsapp: str) -> str | None:
    if whatsapp == deal["seller_whatsapp"]:
        return "Seller"
    if whatsapp == deal["buyer_whatsapp"]:
        return "Buyer"
    return None


def _require_turn(status: str, actor: str) -> None:
    waiting_on = WAITING_ON.get(status)
    if waiting_on is None:
        raise ValueError("This offer is no longer being negotiated.")
    if waiting_on != actor:
        raise ValueError(f"Waiting for the {waiting_on.lower()} to respond.")


# ---------- Deals: actions ----------
def create_deal(listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type,
                offered_price=0, swap_item="", note="", requested_qty=None) -> int | None:
    """Create a validated offer, or return None if this buyer already has a live deal on the listing."""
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
        if listing["expiry_date"] <= _today():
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
        if offer_type == "Swap" and not (swap_item or "").strip():
            raise ValueError("Describe the goods you are offering in exchange.")
        if offer_type == "Swap":
            proposed_price = 0.0

        dup = c.execute(
            """SELECT id FROM deals
               WHERE listing_id=? AND buyer_whatsapp=? AND status IN ('Open','Countered','Accepted')""",
            (listing_id, wa),
        ).fetchone()
        if dup:
            return None
        cur = c.execute(
            """INSERT INTO deals (listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type,
                                  offered_price, swap_item, note, requested_qty)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (listing_id, buyer_name, buyer_city, wa, offer_type, proposed_price,
             (swap_item or "").strip(), (note or "").strip(), quantity),
        )
        _log(c, cur.lastrowid, "Buyer", "Offered", proposed_price, quantity, swap_item, note)
        return cur.lastrowid


def counter_offer(deal_id: int, actor_whatsapp: str, *, offered_price=None, requested_qty=None,
                  swap_item=None, note: str = "") -> None:
    """Propose new terms. Seller counters an Open offer; buyer counters a Countered one."""
    wa = normalize_phone(actor_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = _fetch_deal(c, deal_id)
        actor = _party(deal, wa)
        if actor is None:
            raise PermissionError("Only the buyer or seller on this deal can counter it.")
        _require_turn(deal["status"], actor)
        if deal["listing_status"] != "active":
            raise ValueError("This listing is no longer available.")
        if deal["expiry_date"] <= _today():
            raise ValueError("This listing has expired.")

        try:
            qty = int(deal["requested_qty"] if requested_qty is None else requested_qty)
        except (TypeError, ValueError):
            raise ValueError("Quantity must be a whole number.")
        if qty <= 0 or qty > int(deal["available_qty"]):
            raise ValueError(f"Quantity must be between 1 and {deal['available_qty']}.")

        swap = (deal["swap_item"] if swap_item is None else swap_item or "").strip()
        if deal["offer_type"] == "Cash":
            try:
                price = float(deal["offered_price"] if offered_price is None else offered_price)
            except (TypeError, ValueError):
                raise ValueError("Price must be numeric.")
            if price <= 0:
                raise ValueError("Cash price must be greater than zero.")
        else:
            price = 0.0
            if not swap:
                raise ValueError("Describe the goods for the swap.")

        unchanged = (qty == int(deal["requested_qty"])
                     and abs(price - float(deal["offered_price"])) < 0.005
                     and swap == (deal["swap_item"] or "").strip())
        if unchanged:
            raise ValueError("Change the price, quantity or swap terms to send a counter-offer.")

        c.execute(
            """UPDATE deals SET offered_price=?, requested_qty=?, swap_item=?, status=?,
                                updated_at=datetime('now')
               WHERE id=?""",
            (price, qty, swap, "Countered" if actor == "Seller" else "Open", deal_id),
        )
        _log(c, deal_id, actor, "Countered", price, qty, swap, note)


def accept_deal(deal_id: int, actor_whatsapp: str) -> None:
    """Accept the latest terms and reserve the stock.

    The seller accepts an Open offer; the buyer accepts a seller's counter-offer.
    Other live offers that can no longer be filled are closed automatically.
    """
    wa = normalize_phone(actor_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = _fetch_deal(c, deal_id)
        actor = _party(deal, wa)
        if actor is None:
            raise PermissionError("Only the buyer or seller on this deal can accept it.")
        if deal["status"] not in LIVE_STATUSES:
            raise ValueError("Only open offers or counter-offers can be accepted.")
        _require_turn(deal["status"], actor)
        if deal["listing_status"] != "active" or deal["expiry_date"] <= _today():
            raise ValueError("This listing is no longer available.")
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
        _log(c, deal_id, actor, "Accepted", deal["offered_price"], deal["requested_qty"], deal["swap_item"])
        _close_unfillable(c, deal["listing_id"], remaining)


def reject_deal(deal_id: int, seller_whatsapp: str, note: str = "") -> None:
    wa = normalize_phone(seller_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = _fetch_deal(c, deal_id)
        if deal["seller_whatsapp"] != wa:
            raise PermissionError("Only the listing seller can reject this offer.")
        if deal["status"] not in LIVE_STATUSES:
            raise ValueError("Only open offers or counter-offers can be rejected.")
        c.execute(
            """UPDATE deals SET status='Rejected', status_reason=?, updated_at=datetime('now')
               WHERE id=?""",
            ((note or "").strip() or "The seller declined this offer.", deal_id),
        )
        _log(c, deal_id, "Seller", "Rejected", note=note)


def cancel_deal(deal_id: int, actor_whatsapp: str, note: str = "") -> None:
    """Buyer withdraws a live offer, or either side calls off an accepted deal.

    Calling off an accepted deal puts the reserved units back on the listing.
    """
    wa = normalize_phone(actor_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = _fetch_deal(c, deal_id)
        actor = _party(deal, wa)
        if deal["status"] in LIVE_STATUSES:
            if actor != "Buyer":
                raise PermissionError("Only the buyer who submitted the offer can cancel it.")
            reason = (note or "").strip() or "The buyer withdrew the offer."
        elif deal["status"] == "Accepted":
            if actor is None:
                raise PermissionError("Only the buyer or seller can call off this deal.")
            qty = int(deal["requested_qty"])
            listing_status = "active" if deal["listing_status"] == "sold" else deal["listing_status"]
            c.execute(
                "UPDATE listings SET qty = qty + ?, status=? WHERE id=?",
                (qty, listing_status, deal["listing_id"]),
            )
            reason = f"Called off by the {actor.lower()} after acceptance. {qty} units went back to the listing."
            if (note or "").strip():
                reason += f" Reason: {note.strip()}"
        else:
            raise ValueError("Only open offers or accepted deals can be cancelled.")
        c.execute(
            """UPDATE deals SET status='Cancelled', status_reason=?, updated_at=datetime('now')
               WHERE id=?""",
            (reason, deal_id),
        )
        _log(c, deal_id, actor, "Cancelled", note=note)


def complete_deal(deal_id: int, actor_whatsapp: str) -> None:
    wa = normalize_phone(actor_whatsapp)
    with get_conn() as c:
        c.execute("BEGIN IMMEDIATE")
        deal = _fetch_deal(c, deal_id)
        actor = _party(deal, wa)
        if actor is None:
            raise PermissionError("Only parties to this deal can complete it.")
        if deal["status"] != "Accepted":
            raise ValueError("Only accepted deals can be completed.")
        c.execute(
            "UPDATE deals SET status='Completed', updated_at=datetime('now') WHERE id=?",
            (deal_id,),
        )
        _log(c, deal_id, actor, "Completed")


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


# ---------- Deals: queries ----------
def get_deals(whatsapp: str, role: str) -> list[dict]:
    """Deals where this number is the buyer (role='Buyer') or the listing seller (role='Seller')."""
    col = "d.buyer_whatsapp" if role == "Buyer" else "l.seller_whatsapp"
    sql = f"""SELECT d.*, l.product, l.qty, l.category, l.seller_name, l.seller_city,
                     l.seller_whatsapp, l.offer_price AS list_price, l.original_price,
                     l.status AS listing_status, l.swap_wanted, {DAYS_LEFT_SQL} AS days_left
              FROM deals d JOIN listings l ON l.id = d.listing_id
              WHERE {col} = ? ORDER BY d.updated_at DESC, d.id DESC"""
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(sql, (normalize_phone(whatsapp),)).fetchall()]
    for row in rows:
        row["waiting_on"] = WAITING_ON.get(row["status"])
    return rows


def listings_with_my_offer(buyer_whatsapp: str) -> set[int]:
    """Listing ids where this buyer already has a live or accepted deal."""
    with get_conn() as c:
        rows = c.execute(
            "SELECT listing_id FROM deals WHERE buyer_whatsapp=? AND status IN ('Open','Countered','Accepted')",
            (normalize_phone(buyer_whatsapp),),
        ).fetchall()
    return {r["listing_id"] for r in rows}


def get_deal_events(deal_ids: list[int]) -> dict[int, list[dict]]:
    if not deal_ids:
        return {}
    marks = ",".join("?" * len(deal_ids))
    with get_conn() as c:
        rows = c.execute(
            f"SELECT * FROM deal_events WHERE deal_id IN ({marks}) ORDER BY id",
            list(deal_ids),
        ).fetchall()
    events: dict[int, list[dict]] = {}
    for row in rows:
        events.setdefault(row["deal_id"], []).append(dict(row))
    return events


def action_counts(whatsapp: str) -> dict:
    """How many deals are waiting on this person, as seller and as buyer."""
    wa = normalize_phone(whatsapp)
    with get_conn() as c:
        seller = c.execute(
            """SELECT SUM(d.status='Open') AS reply, SUM(d.status='Accepted') AS complete
               FROM deals d JOIN listings l ON l.id=d.listing_id WHERE l.seller_whatsapp=?""",
            (wa,),
        ).fetchone()
        buyer = c.execute(
            """SELECT SUM(status='Countered') AS reply, SUM(status='Accepted') AS complete
               FROM deals WHERE buyer_whatsapp=?""",
            (wa,),
        ).fetchone()
    result = {
        "seller_reply": seller["reply"] or 0, "seller_complete": seller["complete"] or 0,
        "buyer_reply": buyer["reply"] or 0, "buyer_complete": buyer["complete"] or 0,
    }
    result["total"] = sum(result.values())
    return result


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
        "pending": sum(deal["status"] in LIVE_STATUSES for deal in deals),
        "accepted": sum(deal["status"] == "Accepted" for deal in deals),
        "completed": sum(deal["status"] == "Completed" for deal in deals),
        "total_transaction_value": round(total_value, 2),
        "total_commission": commission["commission"],
    }


# ---------- Impact ----------
def impact_summary(seller_whatsapp: str | None = None) -> dict:
    """Stock saved from write-off through completed deals (marketplace-wide or for one seller).

    value_saved is the original (shelf) value of units that changed hands instead of expiring.
    """
    deal_sql = """SELECT d.offer_type, d.requested_qty, d.offered_price, l.original_price
                  FROM deals d JOIN listings l ON l.id=d.listing_id WHERE d.status='Completed'"""
    risk_sql = f"""SELECT COALESCE(SUM(l.qty * l.original_price), 0) AS value, COUNT(*) AS n
                   FROM listings l
                   WHERE l.status='active' AND l.qty > 0 AND {DAYS_LEFT_SQL} BETWEEN 1 AND 30"""
    params: tuple = ()
    if seller_whatsapp:
        deal_sql += " AND l.seller_whatsapp=?"
        risk_sql += " AND l.seller_whatsapp=?"
        params = (normalize_phone(seller_whatsapp),)
    with get_conn() as c:
        deals = c.execute(deal_sql, params).fetchall()
        risk = c.execute(risk_sql, params).fetchone()
    cash = [d for d in deals if d["offer_type"] == "Cash"]
    return {
        "value_saved": round(sum(d["requested_qty"] * d["original_price"] for d in deals), 2),
        "units_saved": sum(d["requested_qty"] for d in deals),
        "deals_completed": len(deals),
        "swaps_completed": len(deals) - len(cash),
        "cash_recovered": round(sum(d["requested_qty"] * d["offered_price"] for d in cash), 2),
        "value_at_risk": round(risk["value"], 2),
        "listings_at_risk": risk["n"],
    }


# ---------- Ratings / trust ----------
def rate_deal(deal_id: int, rater_whatsapp: str, stars: int, comment: str = "") -> None:
    wa = normalize_phone(rater_whatsapp)
    stars = int(stars)
    if not 1 <= stars <= 5:
        raise ValueError("Rating must be between 1 and 5 stars.")
    with get_conn() as c:
        deal = _fetch_deal(c, deal_id)
        actor = _party(deal, wa)
        if actor is None:
            raise PermissionError("Only the buyer or seller on this deal can rate it.")
        if deal["status"] != "Completed":
            raise ValueError("You can rate a deal only after it is completed.")
        ratee = deal["buyer_whatsapp"] if actor == "Seller" else deal["seller_whatsapp"]
        try:
            c.execute(
                """INSERT INTO ratings (deal_id, rater_whatsapp, ratee_whatsapp, stars, comment)
                   VALUES (?,?,?,?,?)""",
                (deal_id, wa, ratee, stars, (comment or "").strip()),
            )
        except sqlite3.IntegrityError:
            raise ValueError("You have already rated this deal.")


def get_my_ratings(whatsapp: str) -> dict[int, int]:
    """deal_id -> stars, for ratings this person has given."""
    with get_conn() as c:
        rows = c.execute("SELECT deal_id, stars FROM ratings WHERE rater_whatsapp=?",
                         (normalize_phone(whatsapp),)).fetchall()
    return {r["deal_id"]: r["stars"] for r in rows}


def get_reputation() -> dict[str, dict]:
    """whatsapp -> {avg, ratings, completed} for everyone with ratings or completed deals."""
    with get_conn() as c:
        ratings = c.execute(
            "SELECT ratee_whatsapp AS wa, AVG(stars) AS avg, COUNT(*) AS n FROM ratings GROUP BY ratee_whatsapp"
        ).fetchall()
        completed = c.execute(
            """SELECT wa, COUNT(*) AS n FROM (
                   SELECT d.buyer_whatsapp AS wa FROM deals d WHERE d.status='Completed'
                   UNION ALL
                   SELECT l.seller_whatsapp FROM deals d JOIN listings l ON l.id=d.listing_id
                   WHERE d.status='Completed'
               ) GROUP BY wa"""
        ).fetchall()
    rep: dict[str, dict] = {}
    for r in ratings:
        rep.setdefault(r["wa"], {"avg": None, "ratings": 0, "completed": 0}).update(
            avg=round(r["avg"], 1), ratings=r["n"])
    for r in completed:
        rep.setdefault(r["wa"], {"avg": None, "ratings": 0, "completed": 0})["completed"] = r["n"]
    return rep


# ---------- Business profiles ----------
def get_business(whatsapp: str) -> dict | None:
    """Name, city and first-seen date for a WhatsApp number, from its listings or its offers."""
    wa = normalize_phone(whatsapp)
    with get_conn() as c:
        row = c.execute(
            "SELECT seller_name AS name, seller_city AS city FROM listings WHERE seller_whatsapp=? ORDER BY id DESC LIMIT 1",
            (wa,),
        ).fetchone() or c.execute(
            "SELECT buyer_name AS name, buyer_city AS city FROM deals WHERE buyer_whatsapp=? ORDER BY id DESC LIMIT 1",
            (wa,),
        ).fetchone()
        if row is None:
            return None
        since = c.execute(
            """SELECT MIN(created_at) FROM (
                   SELECT created_at FROM listings WHERE seller_whatsapp=?
                   UNION ALL SELECT created_at FROM deals WHERE buyer_whatsapp=?)""",
            (wa, wa),
        ).fetchone()[0]
    return {"wa": wa, "name": row["name"], "city": row["city"], "since": since}


def get_reviews(whatsapp: str) -> list[dict]:
    """Ratings this business received, newest first, with who left them and for which product."""
    with get_conn() as c:
        rows = c.execute(
            """SELECT r.stars, r.comment, r.created_at, r.rater_whatsapp, l.product,
                      CASE WHEN r.rater_whatsapp = d.buyer_whatsapp THEN d.buyer_name ELSE l.seller_name END AS rater_name,
                      CASE WHEN r.rater_whatsapp = d.buyer_whatsapp THEN 'Buyer' ELSE 'Seller' END AS rater_role
               FROM ratings r
               JOIN deals d ON d.id = r.deal_id
               JOIN listings l ON l.id = d.listing_id
               WHERE r.ratee_whatsapp=? ORDER BY r.id DESC""",
            (normalize_phone(whatsapp),),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- Swap matching ----------
def find_swap_matches(whatsapp: str) -> list[dict]:
    """Other sellers' listings that want what I have listed, or that I said I would swap for."""
    wa = normalize_phone(whatsapp)
    mine = [l for l in get_my_listings(wa) if listing_state(l) == "Active"]
    if not mine:
        return []
    return swap_matching.find_matches(mine, get_listings(exclude_whatsapp=wa))
