# CONTEXT.md – SwapNet (Near-Expiry & Dead-Stock Swap Network)

## One-liner
A B2B marketplace where FMCG distributors, kiryana stores and pharmacies post near-expiry / dead stock and other businesses make cash or swap offers before it is written off.

## Hackathon constraints
- 48 hours, **100% free tools**: Python, Streamlit, SQLite, GitHub, Streamlit Community Cloud.
- No paid APIs. **No WhatsApp chat access** – we only generate pre-filled `https://wa.me/<number>?text=...` links and copyable text.
- Goal: basic, clean, working demo. No auth, no payments, no over-engineering.

## Scope (MVP)
1. Demo role switch (Seller / Buyer) + name, city, WhatsApp in sidebar (+ one-click demo personas).
2. Seller form: product, category, qty, days until expiry, city, original price, swap/discount price, optional "would swap for".
3. Buyer feed: filters (city, min days until expiry, category) + "Make Offer / Swap" (cash or swap).
4. Deal tracker `Open -> Offer Sent -> Agreed` with WhatsApp link + copyable message.
5. Seed data auto-loaded when DB is empty.

## Deal flow
| Status | Set by | Trigger |
|---|---|---|
| Open | Buyer | Submits "Make Offer / Swap" |
| Offer Sent | Buyer | Clicks "I've sent the offer" after using the WhatsApp link |
| Agreed | Seller | Clicks "Mark Agreed" (listing is then removed from the feed) |

## Data model (SQLite)
- `listings(id, seller_name, seller_city, seller_whatsapp, product, category, qty, expiry_date, original_price, offer_price, swap_wanted, status[active|sold], created_at)`
- `deals(id, listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type[Cash|Swap], offered_price, swap_item, note, status[Open|Offer Sent|Agreed], created_at, updated_at)`
- `days_left` is computed live from `expiry_date`, so it never goes stale.
- Identity = normalized WhatsApp number (no passwords – demo only). Numbers starting with `0` get country code `92` (`db.DEFAULT_COUNTRY_CODE`).

## Files
- `app.py` – Streamlit UI. `db.py` – all SQL + WhatsApp helpers. `seed.py` – demo data (`python seed.py --reset`).

## ⚠️ Storage caveat (say this in the demo)
Streamlit Community Cloud has an **ephemeral filesystem**. The SQLite file is wiped when the app restarts, redeploys, or wakes from sleep. Data posted during a demo may vanish later. `seed.py` runs on every startup when the DB is empty, so the app is never blank. Sidebar has an Admin "Reset demo data" button.
**Post-hackathon fix:** swap SQLite for a free hosted DB (Supabase/Neon Postgres or Turso) – only `db.py` changes.

## Demo script (2 min)
1. Sidebar -> **Demo seller** (Bilal, Karachi): post a stock item -> Deals tab -> "Offer Sent" deal on tea -> **Mark Agreed**.
2. Switch -> **Demo buyer** (Ali, Karachi): filter city=Karachi, min days=7 -> Make Offer -> My Deals -> Open in WhatsApp -> "I've sent the offer".

## Non-goals / next steps
Auth + OTP, persistent hosted DB, photos/batch numbers, pharmacy regulatory checks (Rx/controlled drugs must be excluded), ratings, logistics, notifications.
