"""
app.py

Gradio interface for FitFindr. The layout and wiring are already set up —
your job is to fill in handle_query() so it calls run_agent() and maps
the session results to the three output panels.

Run with:
    python app.py

Then open the localhost URL shown in your terminal (usually http://localhost:7860,
but check your terminal — the port may differ).
"""

import gradio as gr

from agent import run_agent
from utils.data_loader import (
    get_example_wardrobe,
    get_empty_wardrobe,
    load_wardrobe,
    save_wardrobe,
)


# ── query handler ─────────────────────────────────────────────────────────────

def handle_query(user_query: str, wardrobe_choice: str) -> tuple[str, str, str]:
    """
    Called by Gradio when the user submits a query.

    Args:
        user_query:     The text the user typed into the search box.
        wardrobe_choice: Either "Example wardrobe" or "Empty wardrobe (new user)".

    Returns:
        A tuple of three strings:
            (listing_text, outfit_suggestion, fit_card)
        Each string maps to one of the three output panels in the UI.

    TODO:
        1. Guard against an empty query (return early with an error message).
        2. Select the wardrobe based on wardrobe_choice.
        3. Call run_agent() with the query and selected wardrobe.
        4. If session["error"] is set, return the error in the first panel
           and empty strings for the other two.
        5. Otherwise, format session["selected_item"] into a readable listing_text
           string and return it along with session["outfit_suggestion"] and
           session["fit_card"].
    """
    if not user_query or not user_query.strip():
        return (
            "Please describe what you're looking for (e.g. 'vintage graphic tee under $30').",
            "",
            "",
        )

    wardrobe_note = ""
    if wardrobe_choice == "Empty wardrobe (new user)":
        wardrobe = get_empty_wardrobe()
    elif wardrobe_choice == "Saved wardrobe":
        wardrobe = load_wardrobe()
        if wardrobe is None:
            wardrobe = get_empty_wardrobe()
            wardrobe_note = (
                "ℹ️ No saved wardrobe found — using empty wardrobe. "
                "Pick 'Example wardrobe' and click 'Save current wardrobe' to "
                "create one.\n\n"
            )
    else:
        wardrobe = get_example_wardrobe()

    session = run_agent(query=user_query, wardrobe=wardrobe)

    if session["error"]:
        return wardrobe_note + session["error"], "", ""

    item = session["selected_item"]
    brand = item.get("brand") or "no brand listed"
    price_block = ""
    if session.get("price_assessment"):
        price_block = f"\n\n💰 {session['price_assessment']['message']}"
    fallback_block = ""
    if session.get("fallback_used"):
        fallback_block = f"\n\n⚙️ Adjusted: {session['fallback_used']} to find any matches."
    trend_block = ""
    if session.get("trending") and session["trending"].get("tags"):
        trend_block = f"\n\n📈 {session['trending']['message']}"
    listing_text = (
        f"{wardrobe_note}"
        f"{item['title']}\n"
        f"${item['price']:.2f} on {item['platform']}\n"
        f"Size {item['size']} — {item['condition']} condition\n"
        f"Brand: {brand}\n"
        f"Style: {', '.join(item.get('style_tags', []) or [])}\n\n"
        f"{item.get('description', '')}"
        f"{price_block}"
        f"{fallback_block}"
        f"{trend_block}"
    )
    return listing_text, session["outfit_suggestion"], session["fit_card"]


def handle_save_wardrobe(wardrobe_choice: str) -> str:
    """Save the wardrobe the user is currently using, for future sessions."""
    if wardrobe_choice == "Empty wardrobe (new user)":
        wardrobe = get_empty_wardrobe()
        label = "empty wardrobe"
    elif wardrobe_choice == "Saved wardrobe":
        existing = load_wardrobe()
        if existing is None:
            return "Nothing to save — no current saved wardrobe to copy from."
        wardrobe = existing
        label = "current saved wardrobe (re-saved)"
    else:
        wardrobe = get_example_wardrobe()
        label = "example wardrobe"

    try:
        save_wardrobe(wardrobe)
    except OSError as exc:
        return f"Save failed: {exc}"
    return f"✅ Saved the {label}. Pick 'Saved wardrobe' next time to reuse it."


# ── interface ─────────────────────────────────────────────────────────────────

EXAMPLE_QUERIES = [
    "vintage graphic tee under $30",
    "90s track jacket in size M",
    "flowy midi skirt under $40",
    "black combat boots size 8",
    "designer ballgown size XXS under $5",   # deliberate no-results test
]

def build_interface():
    with gr.Blocks(title="FitFindr") as demo:
        gr.Markdown("""
# FitFindr 🛍️
Find secondhand pieces and get outfit ideas based on your wardrobe.
Describe what you're looking for — include size and price if you want to filter.
        """)

        with gr.Row():
            query_input = gr.Textbox(
                label="What are you looking for?",
                placeholder="e.g. vintage graphic tee under $30, size M",
                lines=2,
                scale=3,
            )
            wardrobe_choice = gr.Radio(
                choices=[
                    "Example wardrobe",
                    "Empty wardrobe (new user)",
                    "Saved wardrobe",
                ],
                value="Example wardrobe",
                label="Wardrobe",
                scale=1,
            )

        with gr.Row():
            submit_btn = gr.Button("Find it", variant="primary", scale=3)
            save_btn = gr.Button("Save current wardrobe", scale=1)
        save_status = gr.Textbox(label="Save status", interactive=False, visible=True)

        with gr.Row():
            listing_output = gr.Textbox(
                label="🛍️ Top listing found",
                lines=8,
                interactive=False,
            )
            outfit_output = gr.Textbox(
                label="👗 Outfit idea",
                lines=8,
                interactive=False,
            )
            fitcard_output = gr.Textbox(
                label="✨ Your fit card",
                lines=8,
                interactive=False,
            )

        gr.Examples(
            examples=[[q, "Example wardrobe"] for q in EXAMPLE_QUERIES],
            inputs=[query_input, wardrobe_choice],
            label="Try these queries",
        )

        submit_btn.click(
            fn=handle_query,
            inputs=[query_input, wardrobe_choice],
            outputs=[listing_output, outfit_output, fitcard_output],
        )
        query_input.submit(
            fn=handle_query,
            inputs=[query_input, wardrobe_choice],
            outputs=[listing_output, outfit_output, fitcard_output],
        )
        save_btn.click(
            fn=handle_save_wardrobe,
            inputs=[wardrobe_choice],
            outputs=[save_status],
        )

    return demo


if __name__ == "__main__":
    demo = build_interface()
    demo.launch()
