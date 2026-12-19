"""StockSwap's two AI agents.

* Clearance agent (sellers): reviews the seller's stock, soonest expiry first, and proposes one
  action per listing: accept, counter or reject an offer, cut the price, or offer a swap.
* Buying assistant (buyers): searches the marketplace for what the buyer asks for and drafts offers.

The agents only look things up and propose. Every proposal is checked against the database here
(ids, ownership, whose move it is, quantities), described from database facts rather than the
model's own words, and carried out by the normal db functions only when the user clicks Approve.

To keep AI usage low (free tiers), the clearance agent gets all of its data in one lookup and
sends all proposals in one batch: a run is usually three AI requests. Without an AI key, or when
the AI service fails, simple rules produce proposals in the same format.
"""
from __future__ import annotations

import statistics
from typing import Callable

import db
import llm
import swap_matching as sm

StepFn = Callable[[str], None] | None


# ---------- small helpers ----------
def rs(x: float) -> str:
    return f"Rs {float(x):,.0f}"


def nice_price(x: float) -> float:
    """Round to a price a shopkeeper would quote: whole rupees, or multiples of 5 from Rs 100."""
    x = float(x)
    return float(round(x)) if x < 100 else float(round(x / 5) * 5)


def discount_pct(listing: dict) -> int:
    original = float(listing["original_price"] or 0)
    return round(100 * (1 - float(listing["offer_price"]) / original)) if original else 0


def rating_short(rep: dict | None) -> str:
    if not rep or not rep.get("ratings"):
        return "new, no ratings yet"
    return f"{rep['avg']:.1f} of 5 from {rep['ratings']} rating(s), {rep.get('completed', 0)} deal(s) completed"


def _int(value, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number.") from None


def _money(value, field: str) -> float:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a number in rupees.") from None
    if amount <= 0:
        raise ValueError(f"{field} must be more than zero.")
    return nice_price(amount)


def _proposal(pid: str, kind: str, title: str, detail: str, reason: str, params: dict) -> dict:
    return {"id": pid, "kind": kind, "title": title, "detail": detail, "reason": reason.strip()[:300],
            "params": params, "status": "pending", "result": ""}


class Plan:
    """Collects validated proposals from an agent's batch tool calls."""

    def __init__(self, user: dict, validate: Callable[[dict, dict], dict]):
        self.user = user
        self.validate = validate
        self.items: dict[str, dict] = {}

    def add(self, actions: list) -> dict:
        drafted, rejected = [], []
        for i, action in enumerate(actions or []):
            try:
                proposal = self.validate(action or {}, self.user)
            except KeyError as exc:
                rejected.append({"item": i, "error": f"Missing field {exc}."})
            except (ValueError, PermissionError) as exc:
                rejected.append({"item": i, "error": str(exc)})
            else:
                self.items[proposal["id"]] = proposal  # a later fix replaces the earlier draft
                drafted.append(proposal["title"])
        return {"drafted": drafted, "rejected": rejected,
                "note": "Nothing has changed yet: the user approves each drafted item."}

    @property
    def proposals(self) -> list[dict]:
        return list(self.items.values())


# ---------- market search (both agents) ----------
def listing_summary(listing: dict, rep: dict, offered: set[int]) -> dict:
    return {
        "listing_id": listing["id"],
        "product": listing["product"],
        "category": listing["category"],
        "business": listing["seller_name"],
        "city": listing["seller_city"],
        "seller_rating": rating_short(rep.get(listing["seller_whatsapp"])),
        "units": listing["qty"],
        "asking_price": listing["offer_price"],
        "shelf_price": listing["original_price"],
        "discount_pct": discount_pct(listing),
        "days_left": listing["days_left"],
        "open_to_swaps_for": listing["swap_wanted"] or None,
        "you_already_offered": listing["id"] in offered,
    }


def search_market(user: dict, query: str = "", city: str | None = None, category: str | None = None,
                  max_price: float | None = None, min_days_left: int | None = None,
                  swaps_only: bool = False, limit: int = 8) -> list[dict]:
    """Other businesses' active listings that match the words in query, best matches first."""
    if city and city not in db.CITIES:
        raise ValueError(f"city must be one of {', '.join(db.CITIES)}.")
    if category and category not in db.CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(db.CATEGORIES)}.")
    items = db.get_listings(city=city, min_days=int(min_days_left or 0), category=category,
                            exclude_whatsapp=user["wa"])
    words = sm.keywords(query)
    scored = []
    for listing in items:
        if max_price and float(listing["offer_price"]) > float(max_price):
            continue
        if swaps_only and not listing["swap_wanted"]:
            continue
        score = len(words & sm.keywords(f"{listing['product']} {listing['category']} {listing['seller_name']}"))
        if words and not score:
            continue
        scored.append((score, listing))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["days_left"]))
    rep = db.get_reputation()
    offered = db.listings_with_my_offer(user["wa"])
    return [listing_summary(l, rep, offered) for _, l in scored[:limit]]


SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Product words; a listing matches if it has ANY of them, so "
                  "put alternatives in one search, e.g. 'juice soft drink cola'. Empty for everything."},
        "city": {"type": "string", "enum": db.CITIES},
        "category": {"type": "string", "enum": db.CATEGORIES},
        "max_price": {"type": "number", "description": "Highest asking price per unit in Rs."},
        "min_days_left": {"type": "integer", "description": "Only stock with at least this many days to expiry."},
        "swaps_only": {"type": "boolean", "description": "Only sellers open to swaps."},
    },
}


def _search_tool(user: dict) -> llm.Tool:
    def run(args: dict) -> dict:
        results = search_market(user, args.get("query") or "", args.get("city"), args.get("category"),
                                args.get("max_price"), args.get("min_days_left"), bool(args.get("swaps_only")))
        return {"results": results, "count": len(results)}

    return llm.Tool(
        "search_listings",
        "Search other businesses' active listings on StockSwap. Returns up to 8 matches with prices in Rs.",
        SEARCH_SCHEMA, run,
        label=lambda a: f"Searching the marketplace for “{a.get('query') or 'everything'}”"
        + (f" in {a['city']}" if a.get("city") else ""),
    )


# ---------- clearance agent (seller) ----------
def seller_snapshot(user: dict) -> list[dict]:
    """Everything the clearance agent needs in one lookup, soonest expiry first."""
    wa = user["wa"]
    listings = sorted((l for l in db.get_my_listings(wa) if db.listing_state(l) == "Active"),
                      key=lambda l: l["days_left"])
    deals = [d for d in db.get_deals(wa, "Seller") if d["status"] in db.LIVE_STATUSES]
    rep = db.get_reputation()
    market = db.get_listings(exclude_whatsapp=wa)
    matches = db.find_swap_matches(wa)
    snapshot = []
    for listing in listings:
        offers = [{
            "deal_id": d["id"],
            "buyer": d["buyer_name"],
            "buyer_city": d["buyer_city"],
            "buyer_rating": rating_short(rep.get(d["buyer_whatsapp"])),
            "type": d["offer_type"],
            "units": d["requested_qty"],
            "price_per_unit": d["offered_price"] if d["offer_type"] == "Cash" else None,
            "swap_goods": d["swap_item"] if d["offer_type"] == "Swap" else None,
            "status": d["status"],
            "your_move": d["waiting_on"] == "Seller",
            "buyer_note": d["note"] or None,
        } for d in deals if d["listing_id"] == listing["id"]]
        same_category = [o for o in market if o["category"] == listing["category"]]
        mine_words = sm.keywords(listing["product"])
        similar = [o for o in same_category if sm.keywords(o["product"]) & mine_words]
        partners = []
        for m in matches:
            they_want = any(l["id"] == listing["id"] for l in m["they_want"])
            i_want = any(l["id"] == listing["id"] for l in m["i_want_for"])
            if they_want or i_want:
                theirs = m["listing"]
                partners.append({
                    "their_listing_id": theirs["id"], "business": theirs["seller_name"],
                    "product": theirs["product"], "units": theirs["qty"], "days_left": theirs["days_left"],
                    "they_want_this_listing": they_want, "you_would_swap_this_for_theirs": i_want,
                })
        snapshot.append({
            "listing_id": listing["id"],
            "product": listing["product"],
            "category": listing["category"],
            "units": listing["qty"],
            "days_left": listing["days_left"],
            "asking_price": listing["offer_price"],
            "shelf_price": listing["original_price"],
            "discount_pct": discount_pct(listing),
            "would_swap_for": listing["swap_wanted"] or None,
            "live_offers": offers,
            "market": {
                "similar_products": [{"product": o["product"], "business": o["seller_name"],
                                      "asking_price": o["offer_price"], "discount_pct": discount_pct(o),
                                      "days_left": o["days_left"]} for o in similar[:3]],
                "listings_in_category": len(same_category),
                "median_discount_in_category_pct": (statistics.median(discount_pct(o) for o in same_category)
                                                    if same_category else None),
            },
            "swap_partners": partners[:3],
        })
    return snapshot


def _seller_deal(user: dict, deal_id: int) -> dict:
    for deal in db.get_deals(user["wa"], "Seller"):
        if deal["id"] == deal_id:
            return deal
    raise ValueError(f"Deal {deal_id} is not an offer on your stock.")


def _own_active_listing(user: dict, listing_id: int) -> dict:
    listing = db.get_listing(listing_id)
    if listing is None or listing["seller_whatsapp"] != user["wa"]:
        raise ValueError(f"Listing {listing_id} is not one of your listings.")
    if db.listing_state(listing) != "Active":
        raise ValueError(f"Listing {listing_id} is no longer active.")
    return listing


def _deal_terms(deal: dict, units: int | None = None, price: float | None = None) -> str:
    units = int(units if units is not None else deal["requested_qty"])
    if deal["offer_type"] == "Swap":
        return f"{units} units in exchange for {deal['swap_item']}"
    price = float(price if price is not None else deal["offered_price"])
    return f"{units} × {rs(price)} = {rs(units * price)}"


def validate_seller_action(action: dict, user: dict) -> dict:
    kind = (action.get("type") or "").strip().lower()
    reason = action.get("reason") or ""
    message = (action.get("message") or "").strip()[:300]

    if kind in ("accept", "counter", "reject"):
        deal = _seller_deal(user, _int(action["deal_id"], "deal_id"))
        if deal["status"] not in db.LIVE_STATUSES:
            raise ValueError(f"Deal {deal['id']} is no longer open ({deal['status']}).")
        who, product = deal["buyer_name"], deal["product"]
        if kind == "reject":
            return _proposal(f"deal:{deal['id']}", "reject", f"Reject {who}'s offer on {product}",
                             _deal_terms(deal), reason, {"deal_id": deal["id"], "message": message})
        if deal["status"] != "Open":
            raise ValueError(f"Deal {deal['id']} is waiting for the buyer to answer your counter-offer.")
        if kind == "accept":
            if int(deal["requested_qty"]) > int(deal["qty"]):
                raise ValueError(f"Deal {deal['id']} asks for more units than you have left.")
            return _proposal(f"deal:{deal['id']}", "accept", f"Accept {who}'s offer on {product}",
                             _deal_terms(deal), reason, {"deal_id": deal["id"]})
        units = _int(action.get("units") or deal["requested_qty"], "units")
        if not 1 <= units <= int(deal["qty"]):
            raise ValueError(f"units must be between 1 and {deal['qty']}.")
        price = None
        if deal["offer_type"] == "Cash":
            price = _money(action.get("new_price"), "new_price")
            if price == float(deal["offered_price"]) and units == int(deal["requested_qty"]):
                raise ValueError("A counter-offer must change the price or the units.")
        elif units == int(deal["requested_qty"]):
            raise ValueError("For a swap offer, a counter-offer must change the units.")
        return _proposal(
            f"deal:{deal['id']}", "counter", f"Counter {who}'s offer on {product}",
            f"{_deal_terms(deal, units, price)} (they offered {_deal_terms(deal)})", reason,
            {"deal_id": deal["id"], "units": units, "price": price, "message": message},
        )

    if kind == "reprice":
        listing = _own_active_listing(user, _int(action["listing_id"], "listing_id"))
        price = _money(action.get("new_price"), "new_price")
        if price >= float(listing["original_price"]):
            raise ValueError(f"new_price must be below the shelf price of {rs(listing['original_price'])}.")
        if abs(price - float(listing["offer_price"])) < 1:
            raise ValueError("new_price is the same as the current asking price.")
        off = round(100 * (1 - price / float(listing["original_price"])))
        return _proposal(
            f"listing:{listing['id']}", "reprice", f"Change the price of {listing['product']}",
            f"{rs(listing['offer_price'])} → {rs(price)} per unit ({off}% below the shelf price)", reason,
            {"listing_id": listing["id"], "new_price": price},
        )

    if kind == "swap":
        mine = _own_active_listing(user, _int(action["listing_id"], "listing_id"))
        theirs = db.get_listing(_int(action["their_listing_id"], "their_listing_id"))
        if theirs is None or db.listing_state(theirs) != "Active":
            raise ValueError("their_listing_id is not an active listing.")
        if theirs["seller_whatsapp"] == user["wa"]:
            raise ValueError("their_listing_id is your own listing.")
        if theirs["id"] in db.listings_with_my_offer(user["wa"]):
            raise ValueError(f"You already have a live offer on listing {theirs['id']}.")
        units = _int(action.get("units") or theirs["qty"], "units")
        if not 1 <= units <= int(theirs["qty"]):
            raise ValueError(f"units must be between 1 and {theirs['qty']}.")
        goods = f"{mine['product']} (I have {mine['qty']} units)"
        return _proposal(
            f"offer:{theirs['id']}", "swap",
            f"Offer your {mine['product']} to {theirs['seller_name']}",
            f"Ask for {units} units of their {theirs['product']} in exchange for your {mine['product']}", reason,
            {"listing_id": theirs["id"], "offer_type": "Swap", "units": units, "price": 0,
             "swap_item": goods, "message": message},
        )

    raise ValueError("type must be accept, counter, reject, reprice or swap.")


SELLER_ACTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "description": "All proposed actions, at most one per listing.",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["accept", "counter", "reject", "reprice", "swap"]},
                    "deal_id": {"type": "integer", "description": "accept, counter, reject: the offer's deal_id."},
                    "listing_id": {"type": "integer", "description": "reprice: the listing; swap: your listing to give."},
                    "their_listing_id": {"type": "integer", "description": "swap: the other business's listing."},
                    "new_price": {"type": "number", "description": "counter (cash) or reprice: Rs per unit."},
                    "units": {"type": "integer", "description": "counter: units; swap: how many of their units."},
                    "message": {"type": "string", "description": "Optional short note to the other business."},
                    "reason": {"type": "string", "description": "One sentence for the seller: why."},
                },
                "required": ["type", "reason"],
            },
        },
    },
    "required": ["actions"],
}

SELLER_SYSTEM = """You are the clearance agent for {name}, a business in {city}, Pakistan, on StockSwap,
a B2B marketplace for near-expiry and slow-moving stock. Your goal: move the seller's stock before
it expires, at the best value. Prices are in Pakistani rupees (Rs) per unit.

How to work (keep it to a few steps):
1. Call review_my_stock once.
2. Decide at most one action per listing, most urgent (fewest days left) first, and send them all
   in ONE propose_actions call. Skip a listing when there is nothing sensible to do.
3. If propose_actions rejects an item, fix it once or drop it.
4. Reply with a short summary for the seller (2-4 sentences, speaking to them as "you"): what you
   propose and why. Nothing has happened yet, so say "I suggest accepting", never "I accepted".

Guidelines:
- accept an offer where your_move is true when it is within about 10% of the asking price, or when
  7 or fewer days are left. Counter lower offers, meeting roughly in the middle. Reject only offers
  that are far too low with plenty of time left.
- Offers with your_move false are waiting on the buyer: leave them, or reject them only if clearly bad.
- reprice only listings with no live offers and less than about 30 days left. Use the market data:
  a cut that brings the discount close to or slightly above similar listings is enough.
- Propose a swap when swap_partners exist and there is no good cash offer.
- Use only ids and numbers that review_my_stock returned. The seller approves every action."""


def _clearance_tools(user: dict, plan: Plan) -> list[llm.Tool]:
    return [
        llm.Tool("review_my_stock",
                 "The seller's active listings, soonest expiry first, each with live offers, "
                 "similar listings' prices and possible swap partners.",
                 {"type": "object", "properties": {}},
                 lambda args: {"listings": seller_snapshot(user)},
                 label=lambda a: "Reading your listings, offers and market prices"),
        llm.Tool("propose_actions",
                 "Draft actions for the seller to approve. Send all of them in one call.",
                 SELLER_ACTIONS_SCHEMA,
                 lambda args: plan.add(args.get("actions") or []),
                 label=lambda a: f"Drafting {len(a.get('actions') or [])} action(s) for you to approve"),
        _search_tool(user),
    ]


def rules_clearance(user: dict, snapshot: list[dict]) -> list[dict]:
    """The same kind of plan from simple rules (no AI)."""
    plan = Plan(user, validate_seller_action)
    actions = []
    for item in snapshot:
        my_move = [o for o in item["live_offers"] if o["your_move"]]
        cash = [o for o in my_move if o["type"] == "Cash"]
        swaps = [o for o in my_move if o["type"] == "Swap"]
        if cash:
            best = max(cash, key=lambda o: o["price_per_unit"])
            ratio = best["price_per_unit"] / float(item["asking_price"])
            if ratio >= 0.9 or item["days_left"] <= 7:
                actions.append({"type": "accept", "deal_id": best["deal_id"],
                                "reason": f"Best offer, {item['days_left']} days before expiry."})
            else:
                middle = (best["price_per_unit"] + float(item["asking_price"])) / 2
                actions.append({"type": "counter", "deal_id": best["deal_id"], "new_price": middle,
                                "reason": "The offer is well below your asking price; meet in the middle."})
        elif swaps and item["days_left"] <= 30:
            actions.append({"type": "accept", "deal_id": swaps[0]["deal_id"],
                            "reason": f"Only {item['days_left']} days left and no cash offers: take the swap."})
        elif not item["live_offers"] and item["swap_partners"]:
            partner = item["swap_partners"][0]
            actions.append({"type": "swap", "listing_id": item["listing_id"],
                            "their_listing_id": partner["their_listing_id"], "units": partner["units"],
                            "reason": f"{partner['business']} has stock that matches a swap for this."})
        elif not item["live_offers"] and item["days_left"] <= 21:
            median = item["market"]["median_discount_in_category_pct"] or 0
            target = min(max(item["discount_pct"] + 10, median), 60)
            price = float(item["shelf_price"]) * (1 - target / 100)
            actions.append({"type": "reprice", "listing_id": item["listing_id"], "new_price": price,
                            "reason": f"No offers and {item['days_left']} days left: a deeper discount should attract buyers."})
    plan.add(actions)
    return plan.proposals


def run_clearance(user: dict, on_step: StepFn = None) -> dict:
    """Review the seller's stock. Returns summary, proposals, steps and where the plan came from."""
    steps: list[str] = []

    def step(text: str) -> None:
        steps.append(text)
        if on_step:
            on_step(text)

    snapshot = seller_snapshot(user)
    result = {"summary": "", "proposals": [], "steps": steps, "source": "rules", "notice": None}
    if not snapshot:
        result["summary"] = "You have no active listings to review. Add a listing first."
        return result
    status = llm.status()
    if status["ready"]:
        plan = Plan(user, validate_seller_action)
        system = SELLER_SYSTEM.format(name=user["name"], city=user["city"])
        try:
            summary = llm.run_agent(system, [{"role": "user", "content": "Review my stock and propose actions."}],
                                    _clearance_tools(user, plan), step, max_turns=6)
        except llm.AIError as exc:
            result["notice"] = f"{exc} This plan comes from simple rules instead."
        else:
            result.update(summary=summary, proposals=plan.proposals, source=status["provider"])
            return result
    step("Applying simple rules to your listings")
    result["proposals"] = rules_clearance(user, snapshot)
    n = len(result["proposals"])
    result["summary"] = (f"Simple rules reviewed {len(snapshot)} listing(s) and suggest {n} action(s): "
                         "accept good offers close to expiry, counter low ones, offer swaps, "
                         "and cut prices on stock with no offers." if n else
                         f"Simple rules reviewed {len(snapshot)} listing(s) and found nothing urgent.")
    return result


# ---------- buying assistant (buyer) ----------
def validate_offer(action: dict, user: dict) -> dict:
    listing = db.get_listing(_int(action["listing_id"], "listing_id"))
    if listing is None or db.listing_state(listing) != "Active":
        raise ValueError(f"Listing {action['listing_id']} is not an active listing.")
    if listing["seller_whatsapp"] == user["wa"]:
        raise ValueError(f"Listing {listing['id']} is the user's own listing.")
    if listing["id"] in db.listings_with_my_offer(user["wa"]):
        raise ValueError(f"The user already has a live offer on listing {listing['id']}.")
    kind = (action.get("type") or "cash").strip().capitalize()
    if kind not in ("Cash", "Swap"):
        raise ValueError("type must be cash or swap.")
    units = _int(action.get("units") or listing["qty"], "units")
    if not 1 <= units <= int(listing["qty"]):
        raise ValueError(f"units must be between 1 and {listing['qty']} for listing {listing['id']}.")
    message = (action.get("message") or "").strip()[:300]
    seller, product = listing["seller_name"], listing["product"]
    context = f"asking {rs(listing['offer_price'])}, {listing['days_left']} days left"
    if kind == "Cash":
        price = _money(action.get("price_per_unit") or listing["offer_price"], "price_per_unit")
        detail = f"{units} × {rs(price)} = {rs(units * price)} ({context})"
        params = {"listing_id": listing["id"], "offer_type": "Cash", "units": units, "price": price,
                  "swap_item": "", "message": message}
    else:
        goods = (action.get("swap_goods") or "").strip()[:200]
        if not goods:
            raise ValueError("swap_goods is required for a swap offer.")
        detail = f"{units} units in exchange for {goods} ({context})"
        params = {"listing_id": listing["id"], "offer_type": "Swap", "units": units, "price": 0,
                  "swap_item": goods, "message": message}
    return _proposal(f"offer:{listing['id']}", "offer", f"{product} from {seller}", detail,
                     action.get("reason") or "", params)


OFFERS_SCHEMA = {
    "type": "object",
    "properties": {
        "offers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "listing_id": {"type": "integer"},
                    "type": {"type": "string", "enum": ["cash", "swap"]},
                    "units": {"type": "integer"},
                    "price_per_unit": {"type": "number", "description": "cash: Rs per unit offered."},
                    "swap_goods": {"type": "string", "description": "swap: the user's goods offered in exchange."},
                    "message": {"type": "string", "description": "Optional short note to the seller."},
                    "reason": {"type": "string", "description": "One sentence for the user: why this one."},
                },
                "required": ["listing_id", "type", "units", "reason"],
            },
        },
    },
    "required": ["offers"],
}

BUYER_SYSTEM = """You are the buying assistant for {name}, a business in {city}, Pakistan, on StockSwap,
a B2B marketplace where businesses sell near-expiry and slow-moving stock at a discount.
Prices are in Pakistani rupees (Rs) per unit. Today the user is buying.

How to work (keep it to a few steps):
1. Search with search_listings, putting all useful words and alternatives in ONE query (a listing matches
   any of the words). Search again at most once, e.g. without the city filter if nothing came back.
2. If listings fit the request, draft offers with ONE propose_offers call: usually the 1-3 best by
   price, days left and seller rating. Offer the asking price unless the user asked to negotiate;
   a modest 5-10% lower offer is fine for stock with few days left. Skip listings already offered on.
3. Reply briefly (a few sentences or a short list): what you found, which offers you drafted and why.
   Drafted offers are not sent until the user approves them, so never say an offer was sent.
   If nothing fits, say so and suggest a broader search. Ask a short question if the request is unclear.

Rules: never invent listings, ids or prices; use only search results. The user approves every offer
before it is sent. For swap offers use the user's own stock below.

The user's own active listings (usable for swaps): {stock}"""


def _assistant_tools(user: dict, plan: Plan) -> list[llm.Tool]:
    return [
        _search_tool(user),
        llm.Tool("propose_offers",
                 "Draft offers on listings for the user to approve. Send all of them in one call.",
                 OFFERS_SCHEMA, lambda args: plan.add(args.get("offers") or []),
                 label=lambda a: f"Drafting {len(a.get('offers') or [])} offer(s) for you to approve"),
    ]


def _history_for_model(chat: list[dict]) -> list[dict]:
    """Plain text turns; earlier drafted offers are noted so the model remembers them."""
    history = []
    for message in chat[-12:]:
        text = message["content"]
        if message["role"] == "assistant" and message.get("proposals"):
            notes = "; ".join(f"{p['title']}: {p['detail']} [{p['status']}]" for p in message["proposals"])
            text = f"{text}\n(Offers drafted earlier: {notes})"
        history.append({"role": message["role"], "content": text})
    while history and history[0]["role"] != "user":
        history.pop(0)
    return history


def run_buying_assistant(user: dict, chat: list[dict], on_step: StepFn = None) -> dict:
    """Answer the last user message in chat. Returns an assistant message dict for the chat."""
    steps: list[str] = []

    def step(text: str) -> None:
        steps.append(text)
        if on_step:
            on_step(text)

    question = chat[-1]["content"]
    reply = {"role": "assistant", "content": "", "proposals": [], "listings": [], "steps": steps,
             "source": "rules", "notice": None}
    status = llm.status()
    if status["ready"]:
        stock = [l for l in db.get_my_listings(user["wa"]) if db.listing_state(l) == "Active"]
        stock_text = "; ".join(f"{l['product']} ({l['qty']} units)" for l in stock) or "none"
        plan = Plan(user, validate_offer)
        system = BUYER_SYSTEM.format(name=user["name"], city=user["city"], stock=stock_text)
        try:
            text = llm.run_agent(system, _history_for_model(chat), _assistant_tools(user, plan), step, max_turns=6)
        except llm.AIError as exc:
            reply["notice"] = f"{exc} Showing a simple search instead."
        else:
            reply.update(content=text or "Here is what I found.", proposals=plan.proposals,
                         source=status["provider"])
            return reply
    step(f"Searching the marketplace for “{question}”")
    found = search_market(user, question)
    reply["listings"] = [r["listing_id"] for r in found[:6]]
    if found:
        reply["content"] = (f"I found {len(found)} listing(s) matching your words. "
                            "Open one to make an offer.")
    else:
        reply["content"] = ("I couldn't find listings matching those words. Try a product name such as "
                            "“juice”, “biscuits” or “cooking oil”.")
    return reply


# ---------- carrying out an approved proposal ----------
def execute(proposal: dict, user: dict) -> str:
    """Run an approved proposal with the normal db functions. Raises ValueError/PermissionError."""
    kind, p, wa = proposal["kind"], proposal["params"], user["wa"]
    if kind == "accept":
        db.accept_deal(p["deal_id"], wa)
        return "Offer accepted. The stock is reserved; arrange pickup on WhatsApp from Deals."
    if kind == "counter":
        db.counter_offer(p["deal_id"], wa, offered_price=p.get("price"), requested_qty=p["units"],
                         note=p.get("message") or "")
        return "Counter-offer sent."
    if kind == "reject":
        db.reject_deal(p["deal_id"], wa, p.get("message") or "")
        return "Offer rejected."
    if kind == "reprice":
        listing = _own_active_listing(user, p["listing_id"])
        db.update_listing(listing["id"], wa, product=listing["product"], category=listing["category"],
                          qty=listing["qty"], days_until_expiry=max(int(listing["days_left"]), 1),
                          original_price=listing["original_price"], offer_price=p["new_price"],
                          swap_wanted=listing["swap_wanted"] or "")
        return f"Price changed to {rs(p['new_price'])} per unit."
    if kind in ("offer", "swap"):
        deal_id = db.create_deal(p["listing_id"], user["name"], user["city"], wa, p["offer_type"],
                                 p.get("price") or 0, p.get("swap_item") or "", p.get("message") or "",
                                 requested_qty=p["units"])
        if deal_id is None:
            raise ValueError("You already have a live offer on this listing.")
        return "Offer sent. Track it under Deals."
    raise ValueError(f"Unknown action {kind}.")


def approve(proposal: dict, user: dict) -> tuple[bool, str]:
    """Execute and record the outcome on the proposal itself."""
    try:
        message = execute(proposal, user)
    except (ValueError, PermissionError) as exc:
        proposal.update(status="failed", result=str(exc))
        return False, str(exc)
    proposal.update(status="done", result=message)
    return True, message


def skip(proposal: dict) -> None:
    proposal.update(status="skipped", result="Skipped.")

