"""Keyword matching between what sellers have and what they would swap for.

Pure functions only (no database, no Streamlit) so they are easy to test.

A seller writes free text in "Would swap for", e.g. "Cooking oil or tea".
That text is split into phrases ("cooking oil", "tea"). A phrase matches a
listing when every keyword in the phrase appears in the listing's product
name or category. Container words such as "box" or "carton" are ignored, so
"water bottles" matches "Mineral Water 1.5L" but not "Vitamin C (bottle of 60)".
"""
from __future__ import annotations

import re

PHRASE_SPLIT = re.compile(r",|;|/|\+|&|\bor\b|\band\b", re.IGNORECASE)
WORD = re.compile(r"[a-z]+")

STOPWORDS = {
    "any", "all", "some", "other", "the", "for", "with", "and", "or", "of", "new",
    "item", "items", "stock", "goods", "product", "products", "brand", "brands",
    "pack", "box", "carton", "bottle", "pouch", "sachet", "bag", "strip", "tin",
    "can", "jar", "pcs", "piece", "unit", "dozen", "case", "crate", "tray",
    "gram", "litre", "liter", "ltr", "kgs",
}


def stem(word: str) -> str:
    """Very small English stemmer: biscuits -> biscuit, boxes -> box."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def keywords(text: str) -> set[str]:
    """Meaningful stemmed words in text (numbers and sizes like 500mg are dropped)."""
    words = (stem(w) for w in WORD.findall((text or "").lower()) if len(w) >= 3)
    return {w for w in words if w not in STOPWORDS}


def wanted_phrases(swap_wanted: str) -> list[tuple[str, set[str]]]:
    """Split "Cooking oil or tea" into [("cooking oil", {"cooking", "oil"}), ("tea", {"tea"})]."""
    phrases = []
    for part in PHRASE_SPLIT.split(swap_wanted or ""):
        words = keywords(part)
        if words:
            phrases.append((" ".join(part.split()).lower(), words))
    return phrases


def listing_words(listing: dict) -> set[str]:
    return keywords(f"{listing.get('product', '')} {listing.get('category', '')}")


def matched_terms(swap_wanted: str, listing: dict) -> list[str]:
    """Phrases from swap_wanted that the listing satisfies (empty list = no match)."""
    words = listing_words(listing)
    return [text for text, needed in wanted_phrases(swap_wanted) if needed <= words]


def find_matches(my_listings: list[dict], other_listings: list[dict]) -> list[dict]:
    """Swap opportunities between my stock and other sellers' stock.

    For every other listing returns who wants what:
      they_want   - my listings that the other seller said they would swap for
      i_want_for  - my listings whose "would swap for" text matches their product
    A match is "mutual" when both lists are non-empty. Best matches come first.
    """
    matches = []
    for theirs in other_listings:
        they_want, i_want_for, terms = [], [], []
        for mine in my_listings:
            hit = matched_terms(theirs.get("swap_wanted", ""), mine)
            if hit:
                they_want.append(mine)
                terms.extend(hit)
            hit = matched_terms(mine.get("swap_wanted", ""), theirs)
            if hit:
                i_want_for.append(mine)
                terms.extend(hit)
        if they_want or i_want_for:
            mutual = bool(they_want and i_want_for)
            matches.append({
                "listing": theirs,
                "they_want": they_want,
                "i_want_for": i_want_for,
                "terms": sorted(set(terms)),
                "mutual": mutual,
                "score": (2 if mutual else 0) + (1 if they_want else 0),
            })
    matches.sort(key=lambda m: (-m["score"], m["listing"].get("days_left", 0)))
    return matches
