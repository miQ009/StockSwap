import tempfile
import unittest
from pathlib import Path

import db
import seed

SELLER = "03001234567"
BUYER = "03111234567"


class TrustAndImpactTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()
        self.listing_id = db.add_listing("Seller", "Karachi", SELLER, "Milk", "Beverages", 20, 30, 100, 80)

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def completed_deal(self, qty=5, kind="Cash", price=80):
        deal_id = db.create_deal(self.listing_id, "Buyer", "Lahore", BUYER, kind, price,
                                 "Juice" if kind == "Swap" else "", requested_qty=qty)
        db.accept_deal(deal_id, SELLER)
        db.complete_deal(deal_id, SELLER)
        return deal_id

    # ---- 14: ratings ----
    def test_both_sides_rate_once_after_completion(self):
        deal_id = self.completed_deal()
        db.rate_deal(deal_id, BUYER, 5, "Great")
        db.rate_deal(deal_id, SELLER, 4)
        with self.assertRaises(ValueError):
            db.rate_deal(deal_id, BUYER, 3)
        rep = db.get_reputation()
        self.assertEqual(rep[db.normalize_phone(SELLER)]["avg"], 5.0)
        self.assertEqual(rep[db.normalize_phone(BUYER)]["avg"], 4.0)
        self.assertEqual(rep[db.normalize_phone(SELLER)]["completed"], 1)
        self.assertEqual(db.get_my_ratings(BUYER), {deal_id: 5})

    def test_cannot_rate_unfinished_deal_or_someone_elses(self):
        deal_id = db.create_deal(self.listing_id, "Buyer", "Lahore", BUYER, "Cash", 80, requested_qty=2)
        with self.assertRaises(ValueError):
            db.rate_deal(deal_id, BUYER, 5)
        db.accept_deal(deal_id, SELLER)
        db.complete_deal(deal_id, BUYER)
        with self.assertRaises(PermissionError):
            db.rate_deal(deal_id, "03339999999", 5)
        with self.assertRaises(ValueError):
            db.rate_deal(deal_id, BUYER, 6)

    # ---- 9: impact ----
    def test_impact_counts_completed_deals_at_shelf_value(self):
        self.completed_deal(qty=5, kind="Cash", price=80)
        self.completed_deal_swap = self.completed_deal(qty=3, kind="Swap", price=0)
        open_offer = db.create_deal(self.listing_id, "Other", "Lahore", "03229999999", "Cash", 80, requested_qty=2)
        self.assertIsNotNone(open_offer)

        impact = db.impact_summary()
        self.assertEqual(impact["units_saved"], 8)
        self.assertEqual(impact["value_saved"], 800)       # 8 units x Rs 100 shelf price
        self.assertEqual(impact["cash_recovered"], 400)    # 5 x Rs 80, swaps excluded
        self.assertEqual(impact["deals_completed"], 2)
        self.assertEqual(impact["swaps_completed"], 1)
        self.assertEqual(impact["value_at_risk"], 1200)    # 12 units left x Rs 100, 30 days out
        self.assertEqual(db.impact_summary("03009999999")["value_saved"], 0)


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "seed.db"

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_demo_data_tells_the_story(self):
        self.assertTrue(seed.seed_if_empty())
        self.assertFalse(seed.seed_if_empty())
        seller, buyer = seed.DEMO_SELLER["whatsapp"], seed.DEMO_BUYER["whatsapp"]
        self.assertGreater(db.impact_summary()["value_saved"], 0)
        self.assertGreater(db.action_counts(seller)["seller_reply"], 0)
        self.assertGreater(db.action_counts(buyer)["buyer_reply"], 0)
        self.assertTrue(any(m["mutual"] for m in db.find_swap_matches(seller)))
        self.assertTrue(any(m["mutual"] for m in db.find_swap_matches(buyer)))


if __name__ == "__main__":
    unittest.main()
