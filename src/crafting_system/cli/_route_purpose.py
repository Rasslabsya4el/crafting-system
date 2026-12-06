"""What a crafted mod that the target does not ask is for, said on its step (#1629, #1632).

A plan crafts mods the target never asks: R11 crafts `+(50-75) to Armour` on an Evasion helmet before each Exalted Orb, R14 crafts `Cannot
roll Attack Modifiers` right after the Regal Orb and pays it 8.44 times. A player reads either as a mistake. What the craft does is in the
plan's own data, and the page now says it in four parts, each a general rule over that data:

* `blocks`: what the mod keeps off the item while it is on. A crafted mod blocks its family (`Mod.families`): the natural mods of that family
  the base can roll are named. A metamod that keeps a tag out of a draw (`BLOCKED_TAG`: Cannot roll Attack or Caster Modifiers) keeps those
  mods out of what is added and, by the same rule, out of what an Orb of Annulment removes (claim `metamods.annulment_respects_locks_and_tags`);
  a lock (`LOCKED_SIDE`) keeps its side.
* `effects`: for each later step whose items hold the mod, the chance one use there makes or loses a wanted mod, on those items with the mod
  and on the same items without it (the abstraction's kernel on the state with the crafted slot taken out), each item by its expected visits.
  The wanted mod said is the one whose chance moves most; a step where no chance moves by half a point is not said.
* `again`: a craft an item comes to more than once in a run is made again after each step that took it off: how many times after each step
  (the visits of the steps that lead into it), and for a step whose items hold it, the share of its uses that takes it off.
* `fills`: a craft that takes the last open slot of its side sends the next added mods to the other side; counted by the step's visits,
  and with the share when some of its items keep the side open (#1745).
* `instead`: the other order (the actions the craft is made before, used first) where the plan's solution holds no value for it: said as
  not priced, since the plan's data holds no figure for it (#1632's 5,102 c was priced by hand; its pricing is planner work).
* `below_target`: a craft of the family of a mod the target asks, at a tier it does not accept, is said to be no step toward it (#1645).
* `freed`: a Remove Crafted Mods step says which of these crafts it takes off and what can be added again.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace

from crafting_system.abstraction import CompressedState, Status
from crafting_system.actions import BLOCKED_TAG, LOCKED_SIDE, crafted_limit_of
from crafting_system.items import spawn_weight
from crafting_system.items.model import Metamod

from ._route import RESTART
from ._route_card import _hashes, mod_text

MOVED = 0.005  # a chance that moves by less than half a point is not said
SURE_LOSS = 0.99  # a wanted mod lost on at least this share of a later step's uses without the craft, and never with it (`effects`)
SAID_STATES = 0.99  # the states of a step read, by weight, at most `MOST_STATES` of them
MOST_STATES = 300
FAMILY_LEAD = "it is of one family with "  # the words of a crafted mod's blocked family (`blocks`)
NAMED = 3  # the natural mods a blocked family names, the rest counted


def added_crafts(view, step, unasked: bool = True) -> list[str]:
    """The crafted mods a step adds (their canonical mod ids), in the order they appear; with `unasked`, only those that meet no leaf of
    the target."""
    before = {slot.kind for state in step.states for slot in state.slots if slot.crafted}
    found = []
    for edge in step.edges:
        if edge.kind not in ("forward", "goal"):
            continue
        for state in edge.states:
            for slot in state.slots:
                if slot.crafted and slot.kind not in before and slot.kind in view.data.mods:
                    if not unasked or all(status is not Status.PASSING for status in slot.contribution):
                        found.append(slot.kind)
    return list(dict.fromkeys(found))


def holds(state: CompressedState, kind: str) -> bool:
    return any(slot.crafted and slot.kind == kind for slot in state.slots)


def without(state: CompressedState, kind: str) -> CompressedState:
    """The state with one crafted slot of `kind` taken out: the same item had the craft not been made."""
    slots = list(state.slots)
    for i, slot in enumerate(slots):
        if slot.crafted and slot.kind == kind:
            del slots[i]
            break
    return replace(state, slots=tuple(slots))


def can_hold(view, state: CompressedState) -> bool:
    """Whether an item can hold the crafted mods of `state` (`crafted_limit_of`): the state without the multimod is no item when it holds
    two crafted mods besides, so a craft is never compared with an item the game cannot have."""
    crafted = [slot.kind for slot in state.slots if slot.crafted]
    multimod = any(Metamod.MULTIPLE_CRAFTED_MODS.value in view.data.mods[kind].families for kind in crafted if kind in view.data.mods)
    return len(crafted) <= crafted_limit_of(view.data, multimod=multimod, enchantment=view.start_item.enchantment)


def blocks(data, base_id: str, item_level: int, kind: str) -> str | None:
    """What the crafted mod `kind` keeps off an item of `base_id` and `item_level` while it is on, in words."""
    mod = data.mods[kind]
    tags = [tag for metamod, tag in BLOCKED_TAG.items() if metamod.value in mod.families]
    if tags:
        named = " or ".join(tags)
        return f"while it is on, no {named} mod is added to the item and an Orb of Annulment removes none of its {named} mods"
    sides = [side for metamod, side in LOCKED_SIDE.items() if metamod.value in mod.families]
    if sides:
        return f"while it is on, the {sides[0].value}es cannot be changed"
    base = data.base_items[base_id]
    natural = [
        other
        for other in data.mods.values()
        if other.id != kind
        and other.domain == base.domain
        and other.generation_type in ("prefix", "suffix")
        and set(other.families) & set(mod.families)
        and other.required_level <= item_level
        and spawn_weight(other, base.tags) > 0
    ]
    names = list(dict.fromkeys(_hashes(mod_text(other)) for other in natural))
    if not names:
        return None
    said = " / ".join(names[:NAMED]) + (f" and {len(names) - NAMED} more" if len(names) > NAMED else "")
    # a player reads a family as "these two cannot both be on the item" (#1645 point 3); a hybrid of another family is not blocked (the
    # family of "+# to Evasion Rating / +# to maximum Life" is not that of "+# to Evasion Rating": Craft of Exile agrees, #1282)
    return f"{FAMILY_LEAD}{said}: an item holds one mod of a family, so while this craft is on, {'none of them can' if len(names) > 1 else 'it cannot'} be added"


def below_target(view, kind: str) -> str | None:
    """When the crafted mod `kind` is of the family of a mod the target asks and is not one the target accepts (R11's bench +(16-20)% Fire
    Resistance where the (29-35)% is asked, #1645): it is no step toward that mod, only a stand-in that holds its slot and its family."""
    mod = view.data.mods[kind]
    for leaf in view.ab.goal.leaves:
        if kind in leaf.mod_ids:
            return None
        asked = [view.data.mods[other] for other in sorted(leaf.mod_ids) if other in view.data.mods and set(view.data.mods[other].families) & set(mod.families)]
        if asked:
            least = min(asked, key=lambda other: (other.required_level, other.id))
            return (
                f"it is not the {_hashes(mod_text(least))} the target asks ({mod_text(least)} or better): this craft is a lower roll of its "
                "family, so it only holds the slot until a step takes it off"
            )
    return None


def _read(states: Sequence[CompressedState], weights: Sequence[float]) -> list[tuple[CompressedState, float]]:
    """The states of most weight, covering `SAID_STATES` of it, at most `MOST_STATES` of them, with their weights."""
    order = sorted(range(len(states)), key=lambda i: -weights[i])
    whole = math.fsum(weights) or 1.0
    taken, sum_ = [], 0.0
    for i in order[:MOST_STATES]:
        if sum_ >= SAID_STATES * whole:
            break
        taken.append((states[i], weights[i]))
        sum_ += weights[i]
    return taken


def fills(view, step, kind: str) -> str | None:
    """When the craft takes the last open slot of its side on most of the items it is made on: the next mods added can only go to the
    other side (R11's Fire Resistance craft, R14's multimod).

    Counted by the weight of the step's items (its visits), not by the number of item states; on a share short of all of them the sentence
    says the share and that the others keep an open slot of the side (#1745: w0227's Cannot roll Attack Modifiers left an open suffix on
    ≈15% of its items, the ones from the Orb of Annulment, and the bare sentence told the reader the next Exalted Orb could only add a prefix).
    """
    side = next((slot.side for edge in step.edges for state in edge.states for slot in state.slots if slot.crafted and slot.kind == kind), None)
    if side is None:
        return None
    weights = step.weights or (1.0,) * len(step.states)
    made_on = [(state, weight) for state, weight in zip(step.states, weights, strict=True) if not holds(state, kind)]
    free = [view._free_slots(state) for state, _ in made_on]
    if not made_on or any(open_ is None for open_ in free):
        return None
    index = 0 if side.value == "prefix" else 1
    whole = math.fsum(weight for _, weight in made_on) or 1.0
    share = math.fsum(weight for (_, weight), open_ in zip(made_on, free, strict=True) if open_[index] == 1 and open_[1 - index] > 0) / whole
    if share <= 0.5:
        return None
    other = "suffix" if index == 0 else "prefix"
    said = f"it fills the last open {side.value}: a mod added next can only be a {other}"
    if share > 0.995:
        return said
    # the others, each part said when it holds more than `MOVED` of the visits: an item with two or more open slots of the side keeps
    # one; one whose other side is full has none left
    keeps = math.fsum(weight for (_, weight), open_ in zip(made_on, free, strict=True) if open_[index] >= 2) / whole
    parts = [words for part, words in ((keeps, f"keep an open {side.value}"), (1.0 - share - keeps, "have no open slot left")) if part > MOVED]
    rest = "the others " + " or ".join(parts or [f"keep an open {side.value}"])
    return f"on {_percent(share)} of the items it is made on, {said}; {rest}"


def chances(ab, state: CompressedState, action) -> tuple[list[float], list[float]] | None:
    """Per leaf, the chance one use of `action` on `state` makes it PASSING (a leaf it is not) and loses it (a leaf it is), from the
    abstraction `ab`'s kernel; None where the action has no outcome there."""
    try:
        kernel = ab.kernel(state, action)
    except Exception:  # noqa: BLE001  (a reason line never takes the page down: an action the abstraction cannot run there is not said)
        return None
    if not kernel:
        return None
    leaves = len(state.status)
    made, lost = [0.0] * leaves, [0.0] * leaves
    for outcome, chance in kernel.items():
        for i in range(leaves):
            if state.status[i] is not Status.PASSING and outcome.status[i] is Status.PASSING:
                made[i] += float(chance)
            if state.status[i] is Status.PASSING and outcome.status[i] is not Status.PASSING:
                lost[i] += float(chance)
    return made, lost


def _effect_sums(view, step, kind: str, held) -> tuple[dict[str, list[list[float]]], float]:
    """Per wanted mod, the chance a use of `step` on its items that hold `kind` (`held`, with their weights) makes it and loses it, with
    the mod on and without it, weighted, and the weight read: the figures `effects` words. Made once per step and mod for the page: each
    step that crafts `kind` reads them again, and each is up to `MOST_STATES` kernels twice (#2282: R20's page spent 87% of 1,044 s here)."""
    cache = view.__dict__.setdefault("_effect_sums", {})
    key = (step.number, kind)
    if key in cache:
        return cache[key]
    leaves = len(view.plan.leaf_labels)
    sums = {"made": [[0.0, 0.0] for _ in range(leaves)], "lost": [[0.0, 0.0] for _ in range(leaves)]}
    whole = 0.0
    for state, weight in _read([s for s, _ in held], [w for _, w in held]):
        bare = without(state, kind)
        if not can_hold(view, bare):
            continue
        on, off = _chances_of(view, state, step.action.label), _chances_of(view, bare, step.action.label)
        if on is None or off is None:
            continue
        whole += weight
        for name, part in (("made", 0), ("lost", 1)):
            for i in range(leaves):
                sums[name][i][0] += weight * on[part][i]
                sums[name][i][1] += weight * off[part][i]
    cache[key] = (sums, whole)
    return sums, whole


def _held(view, step, kind: str, weights) -> list:
    """The items of `step` that hold the crafted mod `kind`, with their weights: read once for the page, since each step row that crafts
    `kind` asks `effects` again, which reads every step (#2282, checker)."""
    cache = view.__dict__.setdefault("_effect_held", {})
    key = (step.number, kind)
    if key not in cache:
        cache[key] = [(state, weight) for state, weight in zip(step.states, weights, strict=True) if holds(state, kind)]
    return cache[key]


def _chances_of(view, state: CompressedState, label: str) -> tuple[list[float], list[float]] | None:
    """`chances` of `state` and the plan's action of offer `label` on the view's abstraction, made once for the page: an item a step holds
    with several crafted mods is read once for each of them (#2282)."""
    cache = view.__dict__.setdefault("_purpose_chances", {})
    key = (state, label)
    if key not in cache:
        cache[key] = chances(view.ab, state, next(priced for priced in view.plan.offers if priced.label == label).offer.action)
    return cache[key]


def effects(view, kind: str) -> tuple[list[str], set[str], bool]:
    """For each step whose items hold `kind`: the wanted mod whose chance to be made or lost moves most with the mod on; the actions of those
    steps (what the craft is made before); and whether at one of them a wanted mod the craft always keeps would be lost on nearly every use
    without it (`SURE_LOSS`): the other order then cannot keep it, so it is not said as a choice (#1518)."""
    lines, used, sure = [], set(), False
    for step in view.flow.steps:
        action = step.action
        if action is None or action.label == RESTART or not step.states:
            continue
        weights = step.weights or (1.0,) * len(step.states)
        held = _held(view, step, kind, weights)
        if not held:
            continue
        used.add(action.label)
        sums, whole = _effect_sums(view, step, kind, held)
        if not whole:
            continue
        said = []
        for name in ("made", "lost"):
            moved = [(abs(a - b) / whole, i, a / whole, b / whole) for i, (a, b) in enumerate(sums[name])]
            gap, i, on, off = max(moved)
            if gap >= MOVED:
                said.append((gap, _effect_words(view, i, name, on, off)))
        if said:  # each effect in a player's words, the one that moves most first (#1518)
            share = math.fsum(w for _, w in held) / (math.fsum(weights) or 1.0)
            where = "" if share > 0.995 else f", on the items there that hold it ({_percent(share)} of its uses)"
            lines.append(f"step {step.number + 1} ({view.title_of(step.number + 1)}){where}: " + "; ".join(text for _, text in sorted(said, reverse=True)))
            sure = sure or any(off >= SURE_LOSS and on == 0 for off, on in [(b / whole, a / whole) for a, b in sums["lost"]])
    return lines, used, sure


def _effect_words(view, i: int, name: str, on: float, off: float) -> str:
    """What the craft changes at a later step for wanted mod `i`, in a player's words (#1518: "is lost on 0% of uses with it, 100% without"
    read oddly): what the uses do with the craft on, then without it. A member of a k-of-n group is said as the group (one resistance of
    the target's three named alone read as that one only)."""
    group = view.leaf_group(i) if hasattr(view, "leaf_group") else None
    mod = view.leaf_text(i) if group is None else view._group_text(tuple(group[1]))
    if name == "lost":
        if on == 0:
            return f"with this craft on, {mod} stays on the item on every use; without it, {_percent(off)} of uses would take it off"
        return f"with this craft on, {_percent(on)} of uses take off {mod}; without it, {_percent(off)} would"
    if on == 0:
        return f"with this craft on, no use adds {mod}; without it, {_percent(off)} of uses would"
    return f"with this craft on, {_percent(on)} of uses add {mod}; without it, {_percent(off)} would"


def _words():
    """The page's own ways of writing a chance, a count and a sum of Chaos (`_route_view`, which imports this module)."""
    from . import _route_view

    return _route_view.chance_text, _route_view.count, _route_view.money


def _percent(chance: float) -> str:
    return "0%" if chance == 0 else _words()[0](chance)


def again(view, step, kind: str) -> str | None:
    """How many times a run that reaches the step makes the craft, after which step each time, and the share of a step's uses that takes it
    off when its items hold it. None for a craft made once."""
    if step.uses is None or not step.reached or not math.isfinite(step.uses) or step.uses / step.reached < 1.05:
        return None  # `uses` counts every run, `reached` the share of runs that come here
    arrivals: dict[int, float] = {}
    for other in view.flow.steps:
        if other.uses is None or not math.isfinite(other.uses) or other.number == step.number:
            continue
        for edge in other.edges:
            if edge.to == step.number:
                arrivals[other.number] = arrivals.get(other.number, 0.0) + other.uses * edge.chance
    if not arrivals:
        return None
    parts = []
    for number, count in sorted(arrivals.items(), key=lambda kv: -kv[1]):
        if count / step.reached < 0.005:
            continue
        source = next(other for other in view.flow.steps if other.number == number)
        said = f"{_count(count / step.reached)} after step {number + 1} ({view.title_of(number + 1)})"
        share = _takes_off(view, source, kind)
        if share is not None and share >= MOVED:
            said += f", whose uses take it off {_percent(share)} of the time while it is on"
        parts.append(said)
    return f"made {_count(step.uses / step.reached)} times in a run that reaches this step: " + "; ".join(parts)


def _count(value: float) -> str:
    return _words()[1](value)


def _takes_off(view, step, kind: str) -> float | None:
    """The share of a step's uses on items holding `kind` that take it off; None when its items never hold it."""
    action = step.action
    if action is None or action.label == RESTART:
        return None
    weights = step.weights or (1.0,) * len(step.states)
    held = [(state, weight) for state, weight in zip(step.states, weights, strict=True) if holds(state, kind)]
    if not held:
        return None
    acting = view.plan.offer_of(action).offer.action
    total = off = 0.0
    for state, weight in _read([s for s, _ in held], [w for _, w in held]):
        try:
            kernel = view.ab.kernel(state, acting)
        except Exception:  # noqa: BLE001  (a reason line never takes the page down: an action the abstraction cannot run there is not said)
            continue
        total += weight
        off += weight * math.fsum(float(chance) for outcome, chance in kernel.items() if not holds(outcome, kind))
    return off / total if total else None


def instead(view, step, against: set[str]) -> list[str]:
    """The other order: the actions the craft is made before (`against`) used here instead, on the item the step sees most, when the plan's
    solution holds no value for what they make there: said as not priced. (Where it holds them, a one-step change of a plan that crafts
    it next anyway is no other order, so no figure is said: checker and crafter on R14, a 10 c gap beside a 1,490 c step read as "skip it".)"""
    values = getattr(getattr(view.plan, "solution", None), "values", None)
    if not values or not step.states or not against:
        return []
    weights = step.weights or (1.0,) * len(step.states)
    state = max(zip(step.states, weights, strict=True), key=lambda pair: pair[1])[0]
    unpriced = []
    for offer in view.plan.offers:
        if offer.label not in against or offer.label == step.action.label:
            continue
        try:
            kernel = view.ab.kernel(state, offer.offer.action)
        except Exception:  # noqa: BLE001  (a reason line never takes the page down: an action the abstraction cannot run there is not said)
            continue
        if kernel and any(outcome != state and outcome not in values and not view.ab.is_goal(outcome) for outcome in kernel):
            unpriced.append(offer.label)
    if not unpriced:
        return []
    return [
        f"the other order, {' or '.join(dict.fromkeys(unpriced))} first and this craft after, was not priced: it may cost less or more"
    ]


def purpose_lines(view, step) -> list[str]:
    """The lines of a step that crafts a mod the target does not ask, or takes such a mod off (empty for any other step)."""
    action = step.action
    if action is None or action.label == RESTART:
        return []
    lines, against, kept = [], set(), False
    for kind in added_crafts(view, step):
        if below := below_target(view, kind):
            lines.append(below)
        if said := blocks(view.data, view.ab.base_id, view.ab.item_level, kind):
            lines.append(said)
        if filled := fills(view, step, kind):
            lines.append(filled)
        made, used, sure = effects(view, kind)
        lines += made
        against |= used
        kept |= sure
    if lines and not kept:  # a lock the next step needs to keep a wanted mod at all is no order a player weighs (crafter on R24, #1518)
        lines += instead(view, step, against)
    return lines + freed(view, step)


def freed(view, step) -> list[str]:
    """For a step whose every use takes off a crafted mod the target does not ask (a sure use: Remove Crafted Mods): which, the step that
    made it, and what may roll again. A reroll that also takes it off (an essence) is not said: what it is used for is the reroll."""
    if not view.sure(step.action):
        return []
    kept = {tuple(slot for slot in state.slots if not slot.crafted) for state in step.states}
    landing = [state for edge in step.edges if edge.kind in ("forward", "goal") for state in edge.states]
    if any(tuple(slot for slot in state.slots if not slot.crafted) not in kept for state in landing):
        return []  # it changes more than the crafted mods (a Scouring): what it is used for is that
    crafted = [slot for state in step.states for slot in state.slots if slot.crafted and slot.kind in view.data.mods]
    held = {slot.kind for slot in crafted if all(x is not Status.PASSING for x in slot.contribution)}
    asked = {slot.kind for slot in crafted} - held  # a crafted mod the target asks, taken off with the rest on the items that hold it (#1645)
    lines, also = [], []
    for kind in sorted(asked):
        if landing and not any(holds(state, kind) for state in landing):
            makers = [other.number + 1 for other in view.flow.steps if other.action is not None and kind in added_crafts(view, other, unasked=False)]
            where = f", crafted in step {makers[0]}" if makers else ""
            also.append(f"{mod_text(view.data.mods[kind])}{where}, a mod the target asks, on the items that hold it: it is crafted again after")
    for kind in sorted(held):
        if not landing or any(holds(state, kind) for state in landing):
            continue
        makers = [other.number + 1 for other in view.flow.steps if other.action is not None and kind in added_crafts(view, other)]
        where = f" (crafted in step {makers[0]})" if makers else ""
        said = f"it takes off {mod_text(view.data.mods[kind])}{where}"
        if (blocked := blocks(view.data, view.ab.base_id, view.ab.item_level, kind)) and blocked.startswith(FAMILY_LEAD):
            said += f": {blocked.removeprefix(FAMILY_LEAD).split(':')[0]} can be added again"
        lines.append(said)
    return lines + [f"it {'also ' if lines else ''}takes off {line}" for line in also]
