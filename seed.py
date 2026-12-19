"""Demo seed data so the app is never empty.

Run manually:   python seed.py            (only if DB empty)
                python seed.py --reset    (wipe + reseed)
app.py also calls seed_if_empty() on startup, which matters because Streamlit
Cloud's disk is ephemeral and the SQLite file disappears on every restart.
"""
import sys

import db

DEMO_SELLER = {"name": "Bilal Wholesale", "city": "Karachi", "whatsapp": "0311-1234567"}
DEMO_BUYER = {"name": "Ali General Store", "city": "Karachi", "whatsapp": "0300-1234567"}

S = {
    "bilal": ("Bilal Wholesale", "Karachi", "0311-1234567"),
    "ali": ("Ali General Store", "Karachi", "0300-1234567"),
    "noor": ("Noor Pharmacy", "Lahore", "0322-7654321"),
    "haji": ("Haji Kiryana Store", "Islamabad", "0333-1112223"),
    "fresh": ("Fresh Mart Distributors", "Karachi", "0345-9998887"),
    "medico": ("City Medico", "Rawalpindi", "0300-5551212"),
    "madina": ("Madina Traders", "Faisalabad", "0301-4443332"),
}

# Buyers that only appear in deals
B = {
    "karachi_mart": ("Karachi Mart", "Karachi", "0302-1112233"),
    "lahore_care": ("Lahore Care Chemist", "Lahore", "0321-5550101"),
    "pindi": ("Pindi Grocers", "Rawalpindi", "0315-2223344"),
}

# (seller, product, category, qty, days_left, original, offer, swap_wanted)
LISTINGS = [
    ("bilal", "Milk Pack 1L (carton of 12)", "Beverages", 40, 6, 290, 210, "Cooking oil or tea"),
    ("bilal", "Black Tea 190g", "FMCG / Grocery", 120, 25, 520, 380, ""),
    ("bilal", "Instant Noodles (box of 24)", "FMCG / Grocery", 30, 18, 1250, 850, "Biscuits"),
    ("bilal", "Cooking Oil 1L pouch", "FMCG / Grocery", 200, 40, 540, 460, ""),
    ("noor", "Paracetamol 500mg (pack of 10 strips)", "Pharmacy / OTC", 60, 45, 180, 110, "Any OTC syrups"),
    ("noor", "ORS Sachets (box of 20)", "Pharmacy / OTC", 80, 21, 400, 260, ""),
    ("noor", "Antiseptic Liquid 500ml", "Pharmacy / OTC", 25, 12, 750, 480, ""),
    ("haji", "Cream Biscuits (box of 36)", "FMCG / Grocery", 50, 9, 900, 520, "Soft drinks"),
    ("haji", "Masala Mix 50g (box of 48)", "FMCG / Grocery", 35, 60, 1700, 1300, ""),
    ("haji", "Laundry Powder 1kg", "Household", 70, 90, 650, 540, ""),
    ("fresh", "Fruit Juice 1L (carton of 12)", "Beverages", 45, 5, 1500, 900, "Water bottles"),
    ("fresh", "Soap Bar 100g (box of 72)", "Personal Care", 28, 75, 3200, 2500, ""),
    ("fresh", "Sensitive Toothpaste 70g", "Personal Care", 90, 30, 420, 300, ""),
    ("medico", "Vitamin C 500mg (bottle of 60)", "Pharmacy / OTC", 40, 15, 600, 380, ""),
    ("medico", "Cough Syrup 120ml", "Pharmacy / OTC", 55, 33, 320, 220, ""),
    ("madina", "Wheat Flour Biscuits (box of 40)", "FMCG / Grocery", 60, 14, 800, 520, "Juice or tea"),
    ("madina", "Dishwash Liquid 750ml", "Household", 48, 120, 380, 300, ""),
    ("madina", "Energy Drink 250ml (carton of 24)", "Beverages", 20, 8, 2400, 1500, ""),
    ("ali", "Soft Drink 1.5L (carton of 6)", "Beverages", 30, 20, 1150, 850, "Biscuits or snacks"),
    ("ali", "Mineral Water 1.5L (carton of 6)", "Beverages", 40, 35, 600, 480, ""),
]


def _completed_deal(listing_id, buyer, offer_type, price, qty, ratings, swap_item=""):
    """Offer -> accept -> complete, then both sides rate each other."""
    name, city, wa = buyer
    seller_wa = db.get_listing(listing_id)["seller_whatsapp"]
    deal_id = db.create_deal(listing_id, name, city, wa, offer_type, price,
                             swap_item=swap_item, requested_qty=qty)
    db.accept_deal(deal_id, seller_wa)
    db.complete_deal(deal_id, wa)
    buyer_stars, buyer_comment, seller_stars = ratings
    db.rate_deal(deal_id, wa, buyer_stars, buyer_comment)
    db.rate_deal(deal_id, seller_wa, seller_stars)


def seed_data() -> None:
    db.init_db()
    ids = []
    for key, product, cat, qty, days, orig, offer, swap in LISTINGS:
        name, city, wa = S[key]
        ids.append(db.add_listing(name, city, wa, product, cat, qty, days, orig, offer, swap))

    ali = (DEMO_BUYER["name"], DEMO_BUYER["city"], DEMO_BUYER["whatsapp"])

    # --- Live negotiations for the demo personas ---
    # Ali -> Bilal's milk: cash offer waiting for Bilal (accept / counter / reject)
    db.create_deal(ids[0], *ali, "Cash", 180, note="Can pick up tomorrow morning.", requested_qty=20)
    # Ali -> Bilal's tea: swap offer waiting for Bilal
    db.create_deal(ids[1], *ali, "Swap", 0, swap_item="20 cartons of cold drinks",
                   note="Happy to deliver to your shop.", requested_qty=40)
    # Ali -> Fresh Mart's juice: Fresh Mart countered, now Ali's move
    juice = db.create_deal(ids[10], *ali, "Cash", 800, note="Need it for a weekend sale.", requested_qty=10)
    db.counter_offer(juice, S["fresh"][2], offered_price=850, note="Can do Rs 850 if you take all 10 today.")
    # Ali -> Madina's energy drinks: open, waiting for Madina
    db.create_deal(ids[17], *ali, "Cash", 1400, requested_qty=5)
    # Another buyer's accepted deal on Noor's ORS
    ors = db.create_deal(ids[5], *B["lahore_care"], "Cash", 250, requested_qty=30)
    db.accept_deal(ors, S["noor"][2])

    # --- Completed + rated deals: trust signals and "saved from write-off" numbers ---
    _completed_deal(ids[3], B["karachi_mart"], "Cash", 470, 50, (5, "Smooth handover, well packed.", 5))
    _completed_deal(ids[6], B["lahore_care"], "Cash", 500, 10, (4, "Good stock, pickup was late.", 5))
    _completed_deal(ids[8], ali, "Cash", 1250, 5, (5, "Exactly as described.", 4))
    _completed_deal(ids[16], B["pindi"], "Swap", 0, 12, (4, "", 5), swap_item="15 boxes of tea bags")
    _completed_deal(ids[13], (S["fresh"][0], S["fresh"][1], S["fresh"][2]), "Cash", 350, 8,
                    (5, "Long expiry left, great deal.", 5))


def seed_if_empty() -> bool:
    db.init_db()
    if db.count_listings() == 0:
        seed_data()
        return True
    return False


if __name__ == "__main__":
    if "--reset" in sys.argv:
        db.reset_all()
        seed_data()
        print("DB reset and reseeded.")
    else:
        print("Seeded." if seed_if_empty() else "DB already has data (use --reset to wipe).")
