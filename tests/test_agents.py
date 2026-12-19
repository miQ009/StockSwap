"""Clearance agent and buying assistant on the demo data, with no AI calls (rules and a scripted model)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agents
import db
import llm
import seed


def user(persona: dict) -> dict:
    return {"name": persona["name"], "city": persona["city"],
            "wa": db.normalize_phone(persona["whatsapp"]), "wa_display": persona["whatsapp"]}


BILAL = user(seed.DEMO_SELLER)
ALI = user(seed.DEMO_BUYER)


def listing_id(product_start: str) -> int:
    return next(l["id"] for l in db.get_listings() if l["product"].startswith(product_start))


def seller_deal(product_start: str) -> dict:
    return next(d for d in db.get_deals(BILAL["wa"], "Seller") if d["product"].startswith(product_start))


class AgentTestCase(unittest.TestCase):
    def setUp(self):
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp_dir.name) / "test.db"
        seed.seed_data()
        # No AI key in tests, whatever is in the local secrets.toml
        self.no_key = mock.patch.object(llm, "get_config", return_value=None)
        self.no_key.start()

    def tearDown(self):
        self.no_key.stop()
        db.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()


class SellerAgentTests(AgentTestCase):
    def test_snapshot_has_offers_market_and_swaps(self):
        snapshot = agents.seller_snapshot(BILAL)
        self.assertEqual([s["days_left"] for s in snapshot], sorted(s["days_left"] for s in snapshot))
        milk = next(s for s in snapshot if s["product"].startswith("Milk"))
        self.assertEqual(len(milk["live_offers"]), 1)
        offer = milk["live_offers"][0]
        self.assertEqual((offer["type"], offer["units"], offer["price_per_unit"], offer["your_move"]),
                         ("Cash", 20, 180, True))
        noodles = next(s for s in snapshot if s["product"].startswith("Instant Noodles"))
        self.assertTrue(any("Biscuits" in p["product"] for p in noodles["swap_partners"]))
        self.assertGreater(milk["market"]["listings_in_category"], 0)

    def test_rules_plan_on_demo_data(self):
        proposals = agents.rules_clearance(BILAL, agents.seller_snapshot(BILAL))
        by_title = {p["title"]: p for p in proposals}
        self.assertEqual(by_title["Accept Ali General Store's offer on Milk Pack 1L (carton of 12)"]["kind"], "accept")
        self.assertEqual(by_title["Accept Ali General Store's offer on Black Tea 190g"]["kind"], "accept")
        self.assertTrue(any(p["kind"] == "swap" and "Noodles" in p["title"] for p in proposals))
        self.assertTrue(all(p["status"] == "pending" for p in proposals))

    def test_validation_rejects_bad_actions(self):
        juice_deal = next(d for d in db.get_deals(ALI["wa"], "Buyer") if d["product"].startswith("Fruit Juice"))
        milk_deal, milk, oil = seller_deal("Milk"), listing_id("Milk"), listing_id("Cooking Oil")
        bad = [
            {"type": "accept", "deal_id": juice_deal["id"]},          # someone else's deal
            {"type": "accept", "deal_id": 99999},
            {"type": "counter", "deal_id": milk_deal["id"], "new_price": 180},  # changes nothing
            {"type": "reprice", "listing_id": oil, "new_price": 9999},          # above shelf price
            {"type": "reprice", "listing_id": listing_id("Fruit Juice"), "new_price": 100},  # not mine
            {"type": "swap", "listing_id": milk, "their_listing_id": oil},      # my own listing
            {"type": "launch", "listing_id": milk},
            {"type": "accept"},                                                # missing deal_id
        ]
        plan = agents.Plan(BILAL, agents.validate_seller_action)
        result = plan.add(bad)
        self.assertEqual(result["drafted"], [])
        self.assertEqual(len(result["rejected"]), len(bad))
        self.assertTrue(all(r["error"] for r in result["rejected"]))

    def test_a_later_fix_replaces_the_draft(self):
        deal = seller_deal("Milk")
        plan = agents.Plan(BILAL, agents.validate_seller_action)
        plan.add([{"type": "counter", "deal_id": deal["id"], "new_price": 200, "reason": "first"}])
        plan.add([{"type": "accept", "deal_id": deal["id"], "reason": "second"}])
        self.assertEqual([(p["kind"], p["reason"]) for p in plan.proposals], [("accept", "second")])

    def test_approve_runs_the_action_once(self):
        deal = seller_deal("Milk")
        proposal = agents.validate_seller_action({"type": "accept", "deal_id": deal["id"], "reason": "x"}, BILAL)
        ok, message = agents.approve(proposal, BILAL)
        self.assertTrue(ok, message)
        self.assertEqual(seller_deal("Milk")["status"], "Accepted")
        self.assertEqual(proposal["status"], "done")
        # The same proposal cannot do it twice
        ok, _ = agents.approve(dict(proposal, status="pending"), BILAL)
        self.assertFalse(ok)

    def test_approved_reprice_and_counter(self):
        noodles = listing_id("Instant Noodles")
        proposal = agents.validate_seller_action({"type": "reprice", "listing_id": noodles, "new_price": 800,
                                                  "reason": "x"}, BILAL)
        self.assertTrue(agents.approve(proposal, BILAL)[0])
        self.assertEqual(db.get_listing(noodles)["offer_price"], 800)

        deal = seller_deal("Milk")
        counter = agents.validate_seller_action({"type": "counter", "deal_id": deal["id"], "new_price": 195,
                                                 "reason": "x"}, BILAL)
        self.assertTrue(agents.approve(counter, BILAL)[0])
        deal = seller_deal("Milk")
        self.assertEqual((deal["status"], deal["offered_price"]), ("Countered", 195))

    def test_run_clearance_without_a_key_uses_rules(self):
        steps = []
        result = agents.run_clearance(BILAL, on_step=steps.append)
        self.assertEqual(result["source"], "rules")
        self.assertIsNone(result["notice"])
        self.assertTrue(result["proposals"])
        self.assertEqual(result["steps"], steps)

    def test_run_clearance_with_a_scripted_model(self):
        deal = seller_deal("Milk")

        def fake_agent(system, history, tools, on_step, max_turns):
            by_name = {t.name: t for t in tools}
            self.assertIn("Bilal Wholesale", system)
            snapshot = by_name["review_my_stock"].run({})["listings"]
            self.assertEqual(snapshot[0]["product"], "Milk Pack 1L (carton of 12)")
            outcome = by_name["propose_actions"].run({"actions": [
                {"type": "accept", "deal_id": deal["id"], "reason": "Six days left."},
                {"type": "accept", "deal_id": 424242, "reason": "made up"},
            ]})
            self.assertEqual(len(outcome["rejected"]), 1)
            return "Accept the milk offer."

        with mock.patch.object(llm, "get_config", return_value=llm.Config("gemini", "AQ.test")), \
                mock.patch.object(llm, "run_agent", side_effect=fake_agent):
            result = agents.run_clearance(BILAL)
        self.assertEqual((result["source"], result["summary"]), ("Gemini", "Accept the milk offer."))
        self.assertEqual([p["kind"] for p in result["proposals"]], ["accept"])

    def test_ai_failure_falls_back_to_rules(self):
        with mock.patch.object(llm, "get_config", return_value=llm.Config("gemini", "AQ.test")), \
                mock.patch.object(llm, "run_agent", side_effect=llm.AIError("The free Gemini quota is used up.")):
            result = agents.run_clearance(BILAL)
        self.assertEqual(result["source"], "rules")
        self.assertIn("quota", result["notice"])
        self.assertTrue(result["proposals"])


class BuyerAgentTests(AgentTestCase):
    def test_search_finds_other_sellers_and_marks_offers(self):
        results = agents.search_market(ALI, "juice drink")
        products = [r["product"] for r in results]
        self.assertIn("Fruit Juice 1L (carton of 12)", products)
        self.assertNotIn("Soft Drink 1.5L (carton of 6)", products)  # Ali's own listing
        juice = next(r for r in results if r["product"].startswith("Fruit Juice"))
        self.assertTrue(juice["you_already_offered"])
        cheap = agents.search_market(ALI, "", max_price=300)
        self.assertTrue(cheap and all(r["asking_price"] <= 300 for r in cheap))
        with self.assertRaises(ValueError):
            agents.search_market(ALI, "juice", city="Atlantis")

    def test_offer_validation(self):
        biscuits = db.get_listing(listing_id("Cream Biscuits"))
        with self.assertRaises(ValueError):
            agents.validate_offer({"listing_id": listing_id("Soft Drink"), "type": "cash", "units": 1}, ALI)
        with self.assertRaises(ValueError):  # Ali already has a live offer on the juice
            agents.validate_offer({"listing_id": listing_id("Fruit Juice"), "type": "cash", "units": 1}, ALI)
        with self.assertRaises(ValueError):
            agents.validate_offer({"listing_id": biscuits["id"], "type": "cash", "units": biscuits["qty"] + 1}, ALI)
        with self.assertRaises(ValueError):
            agents.validate_offer({"listing_id": biscuits["id"], "type": "swap", "units": 5}, ALI)

    def test_approved_offer_creates_a_deal(self):
        biscuits = listing_id("Cream Biscuits")
        proposal = agents.validate_offer({"listing_id": biscuits, "type": "cash", "units": 10,
                                          "price_per_unit": 500, "reason": "Cheapest biscuits."}, ALI)
        self.assertEqual((proposal["kind"], proposal["params"]["price"]), ("offer", 500))
        ok, message = agents.approve(proposal, ALI)
        self.assertTrue(ok, message)
        deal = next(d for d in db.get_deals(ALI["wa"], "Buyer") if d["listing_id"] == biscuits)
        self.assertEqual((deal["offered_price"], deal["requested_qty"], deal["status"]), (500, 10, "Open"))
        # A second offer on the same listing is refused
        self.assertFalse(agents.approve(dict(proposal, status="pending"), ALI)[0])

    def test_assistant_without_a_key_searches(self):
        chat = [{"role": "user", "content": "biscuits"}]
        reply = agents.run_buying_assistant(ALI, chat)
        self.assertEqual((reply["role"], reply["source"]), ("assistant", "rules"))
        found = [db.get_listing(i)["product"] for i in reply["listings"]]
        self.assertTrue(found and all("Biscuits" in p for p in found))

    def test_history_keeps_earlier_offers(self):
        chat = [
            {"role": "assistant", "content": "Hi"},
            {"role": "user", "content": "biscuits"},
            {"role": "assistant", "content": "Drafted one.", "proposals": [
                {"title": "Cream Biscuits from Haji", "detail": "10 × Rs 500", "status": "done"}]},
            {"role": "user", "content": "and juice?"},
        ]
        history = agents._history_for_model(chat)
        self.assertEqual(history[0], {"role": "user", "content": "biscuits"})
        self.assertIn("Cream Biscuits from Haji", history[1]["content"])
        self.assertIn("[done]", history[1]["content"])


if __name__ == "__main__":
    unittest.main()
