import tempfile
import unittest
from pathlib import Path

import db


class DealWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        db.init_db()
        self.listing_id = db.add_listing(
            "Seller", "Karachi", "03001234567", "Milk", "Beverages",
            20, 30, 100, 80,
        )

    def tearDown(self):
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def create_offer(self, phone="03111234567", quantity=5, offer_type="Cash"):
        return db.create_deal(
            self.listing_id, "Buyer", "Lahore", phone, offer_type,
            80 if offer_type == "Cash" else 0,
            "Juice" if offer_type == "Swap" else "",
            "", requested_qty=quantity,
        )

    def test_accept_reserves_stock_and_sells_out_at_zero(self):
        deal_id = self.create_offer(quantity=20)
        db.accept_deal(deal_id, "03001234567")
        with db.get_conn() as conn:
            listing = conn.execute(
                "SELECT qty,status FROM listings WHERE id=?",
                (self.listing_id,),
            ).fetchone()
            deal = conn.execute("SELECT status FROM deals WHERE id=?", (deal_id,)).fetchone()
        self.assertEqual(listing["qty"], 0)
        self.assertEqual(listing["status"], "sold")
        self.assertEqual(deal["status"], "Accepted")

    def test_cannot_over_reserve_stock(self):
        first = self.create_offer(phone="03111111111", quantity=15)
        second = self.create_offer(phone="03221111111", quantity=10)
        db.accept_deal(first, "03001234567")
        with self.assertRaises(ValueError):
            db.accept_deal(second, "03001234567")

    def test_cancel_reject_and_complete_workflow(self):
        cancelled = self.create_offer(phone="03111111111")
        db.cancel_deal(cancelled, "03111111111")

        rejected = self.create_offer(phone="03221111111")
        db.reject_deal(rejected, "03001234567")

        completed = self.create_offer(phone="03331111111")
        db.accept_deal(completed, "03001234567")
        db.complete_deal(completed, "03331111111")

        with db.get_conn() as conn:
            rows = conn.execute(
                "SELECT id,status FROM deals WHERE id IN (?,?,?)",
                (cancelled, rejected, completed),
            ).fetchall()
            statuses = {row["id"]: row["status"] for row in rows}
        self.assertEqual(statuses[cancelled], "Cancelled")
        self.assertEqual(statuses[rejected], "Rejected")
        self.assertEqual(statuses[completed], "Completed")

    def test_only_parties_can_run_actions(self):
        deal_id = self.create_offer()
        with self.assertRaises(PermissionError):
            db.accept_deal(deal_id, "03119999999")
        with self.assertRaises(PermissionError):
            db.cancel_deal(deal_id, "03229999999")

    def test_commission_example(self):
        amounts = db.calculate_commission(4200)
        self.assertEqual(amounts["commission"], 210)
        self.assertEqual(amounts["seller_net"], 3990)

    def test_dashboard_uses_completed_cash_deals_only(self):
        cash = self.create_offer(quantity=5)
        db.accept_deal(cash, "03001234567")
        db.complete_deal(cash, "03001234567")
        swap = self.create_offer(phone="03221111111", quantity=5, offer_type="Swap")
        db.accept_deal(swap, "03001234567")
        db.complete_deal(swap, "03001234567")

        summary = db.deal_summary("03001234567", "Seller")
        self.assertEqual(summary["completed"], 2)
        self.assertEqual(summary["total_transaction_value"], 400)
        self.assertEqual(summary["total_commission"], 20)


if __name__ == "__main__":
    unittest.main()
