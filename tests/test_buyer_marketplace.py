import tempfile
import unittest
from pathlib import Path

import db


class BuyerMarketplaceTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def listing(self, **overrides):
        values = {
            "seller_name": "Seller",
            "seller_city": "Karachi",
            "seller_whatsapp": "03001234567",
            "product": "Milk",
            "category": "Beverages",
            "qty": 20,
            "days_until_expiry": 10,
            "original_price": 100,
            "offer_price": 80,
        }
        values.update(overrides)
        return db.add_listing(**values)

    def test_requested_quantity_must_be_positive_and_within_stock(self):
        listing_id = self.listing()
        with self.assertRaises(ValueError):
            db.create_deal(
                listing_id, "Buyer", "Lahore", "03111234567", "Cash",
                75, "", "", requested_qty=0,
            )
        with self.assertRaises(ValueError):
            db.create_deal(
                listing_id, "Buyer", "Lahore", "03111234567", "Cash",
                75, "", "", requested_qty=21,
            )

    def test_cannot_offer_on_own_listing(self):
        listing_id = self.listing()
        with self.assertRaises(ValueError):
            db.create_deal(
                listing_id, "Seller", "Karachi", "03001234567", "Cash",
                75, "", "", requested_qty=1,
            )

    def test_sold_and_expired_listings_cannot_receive_offers(self):
        sold_id = self.listing()
        with db.get_conn() as conn:
            conn.execute("UPDATE listings SET status='sold' WHERE id=?", (sold_id,))
        with self.assertRaises(ValueError):
            db.create_deal(
                sold_id, "Buyer", "Lahore", "03111234567", "Cash",
                75, "", "", requested_qty=1,
            )

        expired_id = self.listing()
        with db.get_conn() as conn:
            conn.execute(
                "UPDATE listings SET expiry_date=? WHERE id=?",
                ("2000-01-01", expired_id),
            )
        with self.assertRaises(ValueError):
            db.create_deal(
                expired_id, "Buyer", "Lahore", "03111234567", "Cash",
                75, "", "", requested_qty=1,
            )

    def test_duplicate_live_offer_is_rejected(self):
        listing_id = self.listing()
        first = db.create_deal(
            listing_id, "Buyer", "Lahore", "03111234567", "Cash",
            75, "", "", requested_qty=2,
        )
        second = db.create_deal(
            listing_id, "Buyer", "Lahore", "03111234567", "Swap",
            0, "Juice", "", requested_qty=3,
        )
        self.assertIsNotNone(first)
        self.assertIsNone(second)

    def test_requested_quantity_is_persisted(self):
        listing_id = self.listing()
        deal_id = db.create_deal(
            listing_id, "Buyer", "Lahore", "03111234567", "Cash",
            75, "", "Please deliver", requested_qty=5,
        )
        deals = db.get_deals("03111234567", "Buyer")
        deal = next(item for item in deals if item["id"] == deal_id)
        self.assertEqual(deal["requested_qty"], 5)


if __name__ == "__main__":
    unittest.main()
