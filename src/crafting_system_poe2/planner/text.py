"""A PoE2 plan as an action plan a player reads (#2035): the words `python -m crafting_system_poe2.planner` prints.

`plan_text(plan, data)` gives the lines: the label and the mean cost (with its range and how closely it is certified when a limit
stopped the search, OR-32's note), the limit that stopped it, the start (the normal base or the bought item, with its price and where
the price comes from), then numbered steps, then what was considered, what was left out for want of a price, what the price
bound left out as dearer a use than a whole plan (#2047) and what is offered only when asked. `refusal_text(reason)` gives a refusal's.

A step is one player action on one item as the player sees it (OR-18): the item as it is, the action and its price a use, then its
catches, each with where it leads (a later step, or done), and "else" for what starts again. The plan's states that show the player
the same item and take the same action are one step (OR-18, OR-20): a mod the target does not use reads "any prefix (or suffix) the
target does not use", whatever it is, so the plan's states that differ only in such mods are one step, and its catches' chances are
the mixture of theirs, each state weighed by how often one try of the plan reaches it (`_visits`). Where states that look the same
take different actions, each such step lists the mods the target does not use that it is taken on (their text with the numbers left
out: "+# to maximum Life"), so the player can tell the steps apart; at most `_LOOKS` sets are listed, then how many more (#2039:
on a rare the search tells such mods apart by the pool weight they block, which a long list of sets is a poor sign of).

A catch is named by the one sign the next action turns on, never by "may be" rows or ranges of free slots: what the action did to
the wanted mods and the rarity ("it turns rare and gains 35% increased Movement Speed · T1"); where that does not tell two catches of
the step apart, also the mods the target does not use that it added or took ("it gains any suffix the target does not use"), then
those mods by their text, then what the item holds afterwards (`_signs`). A wanted mod is in the one format of OR-15: the mod's
text, then its tier (" · T1"); where the target accepts several tiers of its ladder and the plan does not tell them apart (one state
of the search, `abstraction.state`), the text of the worst accepted tier and " · T3 or better". A mod an essence made is marked
"(crafted)", a fractured or desecrated one by its mark (OR-47).
"""

import re
from collections import Counter
from collections.abc import Iterable

from crafting_system_poe2.abstraction import State
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, tier_table

from .entry import CERTIFIED, Plan, Step
from .offers import DESECRATION_ISSUE, FRACTURING_ISSUE, NOT_BY_DEFAULT_ISSUE, Unpriced
from .search import stop_words

_MARKUP = re.compile(r"\[(?:[^|\]]*\|)?([^\]]*)\]")  # "[Resistances|Chaos Resistance]" -> "Chaos Resistance"
_NUMBERS = re.compile(r"\(\d+-\d+\)|\d+")  # "+(6-11) to Stun Threshold" -> "+# to Stun Threshold"
_LOOKS = 12  # the most sets of mods the target does not use a step or a catch lists; past it, how many more (#2039)
# The command's option that asks for each group of goods offered only when asked (`__main__._parser`; the issue that says why each
# is left out by default): a line of left-out goods names it, so the player knows how to have them used (#2056)
ASKING_OPTIONS = {DESECRATION_ISSUE: "--desecration", FRACTURING_ISSUE: "--fracturing", NOT_BY_DEFAULT_ISSUE: "--replacing-essences"}
_VISIT_ROUNDS = 10_000  # the most rounds `_visits` takes to settle the reach of a plan with a loop through several states


def plan_text(plan: Plan, data: GameData) -> tuple[str, ...]:
    """The plan in words, one line a string; see the module docstring."""
    found = [*_head(plan, data), ""]
    steps = _steps(plan, data)
    found.extend([*steps, ""] if steps else [])
    found.append(f"Considered: {', '.join(f'{name} ({price:.4g} Exalted Orbs)' for name, price in plan.considered)}.")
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
    plain = {step.state: _item(step.state, plan, data) for step in acting}
    actions: dict[str, set[str]] = {}
    for step in acting:
        actions.setdefault(plain[step.state], set()).add(step.move.action)
    members: dict[tuple[str, str], list[Step]] = {}
    for step in acting:  # in the order the plan reaches them (`Plan.steps`), the start's first
        members.setdefault((plain[step.state], step.move.action), []).append(step)
    numbers = {key: index for index, key in enumerate(members, 1)}
    number_of = {step.state: numbers[(plain[step.state], step.move.action)] for step in acting}
    marks = dict(plan.marked)
    again = (
        f"buy a new {plan.base_name} and start again" if plan.bought is None else "buy another such item and start again"
    ) + " (step 1)"  # fmt: skip

    found = []
    for (item, action), number in numbers.items():
        steps = members[(item, action)]
        if len(actions[item]) > 1:  # states that look the same take different actions: the step names what it is taken on
            looks = sorted({"; ".join(_unused(step.item, plan, data, texts=True)) or "none" for step in steps})
            more = f" / and {len(looks) - _LOOKS} other sets" if len(looks) > _LOOKS else ""
            item += f" (the mods the target does not use: {' / '.join(looks[:_LOOKS])}{more})"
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
                    where = number_of[outcome]
                catches[where] = catches.get(where, 0.0) + share * float(probability)
                if where != "repeat":  # an "else" is not printed with a sign, but a catch's sign must tell it from one
                    levels.setdefault(where, []).append(_signs(step.state, step.item, outcome, item_of.get(outcome), plan, data))
        signs = _told_apart(levels)
        mark = marks.get(action)
        found.append(f"Step {number}. {item}")
        found.append(f"   {action} ({steps[0].price:.4g} Exalted Orbs a use" + (f"; {mark}" if mark else "") + ")")
        order = sorted((where for where in catches if where not in ("else", "repeat")), key=lambda where: (where != "done", where))
        alone = len(catches) == 1
        for where in order:
            lead = "done" if where == "done" else f"step {where}"
            if alone:
                found.append(f"   - then {' or '.join(signs[where])}: {lead}")
            else:
                found.append(f"   - if {' or '.join(signs[where])} ({_percent(catches[where])}): {lead}")
        if "repeat" in catches:
            found.append(f"   - if nothing changes ({_percent(catches['repeat'])}): use it again")
        if "else" in catches:
            found.append(f"   - else ({_percent(catches['else'])}): {again}" if not alone else f"   - always: {again}")
    return found


def _told_apart(levels: dict[object, list[tuple[tuple[str, str], ...]]]) -> dict[object, list[str]]:
    """For each catch, its signs at the first level (`_signs`) at which none of them is a sign of another catch at that level; the
    signs of one catch that differ only in their detail are said once, with the details as alternatives."""
    chosen = {}
    for where, signs in levels.items():
        if where == "else":
            continue
        depth = len(signs[0])
        for level in range(depth):
            mine = {sign[level] for sign in signs}
            others = {sign[level] for other, theirs in levels.items() if other != where for sign in theirs}
            if not mine & others or level == depth - 1:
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
    return [*_wanted_mods(state, plan, data), *_unused_words(state)]


def _wanted_mods(state: State, plan: Plan, data: GameData) -> list[str]:
    return [_wanted(slot.groups, slot.meets, plan, data) + _marks(slot) for slot in state.slots if slot.meets]


def _unused_words(state: State) -> list[str]:
    found = [f"any {slot.side} the target does not use{_marks(slot)}" for slot in state.slots if not slot.meets]
    found.extend(f"any {junk.side} the target does not use" + (" (crafted)" if junk.crafted else "") for junk in state.junk)
    found.extend(f"an unrevealed desecrated {side}" for side in state.unrevealed)
    return found


def _marks(mod) -> str:
    return "".join(f" ({mark})" for mark in ("crafted", "fractured", "desecrated") if getattr(mod, mark, False))


def _unused(item: Item, plan: Plan, data: GameData, *, texts: bool = False) -> list[str]:
    """The mods of `item` that meet no requirement, each by its side and its text with the numbers left out (`texts`: the text
    alone)."""
    found = []
    for mod in item.mods:
        if any(mod.mod_id in accepted.tiers for accepted in plan.goal.accepted):
            continue
        known = data.mods[mod.mod_id]
        text = _NUMBERS.sub("#", _MARKUP.sub(r"\1", known.text)).replace("\n", " and ") if known.text else mod.mod_id
        text += _marks(mod)
        found.append(text if texts else f"any {known.generation_type} the target does not use ({text})")
    return sorted(found)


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
    before: State, before_item: Item, after: State, after_item: Item | None, plan: Plan, data: GameData
) -> tuple[tuple[str, str], ...]:
    """What an action changed on the item, in words, at four levels of detail, each a sign and its detail: the wanted mods it added
    or took and the rarity it made; and the mods the target does not use that it added or took; and those by their text (the detail:
    "one of" them); and the first with the mods the target does not use that the item holds afterwards (the detail). `after_item` is
    None for a state the plan does not act in (one that meets the target): the levels past the second are then the second."""
    old, new = Counter(_wanted_mods(before, plan, data)), Counter(_wanted_mods(after, plan, data))
    wanted = []
    if after.rarity is not before.rarity:
        wanted.append(f"it turns {after.rarity}")
    wanted.extend(_changes(old, new))
    unused = _changes(Counter(_unused_words(before)), Counter(_unused_words(after)))
    first = (_sentence(wanted) if wanted else "it gains no mod the target wants", "")
    second = (_sentence(wanted + unused), "")
    if after_item is None:
        return first, second, second, second
    named = Counter(_unused(after_item, plan, data, texts=True)) - Counter(_unused(before_item, plan, data, texts=True))
    third = (second[0], "; ".join(sorted(named.elements())))
    holds = "; ".join(_unused(after_item, plan, data, texts=True)) or "none"
    return first, second, third, (f"{first[0]}, and it then holds, of the mods the target does not use", holds)


def _alternatives(details: list[str]) -> str:
    if not details:
        return ""
    if len(details) == 1:
        return f": {details[0]}"
    listed = sorted(details)
    more = f" / and {len(listed) - _LOOKS} others" if len(listed) > _LOOKS else ""
    return f", one of: {' / '.join(listed[:_LOOKS])}{more}"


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
