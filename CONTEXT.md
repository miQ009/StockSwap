# CONTEXT.md – StockSwap (Near-Expiry & Dead-Stock Swap Network)

## One-liner
A B2B marketplace where FMCG distributors, kiryana stores and pharmacies post near-expiry / dead stock and other businesses make cash or swap offers before it is written off.

## Hackathon constraints
- 48 hours, **100% free tools**: Python, Streamlit (>= 1.68), SQLite, GitHub, Streamlit Community Cloud.
- No paid APIs required. AI features use whatever key is in secrets (`AI_API_KEY`: Gemini, Claude or OpenAI, detected from the key) and the cheapest model of that provider; with no key, or on any AI error, they fall back to rules. A free Gemini key is enough.
- **No WhatsApp chat access**: we only generate pre-filled `https://wa.me/<number>?text=...` links and copyable text.
- Goal: basic, clean, working demo. No auth, no payments, no over-engineering.

## Scope (MVP)
1. Welcome page: business name, city, WhatsApp number and Buying/Selling mode, or one-click demo accounts.
2. Seller: add listings (optional AI pricing), **edit / restock / remove** listings, see own impact.
3. Buyer: marketplace with search, filters (city, category, shelf life, swaps only) and sort; cash or swap offers.
4. Negotiation: **counter-offers** in both directions, accept / reject / withdraw, **call off** an accepted deal.
5. **Swap matches** from "would swap for" text, in both directions.
6. **Ratings** after completed deals; trust line (★ average, ratings, completed deals) shown next to every business.
7. **Impact**: Rs saved from write-off, units moved, stock at risk in the next 30 days.
8. **Business pages** (`views/business.py`, URL `/business?b=<wa>`): click any business name to see its details, rating, live listings and reviews. Hidden from the menu; also works signed out (shared link → browse → sign in on the page).
9. **Clearance agent** (seller, `views/clearance.py`) and **Buying assistant** (buyer chat, `views/assistant.py`): AI agents that propose actions; the user approves each one. See "AI agents" below.
10. Seed data auto-loaded when the DB is empty.

## Deal flow
| Status | Meaning | Whose move | Set by |
|---|---|---|---|
| Open | Buyer made or revised an offer | Seller | Buyer offers or counters |
| Countered | Seller proposed new terms | Buyer | Seller counters |
| Accepted | Terms agreed, units reserved on the listing | Either side | Seller accepts an Open offer, or buyer accepts a counter |
| Completed | Goods exchanged; both sides can rate | — | Either side marks it completed |
| Rejected | Seller said no | — | Seller |
| Cancelled | Buyer withdrew, or an Accepted deal was called off (units go back on the listing) | — | Buyer, or either side if Accepted |
| Closed | Closed automatically: listing sold out, stock reduced below the requested qty, or listing removed | — | System |

Rules: one live (Open / Countered / Accepted) deal per buyer per listing. Every step is logged in `deal_events`, which the UI shows as the negotiation history.

## Data model (SQLite)
- `listings(id, seller_name, seller_city, seller_whatsapp, product, category, qty, expiry_date, original_price, offer_price, swap_wanted, status[active|sold|removed], created_at)`
  - `qty` is the units still available; accepting a deal subtracts, calling it off adds back.
- `deals(id, listing_id, buyer_name, buyer_city, buyer_whatsapp, offer_type[Cash|Swap], offered_price, swap_item, note, requested_qty, status, status_reason, created_at, updated_at)`
  - `offered_price` / `requested_qty` / `swap_item` hold the **latest** terms.
- `deal_events(id, deal_id, actor[Buyer|Seller|System], action, offered_price, requested_qty, swap_item, note, created_at)`
- `ratings(id, deal_id, rater_whatsapp, ratee_whatsapp, stars 1-5, comment, created_at)`, one per rater per deal.
- `days_left` is computed live from `expiry_date`. The marketplace only shows `days_left >= 1`.
- Identity = normalized WhatsApp number (no passwords: demo only). Numbers starting with `0` get country code `92` (`db.DEFAULT_COUNTRY_CODE`).
- "Saved from write-off" = sum of `requested_qty × original_price` over Completed deals.

## AI agents
- `llm.py` is the only module that talks to AI services. `get_config()` finds the key (`AI_API_KEY`, or `GEMINI_API_KEY` / `GOOGLE_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`, or the old `[anthropic] api_key`) and detects the provider: `sk-ant-` = Claude, `AIza` / `AQ.` = Gemini, `sk-` = OpenAI. Optional backend-only `AI_MODEL` and `AI_BASE_URL` (any OpenAI-compatible service). **Never put a model picker in the UI**; `llm.status()` only says whether AI is on and the provider name.
- Cheap defaults on purpose (free tiers): Gemini `gemini-flash-lite-latest` (on API version `v1beta`, where the `-latest` aliases exist), Claude `claude-haiku-5-5` at effort low, OpenAI the newest `gpt-*-nano` / `-mini`. On Gemini, a busy or out-of-quota model is swapped for another flash-lite on the first request only (tool calls carry signatures tied to the model).
- Agents never change data themselves. Their tools read the database; `propose_*` tools validate each proposal (`agents.validate_seller_action` / `validate_offer`) and return errors so the model can fix them. Approved proposals run through `agents.execute`, which calls the normal `db.py` functions, so every existing rule still applies.
- Each tool returns everything in one call and proposals go in one batch, so a run is about 3 requests. `max_turns=6` caps it.
- `agents.rules_clearance` and a keyword search give the same kind of output without AI; `AIError` (bad key, quota, network) always falls back to them with a notice.
- Tests use fake clients and patch `llm.get_config`, so they never use the real key.
- Gemini needs `google-genai>=3` (1.x breaks tool calls with "Corrupted thought signature").

## Files
- `app.py`: page setup, sidebar and `st.navigation`. `views/*.py`: one module per page.
- `db.py`: all SQL + WhatsApp helpers. `swap_matching.py`: keyword matching. `state.py`: session/profile.
- `ui_components.py`: shared UI helpers and the dark-theme CSS. `seed.py`: demo data (`python seed.py --reset`).
- `llm.py`: provider-neutral AI calls. `agents.py`: the two agents. `ai_recommendations.py`: AI pricing. `views/agent_ui.py`: proposal cards.
- `tests/`: `python -m unittest discover -s tests`.

## ⚠️ Storage caveat (say this in the demo)
Streamlit Community Cloud has an **ephemeral filesystem**. The SQLite file is wiped when the app restarts, redeploys, or wakes from sleep. Data posted during a demo may vanish later. The app checks on every run and reseeds an empty DB, so it is never blank. Sidebar → Admin has a "Reset demo data" button.
**Post-hackathon fix:** swap SQLite for a free hosted DB (Supabase/Neon Postgres or Turso); only `db.py` changes.

## Streamlit gotchas
- Widgets lose their value on `st.switch_page` unless they use `persist_state="session"`. The Buying/Selling switch and the Dark theme toggle use it; keep it on any widget that must survive page changes.
- Link to a business with `ui.business_link(name, wa)` (an `st.page_link` with `?b=`). A link from one business page to another does not update the browser URL, so `business.render` writes `st.query_params["b"]` back every run; without it the next click jumps back to the previous business.
- `app.py` clears `open_listing` / `edit_listing` whenever the page or `?b=` changes, so a popup does not reopen after you follow a link out of it.
- Restart `streamlit run` after editing `views/` or `ui_components.py`: those modules are not reloaded in a running server.

## Demo script (2 min)
1. **Demo seller** (Bilal, Karachi): Overview shows offers waiting and a two-way swap match → Deals → counter Ali's milk offer, accept the tea swap, then call it off (stock returns) → My listings → edit a price.
2. **Switch demo account → Ali** (buyer): Deals → accept the milk counter → Mark completed → rate Bilal → Swap matches → Propose swap with Haji (soft drinks ↔ biscuits) → Marketplace → click **Bilal Wholesale** to open his business page.
3. Overview: "Saved from write-off" has gone up.
4. With a key: Bilal → **Clearance agent** → Review my stock → approve one action. Ali → **Buying assistant** → an example question → Send offer.

## Non-goals / next steps
Auth + OTP, persistent hosted DB, photos/batch numbers, pharmacy regulatory checks (Rx/controlled drugs must be excluded), logistics, notifications, Urdu UI.
