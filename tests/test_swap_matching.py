import unittest

import swap_matching as sm


def listing(id, product, category="FMCG / Grocery", swap_wanted="", days_left=10):
    return {"id": id, "product": product, "category": category, "swap_wanted": swap_wanted, "days_left": days_left}


class KeywordTests(unittest.TestCase):
    def test_plural_and_container_words(self):
        self.assertEqual(sm.keywords("Biscuits (box of 36)"), {"biscuit"})
        self.assertEqual(sm.keywords("Water bottles"), {"water"})
        self.assertEqual(sm.keywords("Paracetamol 500mg"), {"paracetamol"})

    def test_phrases_split_on_or_and_commas(self):
        texts = [text for text, _ in sm.wanted_phrases("Cooking oil or tea, biscuits")]
        self.assertEqual(texts, ["cooking oil", "tea", "biscuits"])

    def test_every_word_of_a_phrase_must_match(self):
        oil = listing(1, "Cooking Oil 1L pouch")
        self.assertEqual(sm.matched_terms("Cooking oil", oil), ["cooking oil"])
        self.assertEqual(sm.matched_terms("Olive oil", oil), [])

    def test_category_words_count(self):
        syrup = listing(1, "Cough Syrup 120ml", "Pharmacy / OTC")
        self.assertEqual(sm.matched_terms("Any OTC syrups", syrup), ["any otc syrups"])

    def test_container_words_do_not_cause_false_matches(self):
        vitamins = listing(1, "Vitamin C 500mg (bottle of 60)", "Pharmacy / OTC")
        self.assertEqual(sm.matched_terms("Water bottles", vitamins), [])


class FindMatchesTests(unittest.TestCase):
    def test_mutual_match_ranks_first(self):
        mine = [listing(1, "Soft Drink 1.5L", "Beverages", swap_wanted="Biscuits")]
        others = [
            listing(10, "Fruit Juice 1L", "Beverages", swap_wanted="Soft drinks"),          # they want mine
            listing(11, "Cream Biscuits", swap_wanted="Soft drinks", days_left=20),         # both ways
            listing(12, "Wheat Flour Biscuits", swap_wanted="Tea"),                         # I want theirs
            listing(13, "Laundry Powder", "Household"),                                     # nothing
        ]
        matches = sm.find_matches(mine, others)
        self.assertEqual([m["listing"]["id"] for m in matches], [11, 10, 12])
        self.assertTrue(matches[0]["mutual"])
        self.assertEqual(matches[1]["they_want"][0]["id"], 1)
        self.assertEqual(matches[2]["i_want_for"][0]["id"], 1)

    def test_no_listings_no_matches(self):
        self.assertEqual(sm.find_matches([], [listing(1, "Tea", swap_wanted="Milk")]), [])


if __name__ == "__main__":
    unittest.main()
