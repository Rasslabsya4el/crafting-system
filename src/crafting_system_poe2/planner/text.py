"""A PoE2 plan as an action plan a player reads (#2035): the words `python -m crafting_system_poe2.planner` prints.

`plan_text(plan, data)` gives the lines: the label and the mean cost (with its range and how closely it is certified when a limit
stopped the search, OR-32's note), the limit that stopped it, the start (the normal base or the bought item, with its price and where
the price comes from), then numbered steps, then what was considered, what was left out for want of a price, what the price
bound left out as dearer a use than a whole plan (#2047) and what is offered only when asked. `refusal_text(reason)` gives a refusal's.

A step is one player action on one item as the player sees it (OR-18): the item as it is, the action and its price a use, then its
catches, each with where it leads (a later step, or done), and "else" for what starts again. The plan's states that show the player
the same item and take the same action are one step (OR-18, OR-20): a mod the target does not use reads "any prefix (or suffix) the
target does not use", whatever it is, so the plan's states that differ only in such mods are one step, and its catches' chances are
the mixture of theirs, each state weighed by how often one try of the plan reaches it (`_visits`). A mod of a group the target
wants, below the tiers it accepts, reads by its group's text and "below" the worst accepted tier, and a desecrated or fractured
mod the target does not use keeps its mark: the search tells those apart. Where states that look the same still take different
actions (on a rare the search tells such mods apart by the pool weight they block, `abstraction.Keying`), each such step is named
by the one sign its action turns on, a weight a player reads on Craft of Exile (`_deciding`, #2039), and a catch that leads to one
of them leads to "step N or step M".

An essence's step names the mod the essence adds, by its text and the essence (OR-47, #2043: "+(80-89) to maximum Mana · Greater
Essence of the Mind"). A free action reads only that it is free, with no figure (#2067: the reveal at the Well of Souls).

A catch is named by the one sign the next action turns on, never by "may be" rows or ranges of free slots: what the action did to
the wanted mods and the rarity ("it turns rare and gains 35% increased Movement Speed · T1"); where that does not tell two catches of
the step apart, also the mods the target does not use that it added or took ("it gains any suffix the target does not use"), then
those mods by their text, then what the item holds afterwards (`_signs`). A wanted mod is in the one format of OR-15: the mod's
text, then its tier (" · T1"); where the target accepts several tiers of its ladder and the plan does not tell them apart (one state
of the search, `abstraction.state`), the text of the worst accepted tier and " · T3 or better". A mod an essence made is marked
"(crafted)", a fractured or desecrated one by its mark (OR-47).
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace

from crafting_system_poe2.abstraction import State
from crafting_system_poe2.actions import Action, ActionRefused, ApplyEssence, OrbTier, ReplaceWithEssence, floor_of, floored
from crafting_system_poe2.actions.essence import CRYSTALLISATION, REPLACING
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Pool, Rarity, Side, pool, tier_table

from .entry import CERTIFIED, Plan, Step
from .offers import DESECRATION_ISSUE, FRACTURING_ISSUE, FREE_WORDS, NOT_BY_DEFAULT_ISSUE, Unpriced, action_name
from .search import stop_words

_MARKUP = re.compile(r"\[(?:[^|\]]*\|)?([^\]]*)\]")  # "[Resistances|Chaos Resistance]" -> "Chaos Resistance"
_NUMBERS = re.compile(r"\(\d+-\d+\)|\d+")  # "+(6-11) to Stun Threshold" -> "+# to Stun Threshold"
_RESTART = ""  # the words of starting again among a step's moves (`_steps`): no action's name is empty
# The floors the weight that tells look-alike items apart is read under (`_deciding`): none (every tier the item level allows), then
# each floor of a Greater or Perfect Exalted or Chaos Orb (`currency_tier.floors`), lowest first
_FLOORS = (None, *sorted({floor_of(orb, tier) for orb in ("exalted_orb", "chaos_orb") for tier in OrbTier if tier is not OrbTier.PLAIN}))
_WEIGHT_NOTE = (
    "A weight is Craft of Exile's spawn weight: a mod the target does not use weighs as much as every tier of its group the item "
    "level allows (of the modifier levels named, where they are named); the more such mods weigh, the less of the pool is left to "
    "the others and the likelier the next orb adds a mod the target wants."
)
# The command's option that asks for each group of goods offered only when asked (`__main__._parser`; the issue that says why each
# is left out by default): a line of left-out goods names it, so the player knows how to have them used (#2056)
ASKING_OPTIONS = {DESECRATION_ISSUE: "--desecration", FRACTURING_ISSUE: "--fracturing", NOT_BY_DEFAULT_ISSUE: "--replacing-essences"}
_VISIT_ROUNDS = 10_000  # the most rounds `_visits` takes to settle the reach of a plan with a loop through several states


def plan_text(plan: Plan, data: GameData) -> tuple[str, ...]:
    """The plan in words, one line a string; see the module docstring."""
    found = [*_head(plan, data), ""]
    steps = _steps(plan, data)
    found.extend([*steps, ""] if steps else [])
    marks = dict(plan.marked)
    considered = (f"{name} ({FREE_WORDS if marks.get(name) == FREE_WORDS else f'{price:.4g} Exalted Orbs'})" for name, price in plan.considered)
    found.append(f"Considered: {', '.join(considered)}.")
    if plan.unpriced:
        found.append(f"Left out, no price in the price file: {', '.join(item.name for item in plan.unpriced)}.")
    found.extend(plan.bound_lines())  # the offers the price bound left out, dearer than a whole plan (#2047)
    if plan.not_offered:
        found.extend(_not_asked_for(plan.not_offered))
    found.extend(_not_asked_for(plan.not_asked))  # desecration's goods (#2047): its own line, as each group (#2056)
    return tuple(found)


def _not_asked_for(left: Iterable[Unpriced]) -> list[str]:
    """The goods left out because the command was not asked for them, one line for each option that asks (`ASKING_OPTIONS`), in the
    order the plan lists them (#2056); goods no option asks for, on a line of their own."""
    groups: dict[str | None, list[str]] = {}
    for item in left:
        groups.setdefault(ASKING_OPTIONS.get(item.issue or NOT_BY_DEFAULT_ISSUE), []).append(
            item.name + (f" ({item.marked})" if item.marked else "")
        )
    return [
        f"Not used unless you add {option}: {', '.join(names)}." if option else f"Left out, offered only when asked: {', '.join(names)}."
        for option, names in groups.items()
    ]


def refusal_text(reason: str) -> tuple[str, ...]:
    """A refusal in words: no plan, and why."""
    return (f"No plan: {reason}",)


def _head(plan: Plan, data: GameData) -> list[str]:
    found = [f"Mean cost: {plan.mean_cost:.4g} Exalted Orbs ({plan.label})."]
    if plan.error_bound > CERTIFIED:
        low, high = plan.mean_range()
        found.append(
            f"Between {low:.4g} and {high:.4g} Exalted Orbs: its figures are certified only to within {plan.error_bound:.2%} of "
            "themselves, not to one part in a million (OR-32)."
        )
    if plan.stopped is not None:
        words = stop_words(plan.stopped)
        found.append(f"{words[:1].upper()}{words[1:]}.")
    price = f"{plan.start_price:.4g} Exalted Orbs" + (f" ({plan.start_fact})" if plan.start_fact else "")
    if plan.bought is None:
        found.append(f"Start: buy a normal {plan.base_name}, item level {plan.target.item_level}: {price}.")
    else:
        found.append(f"Start: buy {_bought(plan, data)}: {price}.")
        if not plan.steps:
            found.append("It meets the target as bought: no step.")
    return found


def _steps(plan: Plan, data: GameData) -> list[str]:
    acting = [step for step in plan.steps if not step.move.restart]
    if not acting:
        return []
    restarting = {step.state for step in plan.steps if step.move.restart}
    visits = _visits(plan, restarting)
    item_of = {step.state: step.item for step in plan.steps}
    plain = {step.state: _item(step.state, plan, data) for step in plan.steps}
    moves: dict[str, dict[str, list[Step]]] = {}  # the plan's states by how the player sees them, then by their move's words
    for step in plan.steps:
        moves.setdefault(plain[step.state], {}).setdefault(_RESTART if step.move.restart else step.move.action, []).append(step)
    members: dict[tuple[str, str], list[Step]] = {}
    for step in acting:  # in the order the plan reaches them (`Plan.steps`), the start's first
        members.setdefault((plain[step.state], step.move.action), []).append(step)
    numbers = {key: index for index, key in enumerate(members, 1)}
    number_of = {step.state: numbers[(plain[step.state], step.move.action)] for step in acting}
    marks = dict(plan.marked)
    again = (
        f"buy a new {plan.base_name} and start again" if plan.bought is None else "buy another such item and start again"
    ) + " (step 1)"  # fmt: skip
    pools: dict[tuple[Item, int | None], Pool] = {}
    deciding = {item: _deciding(by_move, plan, data, pools) for item, by_move in moves.items() if len(by_move) > 1}
    alike = {  # a step whose item looks like another step's: the catches that lead to either lead to them as one
        number: tuple(sorted(numbers[(item, action)] for action in moves[item] if action != _RESTART))
        for (item, _), number in numbers.items()
    }

    essences = _essences(plan, data)
    found = []
    for (item, action), number in numbers.items():
        steps = members[(item, action)]
        essence = essences.get(action)
        uses = [visits.get(step.state, 0.0) / (1 - _stays(step)) if _stays(step) < 1 else 0.0 for step in steps]
        total = sum(uses)
        shares = [share / total for share in uses] if total > 0 else [1 / len(steps)] * len(steps)
        catches: dict[object, float] = {}
        levels: dict[object, list[tuple[tuple[str, str], ...]]] = {}
        for step, share in zip(steps, shares):
            for outcome, probability in step.outcomes:
                if outcome in restarting:
                    where: object = "else"
                elif outcome not in number_of:
                    where = "done"
                elif number_of[outcome] == number and outcome == step.state:
                    where = "repeat"
                else:
                    where = alike[number_of[outcome]]
                catches[where] = catches.get(where, 0.0) + share * float(probability)
                if where != "repeat":  # an "else" is not printed with a sign, but a catch's sign must tell it from one
                    added = _essence_added(essence, step.item, item_of.get(outcome), data) if essence else None
                    levels.setdefault(where, []).append(
                        _signs(step.state, step.item, outcome, item_of.get(outcome), plan, data, added)
                    )
        signs = _told_apart(levels)
        mark = marks.get(action)
        found.append(f"Step {number}. {item}" + _when(deciding.get(item), action, again))
        if mark == FREE_WORDS:  # the solver's token figure is no price a player pays (#2067)
            found.append(f"   {action} ({FREE_WORDS})")
        else:
            found.append(f"   {action} ({steps[0].price:.4g} Exalted Orbs a use" + (f"; {mark}" if mark else "") + ")")
        order = sorted((where for where in catches if where not in ("else", "repeat")), key=lambda where: (where != "done", where))
        alone = len(catches) == 1
        for where in order:
            lead = "done" if where == "done" else " or ".join(f"step {number}" for number in where)
            if alone:
                found.append(f"   - then {' or '.join(signs[where])}: {lead}")
            else:
                found.append(f"   - if {' or '.join(signs[where])} ({_percent(catches[where])}): {lead}")
        if "repeat" in catches:
            found.append(f"   - if nothing changes ({_percent(catches['repeat'])}): use it again")
        if "else" in catches:
            found.append(f"   - else ({_percent(catches['else'])}): {again}" if not alone else f"   - always: {again}")
    if deciding:
        found.append(_WEIGHT_NOTE)
    return found


def _when(signs: dict[str, str] | None, action: str, again: str) -> str:
    """What a step's item is taken on, where items that look the same take other moves: its own sign, and the sign of those that
    start again (#2039)."""
    if signs is None:
        return ""
    words = f", when {signs[action]}"
    if _RESTART in signs:
        words += f" (when {signs[_RESTART]}: {again})"
    return words


def _deciding(
    by_move: dict[str, list[Step]], plan: Plan, data: GameData, pools: dict[tuple[Item, int | None], Pool]
) -> dict[str, str]:
    """The one sign that tells apart the plan's states that look the same to a player but take different moves (`by_move`: the
    states by the words of their move, `_RESTART` for starting again), in words for each move (#2039).

    What a player cannot see in the item's words is which mods the target does not use it holds ("any prefix the target does not
    use"), and the search tells them apart by the pool weight their groups block (`abstraction.Keying`): the weight an orb then
    draws the wanted mod against. The sign is the first of these that tells the moves apart on every state:

    1. with two moves, one mod the target does not use, by its text with the numbers left out, that every state of one move holds
       and no state of the other ("when it holds +# to maximum Mana" / "when it holds no +# to maximum Mana"): an essence refused
       where its group is held turns on it, not on a weight. Only where no state keys junk by weight (`State.junk`): a keyed rare
       state stands for items whose junk differs, so a mod one item holds says nothing of the others;
    2. that weight on one side, under one orb's floor (`_FLOORS`, none first), whose ranges for the moves do not overlap, said as a
       threshold ("less than 13,000", "at least 13,000");
    3. an orb of a floor against the plain one: the pool left to one side (the weight of the mods the item can still gain there)
       over every tier, against what it weighs under one floor, a ratio a player reads as how much likelier the floored orb is to
       add a mod of a tier above its floor ("at least 2.07 times").

    Where none does, each move is said with every set of mods the target does not use it is taken on, none left out."""
    first = next(iter(by_move.values()))[0].item
    held = {move: [set(_unused(step.item, plan, data)) for step in steps] for move, steps in by_move.items()}
    exact = all(not step.state.junk for steps in by_move.values() for step in steps)  # every item of each state holds its mods
    if len(held) == 2 and exact:
        (one, mine), (other, theirs) = held.items()
        for keeper, kept, rest, losing in ((one, mine, theirs, other), (other, theirs, mine, one)):
            common = set.intersection(*kept) - set.union(*rest)
            if common:
                text = min(common)
                return {keeper: f"it holds {text}", losing: f"it holds no {text}"}
    for floor in _FLOORS:
        for side in Side:
            weights = {
                move: {_blocked(step.item, side, floor, plan, data, pools) for step in steps} for move, steps in by_move.items()
            }
            spans = _apart(weights)
            if spans is not None:  # whole weights: each lowest value is its own bound
                held = sum(1 for mod in first.mods if _side_of(mod.mod_id, data) is side and not _meets_any(mod.mod_id, plan))
                subject = f"its {side} the target does not use weighs" if held == 1 else f"its {side}es the target does not use weigh, together,"
                where = "" if floor is None else f" among the tiers of modifier level {floor} or more"
                return {move: f"{subject} {span}{where}" for move, span in _spans(spans, lambda cut: f"{cut:,}").items()}
    for floor in _FLOORS[1:]:
        for side in Side:
            ratios = {
                move: {_left(step.item, side, None, data, pools) / max(1, _left(step.item, side, floor, data, pools)) for step in steps}
                for move, steps in by_move.items()
            }
            spans = _apart(ratios)
            if spans is not None:
                return {
                    move: f"the {side}es it can still gain weigh, over every tier, {span} times what they weigh among the tiers of "
                    f"modifier level {floor} or more"
                    for move, span in _spans(_cuts(spans), repr).items()
                }
    return {
        move: "its mods the target does not use are one of: " + " / ".join(sorted({"; ".join(sorted(found)) or "none" for found in sets}))
        for move, sets in held.items()
    }


def _apart(values: dict[str, set]) -> list[tuple[object, object, str]] | None:
    """The moves' values as spans (lowest, highest, move), lowest first, when no two spans overlap; else None."""
    spans = sorted((min(found), max(found), move) for move, found in values.items())
    return spans if all(low[1] < high[0] for low, high in zip(spans, spans[1:])) else None


def _cuts(spans: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """The spans with each lowest value past the first made the shortest decimal above the span before it and not above its own
    lowest value: the figure a player reads (1.9, not 1.8734...)."""
    found = [spans[0]]
    for (_, before, _), (low, high, move) in zip(spans, spans[1:]):
        digits = 0
        while (cut := math.floor(low * 10**digits) / 10**digits) <= before:  # the largest figure of so many decimals not above it
            digits += 1
        found.append((cut, high, move))
    return found


def _spans(spans: list[tuple[object, object, str]], figure) -> dict[str, str]:
    """Each move's span in words, the lowest value of the next span its bound: "less than 13,000", "at least 13,000 and less than
    15,000", "at least 15,000"."""
    words = {}
    for index, (low, _, move) in enumerate(spans):
        above = spans[index + 1][0] if index + 1 < len(spans) else None
        if index == 0:
            words[move] = f"less than {figure(above)}"
        elif above is None:
            words[move] = f"at least {figure(low)}"
        else:
            words[move] = f"at least {figure(low)} and less than {figure(above)}"
    return words


def _empty_pool(item: Item, floor: int | None, data: GameData, pools: dict[tuple[Item, int | None], Pool]) -> Pool:
    """The pool of `item` made empty (its base, item level and raised limits, as a rare with no mod) under `floor`; `pools` keeps
    each for the plan's words."""
    empty = replace(item, rarity=Rarity.RARE, mods=(), unrevealed=(), unrevealed_floor=None)
    if (empty, floor) not in pools:
        pools[(empty, floor)] = floored(data, pool(data, empty), floor)
    return pools[(empty, floor)]


def _blocked(
    item: Item, side: Side, floor: int | None, plan: Plan, data: GameData, pools: dict[tuple[Item, int | None], Pool]
) -> int:
    """The pool weight on `side` the mods of `item` that meet no requirement block, under `floor`: the weight of every mod of the
    item's empty pool (`_empty_pool`) whose groups meet theirs."""
    groups = {group for mod in item.mods if not _meets_any(mod.mod_id, plan) for group in data.mods[mod.mod_id].groups}
    return sum(
        entry.weight
        for entry in _empty_pool(item, floor, data, pools).entries
        if entry.side is side and not groups.isdisjoint(data.mods[entry.mod_id].groups)
    )


def _left(item: Item, side: Side, floor: int | None, data: GameData, pools: dict[tuple[Item, int | None], Pool]) -> int:
    """The pool weight left on `side` under `floor`: the weight of every mod of the item's empty pool (`_empty_pool`) whose groups
    meet none of the item's mods, the mods it can still gain there."""
    groups = {group for mod in item.mods for group in data.mods[mod.mod_id].groups}
    return sum(
        entry.weight
        for entry in _empty_pool(item, floor, data, pools).entries
        if entry.side is side and groups.isdisjoint(data.mods[entry.mod_id].groups)
    )


def _meets_any(mod_id: str, plan: Plan) -> bool:
    return any(mod_id in accepted.tiers for accepted in plan.goal.accepted)


def _side_of(mod_id: str, data: GameData) -> Side | None:
    side = data.mods[mod_id].generation_type
    return Side(side) if side in (Side.PREFIX.value, Side.SUFFIX.value) else None


def _told_apart(levels: dict[object, list[tuple[tuple[str, str], ...]]]) -> dict[object, list[str]]:
    """For each catch, its signs at the first level (`_signs`) at which none of them is a sign of another catch at that level; the
    signs of one catch that differ only in their detail are said once, with the details as alternatives. An item that starts again
    ("else") is told apart by the changes to its wanted mods and to the sides of the others (the first two levels) and no further:
    one that still looks like a catch's is told apart by the sign of the step the catch leads to (`_deciding`, #2039), never by a
    list of the mods it holds."""
    chosen = {}
    for where, signs in levels.items():
        if where == "else":
            continue
        depth = len(signs[0])
        for level in range(depth):
            mine = {sign[level] for sign in signs}
            numbered = {sign[level] for other, theirs in levels.items() if other not in (where, "else") for sign in theirs}
            restarted = {sign[level] for sign in levels.get("else", ())}
            if not mine & (numbered | restarted) or (level >= 1 and not mine & numbered) or level == depth - 1:
                break
        if where == "done" and level == depth - 1:  # an item done is the target: what it holds besides needs no telling
            chosen[where] = list(dict.fromkeys(sign[1][0] for sign in signs))
            continue
        details: dict[str, list[str]] = {}
        for sign in signs:
            head, detail = sign[level]
            found = details.setdefault(head, [])
            if detail and detail not in found:
                found.append(detail)
        chosen[where] = [head + _alternatives(found) for head, found in details.items()]
    return chosen


def _stays(step: Step) -> float:
    """The chance an action leaves the item as it was (it is then used again)."""
    return sum(float(probability) for outcome, probability in step.outcomes if outcome == step.state)


def _visits(plan: Plan, restarting: set[State]) -> dict[State, float]:
    """How often one try of the plan, from the start until it is done or starts again, reaches each state of the plan: the start once,
    and each state as often as the states before it lead there. An action that can leave the item as it was is used again there
    until it changes it (its reach is divided by the chance it changes). A plan with no other loop settles in as many rounds as it
    has steps in a row; one with a loop through several states settles to within a part in 10**12, or after `_VISIT_ROUNDS` rounds."""
    by_state = {step.state: step for step in plan.steps}
    visits = {plan.start: 1.0}
    for _ in range(_VISIT_ROUNDS):
        following: dict[State, float] = {plan.start: 1.0}
        for state, reach in visits.items():
            step = by_state.get(state)
            if step is None or state in restarting:
                continue
            stays = _stays(step)
            uses = reach / (1 - stays) if stays < 1 else 0.0
            for outcome, probability in step.outcomes:
                if outcome in by_state and outcome != state:
                    following[outcome] = following.get(outcome, 0.0) + uses * float(probability)
        settled = following.keys() == visits.keys() and all(
            abs(following[state] - visits[state]) <= 1e-12 * max(1.0, visits[state]) for state in visits
        )  # fmt: skip
        visits = following
        if settled:
            break
    return visits


def _bought(plan: Plan, data: GameData) -> str:
    """The bought start in the one format of OR-15: each mod by its text and its own tier on the base (OR-3), with its marks."""
    bought = plan.bought
    tiers = tier_table(data, plan.goal.base_id, bought.raised.tags)
    mods = []
    for mod in bought.mods:
        known = data.mods.get(mod.mod_id)
        text = _MARKUP.sub(r"\1", known.text).replace("\n", " and ") if known and known.text else mod.mod_id
        tier = tiers.get(mod.mod_id)
        mods.append(text + (f" · T{tier}" if tier is not None else "") + _marks(mod))
    mods.extend(f"an unrevealed desecrated {side}" for side in bought.unrevealed)
    held = f", with {'; '.join(mods)}" if mods else ", with no mod"
    return f"a {bought.rarity} {plan.base_name}, item level {bought.item_level}{held}"


def _item(state: State, plan: Plan, data: GameData) -> str:
    """The item of `state` as the player sees it: its rarity, base and mods (see the module docstring)."""
    mods = _mods(state, plan, data)
    held = ": " + "; ".join(mods) if mods else " with no mod"
    return f"{str(state.rarity).capitalize()} {plan.base_name}{held}"


def _mods(state: State, plan: Plan, data: GameData) -> list[str]:
    """The mods of `state` in words: the wanted ones in the one format, each other one as its side, then the unrevealed slots."""
    return [*_wanted_mods(state, plan, data), *_unused_words(state, plan, data)]


def _wanted_mods(state: State, plan: Plan, data: GameData) -> list[str]:
    return [_wanted(slot.groups, slot.meets, plan, data) + _marks(slot) for slot in state.slots if slot.meets]


def _unused_words(state: State, plan: Plan, data: GameData) -> list[str]:
    """The mods of `state` that meet no requirement, in words: a mod of a group the target wants, below the tiers it accepts, by
    that group's text and "below" the worst accepted tier (#2039: the sign a plan's choice turns on, "#% increased Movement Speed ·
    below T1", where "any prefix" would hide it); any other by its side alone; then the unrevealed slots."""
    found = [_below(slot, plan, data) or f"any {slot.side} the target does not use{_marks(slot)}" for slot in state.slots if not slot.meets]
    found.extend(f"any {junk.side} the target does not use{_marks(junk)}" for junk in state.junk)  # desecrated, fractured too
    found.extend(f"an unrevealed desecrated {side}" for side in state.unrevealed)
    return found


def _below(slot, plan: Plan, data: GameData) -> str | None:
    """A slot that meets no requirement but holds a group a requirement's accepted mods hold: the text of the worst accepted mod of
    its groups with the numbers left out, and "below" its tier, in the one format ("#% increased Movement Speed · below T1"); None
    for a slot of no wanted group."""
    rungs = {
        mod_id: tier
        for accepted in plan.goal.accepted
        for mod_id, tier in accepted.tiers.items()
        if tuple(sorted(data.mods[mod_id].groups)) == tuple(slot.groups)
    }
    if not rungs:
        return None
    worst = max(rungs.values())
    known = data.mods[min(mod_id for mod_id, tier in rungs.items() if tier == worst)]
    text = _NUMBERS.sub("#", _MARKUP.sub(r"\1", known.text)).replace("\n", " and ") if known.text else known.id
    return f"{text} · below T{worst}{_marks(slot)}"


def _marks(mod) -> str:
    return "".join(f" ({mark})" for mark in ("crafted", "fractured", "desecrated") if getattr(mod, mark, False))


def _unused(item: Item, plan: Plan, data: GameData) -> list[str]:
    """The mods of `item` that meet no requirement, each by its text with the numbers left out and its marks."""
    found = []
    for mod in item.mods:
        if any(mod.mod_id in accepted.tiers for accepted in plan.goal.accepted):
            continue
        found.append(_unused_text(data.mods[mod.mod_id], mod))
    return sorted(found)


def _unused_text(known, mod) -> str:
    """A mod the target does not use by its text with the numbers left out, and its marks."""
    text = _NUMBERS.sub("#", _MARKUP.sub(r"\1", known.text)).replace("\n", " and ") if known.text else mod.mod_id
    return text + _marks(mod)


def _wanted(groups: tuple[str, ...], meets: tuple[int, ...], plan: Plan, data: GameData) -> str:
    """A wanted mod in the one format (OR-15): the text of the worst tier the requirements it meets accept, and the tier."""
    tiers: dict[str, int] | None = None
    for index in meets:
        accepted = plan.goal.accepted[index].tiers
        tiers = dict(accepted) if tiers is None else {mod: tier for mod, tier in tiers.items() if mod in accepted}
    rungs = {mod: tier for mod, tier in (tiers or {}).items() if tuple(sorted(data.mods[mod].groups)) == tuple(sorted(groups))}
    if not rungs:  # never on a state of the plan; the requirement's own words then
        return " and ".join(str(plan.goal.accepted[index].requirement) for index in meets)
    worst = max(rungs.values())
    mod = min(mod for mod, tier in rungs.items() if tier == worst)
    text = data.mods[mod].text
    text = _MARKUP.sub(r"\1", text).replace("\n", " and ") if text else mod
    return f"{text} · T{worst}" + ("" if len(set(rungs.values())) == 1 else " or better")


def _signs(
    before: State,
    before_item: Item,
    after: State,
    after_item: Item | None,
    plan: Plan,
    data: GameData,
    essence: tuple[str, tuple[str, ...]] | None = None,
) -> tuple[tuple[str, str], ...]:
    """What an action changed on the item, in words, at four levels of detail, each a sign and its detail: the wanted mods it added
    or took and the rarity it made; and the mods the target does not use that it added or took; and those by their text (the detail:
    "one of" them); and the first with the mods the target does not use that the item holds afterwards (the detail). `after_item` is
    None for a state the plan does not act in (one that meets the target): the levels past the second are then the second.

    `essence`, for an essence's step: the essence's name and the mods it may have added here (`_essence_added`). The mod it added is
    named at the first level, by its text and the essence (OR-47: "+(80-89) to maximum Mana · Greater Essence of the Mind"; #2043),
    in place of its words as a wanted mod or as a mod the target does not use."""
    old, new = Counter(_wanted_mods(before, plan, data)), Counter(_wanted_mods(after, plan, data))
    old_unused, new_unused = Counter(_unused_words(before, plan, data)), Counter(_unused_words(after, plan, data))
    named_essence, as_wanted, as_unused = _essence_words(essence, after, new - old, new_unused - old_unused, plan, data)
    if as_wanted:  # said by the essence: no longer said by the change in the wanted mods
        old[as_wanted] += 1
    if as_unused:
        old_unused[as_unused] += 1
    wanted = []
    if after.rarity is not before.rarity:
        wanted.append(f"it turns {after.rarity}")
    if named_essence:
        wanted.append(f"gains {named_essence}")
    wanted.extend(_changes(old, new))
    unused = _changes(old_unused, new_unused)
    first = (_sentence(wanted) if wanted else "it gains no mod the target wants", "")
    second = (_sentence(wanted + unused), "")
    if after_item is None:
        return first, second, second, second
    named = Counter(_unused(after_item, plan, data)) - Counter(_unused(before_item, plan, data))
    if named_essence:
        named -= Counter(_unused_text(data.mods[mod_id], ExplicitMod(mod_id, crafted=True)) for mod_id in essence[1])
    third = (second[0], "; ".join(sorted(named.elements())))
    holds = "; ".join(_unused(after_item, plan, data)) or "none"
    return first, second, third, (f"{first[0]}, and it then holds, of the mods the target does not use", holds)


def _essences(plan: Plan, data: GameData) -> dict[str, tuple[str, Action]]:
    """The essence actions of the plan's steps by the name the plan calls them (`offers.action_name`): the essence's English name and
    the action."""
    names = {step.move.action for step in plan.steps if not step.move.restart}
    found: dict[str, tuple[str, Action]] = {}
    for essence_id, essence in data.essences.items():
        if essence.tier.lower() in REPLACING:
            actions: list[Action] = [ReplaceWithEssence(essence_id), *(ReplaceWithEssence(essence_id, side) for side in CRYSTALLISATION)]
        else:
            actions = [ApplyEssence(essence_id)]
        for action in actions:
            if (name := action_name(data, action)) in names:
                found[name] = (essence.name, action)
    return found


def _essence_added(
    essence: tuple[str, Action], before: Item, after: Item | None, data: GameData
) -> tuple[str, tuple[str, ...]]:
    """The essence's name and the mods it may have added to `before`: the one it added when the item it made is known (`after`),
    else each it may add there (the essence used on `before` again; an essence may give one of several mods, as Essence of the Infinite
    does). An action the item refuses (never on a step of the plan) gives the essence's mods on the base."""
    name, action = essence
    try:
        results = [outcome.item for outcome in action.outcomes(data, before)]
    except ActionRefused:
        return name, tuple(sorted(data.essence_mods(action.essence_id, before.base_id)))
    held = Counter(mod.mod_id for mod in before.mods)
    added = {mod_id for result in results for mod_id in Counter(mod.mod_id for mod in result.mods) - held}
    if after is not None:
        mine = added & set((Counter(mod.mod_id for mod in after.mods) - held).elements())
        added = mine or added
    return name, tuple(sorted(added))


def _essence_words(
    essence: tuple[str, tuple[str, ...]] | None, after: State, gained: Counter, gained_unused: Counter, plan: Plan, data: GameData
) -> tuple[str | None, str | None, str | None]:
    """The essence's mod in the one format with the essence as its mark (OR-47, #2043), and the words that said it before: as a wanted
    mod (in `gained`) or as a mod the target does not use (in `gained_unused`); (None, None, None) when no essence acts or none of its
    mods is among what the action added. An essence adds one mod: where it may have added several (`_essence_added` with no item
    after), those its added words fit are named as alternatives ("Strength or Intelligence · Essence of the Infinite")."""
    if not essence:
        return None, None, None
    name, mods = essence
    wanted: dict[str, str] = {}  # the mod's text: its words as a wanted mod
    unused: dict[str, str] = {}  # the mod's text: its words as a mod the target does not use
    for mod_id in mods:
        known = data.mods[mod_id]
        text = _MARKUP.sub(r"\1", known.text).replace("\n", " and ") if known.text else mod_id
        if any(mod_id in accepted.tiers for accepted in plan.goal.accepted):
            for slot in after.slots:
                words = _wanted(slot.groups, slot.meets, plan, data) + _marks(slot) if slot.meets else None
                if words and sorted(slot.groups) == sorted(known.groups) and gained[words] > 0:
                    wanted.setdefault(text, words)
        else:
            side = f"any {known.generation_type} the target does not use"
            below = [  # a mod of a wanted group below the accepted tiers reads by its group (`_below`), not by its side
                words
                for slot in after.slots
                if not slot.meets and sorted(slot.groups) == sorted(known.groups)
                and (words := _below(slot, plan, data)) and gained_unused[words] > 0
            ]  # fmt: skip
            fits = below or sorted(
                (words for words in gained_unused if words.startswith(side) and gained_unused[words] > 0),
                key=lambda words: "(crafted)" not in words,
            )
            if fits:
                unused.setdefault(text, fits[0])
    chosen = wanted or unused
    if not chosen:  # the state does not hold the mod (an item that meets the target keeps no other mod): the essence still adds it
        texts = [_MARKUP.sub(r"\1", data.mods[mod_id].text).replace("\n", " and ") if data.mods[mod_id].text else mod_id for mod_id in mods]
        return (" or ".join(dict.fromkeys(texts)) + f" · {name}" if texts else None), None, None
    said = next(iter(chosen.values()))
    return " or ".join(chosen) + f" · {name}", said if wanted else None, None if wanted else said


def _alternatives(details: list[str]) -> str:
    if not details:
        return ""
    if len(details) == 1:
        return f": {details[0]}"
    return f", one of: {' / '.join(sorted(details))}"


def _changes(old: Counter, new: Counter) -> list[str]:
    added, taken = list((new - old).elements()), list((old - new).elements())
    return ([f"gains {_joined(added)}"] if added else []) + ([f"loses {_joined(taken)}"] if taken else [])


def _sentence(parts: list[str]) -> str:
    if not parts:
        return "it stays as it was"
    words = " and ".join(parts)
    return words if words.startswith("it ") else f"it {words}"


def _joined(words: Iterable[str]) -> str:
    counts = Counter(words)
    times = {1: "", 2: " (twice)"}
    return " and ".join(word + times.get(count, f" ({count} times)") for word, count in counts.items())


def _percent(probability: float) -> str:
    return f"{probability * 100:.3g}%"


__all__ = ["plan_text", "refusal_text"]
