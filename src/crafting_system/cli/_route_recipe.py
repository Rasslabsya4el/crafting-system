"""The short recipe at the top of the route page (#2094, #1816 point 3; the owner's «Короткий + полный» of 2026-11-30, OR-62).

The page opens with the short recipe the planner gives beside the plan (`recipe_beside`: routed by a draft, or searched for within the
recipe finder's own time and memory limits), its price beside the full plan's, and the full plan below it, closed until the reader opens it.
Where the planner gives no short recipe the page opens with one sentence that says so and the full plan stays open. The recipe's words are
the `recipe` command's (`_recipe_text`); nothing here computes but the choice of what is drawn.

`page_recipe` asks the planner and words the answer; `recipe_html` draws it. A page given no recipe (`None`) is the page as before.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from ..planner import NoShortRecipe, RecipeDraft, RecipeRefused, ShortRecipe, proof_words, recipe_beside
from ._recipe_text import no_recipe_text, recipe_guide, recipe_text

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
    return RecipeView(True, tuple(lines), drafted_by=drafted_by)


def page_recipe(saved, game, draft: RecipeDraft | RecipeRefused | None = None, *, seconds: float | None = None,
                memory_mb: float | None = None, draft_name: str = "") -> RecipeView:
    """Ask the planner for the short recipe beside the saved plan (`recipe_beside`) and word it for the page, with the guide's route of a
    reference craft and the plan's proof sentence as the `recipe` command says them. `saved` is a loaded plan file (its plan and target);
    `draft` the recipe's routing, None to search, or the refusal of a draft file that could not be read as one; `draft_name` the name of
    the file a person gave it in (the page then says the routing is that file's)."""
    drafted_by = (draft_name or "a draft") if draft is not None else ""
    plan = saved.plan
    plan_mean = float(plan.craft_mean + plan.start_price.chaos)
    try:
        if isinstance(draft, RecipeRefused):
            raise draft
        recipe = recipe_beside(plan, draft, seconds=seconds, memory_mb=memory_mb)
    except RecipeRefused as refused:  # a draft that breaks a rule of the short recipe (the planner answers most refusals itself)
        recipe = NoShortRecipe(f"the draft breaks a rule of the short recipe: {refused.words}", plan_mean, refused.rule)
    if isinstance(recipe, NoShortRecipe):
        return recipe_view(recipe, drafted_by=drafted_by)
    guide = recipe_guide(recipe, saved, game)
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
            link = ""
            if view.buy_url and para[0].startswith("Buy: "):  # the start item's trade search, on the recipe's own buy line
                link = f'<div><a href="{escape(view.buy_url, quote=True)}" rel="noopener noreferrer" target="_blank">{escape(TRADE_WORDS)}</a></div>'
            out.append('<div class="rp">' + "".join(_recipe_line(text) for text in para) + link + "</div>")
        if left_out:
            out.append(f'<div class="rp"><b>{escape(LEFT_OUT_TITLE)}</b>' + "".join(f'<div class="ri">- {escape(text)}</div>' for text in left_out) + "</div>")
    else:
        out.append(f"<h2>{escape(NO_RECIPE_TITLE)}</h2>")
        out += [f"<div>{escape(text)}</div>" for text in view.lines]
        if view.searched:
            out.append(f"<details><summary>{escape(SEARCH_TITLE)}</summary>" + "".join(f"<div>- {escape(text)}</div>" for text in view.searched) + "</details>")
    out.append("</div></section>")
    return "".join(out)
