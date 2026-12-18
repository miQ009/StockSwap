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
    "noor": ("Noor Pharmacy", "Lahore", "0322-7654321"),
    "haji": ("Haji Kiryana Store", "Islamabad", "0333-1112223"),
    "fresh": ("Fresh Mart Distributors", "Karachi", "0345-9998887"),
    "medico": ("City Medico", "Rawalpindi", "0300-5551212"),
    "madina": ("Madina Traders", "Faisalabad", "0301-4443332"),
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
]


def seed_data() -> None:
    db.init_db()
    ids = []
    for key, product, cat, qty, days, orig, offer, swap in LISTINGS:
        name, city, wa = S[key]
        ids.append(db.add_listing(name, city, wa, product, cat, qty, days, orig, offer, swap))

    b = DEMO_BUYER
    # Deal at "Open": demo buyer interested in Haji's biscuits
    db.create_deal(ids[7], b["name"], b["city"], b["whatsapp"], "Cash", 480, note="Can pick up Friday.")
    # Deal at "Offer Sent": demo buyer -> Demo seller's tea (seller can click "Mark Agreed")
    d2 = db.create_deal(ids[1], b["name"], b["city"], b["whatsapp"], "Swap", 0,
                        swap_item="20 cartons of cold drinks", note="Happy to deliver to your shop.")
    db.set_deal_status(d2, "Offer Sent")
    # Deal at "Agreed": another buyer on Noor's ORS (listing leaves the feed)
    d3 = db.create_deal(ids[5], "Lahore Care Chemist", "Lahore", "0321-5550101", "Cash", 250)
    db.set_deal_status(d3, "Offer Sent")
    db.set_deal_status(d3, "Agreed")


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
