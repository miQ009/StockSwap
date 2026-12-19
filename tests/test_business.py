import tempfile
import unittest
from pathlib import Path

import db
import seed

SELLER = "0311-1234567"
OTHER_SELLER = "0322-7654321"
BUYER = "0300-1234567"


class BusinessProfileTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_business_from_listings_or_offers(self):
        db.add_listing("Bilal Wholesale", "Karachi", SELLER, "Milk", "Beverages", 20, 30, 100, 80)
        biz = db.get_business("923111234567")
        self.assertEqual((biz["name"], biz["city"], biz["wa"]), ("Bilal Wholesale", "Karachi", "923111234567"))
        self.assertIsNotNone(biz["since"])
        # Any way of writing the number finds the same business
        self.assertEqual(db.get_business(SELLER)["name"], "Bilal Wholesale")

        # A business that has only made offers still has a page
        listing_id = db.get_listings()[0]["id"]
        db.create_deal(listing_id, "Ali General Store", "Karachi", BUYER, "Cash", 80, requested_qty=2)
        self.assertEqual(db.get_business(BUYER)["name"], "Ali General Store")

        self.assertIsNone(db.get_business("03459999999"))

    def test_listings_for_one_seller_only_shows_live_stock(self):
        keep = db.add_listing("Bilal Wholesale", "Karachi", SELLER, "Milk", "Beverages", 20, 30, 100, 80)
        gone = db.add_listing("Bilal Wholesale", "Karachi", SELLER, "Tea", "FMCG / Grocery", 10, 30, 100, 80)
        db.add_listing("Noor Pharmacy", "Lahore", OTHER_SELLER, "ORS", "Pharmacy / OTC", 10, 30, 100, 80)
        db.remove_listing(gone, SELLER)
        self.assertEqual([l["id"] for l in db.get_listings(seller_whatsapp=SELLER)], [keep])
        self.assertEqual(len(db.get_listings()), 2)

    def test_reviews_show_who_rated_and_for_what(self):
        listing_id = db.add_listing("Bilal Wholesale", "Karachi", SELLER, "Milk", "Beverages", 20, 30, 100, 80)
        deal_id = db.create_deal(listing_id, "Ali General Store", "Karachi", BUYER, "Cash", 80, requested_qty=5)
        db.accept_deal(deal_id, SELLER)
        db.complete_deal(deal_id, SELLER)
        db.rate_deal(deal_id, BUYER, 5, "Well packed")
        db.rate_deal(deal_id, SELLER, 4)

        [about_seller] = db.get_reviews(SELLER)
        self.assertEqual((about_seller["stars"], about_seller["comment"]), (5, "Well packed"))
        self.assertEqual((about_seller["rater_name"], about_seller["rater_role"]), ("Ali General Store", "Buyer"))
        self.assertEqual(about_seller["product"], "Milk")

        [about_buyer] = db.get_reviews(BUYER)
        self.assertEqual((about_buyer["rater_name"], about_buyer["rater_role"]), ("Bilal Wholesale", "Seller"))
        self.assertEqual(db.get_reviews(OTHER_SELLER), [])

    def test_demo_seller_page(self):
        seed.seed_data()
        biz = db.get_business(seed.DEMO_SELLER["whatsapp"])
        self.assertEqual(biz["name"], "Bilal Wholesale")
        products = {l["product"] for l in db.get_listings(seller_whatsapp=biz["wa"])}
        self.assertIn("Milk Pack 1L (carton of 12)", products)
        self.assertEqual(len(products), 4)
        self.assertEqual([r["rater_name"] for r in db.get_reviews(biz["wa"])], ["Karachi Mart"])


if __name__ == "__main__":
    unittest.main()
