"""Deals: offers received on my stock and offers I made, with counter-offers and ratings."""
from __future__ import annotations

import streamlit as st

import db
import state
import ui_components as ui

ACTION_TEXT = {
    "Offered": "made an offer",
    "Countered": "sent a counter-offer",
    "Accepted": "accepted",
    "Rejected": "rejected the offer",
    "Cancelled": "cancelled",
    "Completed": "marked the deal completed",
    "Closed": "closed the offer",
}


# ---------- text helpers ----------
def terms_text(qty: int, price: float, offer_type: str, swap_item: str) -> str:
    if offer_type == "Swap":
        return f"{qty} units in exchange for {swap_item}"
    return f"{qty} × {ui.rs(price)} = {ui.rs(qty * price)}"


def deal_terms(d: dict) -> str:
    return terms_text(int(d["requested_qty"]), float(d["offered_price"]), d["offer_type"], d["swap_item"])


def my_move(d: dict, side: str) -> bool:
    return d["status"] == "Accepted" or d["waiting_on"] == side


def build_message(d: dict, side: str) -> tuple[str, str]:
    """(phone, pre-filled WhatsApp text). We only build links; we never read chats."""
    ref = f"{d['requested_qty']} x {d['product']} (StockSwap listing #{d['listing_id']})"
    terms = deal_terms(d)
    status = d["status"]
    if side == "Buyer":
        phone, them, me = d["seller_whatsapp"], d["seller_name"], d["buyer_name"]
        if status == "Open":
            text = (f"Hi {them}, this is {me} ({d['buyer_city']}) from StockSwap. I'd like your {ref}. "
                    f"My offer: {terms}. {d['note']} Can we agree?")
        elif status == "Countered":
            text = f"Hi {them}, I saw your counter-offer on StockSwap for {ref}: {terms}. Let's discuss."
        elif status in {"Accepted", "Completed"}:
            text = f"Hi {them}, confirming our StockSwap deal for {ref}: {terms}. When can we arrange pickup/delivery?"
        else:
            text = f"Hi {them}, this is {me} from StockSwap about your {d['product']}."
    else:
        phone, them = d["buyer_whatsapp"], d["buyer_name"]
        if status == "Open":
            text = f"Hi {them}, thanks for your offer on {ref} ({terms}). Let's finalize."
        elif status == "Countered":
            text = f"Hi {them}, I've sent you a counter-offer on StockSwap for {ref}: {terms}."
        elif status in {"Accepted", "Completed"}:
            text = f"Hi {them}, happy to confirm our StockSwap deal for {ref}: {terms}. Let's arrange pickup/delivery."
        else:
            text = f"Hi {them}, this is {d['seller_name']} from StockSwap about {d['product']}."
    return phone, " ".join(text.split())


def status_line(d: dict, side: str) -> str:
    seller, buyer = d["seller_name"], d["buyer_name"]
    status = d["status"]
    if status == "Open":
        return ("**Your move:** accept, counter or reject this offer." if side == "Seller"
                else f"Waiting for {seller} to reply.")
    if status == "Countered":
        return (f"**Your move:** {seller} sent a counter-offer. Accept it, counter again or withdraw."
                if side == "Buyer" else f"Waiting for {buyer} to reply to your counter-offer.")
    if status == "Accepted":
        return "**Agreed.** The stock is reserved. Arrange pickup on WhatsApp, then mark the deal completed."
    if status == "Completed":
        return "Completed. Thanks for keeping stock out of the bin."
    return d.get("status_reason") or status


# ---------- actions ----------
def act(fn, *args, ok: str, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except (ValueError, PermissionError) as exc:
        ui.flash(str(exc), "error")
    else:
        ui.flash(ok)
    st.rerun()


def counter_form(d: dict, wa: str) -> None:
    available = max(int(d["qty"]), 1)
    with st.popover("Counter", icon=":material/reply:"):
        with st.form(f"counter_{d['id']}", border=False):
            qty = st.number_input("Quantity (units)", min_value=1, max_value=available,
                                  value=min(int(d["requested_qty"]), available), step=1)
            price, swap = None, None
            if d["offer_type"] == "Cash":
                price = st.number_input("Price per unit (Rs)", min_value=1.0,
                                        value=float(d["offered_price"]), step=5.0)
                st.caption(f"Asking price: {ui.rs(d['list_price'])} / unit")
            else:
                swap = st.text_input("Swap goods", value=d["swap_item"])
            note = st.text_input("Message (optional)", placeholder="e.g. Can do this price if you collect today")
            if st.form_submit_button("Send counter-offer", type="primary", icon=":material/send:"):
                act(db.counter_offer, d["id"], wa, offered_price=price, requested_qty=qty,
                    swap_item=swap, note=note, ok="Counter-offer sent.")


def call_off(d: dict, wa: str) -> None:
    with st.popover("Call off", icon=":material/undo:"):
        st.markdown("**Call off this deal?**")
        st.caption(f"The {d['requested_qty']} reserved units go back on the listing. "
                   "Let the other side know on WhatsApp too.")
        reason = st.text_input("Reason (optional)", key=f"calloff_reason_{d['id']}")
        if st.button("Call off deal", key=f"calloff_{d['id']}", type="primary"):
            act(db.cancel_deal, d["id"], wa, reason, ok="Deal called off. The stock is back on the listing.")


def rating_box(d: dict, side: str, wa: str, my_rating: int | None) -> None:
    other = d["buyer_name"] if side == "Seller" else d["seller_name"]
    if my_rating:
        st.caption(f"You rated {other} {'★' * my_rating}{'☆' * (5 - my_rating)}")
        return
    st.markdown(f"**How was dealing with {other}?**")
    stars = st.feedback("stars", key=f"stars_{d['id']}")
    if stars is not None:
        comment = st.text_input("Comment (optional)", key=f"rate_comment_{d['id']}",
                                placeholder="On time? Stock as described?")
        if st.button("Submit rating", key=f"rate_{d['id']}", type="primary"):
            act(db.rate_deal, d["id"], wa, stars + 1, comment, ok="Thanks for the rating!")


def history(d: dict, side: str, events: list[dict]) -> None:
    names = {"Buyer": d["buyer_name"], "Seller": d["seller_name"], "System": "StockSwap"}
    with st.expander(f"History and WhatsApp message · {ui.plural(len(events), 'step')}", icon=":material/history:"):
        for e in events:
            who = "You" if e["actor"] == side else names.get(e["actor"], e["actor"])
            line = f"**{who}** {ACTION_TEXT.get(e['action'], e['action'].lower())}"
            if e["action"] in {"Offered", "Countered"} and e["requested_qty"]:
                line += f": {terms_text(e['requested_qty'], e['offered_price'] or 0, d['offer_type'], e['swap_item'])}"
            line += f" :gray[· {ui.time_ago(e['created_at'])}]"
            st.markdown(line)
            if e["note"]:
                st.caption(f"“{e['note']}”")
        phone, text = build_message(d, side)
        st.caption("WhatsApp message (copy it if the button does not open WhatsApp):")
        st.code(text, language=None, wrap_lines=True)


# ---------- cards ----------
def deal_card(d: dict, side: str, wa: str, events: list[dict], my_rating: int | None, rep: dict) -> None:
    if side == "Seller":
        other_role, other_name, other_city, other_wa = "Buyer", d["buyer_name"], d["buyer_city"], d["buyer_whatsapp"]
    else:
        other_role, other_name, other_city, other_wa = "Seller", d["seller_name"], d["seller_city"], d["seller_whatsapp"]
    with st.container(border=True):
        head, badge = st.columns([4, 1], vertical_alignment="top")
        with head:
            st.markdown(f"**{d['product']}**")
            with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                ui.business_link(other_name, other_wa)
                st.caption(f"{other_role} · {other_city} · {ui.rating_text(rep.get(other_wa))}")
        with badge:
            with st.container(horizontal=True, horizontal_alignment="right"):
                ui.status_badge(d["status"])

        icon = ":material/swap_horiz:" if d["offer_type"] == "Swap" else ":material/payments:"
        st.markdown(f"{icon} **{deal_terms(d)}**")
        if d["offer_type"] == "Cash" and d["status"] in db.LIVE_STATUSES:
            diff = 100 * (1 - float(d["offered_price"]) / float(d["list_price"])) if d["list_price"] else 0
            st.caption(f"Asking price {ui.rs(d['list_price'])} / unit"
                       + (f" · offer is {abs(diff):.0f}% {'below' if diff > 0 else 'above'}" if abs(diff) >= 0.5 else ""))
        st.markdown(status_line(d, side))

        if d["status"] == "Completed" and d["offer_type"] == "Cash" and side == "Seller":
            total = int(d["requested_qty"]) * float(d["offered_price"])
            amounts = db.calculate_commission(total)
            st.caption(f"Deal value {ui.rs(total)} · StockSwap fee {amounts['commission_rate']:.0%} = "
                       f"{ui.rs(amounts['commission'])} · you receive {ui.rs(amounts['seller_net'])}")

        phone, text = build_message(d, side)
        with st.container(horizontal=True, gap="small"):
            status = d["status"]
            if status in db.LIVE_STATUSES and d["waiting_on"] == side:
                if st.button("Accept", key=f"accept_{d['id']}", type="primary", icon=":material/check:"):
                    act(db.accept_deal, d["id"], wa,
                        ok="Deal accepted. The stock is reserved." if side == "Seller" else "Counter-offer accepted.")
                counter_form(d, wa)
            if status in db.LIVE_STATUSES:
                if side == "Seller":
                    if st.button("Reject", key=f"reject_{d['id']}", icon=":material/close:"):
                        act(db.reject_deal, d["id"], wa, ok="Offer rejected.")
                elif st.button("Withdraw offer", key=f"withdraw_{d['id']}", icon=":material/close:"):
                    act(db.cancel_deal, d["id"], wa, ok="Offer withdrawn.")
            if status == "Accepted":
                if st.button("Mark completed", key=f"complete_{d['id']}", type="primary", icon=":material/task_alt:"):
                    act(db.complete_deal, d["id"], wa, ok="Deal completed. Don't forget to rate it.")
                call_off(d, wa)
            if status not in {"Rejected", "Cancelled", "Closed"}:
                st.link_button("WhatsApp", db.wa_link(phone, text), icon=":material/chat:")

        if d["status"] == "Completed":
            rating_box(d, side, wa, my_rating)
        history(d, side, events)


def deal_list(deals: list[dict], side: str, wa: str, events: dict, my_ratings: dict, rep: dict) -> None:
    if not deals:
        if side == "Seller":
            st.info("No offers on your stock yet. They show up here when buyers respond to your listings.",
                    icon=":material/inbox:")
        else:
            st.info("You haven't made any offers yet. Browse the Marketplace or Swap matches to make one.",
                    icon=":material/inbox:")
        return
    mine = [d for d in deals if my_move(d, side)]
    waiting = [d for d in deals if d["status"] in db.LIVE_STATUSES and not my_move(d, side)]
    to_rate = [d for d in deals if d["status"] == "Completed" and d["id"] not in my_ratings]
    finished = [d for d in deals if d["status"] in db.FINISHED_STATUSES and d not in to_rate]

    def cards(items):
        for d in items:
            deal_card(d, side, wa, events.get(d["id"], []), my_ratings.get(d["id"]), rep)

    if mine:
        ui.section(f"Your move · {len(mine)}")
        cards(mine)
    if to_rate:
        ui.section(f"Rate your trading partner · {len(to_rate)}",
                   "Ratings show next to every business, so good traders get picked first.")
        cards(to_rate)
    if waiting:
        ui.section(f"Waiting on the other side · {len(waiting)}")
        cards(waiting)
    if finished:
        with st.expander(f"Finished · {len(finished)}", expanded=not (mine or waiting or to_rate),
                         icon=":material/inventory:"):
            cards(finished)


# ---------- page ----------
def render() -> None:
    user = state.current_user()
    wa = user["wa"]
    ui.page_header("Deals", "Every offer you've received or made, and whose move it is.")

    received = db.get_deals(wa, "Seller")
    sent = db.get_deals(wa, "Buyer")
    events = db.get_deal_events([d["id"] for d in received + sent])
    my_ratings = db.get_my_ratings(wa)
    rep = db.get_reputation()

    n_received = sum(my_move(d, "Seller") for d in received)
    n_sent = sum(my_move(d, "Buyer") for d in sent)
    labels = [
        "Offers on my stock" + (f" ({n_received})" if n_received else ""),
        "Offers I made" + (f" ({n_sent})" if n_sent else ""),
    ]
    tab_received, tab_sent = st.tabs(labels, default=labels[0] if state.role() == "Seller" else labels[1])

    with tab_received:
        if received:
            s = db.deal_summary(wa, "Seller")
            ui.metrics([
                ("Waiting for you", sum(d["status"] == "Open" for d in received)),
                ("Agreed", s["accepted"]),
                ("Completed", s["completed"]),
                ("Cash received", ui.rs(s["total_transaction_value"]), "Value of your completed cash deals"),
                ("StockSwap fee", ui.rs(s["total_commission"]),
                 f"{db.DEFAULT_COMMISSION_RATE:.0%} of completed cash deals"),
            ])
        deal_list(received, "Seller", wa, events, my_ratings, rep)
    with tab_sent:
        deal_list(sent, "Buyer", wa, events, my_ratings, rep)
