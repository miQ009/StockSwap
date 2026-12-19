import unittest

import ai_recommendations


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.inventory = {
            "product_name": "Milk",
            "category": "Beverages",
            "quantity": 100,
            "original_price": 100.0,
            "days_remaining": 5,
            "seller_city": "Karachi",
            "target_areas": ["Karachi", "Lahore"],
        }

    def test_near_expiry_rule_is_high_urgency(self):
        result = ai_recommendations.rule_based_recommendation(self.inventory)
        self.assertEqual(result["urgency"], "High")
        self.assertGreater(result["recommended_discount_percent"], 0)
        self.assertEqual(
            result["quantity_to_list"] + result["quantity_to_hold"],
            self.inventory["quantity"],
        )

    def test_expired_inventory_is_not_for_sale(self):
        inventory = dict(self.inventory, days_remaining=0)
        result = ai_recommendations.rule_based_recommendation(inventory)
        self.assertEqual(result["quantity_to_list"], 0)
        self.assertEqual(result["quantity_to_hold"], inventory["quantity"])
        self.assertEqual(result["recommended_selling_price"], 0)

    def test_missing_target_area_is_explained(self):
        inventory = dict(self.inventory, target_areas=[])
        result = ai_recommendations.rule_based_recommendation(inventory)
        self.assertIn("No target area", result["suggested_target_area"])
        self.assertIn("sufficient area", result["explanation"].lower())

    def test_validate_rejects_expired_sale(self):
        inventory = dict(self.inventory, days_remaining=0)
        with self.assertRaises(ValueError):
            ai_recommendations.validate_recommendation(
                {
                    "recommended_discount_percent": 10,
                    "recommended_selling_price": 90,
                    "quantity_to_list": 100,
                    "quantity_to_hold": 0,
                    "suggested_target_area": "Karachi",
                    "urgency": "High",
                    "explanation": "Test",
                },
                inventory,
            )


if __name__ == "__main__":
    unittest.main()
