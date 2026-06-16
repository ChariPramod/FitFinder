"""
Tool-level tests for FitFindr.

These tests exercise the deterministic logic of each tool without spending
LLM credits. The empty-outfit guard for create_fit_card and the empty-wardrobe
branch for suggest_outfit both short-circuit before any LLM call.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import (  # noqa: E402
    search_listings,
    suggest_outfit,
    create_fit_card,
    compare_price,
    get_trending_tags,
)
from utils.data_loader import (  # noqa: E402
    get_empty_wardrobe,
    load_listings,
)


# -- search_listings ---------------------------------------------------------

def test_search_returns_results():
    results = search_listings("vintage graphic tee", size=None, max_price=50)
    assert isinstance(results, list)
    assert len(results) > 0


def test_search_empty_results():
    # No XXS items in the dataset and nothing under $5 in "designer ballgown" land.
    results = search_listings("designer ballgown", size="XXS", max_price=5)
    assert results == []  # empty list, never None, never an exception


def test_search_price_filter_inclusive():
    results = search_listings("jacket", size=None, max_price=42)
    assert all(item["price"] <= 42 for item in results)
    # Inclusive ceiling: a $42 jacket should be included.
    titles = {item["title"] for item in results}
    assert "Denim Jacket — Light Wash, Cropped" in titles


def test_size_token_rule_matches_compound_sizes():
    # "M" should match "M", "S/M", and "M/L" — but not "W30 L30" or "US 8".
    results = search_listings("vintage", size="M", max_price=None)
    matched_sizes = {item["size"] for item in results}
    assert any(s == "M" for s in matched_sizes)
    assert any("S/M" in s or "M/L" in s for s in matched_sizes)
    assert not any(s.startswith("W") for s in matched_sizes)
    assert not any(s.startswith("US") for s in matched_sizes)


def test_size_filter_excludes_us_shoe_sizes():
    # "8" is the shoe size token but should not be confused with letter sizing.
    # Filtering on "M" must not return shoes labeled "US 8".
    results = search_listings("vintage", size="M", max_price=None)
    assert not any("US" in item["size"] for item in results)


def test_search_drops_score_zero_listings():
    # Random gibberish keywords should give zero overlap on all items.
    results = search_listings("zzzqqqxxx", size=None, max_price=None)
    assert results == []


# -- suggest_outfit ----------------------------------------------------------

def test_suggest_outfit_handles_empty_wardrobe():
    """
    Empty wardrobe must not raise and must return a non-empty string. This
    test does call the LLM; if Groq is unreachable the fallback string is
    also non-empty, so the assertion still holds.
    """
    listings = load_listings()
    sample_item = listings[0]
    out = suggest_outfit(sample_item, get_empty_wardrobe())
    assert isinstance(out, str)
    assert len(out.strip()) > 0


# -- create_fit_card ---------------------------------------------------------

def test_create_fit_card_empty_outfit_returns_error_string():
    listings = load_listings()
    sample_item = listings[0]
    out = create_fit_card("", sample_item)
    assert isinstance(out, str)
    assert "outfit" in out.lower()  # the guard mentions the missing outfit


def test_create_fit_card_whitespace_outfit_returns_error_string():
    listings = load_listings()
    sample_item = listings[0]
    out = create_fit_card("   \n\t  ", sample_item)
    assert isinstance(out, str)
    assert "outfit" in out.lower()


# -- compare_price (stretch) -------------------------------------------------

def test_compare_price_returns_required_keys():
    listings = load_listings()
    result = compare_price(listings[0])
    assert set(result.keys()) == {"verdict", "median_price", "comparable_count", "message"}
    assert result["verdict"] in {"good_deal", "fair", "high", "insufficient_data"}


def test_compare_price_flags_overpriced_item():
    # Mutate a sample listing's price to 5x its real price — should be "high".
    listings = load_listings()
    sample = dict(listings[0])
    sample["price"] = sample["price"] * 5
    result = compare_price(sample)
    assert result["verdict"] == "high"
    assert result["comparable_count"] >= 2


def test_compare_price_handles_unknown_item():
    # Missing price + category should fall to insufficient_data, not raise.
    result = compare_price({"id": "fake", "title": "Mystery item"})
    assert result["verdict"] == "insufficient_data"
    assert result["comparable_count"] == 0


# -- get_trending_tags (stretch) ---------------------------------------------

def test_trending_tags_returns_required_shape():
    result = get_trending_tags(size=None, top_n=3)
    assert set(result.keys()) == {"source", "size", "tags", "message"}
    assert "not live" in result["source"].lower()
    assert len(result["tags"]) <= 3


def test_trending_tags_size_filter_narrows_results():
    full = get_trending_tags(size=None, top_n=5)
    sized = get_trending_tags(size="M", top_n=5)
    # The total tag count across size-M listings must be <= the total count
    # across all listings.
    assert sum(c for _, c in sized["tags"]) <= sum(c for _, c in full["tags"])
    assert sized["size"] == "M"


def test_trending_tags_handles_no_matches():
    # A size that no listing carries should give empty tags + a clear message.
    result = get_trending_tags(size="QQQ", top_n=5)
    assert result["tags"] == []
    assert "not enough" in result["message"].lower()
