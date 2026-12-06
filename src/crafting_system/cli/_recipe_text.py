"""The short recipe in a player's words (#1816, #2135): `recipe_text(recipe)` prints a `ShortRecipe` the planner made; the `recipe` command
reads a saved plan and a draft, asks the planner for the recipe and prints it. Nothing is computed here but percents, the fold of rare lines
and the choice of words; what the words rest on (the phases, the start over, what a line's items hold) is the planner's.

What the text holds, by the reading rules of #1816 and #2135: the price of the recipe beside the full plan's ("the full plan is N% cheaper")
and, for a reference craft, beside the guide's route as the route page prices it, with where the two part (f); "a craft" said once; the price
list with the source and day the route page gives and each approximate price marked (16); the start item as what to buy, its rarity said
once (6, 11, d); a wipe folded into one "start over with this item" line (g); for a long recipe the phases in play order, "the idea" made
from them, and a finder whose rows cannot both fit one item (8, 14, e, g); each step with what one use takes where that is more than one
thing (c), what its action always gives and on which side (6, 12), its lines in percents (13), each named by what the player sees: a
wanted mod in place of a count of open slots where the two pick the same items, "X is gone" or "X is still there" where every item that
enters the step held X, "a prefix is gone" where the count says just that (a, h), and what the action may have added (the reading of rule
4); the "otherwise" line saying what the player sees (3) and the refused line (1); lines under 0.1% a use and steps used under 0.01 times a
craft folded into "very rare" (13); the finish as the last step (5, 15). Every mod line in the one format of the route page,
`text · T1` (OR-15, OR-47; i). No word of the planner's own (9).
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..planner import (
    RECIPE_AGAIN,
    RECIPE_RARE_STEP,
    RECIPE_START_OVER,
    RECIPE_WIPE,
    NoShortRecipe,
    RecipeDraft,
    RecipeRefused,
    ShortRecipe,
    Sign,
    proof_words,
    recipe_beside,
)

RARE_CHANCE = 0.001  # a line under this chance a use is folded into "very rare" (rule 13)
RARE_STEP = RECIPE_RARE_STEP  # a step used fewer times a craft than this is listed among the very rare steps (rule 13); the planner numbers them last
A_CRAFT = "a craft = one finished item made from the start item, every start over included"


@dataclass(frozen=True)
class RecipeGuide:
    """The guide's route of a reference craft as the route page prices it (`_reference_guide.reference_beside`): its name, its cost with
    the start item, what was added to its words to price it, and the page's lines on where the recipe and the route part (#2135 f)."""

    name: str
    cost: float | None
    reading: str = ""
    recorded: bool = False
    lines: tuple[str, ...] = ()
    refused: str = ""


def percent(x: float) -> str:
    v = 100.0 * x
    if v >= 10 or v == 0:
        return f"{v:.0f}%"
    if v >= 1:
        return f"{v:.1f}%"
    return f"{v:.2f}%"


def _wanted(recipe: ShortRecipe, leaf: int):
    m = recipe.wanted[leaf] if leaf < len(recipe.wanted) else None
    name = m.name if m else f"wanted mod {leaf + 1}"
    return name, (m.generic if m else name)


def sign_words(recipe: ShortRecipe, g: Sign) -> str:
    if g.kind == "mod":
        name, generic = _wanted(recipe, g.leaf)
        return {"pass": f"has {name}", "present": f"has {generic} · any tier", "absent": f"no {generic}",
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
    if g.value.startswith(("crafted", "fractured")):  # a mod on the item, in the one format: "has X · crafted", "no X · crafted"
        if g.value in ("crafted", "fractured"):
            return f"has {words}" if g.present else f"no {words.removeprefix('a ')}"
        return f"has {words}" if g.present else f"no {words}"
    return words if g.present else f"not {words}"


def _held(entering: Sequence[Sign], g: Sign) -> str | None:
    """The words of `g` against what every item entering the step held (#2135 a): "X is gone" for a mod or a bench craft every one held
    and this item lacks, "X is still there" for one every one held and this item keeps; None where the entering items do not say it."""
    if g.kind == "mod":
        had = {x.state for x in entering if x.kind == "mod" and x.leaf == g.leaf}
        if had & {"pass", "present"}:
            if g.state == "absent":
                return "gone"
            if g.state == "present" or (g.state == "pass" and "pass" in had):
                return "kept"
        return None
    if g.kind == "flag":
        held = [x.value for x in entering if x.kind == "flag" and x.present and (x.value == g.value or x.value.startswith(g.value + ":"))]
        if held:
            return "gone" if not g.present else "kept"
    return None


def _flag_held(recipe: ShortRecipe, entering: Sequence[Sign], g: Sign) -> str:
    """The name of the flag `g` stands for on these items: the one bench craft every entering item holds where `g` is "a bench-crafted mod"."""
    held = [x.value for x in entering if x.kind == "flag" and x.present and x.value.startswith(g.value + ":")]
    return recipe.flag_name(held[0]) if len(held) == 1 else recipe.flag_name(g.value)


def _said(recipe: ShortRecipe, entering: Sequence[Sign], g: Sign) -> str:
    how = _held(entering, g)
    if how is None:
        return sign_words(recipe, g)
    if g.kind == "mod":
        name, generic = _wanted(recipe, g.leaf)
        what = name if g.state == "pass" else generic
    else:
        what = _flag_held(recipe, entering, g)
    return f"{what} is gone" if how == "gone" else f"{what} is still there"


def _seen_words(recipe: ShortRecipe, entering: Sequence[Sign], signs: Sequence[Sign]) -> list[str]:
    """What an otherwise line's items show, a wanted mod present and below its tier said once ("has X below the wanted tier")."""
    low = {g.leaf for g in signs if g.kind == "mod" and g.state == "present"} & {g.leaf for g in signs if g.kind == "mod" and g.state == "notpass"}
    out = []
    for g in signs:
        if g.kind == "mod" and g.leaf in low:
            if g.state == "present":
                out.append(_mods_of(recipe, g.leaf, (1,)))
            continue
        out.append(_said(recipe, entering, g))
    return out


def _signs(recipe: ShortRecipe, signs: Sequence[Sign], joint: str = " and ", entering: Sequence[Sign] = ()) -> str:
    return joint.join(_said(recipe, entering, g) for g in signs)


def _mods_of(recipe: ShortRecipe, leaf: int, states: Sequence[int]) -> str:
    name, generic = _wanted(recipe, leaf)
    words = {(2,): f"has {name}", (0,): f"no {generic}", (1,): f"has {generic} below the wanted tier", (1, 2): f"has {generic} · any tier",
             (0, 1): f"no {name} (missing or below that tier)", (0, 2): f"{name} or none (never below that tier)"}
    return words[tuple(states)]


def _not_twice(recipe: ShortRecipe, signs: Sequence[Sign]) -> list[Sign]:
    """`signs` without a bench craft's flag where the same mod is a wanted mod the signs already say is held (one line, not two)."""
    held = {_wanted(recipe, g.leaf)[0] for g in signs if g.kind == "mod" and g.state == "pass"}
    return [g for g in signs if not (g.kind == "flag" and g.present and _same_mod(recipe.flag_name(g.value), held))]


def _text(line: str) -> str:
    """A mod line without its marks and its numbers: "+(6-11)% to Lightning Resistance · T8 · fractured" -> "+#% to Lightning Resistance"."""
    return re.sub(r"\(?[\d.]+-[\d.]+\)?|[\d.]+", "#", line.split(" · ")[0])


def _same_mod(words: str, held) -> bool:
    """Whether a flag's words ("X · T2 · fractured", "X · crafted") name a mod among `held` wanted mods' names (the same mod line, its
    roll aside: a fractured mod at one tier is the wanted mod the item holds, said once, #2260)."""
    return any(_text(words) == _text(name) for name in held)


def _fractured_leaves(recipe: ShortRecipe, signs: Sequence[Sign]) -> set[int]:
    """The wanted mods held at their tier whose mod on the item is fractured (a fractured flag of the same mod line): said once, as the
    wanted mod with its mark (#2260)."""
    out = set()
    for g in signs:
        if g.kind == "mod" and g.state == "pass":
            name = _wanted(recipe, g.leaf)[0]
            if any(x.kind == "flag" and x.present and x.value.startswith("fractured") and _same_mod(recipe.flag_name(x.value), {name})
                   for x in signs):
                out.add(g.leaf)
    return out


def _row_mods(recipe: ShortRecipe, r) -> list[str]:
    """A finder row's wanted mods; where the row's items each hold exactly one of several mods at its tier and none of the others (`one_of`),
    that is said once ("one of: A; B") in place of "A or none", "B or none"."""
    either = [leaf for leaf, states in r.statuses if tuple(states) == (0, 2)]
    out = []
    if len(either) >= 2 and r.one_of:
        out.append("exactly one of: " + "; ".join(_wanted(recipe, leaf)[0] for leaf in either))
    else:
        either = []
    out += [_mods_of(recipe, leaf, states) for leaf, states in r.statuses if leaf not in either]
    return out


def _entering(recipe: ShortRecipe, signs: Sequence[Sign]) -> str:
    fractured = _fractured_leaves(recipe, signs)
    signs = _not_twice(recipe, signs)
    if any(g.kind == "rarity" and g.value == "normal" for g in signs):
        rest = [g for g in signs if g.kind == "flag" and g.value.split(":")[0] in ("influence", "corrupted")]
        return "; ".join(["Normal, no mods"] + [sign_words(recipe, g) for g in rest])
    out = []
    low = {g.leaf for g in signs if g.kind == "mod" and g.state == "present"} & {g.leaf for g in signs if g.kind == "mod" and g.state == "notpass"}
    for g in signs:
        if g.kind == "mod" and g.leaf in low:
            if g.state == "present":
                out.append(_mods_of(recipe, g.leaf, (1,)))
            continue
        out.append(sign_words(recipe, g) + (" · fractured" if g.kind == "mod" and g.state == "pass" and g.leaf in fractured else ""))
    return "; ".join(out) or "nothing common to every item"


def _table_of(recipe: ShortRecipe | None, number) -> object | None:
    """The phase table (`PhaseTable`) that stands for step `number`, if one does."""
    if recipe is None or not isinstance(number, int):
        return None
    return next((t for t in recipe.tables if number in t.steps), None)


def _to(to, here: int, recipe: ShortRecipe | None = None) -> str:
    t = _table_of(recipe, to)
    if t is not None:
        return f"phase {t.phase}: its table"
    if to == RECIPE_AGAIN:
        return f"step {here} again"
    if to == RECIPE_START_OVER:
        if recipe is not None and recipe.restart_wipe:  # a given start wiped back by its orb (#1691, #2176), never bought again
            return f"start over: {' and '.join(recipe.restart_wipe)} on this item ({recipe.restart_price:,.3f} c), back to the start item"
        return "start over with a new start item"
    if to == RECIPE_WIPE:
        return "start over with this item"
    return f"step {to}"


def _rarity_words(rarity: str) -> str:
    return rarity.capitalize() if rarity in ("normal", "magic", "rare", "unique") else rarity


def _start(recipe: ShortRecipe) -> str:
    s = recipe.start
    plain = s.rarity == "normal" and not s.fractured and not s.as_listed
    parts = [s.base, "Normal, no mods" if plain else _rarity_words(s.rarity)]
    if s.item_level:
        parts.append("item level " + str(s.item_level) + " or more")  # words of the page, not a price key (the start price is the plan's)
    if s.influences:
        parts.append(" and ".join(i.capitalize() for i in s.influences) + " influence")
    parts += [f"{f} · fractured" for f in s.fractured]
    other = other_mods_words(recipe)
    if other:
        parts.append(other)
    return f"Buy: {', '.join(parts)}. Price {s.price:,.2f} c."


def other_mods_words(recipe: ShortRecipe, rerolled: bool = False) -> str:
    """What the start item holds beside the mods the Buy line names, in words; "" for a plain Normal item. `rerolled`: the caller knows
    step 1 rolls them anew (the route page reads it from the full plan's start row, #2260)."""
    s = recipe.start
    if s.as_listed:
        return "as listed (the recipe does not look at what else the listing holds)"
    if s.rarity == "normal" and not s.fractured:
        return ""
    first = recipe.steps[0].guarantee if recipe.steps else None
    if s.other_mods == "none" and (rerolled or (first is not None and first.rerolls_rest)):
        return f"any other mods (step 1, {recipe.steps[0].action}, rolls them anew)"
    return "no other mods" if s.other_mods == "none" else s.other_mods


STOCK_HEAD = "Stock up: a craft takes on average"


def units_words(units: float) -> str:
    """A count of goods to three figures, as the route page's shopping list says it: 1,580, 18.8, 9.53."""
    r = float(f"{units:.3g}")
    return f"{r:,.0f}" if r >= 100 else f"{r:g}"


def stock_line(recipe: ShortRecipe) -> str:
    """The goods the recipe takes in a craft on average, in one line (#2260: the bulk currency to stock); "" where the planner gave none."""
    if not recipe.stock:
        return ""
    # a price's own caveat (a stand-in, a vendor recipe's share, no market count) beside the count; its age is the stale-price line's
    marks = {p.name: tuple(m for m in p.marks if not re.match(r"price of \d{4}-\d\d-\d\d", m)) for p in recipe.prices}
    said = [f"{units_words(u)} {g}" + (f" (its price is approximate: {'; '.join(marks[g])})" if marks.get(g) else "") for g, u in recipe.stock]
    return (f"{STOCK_HEAD} about " + (said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1])
            + ". These are means: many crafts take more, so keep more at hand.")


def _numbers(ns: Sequence[int]) -> str:
    """Step numbers as runs: "steps 6 to 16 and 23"."""
    ns = sorted(ns)
    runs: list[list[int]] = []
    for n in ns:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    said = [f"{r[0]}" if len(r) == 1 else f"{r[0]} and {r[1]}" if len(r) == 2 else f"{r[0]} to {r[-1]}" for r in runs]
    word = "step" if len(ns) == 1 else "steps"
    return f"{word} " + (said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1])


def _phase_goal(recipe: ShortRecipe, phase) -> str:
    """What a phase makes, by the wanted mods it makes, else by the state it leaves the item in."""
    mods = [g for g in phase.makes if g.kind == "mod" and g.state in ("pass", "present")]
    shown = mods or [g for g in phase.makes if not (g.kind == "mod" and g.state in ("absent", "notpass"))]
    joint = " and " if mods else "; "
    return joint.join(sign_words(recipe, g).removeprefix("has ") for g in shown) or "the next phase's item"


def _phase_line(recipe: ShortRecipe, phase) -> str:
    acts = ", ".join(phase.actions[:4]) + (f" and {len(phase.actions) - 4} more" if len(phase.actions) > 4 else "")
    goal = _phase_goal(recipe, phase)
    if phase.last:
        head = f"finish the target: {goal}" if goal != "the next phase's item" else "finish the target"
    else:
        head = f"until the item has {goal}" if any(g.kind == "mod" for g in phase.makes) else f"until the item is: {goal}"
    table = next((t for t in recipe.tables if t.phase == phase.number), None)
    if table is not None:
        acts = ", ".join(dict.fromkeys(r.action for r in table.rows if r.action))
        return f"Phase {phase.number} (one table; {acts}): {head}; after every action look at the item again and take the row that fits"
    shown = [n for n in phase.steps if _table_of(recipe, n) is None]
    # Every step of this phase taken into another phase's table: a road step (a phase of its own) that a later loop sends items back
    # to, whose every line leads into that loop (test_a_road_step_a_later_loop_sends_items_back_to_joins_its_table_and_its_phase_is_said_by_it).
    if not shown:
        held = sorted({_table_of(recipe, n).phase for n in phase.steps})
        acts = ", ".join(dict.fromkeys(s.action for s in recipe.steps if s.number in phase.steps))
        return f"Phase {phase.number} ({acts}): {head}; its steps are rows of the table of phase {', '.join(map(str, held))}"
    if len(shown) < len(phase.steps):  # a step of this phase that a table stands for is said with the table
        acts = ", ".join(dict.fromkeys(s.action for s in recipe.steps if s.number in shown))
    loop = "; its steps send the item back among themselves until it is there" if phase.loops else ""
    return f"Phase {phase.number} ({_numbers(shown)}; {acts}): {head}{loop}"


def no_recipe_text(no: NoShortRecipe) -> str:
    text = f"No short recipe for this plan: {no.reason}. Follow the full plan ({no.plan_mean:,.2f} c a craft).\n"
    if no.searched:  # what the search did, so a search stopped by its time or memory limit does not read as one that finished
        text += "What the search did:\n" + "".join(f"- {line}\n" for line in no.searched)
    return text


def _guide_lines(recipe: ShortRecipe, guide: RecipeGuide) -> list[str]:
    if guide.cost is None:
        return [f"The guide's route ({guide.name}): not compared" + (f": {guide.refused}." if guide.refused else ".")]
    how = "the figure its file records" if guide.recorded else "priced on these prices"
    L = [f"The guide's route ({guide.name}): {guide.cost:,.2f} c a craft, {how}" + (f" ({guide.reading})" if guide.reading else "") + "."]
    if guide.cost > 0:
        L.append(f"This recipe costs {recipe.mean / guide.cost:,.2f} times as much as the guide's route, the full plan "
                 f"{recipe.plan_mean / guide.cost:,.2f} times.")
    if guide.lines:
        L.append("Where this recipe and the guide's route spend differently:")
        L += [f"- {x}" for x in guide.lines]
    return L


def recipe_text(recipe: ShortRecipe | NoShortRecipe, guide: RecipeGuide | None = None, proof: str = "") -> str:
    if isinstance(recipe, NoShortRecipe):
        return no_recipe_text(recipe)
    L: list[str] = []
    in_tables = {n for t in recipe.tables for n in t.steps}
    n_steps = len([s for s in recipe.steps if s.number not in in_tables]) + len(recipe.finish)
    phased = len(recipe.phases) > 1 and bool(recipe.outline)
    tables = f" and {len(recipe.tables)} table{'s' if len(recipe.tables) != 1 else ''}" if recipe.tables else ""
    L.append(f"Short recipe: {n_steps} step{'s' if n_steps != 1 else ''}{tables}" + (f", in {len(recipe.phases)} phases." if phased else "."))
    if recipe.over_plan > 0.0005:
        cheaper = (recipe.mean - recipe.plan_mean) / recipe.mean
        L.append(f"Price: {recipe.mean:,.2f} c a craft, the start item included. The full plan costs {recipe.plan_mean:,.2f} c: this recipe is "
                 f"{percent(recipe.over_plan)} dearer (the full plan {percent(cheaper)} cheaper), the price of a recipe this short.")
    else:
        L.append(f"Price: {recipe.mean:,.2f} c a craft, the start item included: the same as the full plan ({recipe.plan_mean:,.2f} c).")
    if proof:  # how sure the full plan is, in the page's one sentence (OR-59): a heavy craft's plan is the best found, not proved
        L.append(f"The full plan: {proof}")
    if guide is not None:
        L += _guide_lines(recipe, guide)
    restarts = recipe.start_over is not None or any(c.to in (RECIPE_START_OVER, RECIPE_WIPE) for st in recipe.steps for c in st.catches) or any(
        st.otherwise is not None and st.otherwise.to in (RECIPE_START_OVER, RECIPE_WIPE) for st in recipe.steps)
    L.append(f"(a craft = one finished item made from the start item{', every start over included' if restarts else ''}; every number "
             "'a craft' below is a mean over many crafts.)")
    L.append("")
    L.append(f"Prices ({recipe.price_words}):" if recipe.price_words else f"Prices of {recipe.price_day}:")
    for p in recipe.prices:
        L.append(f"- {p.name}: {p.chaos:,.3f} c" + (f" (approximate: {'; '.join(p.marks)})" if p.marks else ""))
    L.append("")
    L.append("Target:")
    for m in recipe.wanted:
        L.append(f"- {m.side}: {m.name}" if m.side else f"- {m.name}")
    for _, f in recipe.finish:
        L.append(f"- {f.goal} (the last step, after the mods)")
    L.append("")
    L.append(_start(recipe))
    if stock_line(recipe):
        L.append(stock_line(recipe))
    if recipe.start_over is not None:
        o = recipe.start_over
        then = f"the table of phase {_table_of(recipe, o.then).phase}" if _table_of(recipe, o.then) is not None else f"the lines of step {o.then}"
        L.append(f"Start over with this item (where a line says so): {', then '.join(o.actions)} ({o.price:,.3f} c), then go on by "
                 f"{then}. Done {o.uses:.2f} times a craft ({o.cost:,.2f} c a craft).")
    if phased:
        L.append("")
        L.append("The idea:")
        L += [f"- {_phase_line(recipe, ph)}" for ph in recipe.phases]
    elif recipe.outline:
        L.append("")
        L.append("The idea:")
        L += [f"- {x}" for x in recipe.outline]
    if recipe.finder:
        L.append("")
        L.append("Where is my item (find the row that fits the item in hand):")
        for r in recipe.finder:
            if r.step in in_tables:  # a table is its own finder
                continue
            came = ", ".join(dict.fromkeys(_to(k, -1, recipe) for k in r.came_from)) or ("a start over" if r.after_start_over else "the start")
            if r.after_start_over and r.came_from:
                came += ", a start over"
            said = [_rarity_words(r.rarity)] if r.rarity != "any" else []
            if any(g.kind == "rarity" and g.value == "normal" for g in r.holds):
                said = [_entering(recipe, r.holds)]
            else:
                said += _row_mods(recipe, r)
                held = {_wanted(recipe, leaf)[0] for leaf, states in r.statuses if tuple(states) == (2,)}
                said += [sign_words(recipe, g) for g in r.holds if g.kind not in ("mod", "rarity") and not (g.kind == "flag" and _same_mod(recipe.flag_name(g.value), held))]
            said += [sign_words(recipe, g) for g in r.apart]
            ties = [k for k in r.ties if _table_of(recipe, k) is None]
            ties_said = ", ".join(([_numbers(ties)] if ties else []) + list(dict.fromkeys(_to(k, -1, recipe) for k in r.ties if _table_of(recipe, k) is not None)))
            tie = f"; an item that also fits {ties_said}: the step it came from decides" if r.ties else ""
            L.append(f"- step {r.step} ({r.action}): {'; '.join(said)}; comes from {came}{tie}")
        for t in recipe.tables:  # a table is its own finder: one line says where its items are
            L.append(f"- any other item of phase {t.phase} (the item between its rows' actions): phase {t.phase}: its table")
    rare_steps = [s for s in recipe.steps if s.uses < RARE_STEP and s.number not in in_tables]
    phase_of = {ph.number: ph for ph in recipe.phases}
    shown_phase = None
    shown_tables: set = set()
    for s in recipe.steps:
        if s in rare_steps:
            continue
        t = _table_of(recipe, s.number)
        if t is not None and t.phase in shown_tables:
            continue
        if phased and s.phase != shown_phase and not (s.number in in_tables and _table_of(recipe, s.number).phase != s.phase):
            shown_phase = s.phase
            L += ["", f"== {_phase_line(recipe, phase_of[s.phase])}"]
        if t is not None:
            if t.phase == s.phase and t.phase not in shown_tables:
                shown_tables.add(t.phase)
                L += [""] + _table_lines(recipe, t)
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


def _line_signs(recipe: ShortRecipe, s, c) -> str:
    """A catch's condition by what the player sees: the wanted mod that picks the same items, a slot count said as a mod gone or come."""
    if c.said_as:
        return _signs(recipe, c.said_as, entering=s.entering)
    if c.slot_change:
        side, move = c.slot_change
        return f"a {side} is gone ({sign_words(recipe, c.signs[0])})" if move > 0 else f"a {side} was added ({sign_words(recipe, c.signs[0])})"
    return _signs(recipe, c.signs, entering=s.entering)


def _then(recipe: ShortRecipe, line, shown: Sequence[Sign] = (), given: str = "") -> str:
    """What the line's items hold beyond its own signs: the wanted mods the action may have added, and those it took (#2135). A mod the
    line says is not at its tier and that the items now hold is said "below the wanted tier"."""
    out = ""
    if line.lost:
        out += "; " + " and ".join(f"{_wanted(recipe, g.leaf)[1]} is gone" for g in line.lost)
    added = [g for g in line.then_has if not (given and _text(_wanted(recipe, g.leaf)[0]) == _text(given))]  # the step's own guarantee is said once
    if added:
        low = {g.leaf for g in shown if g.kind == "mod" and g.state == "notpass"}
        words = [_mods_of(recipe, g.leaf, (1,)).removeprefix("has ") if g.state == "present" and g.leaf in low else sign_words(recipe, g).removeprefix("has ")
                 for g in added]
        out += f"; the item then has {' and '.join(words)}"
    return out


_TAG_LOCKS = {"Attack": "Attack Speed", "Caster": "Cast Speed"}  # a metamod's tag and a mod of that tag a player knows


def _tag_lock_lines(recipe: ShortRecipe, s) -> list[str]:
    """Why an Orb of Annulment on an item that holds "Cannot roll Attack Modifiers" (or Caster) never takes its attack (caster) mods: the
    route page says it, the recipe did not (#2136: R14's steps 10 to 12 show no outcome that loses the Attack Speed). The rule is the game's
    up to 3.29 (claim `metamods.annulment_respects_locks_and_tags`; Craft of Exile's emulator, 0 of 1,000 Annulments took it)."""
    if "Annulment" not in s.action:
        return []
    held = [recipe.flag_name(g.value) for g in s.entering if g.kind == "flag" and g.present]
    out = []
    for tag, example in _TAG_LOCKS.items():
        if any(words.startswith(f"Cannot roll {tag} Modifiers") for words in held):
            named = any(example in mod.name for mod in recipe.wanted)  # the example only where the target asks such a mod (checker)
            out.append(
                f"Cannot roll {tag} Modifiers is on the item here: while it is on, the {s.action} removes none of the item's {tag.lower()} mods"
                + (f" (its {example} stays)" if named else "") + ", only its other mods."
            )
    return out


def _table_lines(recipe: ShortRecipe, t) -> list[str]:
    """A phase written as one table (#1816, board line D): the rows in order, each with what it is taken for a craft."""
    letter = chr(ord("A") + [x.phase for x in recipe.tables].index(t.phase))
    L = ["Look at the item and take the FIRST row that fits (the order matters); after the row's action, look at the item again."]
    members = [s for s in recipe.steps if s.number in t.steps]  # none of them finishes the item: a phase that does stays as steps
    for n, r in enumerate(t.rows, 1):
        cond = _signs(recipe, r.signs) if r.signs else "otherwise"
        if r.action:
            needs = next((s.needs for s in members if s.action == r.action and s.needs), "")
            what = f"{r.action}" + (f" (one use takes {needs})" if needs else "")
            count = f"(about {r.times:.2f} uses a craft, {r.cost:,.2f} c a craft)"
        else:
            what = _to(r.to, -1, recipe)
            count = f"(about {r.times:.2f} times a craft)"
        L.append(f"- {letter}{n}. {'if ' if r.signs else ''}{cond} -> {what} {count}")
    for s in members:
        for line in _tag_lock_lines(recipe, s):
            if line not in L:
                L.append(line)
    # where the table is left for steps: from there the steps lead, even where the item would also fit a row of the table (#2170)
    exits = [(n, r.to) for n, r in enumerate(t.rows, 1) if not r.action and isinstance(r.to, int) and _table_of(recipe, r.to) is None]
    if exits:  # said once a table
        rows = " and ".join(f"{letter}{n}" for n, _ in exits)
        to = " and ".join(dict.fromkeys(f"step {k}" for _, k in exits))
        verb = "leaves" if len(exits) == 1 else "leave"
        L.append(f"Row{'s' if len(exits) > 1 else ''} {rows} {verb} the table for {to}; from there follow the steps' own lines, even where "
                 "the item would also fit a row of this table.")
    return L


def _step_lines(recipe: ShortRecipe, s) -> list[str]:
    L = [f"Step {s.number}: {s.action}, {s.price:,.3f} c a use" + (f" (one use takes {s.needs})" if s.needs else "")]
    L.append(f"The item here: {_entering(recipe, s.entering)}.")
    g = s.guarantee
    if g is not None:
        side = f" (a {g.side})" if g.side else ""
        L.append(f"{s.action} always gives {g.mod}{side}" + ("; every other mod is rolled anew, except a fractured mod, which stays." if g.rerolls_rest else "."))
    L += _tag_lock_lines(recipe, s)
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
        lines.append((c.chance, f"if {_line_signs(recipe, s, c)} -> {_to(c.to, s.number, recipe)}{_then(recipe, c, c.signs, s.guarantee.mod if s.guarantee else "")}"))
    if s.otherwise is not None:
        seen = _seen_words(recipe, s.entering, s.otherwise.seen)
        if s.otherwise.not_all:  # no one sign says what is left: say what every such item holds
            seen += _seen_words(recipe, s.entering, s.otherwise.common) or [
                " or ".join(sign_words(recipe, n) if (n := x.negation()) is not None else f"not {sign_words(recipe, x)}" for x in grp)
                for grp in s.otherwise.not_all]
        seen = list(dict.fromkeys(seen))
        lines.append((s.otherwise.chance, "otherwise" + (f" ({'; '.join(seen)})" if seen and s.catches else "") + f" -> {_to(s.otherwise.to, s.number, recipe)}"
                       + _then(recipe, s.otherwise, s.otherwise.seen, s.guarantee.mod if s.guarantee else "")))
    rare = [x for x in lines if x[0] < RARE_CHANCE]
    for ch, text in lines:
        if ch >= RARE_CHANCE:
            L.append(f"- {text} ({percent(ch)} a use)")
    if rare:
        L.append(f"- very rare, under {percent(RARE_CHANCE)} a use each: " + "; ".join(t for _, t in rare))
    if s.refused is not None:
        why = f": {'; or '.join(s.refused.why[:3])}" if s.refused.why else ""
        L.append(f"- if the game refuses {s.action} on the item{why} -> {_to(s.refused.to, s.number, recipe)} ({s.refused.times:.2f} times a craft)")
    return L


RECKON = object()  # `recipe_guide`'s `beside` when the caller has not priced the guide: it is priced here


def recipe_guide(recipe: ShortRecipe, saved, game, beside=RECKON) -> RecipeGuide | None:
    """The guide's route of the saved plan's target when it is a reference craft, priced as the route page prices it (`reference_beside`),
    with the page's own lines on where the two spend differently (`against_guide`), read for the recipe's steps in place of the plan's;
    None for a target that is no reference craft. `saved` is the loaded plan file (its plan and the target as its file states it).
    `beside` is the guide the page already priced (`reference_beside`'s answer, None for no reference craft), so it is not priced twice."""
    from ._reference_guide import reference_beside
    from ._route_view import AGAINST_GUIDE, StepRow, _View, against_guide, cost_rows, given_route_input, guide_name, route_input

    if beside is RECKON:
        beside = reference_beside(game, saved.plan, saved.target)
    if beside is None:
        return None
    from crafting_system.config import find_project_root

    from ._reference_guide import _reference

    bench = _reference(game, saved.target, find_project_root())
    titled = bench.title.rsplit("(", 1)[-1].rstrip(")") if bench is not None and bench.title.endswith(")") else ""
    name = titled or (guide_name(beside.route.name) if beside.route is not None and beside.route.name else "the guide's route")
    cost, recorded = beside.cost()
    lines: tuple[str, ...] = ()
    if cost is not None and beside.given is not None and beside.route is not None:
        try:
            theirs = cost_rows(given_route_input(beside.judged, beside.route, beside.given), game, None)
            view = _View(route_input(saved.plan), game, None, "p-", False)
            titles = {}
            for step in view.flow.steps:  # the page's title of each action, so the two routes' kinds of step are named alike
                if step.action is not None and step.action.label not in titles:
                    titles[step.action.label] = view.title(step.action)
            ours = [StepRow(1, "the start item", (), None, "", cost=recipe.start.price)]
            for st in recipe.steps:
                ours.append(StepRow(len(ours) + 1, titles.get(st.action, st.action), (), None, "", cost=st.cost, uses=st.uses))
            if recipe.start_over is not None:
                o = recipe.start_over
                ours.append(StepRow(len(ours) + 1, titles.get(o.actions[0], o.actions[0]), (), None, "", cost=o.cost, uses=o.uses))
            for _, f in recipe.finish:
                ours.append(StepRow(len(ours) + 1, f.action, (), None, "", cost=f.cost, uses=f.uses))
            spent = sum(row.cost for row in ours)
            if recipe.mean - spent > 0.005:  # what the "start over" lines spend: new start items, or the wipe of a given one
                ours.append(StepRow(len(ours) + 1, "Restart", (), None, "", cost=recipe.mean - spent))
            block = against_guide(tuple(ours), theirs, (recipe.mean, cost), beside.reading)
            if block is not None and block.label == AGAINST_GUIDE:
                lines = tuple(line.text.replace("this plan", "this recipe").replace(" (step 1 and every restart)", "") for line in block.lines[1:])
        except Exception:  # noqa: BLE001  (the lines are for the comparison only: without them the two costs are said alone)
            lines = ()
    return RecipeGuide(name, cost, beside.reading, recorded, lines, beside.refused)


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
                        help="the search's memory limit in MB (default: the planner's memory limit setting); a recipe that does not fit "
                             "it is answered 'no short recipe: too large for the memory limit'")
    parser.add_argument("--plan-of-older-code", action="store_true",
                        help="read a plan file written by older plan-making code (as the board pipeline reads them); its classes must still load")
    args = parser.parse_args(list(argv))
    config = load_config(env)
    game = data if data is not None else load_game_data(cache_dir=config.cache_dir)
    saved = load_plan(Path(args.plan), game, check_code=not args.plan_of_older_code)
    plan = saved.plan
    try:
        draft = RecipeDraft.from_dict(json.loads(Path(args.draft).read_text(encoding="utf-8"))) if args.draft else None
    except RecipeRefused as refused:  # a draft file that says a thing no sign says, or hides a refusal
        print(no_recipe_text(NoShortRecipe(f"the draft breaks a rule of the short recipe: {refused.words}", float(plan.craft_mean + plan.start_price.chaos), refused.rule)), end="")
        return 0
    memory = args.memory_mb if args.memory_mb is not None else config.memory_limit_mb
    if memory == MEMORY_SHARE_SETTING:
        memory = default_memory_mb()
    recipe = recipe_beside(plan, draft, catches=args.catches, signs=args.signs, max_over=args.max_over / 100.0, seconds=args.seconds, memory_mb=memory)
    guide = recipe_guide(recipe, saved, game) if isinstance(recipe, ShortRecipe) else None
    proof = ""
    if isinstance(recipe, ShortRecipe):
        try:  # the plan's proof sentence as the route page says it (OR-59), against the guide as the page compares it (#1596)
            proof = proof_words(plan, guide.cost if guide is not None else None, recorded=bool(guide is not None and guide.recorded)).sentence
        except Exception:  # noqa: BLE001  (a plan saved by older code whose search record cannot say it: the recipe stands without it)
            proof = ""
    print(recipe_text(recipe, guide, proof), end="")
    return 0
