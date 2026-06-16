# FitFindr

A multi-tool AI agent for thrifting. You describe what you're looking for in
plain English (with optional size and price), pick whether to use the example
wardrobe or start from an empty one, and FitFindr searches the mock listings
dataset, suggests an outfit that pairs the find with your existing pieces, and
writes a short shareable caption. State flows through a single session dict so
nothing has to be re-entered between steps, and each tool handles its own
failure mode so the agent stays useful when something breaks.

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
echo "GROQ_API_KEY=your_key_here" > .env
```

`.env` is gitignored — never commit it. Get a free Groq key at
[console.groq.com](https://console.groq.com).

## Run

```bash
python app.py      # Gradio UI — open the URL shown in your terminal
python agent.py    # CLI smoke test (happy path + no-results path)
pytest tests/      # 9 tool-level tests
```

## Tool Inventory

### `search_listings(description, size, max_price) -> list[dict]`

| Parameter | Type | Meaning |
|---|---|---|
| `description` | `str` | Free-text keywords. Tokenized and scored against each listing's `title + description + style_tags + category + colors + brand`. |
| `size` | `str \| None` | Size string to filter by, or `None` to skip. Token-based match (see below). |
| `max_price` | `float \| None` | Inclusive price ceiling (`price <= max_price`), or `None` to skip. |

**Returns:** `list[dict]` — full listing dicts sorted by relevance score (highest
first). Listings with a score of 0 (no token overlap) are dropped. Returns `[]`
on no match — never `None`, never raises.

**Size-matching rule.** The dataset mixes letter sizes (`M`, `S/M`, `M/L`, `L`),
waist/inseam (`W30 L30`, `W29`), US shoe sizes (`US 8`, `US 8.5`), and one-size
labels. A naive substring match would treat the `8` in `US 8` as a size match
for `8`. The rule used here: lowercase both sides, split the listing's size on
non-alphanumeric characters into tokens, and keep the listing iff the lowercased
query equals any token. So `size="M"` matches `{M, S/M, M/L}` and correctly
excludes `W30 L30` and `US 8`. Verified by
`tests/test_tools.py::test_size_filter_excludes_us_shoe_sizes`.

### `suggest_outfit(new_item, wardrobe) -> str`

| Parameter | Type | Meaning |
|---|---|---|
| `new_item` | `dict` | A listing dict — `title`, `category`, `colors`, `style_tags`, `condition` (and `brand` if present) are formatted into the prompt. |
| `wardrobe` | `dict` | A wardrobe dict with an `items` list. May be empty. |

**Returns:** `str` — a 3–5 sentence styling suggestion. Calls Groq
`llama-3.3-70b-versatile` at temperature 0.7. If `wardrobe["items"]` is empty,
switches to a general-styling-advice prompt instead of a wardrobe-pairing one.

### `create_fit_card(outfit, new_item) -> str`

| Parameter | Type | Meaning |
|---|---|---|
| `outfit` | `str` | The string returned by `suggest_outfit`. |
| `new_item` | `dict` | The listing dict — `title`, `price`, `platform` are woven into the caption once each. |

**Returns:** `str` — a casual 2–4 sentence social-media-style caption. Calls
Groq `llama-3.3-70b-versatile` at temperature 1.1 with top_p 0.95, so repeated
calls on the same input produce different captions. If `outfit` is empty or
whitespace-only, returns a descriptive guard string instead of calling the LLM
or raising.

## Planning Loop

`run_agent(query, wardrobe)` is a conditional sequence driven by the contents
of the `session` dict, not a fixed three-step pipeline:

1. `_new_session(query, wardrobe)` initializes the session.
2. `_parse_query(query)` regex-extracts `max_price` (from `under $X` /
   `below X` / `less than $X` / `$X or less`), `size` (from `size X`), and
   uses the remaining text as `description`. Result stored in
   `session["parsed"]`.
3. `search_listings(...)` runs against the parsed parameters. Result stored
   in `session["search_results"]`.
4. **Branch.** If `search_results` is empty: write an actionable message into
   `session["error"]` (naming what was searched and suggesting concrete
   adjustments) and **return the session immediately**. `suggest_outfit` and
   `create_fit_card` are not called; `outfit_suggestion` and `fit_card` stay
   `None`.
5. Otherwise: `session["selected_item"] = search_results[0]` (top-ranked
   match).
6. `suggest_outfit(selected_item, wardrobe)` → `session["outfit_suggestion"]`.
7. `create_fit_card(outfit_suggestion, selected_item)` → `session["fit_card"]`.
8. Return the session.

What makes this a planning loop and not a script is step 4: the agent's
behavior visibly differs between a query that matches (three panels populate)
and one that doesn't (only an error message). See M5 examples below.

```
User query + wardrobe
        │
        ▼
run_agent() → _new_session()
        │
        ▼
_parse_query  ─► session["parsed"] = {description, size, max_price}
        │
        ▼
search_listings ─► session["search_results"]
        │
        ├──── results == []  ──► session["error"] set, return session ✗
        │
        ▼  results found
session["selected_item"] = results[0]
        │
        ▼
suggest_outfit(selected_item, wardrobe)
        │   (wardrobe empty? switch to general-advice prompt)
        ▼
session["outfit_suggestion"]
        │
        ▼
create_fit_card(outfit_suggestion, selected_item)
        │   (outfit empty? return guard string)
        ▼
session["fit_card"]
        │
        ▼
return session  ─►  app.handle_query maps to 3 Gradio panels
```

## State Management

A single `session` dict (built by `_new_session`) is the source of truth for
the whole interaction. Each tool reads its inputs from the session and writes
its outputs back — nothing is re-prompted to the user mid-flow and no values
are hardcoded between steps:

| Session key | Set by | Read by |
|---|---|---|
| `query` | `_new_session` | `_parse_query` |
| `parsed` (`description`/`size`/`max_price`) | `_parse_query` | `search_listings` call |
| `search_results` | `search_listings` | branch check + `selected_item` |
| `selected_item` | branch step | `suggest_outfit`, `create_fit_card`, app listing panel |
| `wardrobe` | `_new_session` | `suggest_outfit` |
| `outfit_suggestion` | `suggest_outfit` | `create_fit_card`, app outfit panel |
| `fit_card` | `create_fit_card` | app fit-card panel |
| `error` | branch step (only on empty search) | app, signals early termination |

You can see state flowing in the M4 CLI output: the selected item's title
(`Graphic Tee — 2003 Tour Bootleg Style`) appears verbatim in
`session["outfit_suggestion"]` (`pairing the Graphic Tee with the Baggy
straight-leg jeans...`) and again in `session["fit_card"]` (`graphic tee -
2003 tour bootleg style on depop for $24`). The outfit's phrasing (`baggy
straight-leg jeans and black combat boots for a grunge-inspired look`)
propagates into the caption.

## Error Handling

| Tool | Failure mode | What the agent does | Concrete example from testing |
|---|---|---|---|
| `search_listings` | No listings match the description / size / price filter | Tool returns `[]`. The planning loop writes a specific message into `session["error"]` and returns early; `suggest_outfit` is **not** called. | M5 trigger: `search_listings('designer ballgown', size='XXS', max_price=5)` → `[]`. Full agent on the same impossible query produced: *"No listings matched 'designer ballgown' at size XXS under $5. Try loosening the filters — raise the budget, drop the size filter, or use broader keywords (e.g. 'graphic tee' instead of 'designer ballgown')."* and confirmed `session["outfit_suggestion"]` / `session["fit_card"]` were both `None`. |
| `suggest_outfit` | `wardrobe["items"]` is empty (brand-new user) | Tool detects the empty list and switches from a wardrobe-pairing prompt to a general-styling-advice prompt instead of crashing or returning `""`. Flow continues to `create_fit_card` normally. | M5 trigger: `suggest_outfit(results[0], get_empty_wardrobe())` returned a 5-sentence string ("This graphic tee is perfect for adding a grunge touch to your outfits, pairing well with distressed denim jeans..."). |
| `create_fit_card` | `outfit` is `""` or whitespace-only | Tool guards the input before any LLM call and returns a descriptive error string. | M5 trigger: `create_fit_card('', results[0])` returned *"Can't write a fit card without an outfit suggestion. Run suggest_outfit first and pass its result back in."* |

Both LLM-backed tools additionally wrap the Groq call in a try/except so an
API error returns a short fallback string instead of propagating an
exception. The complete raw outputs from M5 triggers are saved in
`docs/m5_failure_outputs.txt`.

## Testing

```bash
pytest tests/
```

9 tests in `tests/test_tools.py`:

- `test_search_returns_results` — positive path returns a non-empty list.
- `test_search_empty_results` — impossible query returns `[]` (not an
  exception).
- `test_search_price_filter_inclusive` — `price <= max_price`, and a listing
  exactly at the cap is included.
- `test_size_token_rule_matches_compound_sizes` — `size="M"` returns items
  labeled `M`, `S/M`, and `M/L`.
- `test_size_filter_excludes_us_shoe_sizes` — `size="M"` does not return items
  labeled `US 8` / `US 9` etc.
- `test_search_drops_score_zero_listings` — gibberish query returns `[]`.
- `test_suggest_outfit_handles_empty_wardrobe` — empty wardrobe returns a
  non-empty string (no crash, no empty return).
- `test_create_fit_card_empty_outfit_returns_error_string` — empty outfit
  triggers the guard string.
- `test_create_fit_card_whitespace_outfit_returns_error_string` — `"   \n\t "`
  also triggers the guard.

The two `create_fit_card` empty-input tests do not hit the network — the
guard short-circuits before any Groq call, so they're fast and free.

## AI Usage

### Instance 1 — implementing `search_listings`

**Tool used:** Claude. **Input I gave:** the Tool 1 spec block from
`planning.md`, including the explicit token-based size-matching rule, the
inclusive-price contract, the empty-list return contract, and the keyword-
overlap scoring approach. **What it produced:** a draft implementation that
loaded listings, filtered by price and size, scored remaining listings, and
returned sorted matches. **What I changed before using it:** the first draft
used naive `query_size.lower() in listing_size.lower()` for the size filter,
which would have let `size="8"` match `"US 8"` and `"US 8.5"` indistinguishably
and `size="M"` match `"medium"` substrings that weren't size tokens. I
replaced it with the planning.md token rule (lowercase both sides, regex-
tokenize the listing size on `[a-z0-9]+`, accept iff the lowercased query
equals any token) and wrote
`tests/test_tools.py::test_size_filter_excludes_us_shoe_sizes` to lock the
behavior down.

### Instance 2 — implementing `run_agent` and the planning loop

**Tool used:** Claude. **Input I gave:** the Architecture mermaid diagram and
the Planning Loop + State Management sections from `planning.md`, plus the
`run_agent` stub with its numbered TODOs. **What it produced:** a draft that
parsed the query, called the three tools in sequence, and stored each tool's
output in the session. **What I changed before using it:** the first draft
called `suggest_outfit` and `create_fit_card` unconditionally and only wrote
the error message after — meaning on the no-results path the LLM still ran
twice on empty input. I restructured the function to early-`return` from the
empty-results branch before any LLM call and confirmed via the M5 full-agent
trigger that `session["outfit_suggestion"]` and `session["fit_card"]` stay
`None` on impossible queries. I also generated the `_parse_query` regexes
locally to match the four price phrasings called out in planning.md's
"Query parsing approach" trade-off note.

## Stretch Features

All four stretch features from project.md are implemented. Their specs are in
`planning.md`; here's what the user sees.

### Price comparison (`compare_price`)
Called automatically right after `selected_item` is set. Compares the chosen
item against other listings in the same `category` with at least one
overlapping `style_tag`. The verdict (`good_deal` / `fair` / `high` /
`insufficient_data`) appears as a one-liner in the listing panel — e.g.
"💰 Fair price — $24 is close to the median $20 for 12 similar tops." Stored
in `session["price_assessment"]`. Tests:
`test_compare_price_returns_required_keys`,
`test_compare_price_flags_overpriced_item`,
`test_compare_price_handles_unknown_item`.

### Retry with loosened constraints (planning-loop change)
When `search_listings` returns `[]`, `run_agent` now tries up to three
fallbacks — drop size, drop price, drop both — before declaring failure.
The first retry that returns results wins; the loop records which filter
was dropped in `session["fallback_used"]` and the UI shows
"⚙️ Adjusted: dropped the size filter to find any matches." The planning-loop
section of `planning.md` and its mermaid diagram have been updated to
reflect this change.

### Style profile memory (persisted wardrobe)
A third wardrobe choice — "Saved wardrobe" — and a "Save current wardrobe"
button are wired into the UI. Save writes to `data/saved_wardrobe.json`
(gitignored). Load reads it; on a missing or malformed file, the agent falls
back to the empty wardrobe and tells the user how to create one. Implemented
in `utils/data_loader.py::save_wardrobe` / `load_wardrobe`.

### Trend awareness (`get_trending_tags`) — mock-dataset frequency
Per the project constraint, this tool does **not** scrape a live site. It
counts `style_tag` frequency across listings whose size token-matches the
user's parsed size and returns the top N. The UI surfaces it as
"📈 Trending in our catalog at size M: vintage, cottagecore, earth tones,
classic, minimal." The `source` field on the result names the data origin
explicitly so users can't mistake it for a live feed. Tests:
`test_trending_tags_returns_required_shape`,
`test_trending_tags_size_filter_narrows_results`,
`test_trending_tags_handles_no_matches`.

## Spec Reflection

A few things I'd revisit if I had more time:

- **Token-overlap scoring is order-blind.** `"vintage graphic tee"` ranks
  `lst_006` (Graphic Tee — 2003 Tour Bootleg Style) above `lst_033` (Vintage
  Band Tee) because `graphic` happens to appear three times in lst_006's
  haystack vs twice in lst_033's. Both are valid matches, but if a user
  emphasizes a specific word (e.g. `"vintage"`), there's no signal that
  matches with the *first* token should weigh more.
- **Query parsing is regex, not semantic.** A phrasing like
  `"around 30 bucks"` won't extract a price; the spec already calls this out
  as a trade-off and suggests swapping in an LLM extraction call if it gets
  brittle, but I haven't measured how often regex parsing fails on real
  phrasings.
- **`create_fit_card` variation is "different enough" rather than measured.**
  Temperature 1.1 with top_p 0.95 produces distinguishable captions but the
  openings still gravitate to similar phrasings ("i just scored…" / "i've been
  wearing…"). A real fix would seed the prompt with a randomly selected
  caption style each call.

## Demo Video

⚠ **Not recorded — to be done manually.** A 3–5 minute demo should show:
(1) a complete happy-path interaction in the Gradio UI showing all three
panels populate, (2) a moment where state passing between tools is visible or
narrated, and (3) at least one triggered failure with the agent's graceful
response. The M5 failure outputs in `docs/m5_failure_outputs.txt` cover (3)
in text form and can be screen-shared during the demo.
