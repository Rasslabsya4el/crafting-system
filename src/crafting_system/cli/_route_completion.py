"""The rule of a completed route, as a check (ticket #599, decision #628).

A guide leaves gaps: states where its rules say nothing. A completed route is the guide's rules plus rules the guide does not have, so that the
route finishes and has a cost to compare with the planner's (`BenchmarkRoute.completed`). The rule for what it may add, written once in the route
language (`_route.py`, "A completed route"): it fills a gap with the guide's own loop and the actions the game forces to make that loop legal; it never
takes the planner's own move; and it never restarts where the guide's loop could keep the progress.

The last clause is the one a program can check, and this module does. A `restart` that a rule the guide does not have fires (a catch-all at the end of the
file, say) throws the item away. It is justified only where every action the guide's own rules name is refused by the game: the guide's loop cannot go on
from there, so nothing the item holds could have been kept by it. A state where such a restart fires while one of the guide's actions is legal is a
`Loss`: it names the legal actions. (The guide's own `restart` rules are not checked: the guide says them.)

Two readings of the same check:

* `losses_at_item`: on a concrete item, which the tests build by hand (R04's gap states are a handful of items).
* `walked_losses`: on every state the completed route reaches in the walked graph of a packed plan (R04 and R14, run by a heavy run:
  `.github/scripts/completion_check.py`).

A second clause (#1928): a completed route never spends an action that only ADDS mods on an item that adding mods can no longer finish. Each use
of a step like "Use two Exalted Orbs" is for an item the step can still make the target; once an earlier use ruined it (a target mod landed
below its tier, or a mod that is not the target's took a slot the target needs), the next use is spent on an item the route then rerolls.
`finishable_by_adding` reads that off a compressed state, `waste_at_item` and `walked_waste` find such a spend on a concrete item and on every
state the route itself reaches (its own walk, `_route_packed.walk_route`: nothing is planned). A guide's own words may say such a spend; the
completion then edits the guide's step, as R04's step 7 (#1925) and step 8 (#1928), and names the edit in its header.

Pure reading of a route against a plan; nothing is solved here.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from crafting_system.abstraction import AtLeast, CompressedState, Status, Wanted
from crafting_system.actions import NotApplicableError, OutOfScopeError
from crafting_system.data import GameData
from crafting_system.items import Item, Rarity, Side, capacity
from crafting_system.planner import Plan

from ._route import RESTART, Route
from ._route_packed import _Reading, route_actions, walk_route


@dataclass(frozen=True)
class Loss:
    """A state where a rule the guide does not have restarts, though the guide's own actions `legal` could go on from it."""

    state: CompressedState | Item
    rule_line: int  # the line of the added rule in the completed route's file
    legal: tuple[str, ...]


def guide_actions(guide: Route) -> tuple[str, ...]:
    """The actions the guide's own rules name, in the order they first appear; `restart` is not one of them (it is what is being checked)."""
    found: list[str] = []
    for rule in guide.rules:
        if rule.do != RESTART and rule.do not in found:
            found.append(rule.do)
    return tuple(found)


def added_restarts(guide: Route, completed: Route) -> frozenset[int]:
    """The indexes in `completed.rules` of the `restart` rules the guide does not have (a rule is the guide's when its conditions and action are the same)."""
    mine = {(rule.when, rule.do) for rule in guide.rules}
    return frozenset(k for k, rule in enumerate(completed.rules) if rule.do == RESTART and (rule.when, rule.do) not in mine)


def losses_at_item(plan: Plan, guide: Route, completed: Route, data: GameData, item: Item) -> tuple[Loss, ...]:
    """The loss at the concrete `item`, if the completed route restarts there by a rule the guide does not have and a guide action is legal on it."""
    added = added_restarts(guide, completed)
    state = plan.abstraction.compress(item)
    offers = {priced.label: priced for priced in plan.offers}

    def refused(label: str) -> bool:
        try:
            offers[label].offer.action.outcomes(data, item)
        except (NotApplicableError, OutOfScopeError):
            return True
        return False

    for k, rule in enumerate(completed.rules):
        if not rule.when.matches(state, data):
            continue
        if refused(rule.do):
            if completed.skip_refused:
                continue
            return ()  # the route has a gap here, not a restart
        if k not in added:
            return ()
        legal = tuple(label for label in guide_actions(guide) if not refused(label))
        return (Loss(item, rule.line, legal),) if legal else ()
    return ()


def walked_losses(plan: Plan, guide: Route, completed: Route, data: GameData) -> tuple[Loss, ...]:
    """Every state of the completed route on the walked graph of a packed plan where an added `restart` fires and a guide action is legal."""
    added = added_restarts(guide, completed)
    if not added:
        return ()
    reading = _Reading(plan, completed, data)
    _, labels, _, _ = route_actions(plan, completed, data)
    names = guide_actions(guide)
    found = []
    for i, label in sorted(labels.items()):
        if label != RESTART:
            continue
        k = _fired(reading, completed, i)
        if k not in added:
            continue
        legal = tuple(name for name in names if reading.action(i, name) is not None)
        if legal:
            found.append(Loss(reading.walked.states[i], completed.rules[k].line, legal))
    return tuple(found)


def _fired(reading: _Reading, completed: Route, i: int) -> int | None:
    """The index of the rule of `completed` that acts at graph state `i`, as `_Reading.choose` finds it."""
    state = reading.walked.states[i]
    for k, rule in enumerate(completed.rules):
        if not rule.when.matches(state, reading.data):
            continue
        if reading.action(i, rule.do) is not None:
            return k
        if not completed.skip_refused:
            return None
    return None


# -- the second clause: no adding to a ruined item (#1928) -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Waste:
    """A state where the route spends `action`, which only adds mods, though adding mods can no longer make the item the target."""

    state: CompressedState | Item
    rule_line: int  # the line of the rule that fires, in the route's file
    action: str


def _needs(node: Wanted | AtLeast, kept: tuple[Status, ...], sides: tuple[frozenset[Side], ...], start: int) -> tuple[frozenset[tuple[int, int]], int]:
    """The ways to meet `node` by adding mods: the least (prefixes, suffixes) each needs, none when no way is left; and the index after its leaves.

    A leaf held passing needs nothing; a leaf held below its limit has no way (the mod that holds it keeps its family, and an item takes one mod of
    a family); an absent leaf needs one slot of a side its mods are on (none for a leaf whose mods are on neither side: not counted here). An
    `AtLeast` takes the best k of its members."""
    if isinstance(node, Wanted):
        status = kept[start]
        if status is Status.PASSING or not sides[start]:
            return frozenset({(0, 0)}), start + 1
        if status is Status.BELOW:
            return frozenset(), start + 1
        return frozenset((int(side is Side.PREFIX), int(side is Side.SUFFIX)) for side in sides[start]), start + 1
    members = []
    position = start
    for member in node.members:
        ways, position = _needs(member, kept, sides, position)
        members.append(ways)
    found: set[tuple[int, int]] = set()
    for chosen in combinations(members, node.k):
        found |= _sum(chosen)
    return _least(found), position


def _sum(parts) -> set[tuple[int, int]]:
    ways = {(0, 0)}
    for part in parts:
        ways = {(p + q, s + t) for p, s in ways for q, t in part}
    return ways


def _least(ways: set[tuple[int, int]]) -> frozenset[tuple[int, int]]:
    return frozenset(w for w in ways if not any(o != w and o[0] <= w[0] and o[1] <= w[1] for o in ways))


def finishable_by_adding(plan: Plan, data: GameData, state: CompressedState) -> bool:
    """Whether the item of `state` can still become the target by adding mods to it and taking its crafted mods off (they come off at the bench).

    Read on the mods the item keeps (fractured, and not crafted): every requirement must still be met by them and by mods added to the slots left,
    a rare item's slots (the most adding can give, a Regal Orb included). True where the state cannot tell (a fractured mod held as its family type,
    whose side is not known, or a plan whose states keep no mods besides the fractured ones): the check never calls an item ruined that is not."""
    goal = plan.abstraction.goal
    if not plan.abstraction.keeps_junk or any(entry.mod_id not in data.mods for entry in state.fractured):
        return True
    kept = [Status.ABSENT] * len(goal.leaves)
    by_crafted = set()
    for entry in (*state.fractured, *state.slots):
        crafted = getattr(entry, "crafted", False)
        for j, given in enumerate(entry.contribution):
            if crafted:
                if given > Status.ABSENT:
                    by_crafted.add(j)
            else:
                kept[j] = max(kept[j], given)
    for j, status in enumerate(state.status):  # what the item's implicits give (the state holds it in `status` only): kept unless a craft gives it
        if j not in by_crafted:
            kept[j] = max(kept[j], status)
    sides = tuple(
        frozenset(Side(data.mods[m].generation_type) for m in leaf.mod_ids if m in data.mods and data.mods[m].generation_type in ("prefix", "suffix"))
        for leaf in goal.leaves
    )
    room = capacity(data, plan.target.base_id, Rarity.RARE)
    held = Counter(Side(data.mods[entry.mod_id].generation_type) for entry in state.fractured)
    held.update(slot.side for slot in state.slots if not slot.crafted)
    free = (room.of(Side.PREFIX) - held[Side.PREFIX], room.of(Side.SUFFIX) - held[Side.SUFFIX])
    ways = {(0, 0)}
    position = 0
    for node in goal.requirements:
        found, position = _needs(node, tuple(kept), sides, position)
        ways = set(_least(_sum((ways, found))))
    return any(p <= free[0] and s <= free[1] for p, s in ways)


def _adds(state: CompressedState, successors) -> bool:
    """Whether an action with these outcomes only adds: every outcome keeps the rarity, influences, corruption, the fractured mods and every mod that
    is not crafted, and one adds a mod. An action that changes the item besides (a Regal Orb makes a magic item rare, for the Annulments of R14's
    step 3) is a step of its own, not an addition."""
    mine = Counter(slot for slot in state.slots if not slot.crafted)
    grows = False
    for after in successors:
        if after.flags != state.flags or after.fractured != state.fractured:
            return False
        theirs = Counter(slot for slot in after.slots if not slot.crafted)
        if mine - theirs:
            return False
        grows = grows or len(after.slots) > len(state.slots)
    return grows


def _fired_rule(route: Route, data: GameData, state: CompressedState, label: str) -> int:
    """The line of the first rule matching `state` that names `label` (the rule the walk followed; under `skip_refused` earlier ones were refused)."""
    for rule in route.rules:
        if rule.do == label and rule.when.matches(state, data):
            return rule.line
    return 0


def waste_at_item(plan: Plan, route: Route, data: GameData, item: Item) -> tuple[Waste, ...]:
    """The waste at the concrete `item`: the route's action there only adds mods, and adding mods can no longer make the item the target."""
    state = plan.abstraction.compress(item)
    if plan.is_goal(state) or finishable_by_adding(plan, data, state):
        return ()
    offers = {priced.label: priced for priced in plan.offers}
    for rule in route.rules:
        if not rule.when.matches(state, data):
            continue
        if rule.do == RESTART:
            return ()
        try:
            successors = plan.abstraction.kernel(state, offers[rule.do].offer.action)
        except (NotApplicableError, OutOfScopeError):
            if route.skip_refused:
                continue
            return ()
        return (Waste(item, rule.line, rule.do),) if _adds(state, successors) else ()
    return ()


def walked_waste(plan: Plan, route: Route, data: GameData) -> tuple[Waste, ...]:
    """Every state the route reaches (its own walk, nothing planned) where it spends an action that only adds mods on an item adding cannot finish."""
    reach = walk_route(plan, route, data)
    graph, states = reach.walked.graph, reach.walked.states
    found = []
    for i, label in sorted(reach.labels.items()):
        state = states[i]
        if label == RESTART or finishable_by_adding(plan, data, state):
            continue
        kernel = int(graph.act_kernel[int(reach.chosen[i])])
        successors = [states[int(s)] for s in graph.k_succ[int(graph.k_ptr[kernel]) : int(graph.k_ptr[kernel + 1])]]
        if _adds(state, successors):
            found.append(Waste(state, _fired_rule(route, data, state, label), label))
    return tuple(found)
