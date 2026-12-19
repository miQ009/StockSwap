import tempfile
import unittest
from pathlib import Path

import db

SELLER = "03001234567"
BUYER = "03111234567"
OTHER_BUYER = "03221234567"


class NegotiationTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()
        self.listing_id = db.add_listing("Seller", "Karachi", SELLER, "Milk", "Beverages", 20, 30, 100, 80, "Tea")

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def offer(self, phone=BUYER, qty=5, price=70, kind="Cash"):
        return db.create_deal(self.listing_id, "Buyer", "Lahore", phone, kind, price,
                              "Juice" if kind == "Swap" else "", "", requested_qty=qty)

    def deal(self, deal_id):
        with db.get_conn() as conn:
            return dict(conn.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone())

    def listing(self):
        return db.get_listing(self.listing_id)

    # ---- counter-offers ----
    def test_seller_counter_then_buyer_accepts(self):
        deal_id = self.offer(qty=5, price=70)
        db.counter_offer(deal_id, SELLER, offered_price=75, note="Meet me halfway")
        self.assertEqual(self.deal(deal_id)["status"], "Countered")
        self.assertEqual(self.deal(deal_id)["offered_price"], 75)

        db.accept_deal(deal_id, BUYER)
        self.assertEqual(self.deal(deal_id)["status"], "Accepted")
        self.assertEqual(self.listing()["qty"], 15)

    def test_buyer_can_counter_back(self):
        deal_id = self.offer(qty=5, price=70)
        db.counter_offer(deal_id, SELLER, offered_price=78)
        db.counter_offer(deal_id, BUYER, offered_price=74, requested_qty=8)
        deal = self.deal(deal_id)
        self.assertEqual(deal["status"], "Open")
        self.assertEqual((deal["offered_price"], deal["requested_qty"]), (74, 8))

    def test_turns_are_enforced(self):
        deal_id = self.offer()
        with self.assertRaises(ValueError):  # buyer cannot accept their own offer
            db.accept_deal(deal_id, BUYER)
        with self.assertRaises(ValueError):  # buyer cannot counter while waiting on seller
            db.counter_offer(deal_id, BUYER, offered_price=60)
        db.counter_offer(deal_id, SELLER, offered_price=78)
        with self.assertRaises(ValueError):  # now the seller has to wait
            db.accept_deal(deal_id, SELLER)
        with self.assertRaises(PermissionError):
            db.counter_offer(deal_id, OTHER_BUYER, offered_price=60)

    def test_counter_must_change_terms_and_respect_stock(self):
        deal_id = self.offer(qty=5, price=70)
        with self.assertRaises(ValueError):
            db.counter_offer(deal_id, SELLER, offered_price=70)
        with self.assertRaises(ValueError):
            db.counter_offer(deal_id, SELLER, requested_qty=21)

    def test_history_is_recorded(self):
        deal_id = self.offer()
        db.counter_offer(deal_id, SELLER, offered_price=78, note="Best I can do")
        db.accept_deal(deal_id, BUYER)
        actions = [e["action"] for e in db.get_deal_events([deal_id])[deal_id]]
        self.assertEqual(actions, ["Offered", "Countered", "Accepted"])

    # ---- 1: stuck offers are closed automatically ----
    def test_selling_out_closes_other_offers(self):
        first = self.offer(phone=BUYER, qty=20)
        second = self.offer(phone=OTHER_BUYER, qty=3)
        db.accept_deal(first, SELLER)
        self.assertEqual(self.deal(second)["status"], "Closed")
        self.assertIn("sold out", self.deal(second)["status_reason"])

    def test_partial_sale_closes_only_offers_that_no_longer_fit(self):
        first = self.offer(phone=BUYER, qty=15)
        fits = self.offer(phone=OTHER_BUYER, qty=5)
        too_big = self.offer(phone="03331234567", qty=6)
        db.accept_deal(first, SELLER)
        self.assertEqual(self.deal(fits)["status"], "Open")
        self.assertEqual(self.deal(too_big)["status"], "Closed")

    # ---- 2: accepted deals can be called off ----
    def test_calling_off_accepted_deal_returns_stock(self):
        deal_id = self.offer(qty=20)
        db.accept_deal(deal_id, SELLER)
        self.assertEqual(self.listing()["status"], "sold")
        db.cancel_deal(deal_id, SELLER, "Truck broke down")
        self.assertEqual(self.deal(deal_id)["status"], "Cancelled")
        self.assertEqual(self.listing()["qty"], 20)
        self.assertEqual(self.listing()["status"], "active")

    def test_buyer_can_call_off_but_strangers_cannot(self):
        deal_id = self.offer(qty=5)
        db.accept_deal(deal_id, SELLER)
        with self.assertRaises(PermissionError):
            db.cancel_deal(deal_id, OTHER_BUYER)
        db.cancel_deal(deal_id, BUYER)
        self.assertEqual(self.listing()["qty"], 20)

    def test_completed_deal_cannot_be_called_off(self):
        deal_id = self.offer(qty=5)
        db.accept_deal(deal_id, SELLER)
        db.complete_deal(deal_id, BUYER)
        with self.assertRaises(ValueError):
            db.cancel_deal(deal_id, SELLER)

    # ---- 8: edit / remove listings ----
    def test_edit_listing_updates_fields_and_closes_oversized_offers(self):
        small = self.offer(phone=BUYER, qty=4)
        big = self.offer(phone=OTHER_BUYER, qty=10)
        closed = db.update_listing(self.listing_id, SELLER, product="Milk 1L", category="Beverages", qty=5,
                                   days_until_expiry=10, original_price=100, offer_price=60, swap_wanted="")
        self.assertEqual(closed, 1)
        listing = self.listing()
        self.assertEqual((listing["product"], listing["qty"], listing["offer_price"]), ("Milk 1L", 5, 60))
        self.assertEqual(self.deal(small)["status"], "Open")
        self.assertEqual(self.deal(big)["status"], "Closed")

    def test_edit_to_zero_marks_sold_and_restock_reactivates(self):
        fields = dict(product="Milk", category="Beverages", days_until_expiry=10, original_price=100, offer_price=80)
        db.update_listing(self.listing_id, SELLER, qty=0, **fields)
        self.assertEqual(self.listing()["status"], "sold")
        db.update_listing(self.listing_id, SELLER, qty=12, **fields)
        self.assertEqual(self.listing()["status"], "active")

    def test_only_seller_can_edit_or_remove(self):
        with self.assertRaises(PermissionError):
            db.update_listing(self.listing_id, BUYER, product="X", category="Other", qty=1,
                              days_until_expiry=5, original_price=10, offer_price=5)
        with self.assertRaises(PermissionError):
            db.remove_listing(self.listing_id, BUYER)

    def test_edit_validates_prices(self):
        with self.assertRaises(ValueError):
            db.update_listing(self.listing_id, SELLER, product="Milk", category="Beverages", qty=5,
                              days_until_expiry=10, original_price=50, offer_price=80)

    def test_remove_listing_hides_it_and_closes_live_offers(self):
        live = self.offer(phone=BUYER, qty=2)
        accepted = self.offer(phone=OTHER_BUYER, qty=3)
        db.accept_deal(accepted, SELLER)
        closed = db.remove_listing(self.listing_id, SELLER)
        self.assertEqual(closed, 1)
        self.assertEqual(self.deal(live)["status"], "Closed")
        self.assertEqual(self.deal(accepted)["status"], "Accepted")
        self.assertNotIn(self.listing_id, [l["id"] for l in db.get_listings()])
        self.assertEqual(db.get_my_listings(SELLER), [])

    # ---- 4: stock expiring today is hidden ----
    def test_marketplace_hides_stock_expiring_today(self):
        with db.get_conn() as conn:
            conn.execute("UPDATE listings SET expiry_date=date('now','localtime') WHERE id=?", (self.listing_id,))
        self.assertEqual(db.get_listings(), [])
        self.assertEqual(db.listing_state(db.get_my_listings(SELLER)[0]), "Expired")

    def test_action_counts(self):
        open_offer = self.offer(phone=BUYER, qty=2)
        countered = self.offer(phone=OTHER_BUYER, qty=2)
        db.counter_offer(countered, SELLER, offered_price=79)
        self.assertEqual(db.action_counts(SELLER)["seller_reply"], 1)
        self.assertEqual(db.action_counts(OTHER_BUYER)["buyer_reply"], 1)
        db.accept_deal(open_offer, SELLER)
        self.assertEqual(db.action_counts(BUYER)["buyer_complete"], 1)


if __name__ == "__main__":
    unittest.main()
