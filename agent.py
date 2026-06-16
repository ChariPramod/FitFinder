"""
agent.py

The FitFindr planning loop. Orchestrates the three tools in response to a
natural language user query, passing state between them via a session dict.

Usage:
    from agent import run_agent
    from utils.data_loader import get_example_wardrobe

    result = run_agent(
        query="vintage graphic tee under $30, size M",
        wardrobe=get_example_wardrobe(),
    )
    print(result["fit_card"])
    print(result["error"])   # None on success
"""

import re

from tools import (
    search_listings,
    suggest_outfit,
    create_fit_card,
    compare_price,
    get_trending_tags,
)


# -- session state -----------------------------------------------------------

def _new_session(query: str, wardrobe: dict) -> dict:
    """Initialize and return a fresh session dict for one user interaction."""
    return {
        "query": query,
        "parsed": {},
        "search_results": [],
        "selected_item": None,
        "wardrobe": wardrobe,
        "outfit_suggestion": None,
        "fit_card": None,
        "price_assessment": None,   # stretch: compare_price output
        "fallback_used": None,      # stretch: which filter was relaxed on retry
        "trending": None,           # stretch: get_trending_tags output
        "error": None,
    }


# -- query parsing -----------------------------------------------------------

_PRICE_PATTERNS = [
    # "under $30", "below 30", "less than $30"
    re.compile(r"(?:under|below|less\s+than)\s*\$?\s*(\d+(?:\.\d+)?)", re.IGNORECASE),
    # "$30 or less"
    re.compile(r"\$?\s*(\d+(?:\.\d+)?)\s*(?:or\s+less|max(?:imum)?)", re.IGNORECASE),
]

_SIZE_PATTERN = re.compile(
    r"\bsize\s+([A-Za-z0-9./]+)",
    re.IGNORECASE,
)


def _parse_query(query: str) -> dict:
    """
    Regex parse a query into description / size / max_price.

    Captures "under $30" / "below 30" / "less than $30" / "$30 or less"
    for price, "size M" / "size 8" for size, and uses whatever item-focused
    text remains as the description.
    """
    text = query or ""
    max_price: float | None = None
    for pat in _PRICE_PATTERNS:
        m = pat.search(text)
        if m:
            max_price = float(m.group(1))
            text = pat.sub("", text)
            break

    size: str | None = None
    m = _SIZE_PATTERN.search(text)
    if m:
        size = m.group(1).strip()
        text = _SIZE_PATTERN.sub("", text)

    # Clean up leftover punctuation/whitespace; treat as the description.
    description = re.sub(r"\s+", " ", text).strip(" ,.;:")
    return {"description": description, "size": size, "max_price": max_price}


# -- planning loop -----------------------------------------------------------

def run_agent(query: str, wardrobe: dict) -> dict:
    """
    Main agent entry point. Runs the FitFindr planning loop for a single
    user interaction and returns the completed session dict.

    Returns the session dict after the interaction completes. Check
    session["error"] first — if it is not None, the interaction ended early
    and outfit_suggestion / fit_card will be None.
    """
    # Step 1 — fresh session
    session = _new_session(query, wardrobe)

    # Step 2 — parse the query
    parsed = _parse_query(query)
    session["parsed"] = parsed

    # Step 3 — search
    results = search_listings(
        description=parsed["description"],
        size=parsed["size"],
        max_price=parsed["max_price"],
    )
    session["search_results"] = results

    # Step 4 — branch on empty results (planning loop's key decision)
    # Stretch: retry with loosened constraints before giving up.
    if not results:
        retry_plan = []
        if parsed["size"] is not None:
            retry_plan.append(("dropped the size filter", None, parsed["max_price"]))
        if parsed["max_price"] is not None:
            retry_plan.append(("dropped the price filter", parsed["size"], None))
        if parsed["size"] is not None and parsed["max_price"] is not None:
            retry_plan.append(("dropped both size and price filters", None, None))

        for label, retry_size, retry_max in retry_plan:
            retry_results = search_listings(
                description=parsed["description"],
                size=retry_size,
                max_price=retry_max,
            )
            if retry_results:
                results = retry_results
                session["search_results"] = retry_results
                session["fallback_used"] = label
                break

    if not results:
        bits = [f'"{parsed["description"]}"' if parsed["description"] else "your query"]
        if parsed["size"]:
            bits.append(f'at size {parsed["size"]}')
        if parsed["max_price"] is not None:
            bits.append(f'under ${parsed["max_price"]:.0f}')
        scope = " ".join(bits)
        session["error"] = (
            f"No listings matched {scope}, even after relaxing size and price. "
            "Try broader keywords (e.g. 'graphic tee' instead of 'designer "
            "ballgown')."
        )
        return session

    # Step 5 — pick the top result
    session["selected_item"] = results[0]

    # Stretch — price assessment against comparable listings
    session["price_assessment"] = compare_price(session["selected_item"])

    # Stretch — trending tags derived from the catalog (NOT a live source)
    session["trending"] = get_trending_tags(size=parsed["size"], top_n=5)

    # Step 6 — outfit suggestion (LLM)
    session["outfit_suggestion"] = suggest_outfit(
        new_item=session["selected_item"],
        wardrobe=wardrobe,
    )

    # Step 7 — fit card (LLM, raised temperature)
    session["fit_card"] = create_fit_card(
        outfit=session["outfit_suggestion"],
        new_item=session["selected_item"],
    )

    return session


# -- CLI test ----------------------------------------------------------------

if __name__ == "__main__":
    from utils.data_loader import get_example_wardrobe

    print("=== Happy path: graphic tee ===\n")
    session = run_agent(
        query="looking for a vintage graphic tee under $30",
        wardrobe=get_example_wardrobe(),
    )
    if session["error"]:
        print(f"Error: {session['error']}")
    else:
        print(f"Parsed: {session['parsed']}")
        print(f"Found: {session['selected_item']['title']}")
        print(f"\nOutfit: {session['outfit_suggestion']}")
        print(f"\nFit card: {session['fit_card']}")

    print("\n\n=== No-results path ===\n")
    session2 = run_agent(
        query="designer ballgown size XXS under $5",
        wardrobe=get_example_wardrobe(),
    )
    print(f"Parsed: {session2['parsed']}")
    print(f"Error message: {session2['error']}")
    print(f"outfit_suggestion is None: {session2['outfit_suggestion'] is None}")
    print(f"fit_card is None: {session2['fit_card'] is None}")
