"""The short recipe at the top of the route page (#2094, #1816 point 3; the owner's «Короткий + полный» of 2026-11-30, OR-62).

The page opens with the short recipe the planner gives beside the plan (`recipe_beside`: routed by a draft, or searched for within the
recipe finder's own time and memory limits), its price beside the full plan's, and the full plan below it, closed until the reader opens it.
Where the planner gives no short recipe the page opens with one sentence that says so and the full plan stays open. The recipe's words are
the `recipe` command's (`_recipe_text`); nothing here computes but the choice of what is drawn.

`page_recipe` asks the planner and words the answer; `recipe_html` draws it. A page given no recipe (`None`) is the page as before.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from html import escape

from ..planner import NoShortRecipe, RecipeDraft, RecipeRefused, ShortRecipe, held_recipe, proof_words, recipe_beside
from ._recipe_text import RECKON, STOCK_HEAD, no_recipe_text, other_mods_words, recipe_guide, recipe_text

RECIPE_TITLE = "Short recipe"
NO_RECIPE_TITLE = "No short recipe for this item"
SEARCH_TITLE = "What the search for a short recipe did"
LEFT_OUT_TITLE = "What this recipe and the full plan leave out"
FULL_PLAN_TITLE = "The full plan (the cheapest plan found, every result of every step): open it"
WHERE_FULL = ("The full plan is at the bottom of this page, closed: open it there. It numbers its steps on its own, so a step number of this "
              "recipe is not the same step there.")
FULL_NUMBERS = "The full plan's steps are numbered on their own: step N here is not step N of the recipe above."
TRADE_WORDS = "Search the trade site for it"


@dataclass(frozen=True)
class RecipeView:
    """What the page draws above the full plan: the recipe's lines in the `recipe` command's words when one was found (`found`), else the
    one sentence that there is none (`lines` holds it) and what the search did (`searched`)."""

    found: bool
    lines: tuple[str, ...]
    searched: tuple[str, ...] = ()
    buy_url: str = ""  # the trade search of the start item, as the full plan's buy step links it (set by the page, `route_page`)
    drafted_by: str = ""  # the name of the draft file a person gave (`--recipe`): the planner priced and checked its routing, it did not find it
    recipe: ShortRecipe | None = None  # the planner's recipe the lines word, when one was found (`with_start_row` reads its first step)


def drafted_words(name: str) -> str:
    """The line a recipe routed by a given file carries, so that it never reads as one the planner found (#2094, #2199)."""
    return f"Routed by the file you gave ({name}): the planner priced this routing and checked its rules; it did not find it."


def recipe_view(recipe: ShortRecipe | NoShortRecipe, guide=None, proof: str = "", drafted_by: str = "") -> RecipeView:
    """The page's block of a planner's answer: a `ShortRecipe` in the recipe text's lines; a `NoShortRecipe` as its first sentence, the
    full plan then being the plan to follow (the owner's answer of 2026-12-04: "no short recipe: show the full plan with a note").
    `drafted_by` names the draft file a person gave: the answer then says the routing is that file's, not the planner's find."""
    if isinstance(recipe, NoShortRecipe):
        reason = recipe.reason
        if drafted_by:  # the planner's words of a too-dear or refused draft are its own search's ("the shortest recipe found costs")
            reason = reason.replace("the shortest recipe found costs", f"the routing of the file you gave ({drafted_by}) costs", 1)
            reason = reason.replace("the draft breaks a rule", f"the file you gave ({drafted_by}) breaks a rule", 1)
        first = no_recipe_text(NoShortRecipe(reason, recipe.plan_mean, recipe.rule, recipe.over_plan)).strip()
        return RecipeView(False, (first.replace("Follow the full plan", "The full plan below is the plan to follow"),), tuple(recipe.searched),
                          drafted_by=drafted_by)
    lines = recipe_text(recipe, guide, proof).rstrip("\n").split("\n")
    if drafted_by:  # said right under the recipe's first line, before its price
        lines[1:1] = [drafted_words(drafted_by)]
    return RecipeView(True, tuple(lines), drafted_by=drafted_by, recipe=recipe)


BUY_HEAD = "Buy: "
START_PRICE_HEAD = "- the start item ("
NINE_IN_TEN = "9 runs in 10"
STALE_HEAD = "Prices of "
ESTIMATES = "Prices are estimates"
REROLLED_CAPTION = "the next step rerolls them"
TRADE_LINK_WORDS = "Search on the trade site"  # the full plan's link line: the recipe draws its own under the Buy line


def _field(row, label: str) -> tuple[str, ...]:
    fields = row.player if row.player is not None else row.fields
    return next((tuple(line.text for line in f.lines) for f in fields if f.label == label), ())


def _first_rerolls(recipe: ShortRecipe, rows) -> bool:
    """Whether the recipe's step 1 rolls the bought item's other mods anew: its action always does (`Guarantee.rerolls_rest`), or it is the
    full plan's step after the buy, whose card the page says the next step rerolls."""
    if not recipe.steps:
        return False
    first = recipe.steps[0]
    if first.guarantee is not None and first.guarantee.rerolls_rest:
        return True
    return len(rows) > 1 and REROLLED_CAPTION in rows[0].caption and rows[1].title == first.action


MARKET_HEAD = "The average cost above"  # the full plan's "In short" line on a purchase past the market's reading (`_route_player.market_line`)


def _only_goods(stale: str, goods: set[str]) -> str:
    """The page's stale-price line ("Prices of DATE (A, B and C): ...") naming only the goods the recipe buys; "" where it buys none of
    them. A line that folds its names ("... and 3 more") stays as the page says it."""
    head, _, rest = stale.partition(" (")
    names, _, tail = rest.partition("): ")
    if not tail or " more" in names:
        return stale
    listed = [x for part in names.split(", ") for x in part.split(" and ")]
    kept = [x for x in listed if x in goods]
    if not kept:
        return ""
    said = kept[0] if len(kept) == 1 else ", ".join(kept[:-1]) + " and " + kept[-1]
    return f"{head} ({said}): {tail}"


def with_start_row(view: RecipeView, section) -> RecipeView:
    """The recipe's start item and its one-line figures as the full plan's section says them (#2260): the price and the trade link are
    those of the start row (row 1 of the full plan: the item the price was taken for, a wider one where the exact item has no market), so the
    recipe's Buy line names that item by the link's own filters, with the start row's price lines under it (what it was taken for, what the
    exact item costs, what the wider item changes and which bases to avoid, where the price comes from); its price list names the same item;
    under its price the full plan's 9-in-10 figure; under its price list the page's stale-price warning. Nothing is computed here: every
    line is the section's. A section whose row 1 buys nothing (a given, made or vendor start) leaves the recipe's own lines."""
    recipe = view.recipe
    if not view.found or recipe is None or not section.rows:
        return view
    lines = list(view.lines)
    row = section.rows[0]
    start_name = ""  # the start item as the page names it, where row 1 buys it
    if row.number == 1 and row.title.startswith("Buy "):
        bought = _field(row, "Buy")
        price = _field(row, "Price")
        if bought and price:
            other = other_mods_words(recipe, _first_rerolls(recipe, section.rows))
            head = f"{BUY_HEAD}{', '.join((*bought, other) if other else bought)}. Price {price[0]}."
            trade = _field(row, "Trade")
            under = [f"- {text}" for text in (*trade[-1:], *price[1:]) if text != TRADE_LINK_WORDS]  # how to buy from the link, then the price's lines
            i = next((k for k, text in enumerate(lines) if text.startswith(BUY_HEAD)), None)
            if i is not None:
                lines[i : i + 1] = [head, *under]
            name = start_name = row.title.removeprefix("Buy ")
            k = next((k for k, text in enumerate(lines) if text.startswith(START_PRICE_HEAD)), None)
            if k is not None and "): " in lines[k]:  # the price list's start line names the same item, its price's lines said once, under Buy
                said = lines[k][len(START_PRICE_HEAD):].split("): ", 1)[1]
                chaos, approximate = said.split(" (approximate")[0], " (approximate" in said
                lines[k] = (f"{START_PRICE_HEAD}{name}): {chaos} ({'approximate; ' if approximate else ''}the price's source and what it is of: "
                            "under the Buy line)")
    top = section.top
    if top is not None:
        nine = next((text for text in top.short if text.startswith(NINE_IN_TEN)), "")
        p = next((k for k, text in enumerate(lines) if text.startswith("Price: ")), None)
        if not nine:  # the full plan has no such figure: the page's own sentence of why (its run stopped before it was worked out)
            nine = next((text.removeprefix("- ") for text in top.not_covered if NINE_IN_TEN in text and "Not computed" in text), "")
            nine = f"The full plan: {nine}" if nine else ""
        elif recipe.over_plan > 0.0005:  # the same plan's figure where the recipe costs what the full plan does; else said as the full plan's
            nine = f"The full plan's {nine.removesuffix('.')}; this recipe's own figure is not worked out."
        if nine and p is not None:
            lines.insert(p + 1, nine)
        market = next((text for text in top.short if text.startswith(MARKET_HEAD)), "")
        k = next((k for k, text in enumerate(lines) if text.startswith(STOCK_HEAD)), None)
        if market and k is not None:  # the full plan's warning that it buys past what the market showed, or goods no market count backs
            lines.insert(k + 1, f"The full plan's own warning (its counts, not this recipe's): {market}")
        goods = {note.name for note in recipe.prices} | {g for g, _ in recipe.stock} | ({start_name} if start_name else set())
        stale = [said for label, texts in top.facts if label == ESTIMATES for text in texts if text.startswith(STALE_HEAD)
                 if (said := _only_goods(text, goods))]
        if stale:
            q = next((k for k, text in enumerate(lines) if text.startswith("Prices (") or text.startswith("Prices of ")), None)
            if q is not None:
                end = q + 1
                while end < len(lines) and lines[end].startswith("- "):
                    end += 1
                lines[end:end] = stale
    return replace(view, lines=tuple(lines))


def page_recipe(saved, game, draft: RecipeDraft | RecipeRefused | None = None, *, search: bool = False, seconds: float | None = None,
                memory_mb: float | None = None, draft_name: str = "", beside=RECKON) -> RecipeView:
    """The short recipe of the saved plan, worded for the page with the guide's route of a reference craft and the plan's proof sentence as
    the `recipe` command says them. By default it is the recipe the plan holds, searched in the run that made the plan (`held_recipe`,
    #2261): nothing is searched here, and a plan that holds none gets the planner's sentence. `search` asks the planner to search again
    (`recipe_beside`, within `seconds` and `memory_mb`); `draft` routes the recipe as a draft says (or is the refusal of a draft file that
    could not be read as one). `saved` is a loaded plan file (its plan and target); `draft_name` the name of the file a person gave the
    draft in (the page then says the routing is that file's); `beside` the guide the page already priced (`reference_beside`), so the
    recipe's comparison with the guide does not price it again."""
    drafted_by = (draft_name or "a draft") if draft is not None else ""
    plan = saved.plan
    plan_mean = float(plan.craft_mean + plan.start_price.chaos)
    try:
        if isinstance(draft, RecipeRefused):
            raise draft
        if draft is None and not search:
            recipe = held_recipe(plan)
        else:
            recipe = recipe_beside(plan, draft, seconds=seconds, memory_mb=memory_mb)
    except RecipeRefused as refused:  # a draft that breaks a rule of the short recipe (the planner answers most refusals itself)
        recipe = NoShortRecipe(f"the draft breaks a rule of the short recipe: {refused.words}", plan_mean, refused.rule)
    if isinstance(recipe, NoShortRecipe):
        return recipe_view(recipe, drafted_by=drafted_by)
    guide = recipe_guide(recipe, saved, game, beside)
    try:  # the plan's proof sentence as the page says it (OR-59)
        proof = proof_words(plan, guide.cost if guide is not None else None, recorded=bool(guide is not None and guide.recorded)).sentence
    except (AttributeError, KeyError, TypeError):  # a plan saved by older code whose search record lacks a field: the recipe stands without it
        proof = ""
    return recipe_view(recipe, guide, proof, drafted_by)


def _recipe_line(text: str) -> str:
    if text.startswith("== "):  # a phase's heading
        return f"<h3>{escape(text[3:])}</h3>"
    if text.startswith("Step ") and ":" in text.split(" ", 2)[-1][:40]:
        return f"<div><b>{escape(text)}</b></div>"
    if text.startswith("- "):
        return f'<div class="ri">{escape(text)}</div>'
    return f"<div>{escape(text)}</div>"


def recipe_html(view: RecipeView, left_out: tuple[str, ...] = ()) -> str:
    """The recipe's block at the top of the page: the recipe in paragraphs (a blank line of its text parts two), or the one sentence of
    no recipe with what the search did closed under it; then what the recipe and the plan leave out (#1965, OR-59), which the full
    plan's own block says at its end, said here too because the full plan is closed below a recipe."""
    out = ['<section id="recipe"><div class="go rc">']
    if view.found:
        out.append(f"<h2>{escape(view.lines[0] if view.lines else RECIPE_TITLE)}</h2>")  # "Short recipe: 5 steps and 2 tables, in 4 phases."
        paragraphs: list[list[str]] = [[]]
        for text in view.lines[1:]:
            if text.strip():
                paragraphs[-1].append(text)
            elif paragraphs[-1]:
                paragraphs.append([])
        out.append(f'<div class="rp"><div>{escape(WHERE_FULL)}</div></div>')
        for para in paragraphs:
            if not para:
                continue
            drawn = [_recipe_line(text) for text in para]
            if view.buy_url and para[0].startswith(BUY_HEAD):  # the start item's trade search, right under the recipe's own buy line
                drawn.insert(1, f'<div><a href="{escape(view.buy_url, quote=True)}" rel="noopener noreferrer" target="_blank">{escape(TRADE_WORDS)}</a></div>')
            out.append('<div class="rp">' + "".join(drawn) + "</div>")
        if left_out:
            out.append(f'<div class="rp"><b>{escape(LEFT_OUT_TITLE)}</b>' + "".join(f'<div class="ri">- {escape(text)}</div>' for text in left_out) + "</div>")
    else:
        out.append(f"<h2>{escape(NO_RECIPE_TITLE)}</h2>")
        out += [f"<div>{escape(text)}</div>" for text in view.lines]
        if view.searched:
            out.append(f"<details><summary>{escape(SEARCH_TITLE)}</summary>" + "".join(f"<div>- {escape(text)}</div>" for text in view.searched) + "</details>")
    out.append("</div></section>")
    return "".join(out)
