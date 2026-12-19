# StockSwap

A B2B marketplace where distributors, kiryana stores and pharmacies sell or swap **near-expiry and slow-moving stock** before it has to be written off. Sellers post stock, buyers offer cash or a swap, both sides negotiate in the app, and the deal is closed on WhatsApp.

Built with Python, Streamlit and SQLite for a 48-hour hackathon, using free tools only.

## Features

- **Marketplace**: search and filter by city, category and shelf life, and sort by expiry, discount or price. Stock that expires today or earlier is hidden.
- **Offers and counter-offers**: buyers offer cash or goods. Seller and buyer can counter back and forth until one side accepts. The app shows whose move it is and keeps the full negotiation history.
- **Stock reservation**: accepting a deal reserves the units. When a listing sells out or runs low, other offers that can no longer be filled are closed automatically, with the reason shown to the buyer.
- **Calling off a deal**: either side can call off an agreed deal, and the units go back on the listing.
- **Listing management**: sellers can edit price, quantity, expiry and swap terms, mark stock sold out, restock, or remove a listing.
- **Swap matching**: StockSwap matches what you have listed against what other sellers said they'd swap for, and the other way round. Two-way matches come first, and **Propose swap** pre-fills the offer.
- **Ratings**: after a completed deal, buyer and seller rate each other from 1 to 5 stars. Ratings and completed-deal counts appear next to every business.
- **Business pages**: click a business name anywhere (marketplace cards, the listing popup, swap matches, deals, reviews) to open its page: contact details, rating, all its live listings, what it would swap for, and reviews from other businesses. Each page has its own link, `/business?b=<WhatsApp number>`, which a seller can share on WhatsApp. Someone who opens it without signing in can browse, then sign in on the same page to make an offer.
- **Impact**: shows how much stock (shelf value, in Rs) was saved from write-off and how much is at risk in the next 30 days, for the whole marketplace and for each seller.
- **Clearance agent** (sellers): one click reviews all your stock, soonest expiry first. The agent reads your listings, live offers, similar listings' prices and swap matches, then proposes one action per listing: accept, counter or reject an offer, cut a price, or offer a swap. Nothing happens until you press **Approve** on an action; the app checks every proposal against the database first.
- **Buying assistant** (buyers): a chat. Say what you need ("juice in Karachi under Rs 1,000", "biscuits I can swap for my soft drinks"); it searches the marketplace, compares sellers and drafts offers. Each offer is sent only when you press **Send offer**.
- **AI pricing**: suggests a discount and quantity for stock you are about to list.
- **Works with any AI key, or none**: put a Gemini, Claude or OpenAI key in the secrets file and the app detects which one it is. It always uses that provider's cheapest fast model (Gemini flash-lite, Claude Haiku, OpenAI nano/mini), and each agent run takes about 3 requests, so a free Gemini key is enough. There is no model picker in the app. Without a key, or if the AI service is busy or out of quota, every AI feature falls back to simple rules and still works.
- **WhatsApp**: every deal has a pre-filled WhatsApp message. The app only builds `wa.me` links; it never reads chats.

## Run it locally

You need Python 3.10 or newer.

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open the URL Streamlit prints (usually http://localhost:8501). The database is created and filled with demo data on first run.

### Optional: turn on the AI features

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and add **one** key of any kind:

```toml
AI_API_KEY = "AIza..."   # Gemini (free at aistudio.google.com), or "sk-ant-..." (Claude), or "sk-..." (OpenAI)
```

`secrets.toml` is git-ignored: never commit it. The provider is detected from the key. Optional backend-only settings are described in the example file: `AI_MODEL` to force a model, and `AI_BASE_URL` for any OpenAI-compatible service. Without a key, the AI features use built-in rules.

## Demo (2 minutes)

On the welcome page, click **Demo seller** or **Demo buyer**. You can switch accounts any time from the sidebar (**Switch demo account**).

1. **Demo seller (Bilal Wholesale)**: the Overview shows 2 offers waiting and a two-way swap match. Open **Deals**, **counter** Ali's milk offer at Rs 200, and **accept** the tea swap. Then **Call off** the tea deal and watch the 40 units go back on the listing in **My listings**.
2. **Demo buyer (Ali General Store)**: open **Deals** and **accept** the milk counter-offer, then **Mark completed** and **rate** Bilal. Open **Swap matches**: Haji Kiryana wants soft drinks, Ali has them, and Ali wants biscuits. Click **Propose swap**.
3. Still as Ali, open **Marketplace** and click **Bilal Wholesale** on any card: Bilal's page lists all 4 of his listings and his reviews. Click a reviewer's name to open their page.
4. Back on **Overview**, the "Saved from write-off" figure has gone up.
5. With an AI key set: as Bilal, open **Clearance agent** and click **Review my stock**, then approve a proposal. As Ali, open **Buying assistant** and click an example question.

**Reset demo data** (sidebar → Admin) puts everything back.

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests cover the deal workflow, counter-offers, automatic closing of offers, calling off deals, editing and removing listings, ratings, impact numbers, swap matching, business pages, the demo data, the two agents (validation, approval, rules fallback) and the AI layer (key detection and the tool loops, with fake clients). The tests never call a real AI service.

## Project structure

| Path | What it does |
|---|---|
| `app.py` | Entry point: page setup, sidebar, navigation |
| `views/` | One module per page: `landing`, `overview`, `marketplace`, `listings` (My listings and Add listing), `ai_pricing`, `clearance` (clearance agent), `assistant` (buying assistant), `swaps`, `deals`, `business` (business pages); `agent_ui` holds the shared proposal cards |
| `db.py` | All SQL: schema, listings, deals and negotiation, ratings, impact, business profiles, WhatsApp links |
| `swap_matching.py` | Keyword matching for swaps (pure Python, no database) |
| `llm.py` | The only file that talks to AI services: detects the provider from the key, picks the cheap model, runs the tool-calling loop for Gemini, Claude or OpenAI |
| `agents.py` | The two agents: their tools (all reading the database), prompts, validation of every proposal, rule-based fallbacks, and carrying out approved actions with the normal `db.py` functions |
| `ai_recommendations.py` | AI pricing call with a rule-based fallback |
| `state.py` | Who is signed in and in which mode (buying or selling) |
| `ui_components.py` | Shared badges, metrics, formatting, toasts and the optional dark theme |
| `seed.py` | Demo data (`python seed.py --reset` wipes and reseeds) |
| `tests/` | Unit tests (`unittest`) |

## Storage

The app uses SQLite, stored at `data/stockswap.db` (set `STOCKSWAP_DB` to change it). On Streamlit Community Cloud the disk is **temporary**: the database is wiped whenever the app restarts, and the demo data is loaded again automatically. To keep real data, move to a free hosted database such as Supabase or Neon. Only `db.py` would need to change.

## Deploy on Streamlit Community Cloud

1. Push this repo to GitHub.
2. On share.streamlit.io, create an app from the repo with `app.py` as the main file.
3. Optional: paste `AI_API_KEY = "..."` (any Gemini, Claude or OpenAI key) in the app's **Settings → Secrets**.

## Not in this MVP

Real login (OTP), payments, delivery, notifications, photos and batch numbers, and checks that keep prescription or controlled drugs off the marketplace.
