# FitFindr — planning.md

> Complete this document before writing any implementation code.
> Your spec and agent diagram are what you'll use to direct AI tools (Claude, Copilot, etc.) to generate your implementation — the more specific they are, the more useful the generated code will be.
> Your planning.md will be reviewed as part of your submission.
> Update it before starting any stretch features.

---

## Tools

List every tool your agent will use. For each tool, fill in all four fields.
You must have at least 3 tools. The three required tools are listed — add any additional tools below them.

### Tool 1: search_listings

**What it does:**
Searches the 40-item mock listings dataset (`data/listings.json`, loaded via `load_listings()`) for items that match the user's keyword description, then applies optional size and price filters and returns the matches ranked by relevance.

**Input parameters:**

- `description` (str): Free-text keywords describing the item, e.g. `"vintage graphic tee"`. Tokenized and scored against each listing.
- `size` (str | None): Size string to filter by, or `None` to skip size filtering. Matching is case-insensitive and token-based (see size rule below), so `"M"` matches `"M"`, `"S/M"`, and `"M/L"` but not `"W30 L30"` or `"US 8"`.
- `max_price` (float | None): Inclusive price ceiling (`price <= max_price`), or `None` to skip price filtering.

**Size-matching rule (important, because the dataset sizes are inconsistent):**
The dataset mixes letter sizes (`"M"`, `"S/M"`, `"M/L"`, `"L"`), waist/inseam (`"W30 L30"`, `"W29"`), US shoe sizes (`"US 8"`, `"US 8.5"`), and one-size labels (`"One Size (adjustable)"`). Rule: lowercase both sides, split the listing's size field on non-alphanumeric characters into tokens, and keep the listing if the lowercased query size equals any token. This makes `"m"` match `{s, m}` and `{m, l}` while correctly excluding waist/shoe sizes.

**What it returns:**
A `list[dict]` of full listing dictionaries (each with `id`, `title`, `description`, `category`, `style_tags`, `size`, `condition`, `price`, `colors`, `brand`, `platform`), sorted by relevance score (highest first). Listings with a relevance score of 0 are dropped. Returns an empty list `[]` when nothing matches — never `None`, never an exception.

**Relevance scoring:**
Tokenize `description`. For each surviving listing (after price/size filters), count keyword overlap against the listing's `title`, `description`, `style_tags`, `category`, `colors`, and `brand`. Higher overlap = higher rank. Drop score-0 listings.

**What happens if it fails or returns nothing:**
Returns `[]`. The planning loop detects the empty list, writes a helpful message into `session["error"]` (naming what was searched and suggesting loosening size/price/keywords), and returns early without calling `suggest_outfit`.

---

### Tool 2: suggest_outfit

**What it does:**
Given a thrifted item and the user's wardrobe, calls the Groq-hosted `llama-3.3-70b-versatile` model to propose one to two complete, specific outfits that pair the new item with named pieces the user already owns.

**Input parameters:**

- `new_item` (dict): A single listing dict (typically `session["selected_item"]`, the top search result). Its `title`, `category`, `colors`, `style_tags`, and `condition` are formatted into the prompt.
- `wardrobe` (dict): A wardrobe dict with an `items` key (a list of wardrobe-item dicts, each with `name`, `category`, `colors`, `style_tags`, optional `notes`). May be empty.

**What it returns:**
A non-empty `str` containing the outfit suggestion(s) in natural language, naming specific wardrobe pieces (e.g. "pair with your baggy straight-leg jeans and platform boots").

**What happens if it fails or returns nothing:**
If `wardrobe["items"]` is empty, the tool does not crash or return an empty string. It switches to a "general styling advice" prompt that suggests what kinds of pieces and vibe pair well with the item, so a brand-new user with no wardrobe still gets useful output. If the LLM call itself errors, return a short fallback styling string so the loop can still proceed to the fit card.

---

### Tool 3: create_fit_card

**What it does:**
Turns the chosen item plus the outfit suggestion into a short, casual, shareable caption — the kind of thing someone would post with an OOTD photo. Uses the LLM at a higher temperature so the output varies across runs.

**Input parameters:**

- `outfit` (str): The outfit suggestion string returned by `suggest_outfit()`.
- `new_item` (dict): The listing dict for the thrifted item (used to weave in `title`, `price`, and `platform` naturally, once each).

**What it returns:**
A `str` of roughly 2–4 sentences, casual and authentic (not a product description), mentioning the item name, price, and platform once each and capturing the outfit vibe in specific terms. Because temperature is raised, the same inputs produce different captions on repeated calls.

**What happens if it fails or returns nothing:**
First it guards against an empty or whitespace-only `outfit` string and returns a descriptive error message string (e.g. "Can't write a fit card without an outfit suggestion.") rather than raising. If the LLM call errors, it returns a short error string instead of crashing.

---

### Additional Tools — Stretch Features

### Tool 5 (stretch): get_trending_tags

**What it does:**
Surfaces what's "trending" within the user's size range, derived from the
mock listings dataset — explicitly NOT from a live site, per the project
constraint. Counts `style_tag` frequency across all listings whose `size`
token-matches the user's size; returns the top N tags with counts. If no size
is provided, counts across the whole dataset.

**Input parameters:**

- `size` (str | None): Token-matched the same way `search_listings` does.
- `top_n` (int, default 5): How many tags to return.

**What it returns:**
A `dict`:

```python
{
  "source": "mock-dataset frequency (catalog snapshot, not live)",
  "size": "M" | None,
  "tags": [("vintage", 8), ("y2k", 4), ...],   # top_n tuples
  "message": "Trending in our catalog at size M: vintage, y2k, grunge.",
}
```

**Failure modes:**
- No listings match the size (very narrow size) → `tags` empty, `message`
  says so. Never raises.

**Source disclosure:** The `source` field and the UI message both name the
catalog explicitly so a user knows this is a snapshot of `listings.json`, not
a live feed.

### Stretch — Style profile memory

**What it does:**
Persists a user's wardrobe to disk so they don't have to re-enter it every
session. Implemented as two helpers in `utils/data_loader.py`:

- `save_wardrobe(wardrobe, path="data/saved_wardrobe.json") -> None`
- `load_wardrobe(path="data/saved_wardrobe.json") -> dict | None`

The Gradio UI adds a third wardrobe choice ("Saved wardrobe") and a "Save
current wardrobe" button. When "Saved wardrobe" is selected, the app reads
the JSON file; if it doesn't exist yet, the app falls back to the empty
wardrobe and surfaces a hint. The saved file is gitignored alongside `.env`.

**Failure modes:**
- File missing → return `None`; UI falls back to empty wardrobe + hint.
- File present but malformed JSON → log + return `None`; UI does the same.
- Save failure → app surfaces an error message in the listing panel.

### Tool 4 (stretch): compare_price

**What it does:**
Estimates whether the selected item's price is fair relative to comparable
listings in the dataset. "Comparable" = same `category` AND at least one
overlapping `style_tag`. Called automatically by the planning loop right after
`selected_item` is set, so the verdict shows up in the listing panel.

**Input parameters:**

- `item` (dict): A listing dict (typically `session["selected_item"]`).

**What it returns:**
A `dict` of the form:

```python
{
  "verdict": "good_deal" | "fair" | "high" | "insufficient_data",
  "median_price": float | None,
  "comparable_count": int,
  "message": str,   # human-readable one-liner for the UI
}
```

Heuristic: if `price <= 0.75 * median` → `"good_deal"`; if `price >= 1.25 *
median` → `"high"`; otherwise `"fair"`. If fewer than 2 comparable listings
exist (excluding the item itself), return `"insufficient_data"` and a message
that names the constraint.

**What happens if it fails or returns nothing:**
Never raises. On insufficient comparable data the verdict is
`"insufficient_data"` and the message explains why. The planning loop stores
the result in `session["price_assessment"]` regardless; the listing panel
appends the message.

---

## Planning Loop

**How does your agent decide which tool to call next?**

The loop is a conditional sequence driven by the contents of the `session` dict, not a fixed run-all-three pipeline. `run_agent(query, wardrobe)` does the following:

1. Initialize a fresh session with `_new_session(query, wardrobe)`.
2. Parse the query into `description`, `size`, and `max_price` and store them in `session["parsed"]` (parsing approach documented below).
3. Call `search_listings(description, size, max_price)` and store the result in `session["search_results"]`.
4. **Branch point:** if `search_results` is empty, the loop tries up to three loosenings before giving up: (a) drop the `size` filter, (b) drop the `max_price` filter, (c) drop both. The first retry that returns results wins; the loop records which filter was relaxed in `session["fallback_used"]` and surfaces it to the user as "Adjusted: dropped size filter (no exact matches at size XXS)" or similar. Only if all three retries also return `[]` does the loop write a helpful message into `session["error"]` and return immediately — `suggest_outfit` / `create_fit_card` are not called, and `outfit_suggestion` / `fit_card` stay `None`.
5. If results exist, set `session["selected_item"] = search_results[0]` (top-ranked match) and proceed.
6. Call `suggest_outfit(selected_item, wardrobe)`; store the string in `session["outfit_suggestion"]`.
7. Call `create_fit_card(outfit_suggestion, selected_item)`; store the string in `session["fit_card"]`.
8. Return the session.

The behavior visibly differs between a query that matches (all three tools run, all three output panels populate) and one that doesn't (only `search_listings` runs, an error is surfaced, the other panels stay empty). That branch is what makes this a planning loop rather than a fixed script.

**Query parsing approach:** Regex extracts `max_price` from patterns like "under $30" / "below 30" / "$30 or less", and `size` from patterns like "size M" / "size 8". Those matched phrases are stripped, and the remaining item-focused text becomes `description`. This keeps a query like *"vintage graphic tee under $30, size M"* mapping cleanly to `search_listings("vintage graphic tee", size="M", max_price=30.0)`. Trade-off documented: regex is fast and dependency-free but less flexible than an LLM parse; if parsing proves brittle on messier phrasings, swap step 2 for a single LLM extraction call returning the three fields as JSON.

---

## State Management

**How does information from one tool get passed to the next?**

A single `session` dict (created by `_new_session()`) is the one source of truth for the whole interaction. Nothing is re-entered by the user mid-flow and no values are hardcoded between steps — each tool reads its inputs from the session and writes its outputs back into it:

- `query` — the original user text
- `parsed` — `{description, size, max_price}` from the parse step
- `search_results` — list returned by `search_listings`
- `selected_item` — `search_results[0]`, the exact dict passed into `suggest_outfit`
- `wardrobe` — the wardrobe dict supplied to `run_agent`
- `outfit_suggestion` — the exact string passed into `create_fit_card`
- `fit_card` — final caption
- `error` — set only if the run terminated early; `None` on success

Verification I'll run: print `session["selected_item"]` and confirm it's the identical dict handed to `suggest_outfit`, and print `session["outfit_suggestion"]` and confirm it's exactly what `create_fit_card` received. If anything is re-prompted or hardcoded between steps, state isn't actually flowing.

---

## Error Handling

For each tool, describe the specific failure mode you're handling and what the agent does in response.

| Tool | Failure mode | Agent response |
|------|-------------|----------------|
| search_listings | No listings match the description / size / price | Tool returns `[]`. Loop sets `session["error"]` to a specific, actionable message that names the search ("No listings matched 'designer ballgown' at size XXS under $5") and suggests concrete adjustments (raise the budget, drop the size filter, or use broader keywords). Loop returns early; `suggest_outfit` is not called. |
| suggest_outfit | Wardrobe is empty (`items == []`) | Tool detects the empty wardrobe and switches to a general-styling-advice prompt instead of crashing, returning a useful string about what pairs well with the item and the vibe it suits. The flow continues to `create_fit_card` normally. |
| create_fit_card | Outfit string is missing, empty, or whitespace-only | Tool guards the input first and returns a descriptive error message string ("Can't generate a fit card without an outfit suggestion.") rather than raising an exception. The agent surfaces this string in the fit-card panel. |

(Each LLM-backed tool also wraps its Groq call so an API error returns a short fallback string rather than propagating an exception that would crash the agent.)

---

## Architecture

```mermaid
flowchart TD
    A["User query + wardrobe choice"] --> B["run_agent(): _new_session()"]
    B --> C["Parse query -> description, size, max_price<br/>store in session['parsed']"]
    C --> D["search_listings(description, size, max_price)"]
    D -->|"results == []"| R["Retry loop: drop size -> drop price -> drop both<br/>(stretch)"]
    R -->|"any retry hits"| F2["session['fallback_used'] = which filter dropped"]
    F2 --> F
    R -->|"all retries empty"| E["session['error'] = helpful message<br/>(ERROR BRANCH: return session early)"]
    D -->|"results found"| F["session['selected_item'] = results[0]"]
    F --> G["suggest_outfit(selected_item, wardrobe)"]
    G -->|"wardrobe empty"| G2["general styling advice (no crash)"]
    G --> H["session['outfit_suggestion'] = string"]
    G2 --> H
    H --> I["create_fit_card(outfit_suggestion, selected_item)"]
    I -->|"outfit empty/invalid"| J["fit_card = descriptive error string"]
    I -->|"valid outfit"| K["session['fit_card'] = caption"]
    E --> L["Return session"]
    J --> L
    K --> L
    L --> M["app.py handle_query() maps session -> 3 output panels"]
```

State (the `session` dict) is read and written at every node above; the error branch from `search_listings` terminates the flow before any LLM tool runs.

---

## AI Tool Plan

**Milestone 3 — Individual tool implementations:**
I'll use Claude, one tool at a time.

- *search_listings:* I'll paste the Tool 1 spec block above (inputs, return contract, the explicit size-matching rule, the scoring approach, and the empty-list failure mode) and ask Claude to implement it using `load_listings()` from `utils/data_loader.py` rather than re-reading the file. Before trusting it I'll verify the generated code (a) filters price inclusively, (b) implements the token-based size rule and not a naive substring match, (c) returns `[]` not `None` on no match, and (d) drops score-0 listings. Then I'll run it against three queries: a normal match, a size-filtered match, and the impossible `"designer ballgown" / "XXS" / 5` case.
- *suggest_outfit and create_fit_card:* I'll give Claude each tool's spec block plus the wardrobe schema and one example listing dict, and ask for a Groq `llama-3.3-70b-versatile` implementation. I'll check that `suggest_outfit` branches on an empty `items` list and that `create_fit_card` guards empty input and uses a raised temperature. I'll run `create_fit_card` on the same input three times to confirm the output actually varies; if it doesn't, I'll raise temperature further.

**Milestone 4 — Planning loop and state management:**
I'll give Claude the Architecture (Mermaid) diagram plus the Planning Loop and State Management sections, and the existing `run_agent()` stub with its numbered TODO. I'll ask it to implement `run_agent()` to match the diagram exactly. Before running, I'll review that the generated loop (a) branches on the `search_listings` result, (b) returns early on the empty-results path without calling `suggest_outfit`, and (c) writes each tool's output into the session dict instead of passing values around in local variables only. I'll then test both the happy path and the no-results path from `python agent.py` and confirm `session["error"]` / `session["fit_card"]` behave as specified.

For the README AI-usage section, I'll log each of these exchanges as I go: which spec section I pasted, what Claude produced, and what I changed before using it.

---

## A Complete Interaction (Step by Step)

**What FitFindr needs to do (in plain terms):** Take a natural-language thrift query plus a wardrobe and run three tools in a conditional sequence — `search_listings` is triggered by the parsed query, and on a non-empty result its top match flows into `suggest_outfit` (paired with the wardrobe) and then `create_fit_card` (with the suggestion + the item). If `search_listings` returns `[]`, the loop sets `session["error"]` with a specific message and returns early without calling the LLM tools; if the wardrobe is empty, `suggest_outfit` switches to general styling advice; if the outfit string is empty/whitespace, `create_fit_card` returns a descriptive error string rather than crashing.

**Example user query:** "I'm looking for a vintage graphic tee under $30. I mostly wear baggy jeans and chunky sneakers. What's out there and how would I style it?" (wardrobe: example wardrobe selected in the UI)

**Step 1 — Parse + search.**
The loop parses the query: `max_price = 30.0` (from "under $30"), `size = None` (no explicit size given), `description = "vintage graphic tee"` (item phrase, with the styling-preference sentence treated as context rather than search keywords). It calls `search_listings("vintage graphic tee", size=None, max_price=30.0)`. The dataset contains qualifying graphic tees under $30, including `lst_033` "Vintage Band Tee — Faded Grey" ($19), `lst_006` "Graphic Tee — 2003 Tour Bootleg Style" ($24), and `lst_002` "Y2K Baby Tee — Butterfly Print" ($18). The "vintage" keyword boosts `lst_033`, so it ranks first. Results are stored in `session["search_results"]`, and `session["selected_item"]` is set to `lst_033`.

**Step 2 — Suggest outfit.**
The loop calls `suggest_outfit(selected_item=<Vintage Band Tee>, wardrobe=<example wardrobe>)`. The example wardrobe includes "Baggy straight-leg jeans, dark wash" and other pieces, so the LLM returns something like: pair the faded band tee with your baggy straight-leg jeans and chunky sneakers, half-tuck the front for shape, layer with a flannel for a grunge-leaning look. This string is stored in `session["outfit_suggestion"]`.

**Step 3 — Create fit card.**
The loop calls `create_fit_card(outfit=<that suggestion>, new_item=<Vintage Band Tee>)`. The LLM (higher temperature) returns a casual caption that mentions the item, its $19 price, and its platform once each, capturing the grunge vibe. Stored in `session["fit_card"]`.

**Final output to user:**
`handle_query()` in `app.py` maps the session to the three panels: the **listing panel** shows the formatted Vintage Band Tee ($19, condition, platform); the **outfit panel** shows the styling suggestion; the **fit-card panel** shows the shareable caption. No error is set, so all three panels populate.

**Contrast — error path:** for the query *"designer ballgown size XXS under $5"*, parsing yields `description="designer ballgown"`, `size="XXS"`, `max_price=5.0`. `search_listings` returns `[]` (nothing is XXS or under $5). The loop sets `session["error"]` to a message explaining what was searched and what to adjust, returns early, and the outfit and fit-card panels stay empty.
