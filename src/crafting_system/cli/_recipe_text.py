"""The short recipe in a player's words (#1816): `recipe_text(recipe)` prints a `ShortRecipe` the planner made; the `recipe` command reads a
saved plan and a draft, asks the planner for the recipe and prints it. Nothing is computed here but percents and the fold of rare lines.

What the text holds, by the reading rules of #1816: the price of the recipe beside the full plan's ("the full plan is N% cheaper"); "a
craft" said once; the price list with its day and each approximate price marked (16); the start item as what to buy (6, 11); for a recipe
over ten steps an outline and a finder (8, 14); each step with what its action always gives and on which side (6, 12), its lines in
percents (13) with the "otherwise" line saying what the player sees (3) and the refused line (1); lines under 0.1% a use and steps used
under 0.01 times a craft folded into "very rare" (13); the finish as the last step, where "the item is the target" leads (5, 15). No word
of the planner's own (9).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..planner import RECIPE_AGAIN, RECIPE_START_OVER, NoShortRecipe, RecipeDraft, RecipeRefused, ShortRecipe, Sign, recipe_beside

RARE_CHANCE = 0.001  # a line under this chance a use is folded into "very rare" (rule 13)
RARE_STEP = 0.01  # a step used fewer times a craft than this is listed among the very rare steps (rule 13)
A_CRAFT = "a craft = one finished item made from the start item, every start over included"


def percent(x: float) -> str:
    v = 100.0 * x
    if v >= 10 or v == 0:
        return f"{v:.0f}%"
    if v >= 1:
        return f"{v:.1f}%"
    return f"{v:.2f}%"


def sign_words(recipe: ShortRecipe, g: Sign) -> str:
    if g.kind == "mod":
        m = recipe.wanted[g.leaf] if g.leaf < len(recipe.wanted) else None
        name = m.name if m else f"wanted mod {g.leaf + 1}"
        generic = m.generic if m else name
        return {"pass": f"has {name}", "present": f"has {generic} (any tier)", "absent": f"no {generic}",
                "notpass": f"no {name} (missing or below that tier)"}[g.state]
    if g.kind in ("open prefixes", "open suffixes"):
        side = "prefix" if g.kind == "open prefixes" else "suffix"

        def w(k: int) -> str:
            return f"{k} open {side}{'es' if k != 1 else ''}"

        if g.op == "=":
            return w(g.n)
        return f"at least {w(g.n)}" if g.op == ">=" else f"at most {w(g.n)}"
    if g.kind == "rarity":
        return g.value.capitalize()
    words = recipe.flag_name(g.value)
    return words if g.present else f"not {words}"


def _signs(recipe: ShortRecipe, signs: Sequence[Sign], joint: str = " and ") -> str:
    return joint.join(sign_words(recipe, g) for g in signs)


def _entering(recipe: ShortRecipe, signs: Sequence[Sign]) -> str:
    if any(g.kind == "rarity" and g.value == "normal" for g in signs):
        rest = [g for g in signs if g.kind == "flag" and g.value.split(":")[0] in ("influence", "corrupted")]
        return "; ".join(["Normal, no mods"] + [sign_words(recipe, g) for g in rest])
    out = []
    low = {g.leaf for g in signs if g.kind == "mod" and g.state == "present"} & {g.leaf for g in signs if g.kind == "mod" and g.state == "notpass"}
    for g in signs:
        if g.kind == "mod" and g.leaf in low:
            if g.state == "present":
                m = recipe.wanted[g.leaf] if g.leaf < len(recipe.wanted) else None
                out.append(f"has {m.generic if m else f'wanted mod {g.leaf + 1}'} below the wanted tier")
            continue
        out.append(sign_words(recipe, g))
    return "; ".join(out) or "nothing common to every item"


def _to(to, here: int) -> str:
    if to == RECIPE_AGAIN:
        return f"step {here} again"
    if to == RECIPE_START_OVER:
        return "start over with a new start item"
    return f"step {to}"


def _start(recipe: ShortRecipe) -> str:
    s = recipe.start
    plain = s.rarity == "normal" and not s.fractured and not s.as_listed
    parts = [s.base, "Normal, no mods" if plain else s.rarity.capitalize()]
    if s.item_level:
        parts.append("item level " + str(s.item_level) + " or more")  # words of the page, not a price key (the start price is the plan's)
    if s.influences:
        parts.append(" and ".join(i.capitalize() for i in s.influences) + " influence")
    parts += [f"fractured {f}" for f in s.fractured]
    if s.as_listed:
        parts.append("as listed (the recipe does not look at what else the listing holds)")
    elif s.rarity != "normal" or s.fractured:
        first = recipe.steps[0].guarantee if recipe.steps else None
        if s.other_mods == "none" and first is not None and first.rerolls_rest:
            parts.append(f"any other mods (step 1, {recipe.steps[0].action}, rolls them anew)")
        else:
            parts.append("no other mods" if s.other_mods == "none" else s.other_mods)
    return f"Buy: {', '.join(parts)}. Price {s.price:,.2f} c."


def no_recipe_text(no: NoShortRecipe) -> str:
    text = f"No short recipe for this plan: {no.reason}. Follow the full plan ({no.plan_mean:,.2f} c a craft).\n"
    if no.searched:  # what the search did, so a search stopped by its time or memory limit does not read as one that finished
        text += "What the search did:\n" + "".join(f"- {line}\n" for line in no.searched)
    return text


def recipe_text(recipe: ShortRecipe | NoShortRecipe) -> str:
    if isinstance(recipe, NoShortRecipe):
        return no_recipe_text(recipe)
    L: list[str] = []
    n_steps = len(recipe.steps) + len(recipe.finish)
    L.append(f"Short recipe: {n_steps} step{'s' if n_steps != 1 else ''}.")
    if recipe.over_plan > 0.0005:
        cheaper = (recipe.mean - recipe.plan_mean) / recipe.mean
        L.append(f"Price: {recipe.mean:,.2f} c a craft, the start item included. The full plan costs {recipe.plan_mean:,.2f} c: this recipe is "
                 f"{percent(recipe.over_plan)} dearer (the full plan {percent(cheaper)} cheaper), the price of a recipe this short.")
    else:
        L.append(f"Price: {recipe.mean:,.2f} c a craft, the start item included: the same as the full plan ({recipe.plan_mean:,.2f} c).")
    restarts = any(c.to == RECIPE_START_OVER for st in recipe.steps for c in st.catches) or any(
        st.otherwise is not None and st.otherwise.to == RECIPE_START_OVER for st in recipe.steps)
    L.append(f"(a craft = one finished item made from the start item{', every start over included' if restarts else ''}; every number "
             "'a craft' below is a mean over many crafts.)")
    L.append("")
    L.append(f"Prices of {recipe.price_day}:")
    for p in recipe.prices:
        L.append(f"- {p.name}: {p.chaos:,.3f} c" + (f" (approximate: {'; '.join(p.marks)})" if p.marks else ""))
    L.append("")
    L.append("Target:")
    for m in recipe.wanted:
        L.append(f"- {m.name} ({m.side})" if m.side else f"- {m.name}")
    for _, f in recipe.finish:
        L.append(f"- {f.goal} (the last step, after the mods)")
    L.append("")
    L.append(_start(recipe))
    if recipe.outline:
        L.append("")
        L.append("The idea:")
        L += [f"- {x}" for x in recipe.outline]
    if recipe.finder:
        L.append("")
        L.append("Where is my item (find the row that fits the item in hand; where two fit, the step it came from decides):")
        for r in recipe.finder:
            came = ", ".join(f"step {k}" for k in r.came_from) or "the start"
            L.append(f"- step {r.step} ({r.action}): {_entering(recipe, r.holds)}; {r.rarity.capitalize()}; comes from {came}")
    rare_steps = [s for s in recipe.steps if s.uses < RARE_STEP]
    for s in recipe.steps:
        if s in rare_steps:
            continue
        L += [""] + _step_lines(recipe, s)
    for n, f in recipe.finish:
        L.append("")
        L.append(f"Step {n}: {f.action} (the finish)")
        L.append(f"The mods are done. Use {f.action} until the item has {f.goal}: about {f.uses:.1f} uses at {f.price:,.3f} c, {f.cost:,.2f} c a craft.")
        if f.approximate:
            L.append(f"The count is approximate: {f.approximate}.")
    if rare_steps:
        L.append("")
        L.append(f"Very rare steps (used under {RARE_STEP} times a craft):")
        for s in rare_steps:
            L += [""] + _step_lines(recipe, s)
    return "\n".join(L) + "\n"


def _step_lines(recipe: ShortRecipe, s) -> list[str]:
    L = [f"Step {s.number}: {s.action}, {s.price:,.3f} c a use"]
    L.append(f"The item here: {_entering(recipe, s.entering)}.")
    g = s.guarantee
    if g is not None:
        side = f" (a {g.side})" if g.side else ""
        L.append(f"{s.action} always gives {g.mod}{side}" + ("; every other mod is rolled anew, except a fractured mod, which stays." if g.rerolls_rest else "."))
    L.append(f"Used {s.uses:.2f} times a craft ({s.cost:,.2f} c a craft).")
    lines: list[tuple[float, str]] = []
    if s.done_chance > 0:  # always the first line and never folded: the player checks for the finished item before anything else
        where = "done" if s.done_to == "done" else s.done_to
        held = {g.leaf for g in s.entering if g.kind == "mod" and g.state == "pass"}
        new = [m.name for i, m in enumerate(recipe.wanted) if i not in held]
        what = f" (it now has {' and '.join(new)})" if new else ""
        if not s.catches and s.otherwise is None and s.done_chance >= 1 - 1e-9:
            L.append(f"- every use makes the target -> {where}")
        else:
            L.append(f"- if the item is the target{what} -> {where} ({percent(s.done_chance)} a use)")
    for c in s.catches:
        lines.append((c.chance, f"if {_signs(recipe, c.signs)} -> {_to(c.to, s.number)}"))
    if s.otherwise is not None:
        seen = [sign_words(recipe, x) for x in s.otherwise.seen]
        if s.otherwise.not_all:  # no one sign says what is left: say what every such item holds
            seen += [sign_words(recipe, x) for x in s.otherwise.common] or [
                " or ".join(sign_words(recipe, n) if (n := x.negation()) is not None else f"not {sign_words(recipe, x)}" for x in grp)
                for grp in s.otherwise.not_all]
        lines.append((s.otherwise.chance, "otherwise" + (f" ({'; '.join(seen)})" if seen and s.catches else "") + f" -> {_to(s.otherwise.to, s.number)}"))
    rare = [x for x in lines if x[0] < RARE_CHANCE]
    for ch, text in lines:
        if ch >= RARE_CHANCE:
            L.append(f"- {text} ({percent(ch)} a use)")
    if rare:
        L.append(f"- very rare, under {percent(RARE_CHANCE)} a use each: " + "; ".join(t for _, t in rare))
    if s.refused is not None:
        L.append(f"- if the game refuses {s.action} on the item -> {_to(s.refused.to, s.number)} ({s.refused.times:.2f} times a craft)")
    return L


def recipe_main(argv: Sequence[str], *, env: Mapping[str, str] | None = None, data=None) -> int:
    """`recipe PLAN [DRAFT]`: the short recipe of a saved plan, routed as the draft says (a recipe file), or searched for without one."""
    from ..budget import default_memory_mb
    from ..config import MEMORY_SHARE_SETTING, load_config
    from ..data import load_game_data
    from ._plan_file import load_plan

    parser = argparse.ArgumentParser(prog="crafting-system recipe", description="Print the short recipe of a saved plan: searched for, or routed by a draft file.")
    parser.add_argument("plan", help="a plan file written by --save-plan")
    parser.add_argument("draft", nargs="?", help="the recipe's routing (JSON: steps with action, catches, else, refused); without it the recipe is searched for")
    parser.add_argument("--catches", type=int, default=3, help="at most this many checks a step (default 3)")
    parser.add_argument("--signs", type=int, default=1, help="at most this many things to look at in one check (default 1, the owner's form)")
    parser.add_argument("--max-over", type=float, default=25.0, help="offer a recipe only within this many percent over the full plan (default 25)")
    parser.add_argument("--seconds", type=float, default=None, help="the search's time budget in seconds (default: the planner's, a setting of the machine)")
    parser.add_argument("--memory-mb", type=float, default=None,
                        help="the search's memory limit in MB (default: the planner's memory_limit_mb setting); a recipe that does not fit "
                             "it is answered 'no short recipe: too large for the memory limit'")
    parser.add_argument("--plan-of-older-code", action="store_true",
                        help="read a plan file written by older plan-making code (as the board pipeline reads them); its classes must still load")
    args = parser.parse_args(list(argv))
    config = load_config(env)
    game = data if data is not None else load_game_data(cache_dir=config.cache_dir)
    plan = load_plan(Path(args.plan), game, check_code=not args.plan_of_older_code).plan
    try:
        draft = RecipeDraft.from_dict(json.loads(Path(args.draft).read_text(encoding="utf-8"))) if args.draft else None
    except RecipeRefused as refused:  # a draft file that says a thing no sign says, or hides a refusal
        print(no_recipe_text(NoShortRecipe(f"the draft breaks a rule of the short recipe: {refused.words}", float(plan.craft_mean + plan.start_price.chaos), refused.rule)), end="")
        return 0
    memory = args.memory_mb if args.memory_mb is not None else config.memory_limit_mb
    if memory == MEMORY_SHARE_SETTING:
        memory = default_memory_mb()
    print(recipe_text(recipe_beside(plan, draft, catches=args.catches, signs=args.signs, max_over=args.max_over / 100.0, seconds=args.seconds,
                                    memory_mb=memory)), end="")
    return 0
