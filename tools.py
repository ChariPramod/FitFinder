"""
tools.py

The three required FitFindr tools. Each tool is a standalone function that
can be called and tested independently before being wired into the agent loop.

Tools:
    search_listings(description, size, max_price)  -> list[dict]
    suggest_outfit(new_item, wardrobe)              -> str
    create_fit_card(outfit, new_item)               -> str
"""

import os
import re

from dotenv import load_dotenv
from groq import Groq

from utils.data_loader import load_listings

load_dotenv()

_MODEL = "llama-3.3-70b-versatile"


# -- Groq client --------------------------------------------------------------

def _get_groq_client():
    """Initialize and return a Groq client using GROQ_API_KEY from .env."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError(
            "GROQ_API_KEY not set. Add it to a .env file in the project root."
        )
    return Groq(api_key=api_key)


# -- shared helpers -----------------------------------------------------------

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    """Lowercase and split on any non-alphanumeric run."""
    return _TOKEN_RE.findall((text or "").lower())


def _size_matches(query_size: str, listing_size: str) -> bool:
    """
    Token-based size match (planning.md size rule).

    Lowercase both sides, tokenize listing_size on non-alphanumerics, and
    accept the listing iff the lowercased query equals any token. So "M"
    matches "M", "S/M", "M/L" but not "W30 L30" or "US 8".
    """
    if query_size is None:
        return True
    q = query_size.strip().lower()
    if not q:
        return True
    return q in _tokenize(listing_size)


# -- Tool 1: search_listings --------------------------------------------------

def search_listings(
    description: str,
    size: str | None = None,
    max_price: float | None = None,
) -> list[dict]:
    """
    Search the mock listings dataset for items matching the description,
    optional size, and optional price ceiling.

    Returns a list of matching listing dicts sorted by relevance (best first).
    Returns [] (never None, never raises) when nothing matches.

    Scoring: tokenize `description`, count overlap against each surviving
    listing's title + description + style_tags + category + colors + brand.
    Listings with score 0 are dropped.
    """
    listings = load_listings()
    query_tokens = set(_tokenize(description))

    matches: list[tuple[int, dict]] = []
    for item in listings:
        if max_price is not None and item["price"] > max_price:
            continue
        if not _size_matches(size, item.get("size", "")):
            continue

        haystack = " ".join([
            item.get("title", ""),
            item.get("description", ""),
            " ".join(item.get("style_tags", []) or []),
            item.get("category", "") or "",
            " ".join(item.get("colors", []) or []),
            item.get("brand") or "",
        ])
        haystack_tokens = _tokenize(haystack)
        if not query_tokens:
            score = 1
        else:
            score = sum(1 for tok in haystack_tokens if tok in query_tokens)
        if score == 0:
            continue
        matches.append((score, item))

    matches.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in matches]


# -- Tool 2: suggest_outfit ---------------------------------------------------

def _format_item_for_prompt(item: dict) -> str:
    parts = [
        f"Title: {item.get('title', '')}",
        f"Category: {item.get('category', '')}",
        f"Style tags: {', '.join(item.get('style_tags', []) or [])}",
        f"Colors: {', '.join(item.get('colors', []) or [])}",
        f"Condition: {item.get('condition', '')}",
    ]
    if item.get("brand"):
        parts.append(f"Brand: {item['brand']}")
    return "\n".join(parts)


def _format_wardrobe_for_prompt(wardrobe: dict) -> str:
    lines = []
    for w in wardrobe.get("items", []) or []:
        line = f"- {w.get('name', '')} ({w.get('category', '')}, colors: {', '.join(w.get('colors', []) or [])}, style: {', '.join(w.get('style_tags', []) or [])})"
        if w.get("notes"):
            line += f"; notes: {w['notes']}"
        lines.append(line)
    return "\n".join(lines)


def suggest_outfit(new_item: dict, wardrobe: dict) -> str:
    """
    Given a thrifted item and the user's wardrobe, suggest 1-2 complete outfits.

    If wardrobe['items'] is empty, return general styling advice instead of
    crashing or returning an empty string. If the Groq call errors, return a
    short fallback string so the planning loop can still proceed.
    """
    items = (wardrobe or {}).get("items") or []
    item_block = _format_item_for_prompt(new_item or {})

    if not items:
        prompt = (
            "You are a thoughtful personal stylist. The user just found this "
            "secondhand piece but has not entered any wardrobe yet, so give "
            "general styling advice: what kinds of pieces pair well with it, "
            "what occasions/vibes it suits, and one or two specific example "
            "outfits using categories (not branded items).\n\n"
            f"Item:\n{item_block}\n\n"
            "Keep it to 3-5 sentences. Be specific and visual."
        )
    else:
        wardrobe_block = _format_wardrobe_for_prompt(wardrobe)
        prompt = (
            "You are a thoughtful personal stylist. Suggest 1-2 complete outfits "
            "that pair the new thrifted item with specific pieces the user "
            "already owns. Name the wardrobe pieces explicitly. Include a small "
            "styling detail (e.g. how to tuck, layer, or roll). Keep it to 3-5 "
            "sentences total.\n\n"
            f"New item:\n{item_block}\n\n"
            f"User's wardrobe:\n{wardrobe_block}"
        )

    try:
        client = _get_groq_client()
        response = client.chat.completions.create(
            model=_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
        )
        text = (response.choices[0].message.content or "").strip()
        if not text:
            return (
                "Couldn't generate a styling suggestion right now. Try pairing "
                "this piece with neutral basics and a contrasting shoe to start."
            )
        return text
    except Exception as exc:  # noqa: BLE001 — surfacing a fallback per spec
        return (
            f"Styling suggestion unavailable (LLM error: {type(exc).__name__}). "
            "As a starting point, pair this piece with simple basics in a "
            "neutral palette and let it be the focal point."
        )


# -- Tool 3: create_fit_card --------------------------------------------------

def create_fit_card(outfit: str, new_item: dict) -> str:
    """
    Generate a short, shareable outfit caption for the thrifted find.

    Guards an empty/whitespace outfit string by returning a descriptive error
    message string (does not raise). Uses a raised temperature so repeated
    calls produce different captions.
    """
    if not isinstance(outfit, str) or not outfit.strip():
        return (
            "Can't write a fit card without an outfit suggestion. "
            "Run suggest_outfit first and pass its result back in."
        )

    item = new_item or {}
    item_title = item.get("title", "this piece")
    item_price = item.get("price")
    item_platform = item.get("platform", "the app")
    price_str = f"${item_price:.0f}" if isinstance(item_price, (int, float)) else "a steal"

    prompt = (
        "Write a short, casual social-media-style caption (2-4 sentences) for "
        "a thrifted outfit. It should sound like an authentic OOTD post — not "
        "a product description. Mention the item name, the price, and the "
        "platform once each, naturally. Capture the vibe of the outfit "
        "suggestion in specific terms. Lowercase is fine. Avoid hashtags.\n\n"
        f"Item: {item_title}\n"
        f"Price: {price_str}\n"
        f"Platform: {item_platform}\n"
        f"Outfit suggestion: {outfit}"
    )

    try:
        client = _get_groq_client()
        response = client.chat.completions.create(
            model=_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=1.1,
            top_p=0.95,
        )
        text = (response.choices[0].message.content or "").strip()
        if not text:
            return "Fit card generation came back empty — try again in a moment."
        return text
    except Exception as exc:  # noqa: BLE001 — surfacing a fallback per spec
        return f"Fit card unavailable (LLM error: {type(exc).__name__})."


# -- Tool 4 (stretch): compare_price -----------------------------------------

def compare_price(item: dict) -> dict:
    """
    Estimate whether `item`'s price is fair relative to comparable listings.

    Comparable = same category + at least one overlapping style_tag, excluding
    the item itself. Verdict from the median of comparable prices:
      <= 0.75 * median  -> good_deal
      >= 1.25 * median  -> high
      otherwise          -> fair

    With fewer than 2 comparable listings, returns "insufficient_data" rather
    than guessing. Never raises.
    """
    item = item or {}
    item_id = item.get("id")
    item_price = item.get("price")
    category = item.get("category")
    style_tags = set(item.get("style_tags") or [])

    if not isinstance(item_price, (int, float)) or category is None:
        return {
            "verdict": "insufficient_data",
            "median_price": None,
            "comparable_count": 0,
            "message": "Not enough info on this listing to compare prices.",
        }

    listings = load_listings()
    comparables = [
        listing for listing in listings
        if listing.get("id") != item_id
        and listing.get("category") == category
        and set(listing.get("style_tags") or []) & style_tags
    ]

    if len(comparables) < 2:
        return {
            "verdict": "insufficient_data",
            "median_price": None,
            "comparable_count": len(comparables),
            "message": (
                f"Only {len(comparables)} comparable listing(s) in the dataset — "
                "not enough to judge the price."
            ),
        }

    prices = sorted(listing["price"] for listing in comparables)
    n = len(prices)
    median = (prices[n // 2] if n % 2 else (prices[n // 2 - 1] + prices[n // 2]) / 2)

    if item_price <= 0.75 * median:
        verdict = "good_deal"
        msg = (
            f"Good deal — ${item_price:.0f} is well under the median "
            f"${median:.0f} for {n} similar {category}."
        )
    elif item_price >= 1.25 * median:
        verdict = "high"
        msg = (
            f"On the high side — ${item_price:.0f} vs a median ${median:.0f} "
            f"across {n} similar {category}."
        )
    else:
        verdict = "fair"
        msg = (
            f"Fair price — ${item_price:.0f} is close to the median "
            f"${median:.0f} for {n} similar {category}."
        )

    return {
        "verdict": verdict,
        "median_price": median,
        "comparable_count": n,
        "message": msg,
    }


# -- Tool 5 (stretch): get_trending_tags -------------------------------------

def get_trending_tags(size: str | None = None, top_n: int = 5) -> dict:
    """
    Derive "trending" tags from the mock listings dataset — explicitly NOT
    from a live source. Counts style_tag frequency across listings whose
    size token-matches `size` (or across all listings if `size` is None).

    Returns a dict including a `source` field so a caller can disclose that
    this is a catalog snapshot, not a live feed. Never raises.
    """
    from collections import Counter

    listings = load_listings()
    if size is not None:
        listings = [
            listing for listing in listings
            if _size_matches(size, listing.get("size", ""))
        ]

    counter: Counter[str] = Counter()
    for listing in listings:
        for tag in listing.get("style_tags") or []:
            counter[tag] += 1

    top = counter.most_common(top_n)
    if not top:
        message = (
            f"Not enough catalog data to call any tags trending at size {size}."
            if size is not None else
            "Not enough catalog data to call any tags trending."
        )
    else:
        tags_str = ", ".join(tag for tag, _ in top)
        scope = f" at size {size}" if size is not None else ""
        message = f"Trending in our catalog{scope}: {tags_str}."

    return {
        "source": "mock-dataset frequency (catalog snapshot, not live)",
        "size": size,
        "tags": top,
        "message": message,
    }
