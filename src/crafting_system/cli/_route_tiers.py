"""The chance of each tier of a wanted mod at a step (OR-31, ticket #466).

A guide's "guarantee" is of a family, not of a tier: two Exalted Orbs force the Life and the Bow Skills damage prefixes, and the
chance that each comes at the top tier is 2 in 15 and 1 in 5 (the published odds, `_benchmark_outcomes.py`). So a step that can
add a mod of a family the target wants shows, per family, the chance of each tier: `tier_lines(ab, action, states, weights)`.

The chances are read from the game data for the item at the step, the way `published_outcomes` reads them for "any tier" against
"top tier": the action's own outcomes on the item a state stands for (`Abstraction._prepare`, the item the kernel itself acts on),
seen through a label that is the mod's id for a mod of the family and nothing for the rest (`Outcomes.distribution`, exact), plus
the mod an essence forces (it is kept, not drawn). The chance of tier t is the chance that the use adds that tier's mod. Over the
states of one step they are mixed as the chances of the step are (OR-20): the sum over its states of (weight x chance) divided by the
sum of the weights, the weight being the expected visits of the state from the start (`_route_flow`). "None" is what is left: the
use adds no mod of the family (it holds one already, the draw picked another family, or the action adds nothing). The tiers are the
tiers of the base with the item's influences (`_route_card.page_tiers`, 1 is the best), one ladder per mod type as the game counts them: a
family the target names can hold several mods of other types (the Hunter's Chaos Damage over Time shares its family with spell damage),
and a line is only for a ladder that holds a mod the leaf accepts (#980). The tiers the target accepts are marked (`Abstraction.passes`).
A base with no tiers (a base jewel, `TierTable.tierless`) has no ladder: its line gives the chance of the mod in the page's one mod format,
its ranges written out (#963). A mod alone on its ladder on a base with ladders keeps `T1`, as its mod line does.

Two states with the same draw (the same pool on the same free slots) share one distribution, so a step of thousands of states asks
for as many distributions as it has pools.
"""

import math
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from crafting_system.abstraction import Abstraction, CompressedState, Status
from crafting_system.actions import Action
from crafting_system.items import Influence
from crafting_system.items.words import mod_text

from ._report_net import ask
from ._route_card import _FIGURE, _hashes, page_tiers


@dataclass(frozen=True)
class TierShare:
    """The chance, per use, that the use adds the mod of tier `tier`; `wanted`: the target accepts that tier."""

    tier: int
    chance: float
    wanted: bool
    rolled: float | None = None  # a tier the target takes only at a high enough roll: the chance a use adds it at that roll (#1696)


@dataclass(frozen=True)
class TierLine:
    """One family the target wants: its text (the game's, ranges as `#`), the chance of each tier, the chance of none of them.

    `tiered` False: the base has no tiers (a base jewel), so the text has its ranges and the page writes no tier (#963)."""

    text: str
    tiers: tuple[TierShare, ...]
    none: float
    tiered: bool = True


@dataclass(frozen=True)
class _Family:
    text: str
    ladder: dict[str, int]  # mod id -> table tier, for every mod of the ladder that can spawn on the base
    wanted: frozenset[int]
    tiered: bool = True  # False on a base with no tiers (#963)
    meets: Mapping[str, Fraction] = field(default_factory=dict)  # a mod the target takes only at some rolls: the chance its roll meets it


def wanted_families(ab: Abstraction, influences: frozenset[Influence] = frozenset()) -> list[_Family]:
    """The ladders the target wants, one per (mod type, side, domain) as the game counts tiers: the ladder and the tiers a leaf accepts.

    `influences` are the item's: an influence adds its own mods and ladders (`page_tiers`). A ladder no mod of which the leaf accepts gets no
    line: a family can hold the mods of other ladders (the Hunter's Chaos Damage over Time shares its family with spell damage, #980).
    """
    data = ab.data
    tiers = page_tiers(data, ab.base_id, influences)
    found: dict[tuple, dict[str, int]] = {}
    accepted: dict[tuple, set[int]] = {}
    meets: dict[tuple, dict[str, Fraction]] = {}
    taken_at_any_roll: set[str] = set()  # a mod some leaf takes at its low roll: no roll is asked of it, whatever another leaf asks
    for index, leaf in enumerate(ab.goal.leaves):
        for mod_id in sorted(leaf.mod_ids):
            mod = data.mods.get(mod_id)
            # a mod the item level lets spawn: a higher tier of the table cannot come at all; a crafted mod is no draw
            if mod is None or mod_id not in tiers or mod.domain == "crafted" or mod.required_level > ab.item_level:
                continue
            key = (mod.type, mod.generation_type, mod.domain)
            found.setdefault(key, {})[mod_id] = tiers[mod_id]  # the ladder is the leaf's own mods: a family can hold other mods (a gem level of another skill)
            accepted.setdefault(key, set())
            if ab.passes(mod, index):
                accepted[key].add(tiers[mod_id])
                taken_at_any_roll.add(mod_id)
                continue
            # a tier the leaf takes only at a high enough roll (R06's Attributes T1, roll 12 or more): its low roll fails, so it is
            # wanted with the chance its roll meets the leaf; without this the step that aims at it showed no line of it (#1696)
            met = sum((Fraction(chance) for cell, chance in ab._law(mod, influences) if cell[index] == int(Status.PASSING)), Fraction(0))
            if met > 0:
                accepted[key].add(tiers[mod_id])
                held = meets.setdefault(key, {})
                held[mod_id] = max(held.get(mod_id, Fraction(0)), met)  # two leaves on one mod: the widest roll (checker)
    # the lower tiers of a leaf named by its top mod alone (OR-1; R20's Trap and Mine Damage, Uber3 of Uber1 to Uber3, #1442): the mods of the
    # base's table with the same type, side, domain, families and stats as a leaf's mod are its ladder too, so a draw of them is said by its
    # tier and not folded into "none"; a mod of the family with other stats (a gem level of another skill) stays out
    shapes = {key: {_shape(data.mods[mod_id]) for mod_id in ladder} for key, ladder in found.items()}
    for mod_id, tier in tiers.items():
        mod = data.mods.get(mod_id)
        if mod is None or mod.domain == "crafted" or mod.required_level > ab.item_level:
            continue
        key = (mod.type, mod.generation_type, mod.domain)
        if key in found and mod_id not in found[key] and _shape(mod) in shapes[key]:
            found[key][mod_id] = tier
    families = []
    for key, ladder in found.items():
        if not accepted[key]:
            continue  # no tier of this ladder meets a leaf: it is another mod of the family, not a wanted one
        best = min(ladder, key=lambda mod_id: (ladder[mod_id], mod_id))
        tiered = not tiers.tierless  # a base jewel has no tiers (#963)
        text = mod_text(data.mods[best])
        if tiered and len({_FIGURE.sub("#", _hashes(mod_text(data.mods[mod_id]))) for mod_id in ladder}) == 1 and len({_hashes(mod_text(data.mods[mod_id])) for mod_id in ladder}) > 1:
            text = _FIGURE.sub("#", _hashes(text))  # tiers that differ in a fixed figure too ("Level 20" of T1, "Level 18" of T2, R20): the line names none
        rolled = {mod_id: met for mod_id, met in meets.get(key, {}).items() if mod_id not in taken_at_any_roll}
        families.append(_Family(_hashes(text) if tiered else text, ladder, frozenset(accepted[key]), tiered, rolled))
    return families


def _shape(mod) -> tuple:
    """What makes two mods tiers of one ladder beyond their type: their families and the ids of their stats."""
    return tuple(mod.families), tuple(stat.id for stat in mod.stats)


def _signature(outcomes) -> Hashable | None:
    """What decides an exact distribution of a pool draw: for each part, its pool, free slots, guaranteed tag, totals, kept mods and forced mod.

    None when some part is not a pool draw (a fixed result needs no sharing, it is cheap).
    """
    parts = []
    for share, part in outcomes.components:
        if not hasattr(part, "pool"):
            return None
        parts.append(
            (
                share,
                part.pool,
                tuple(sorted((side.value, free) for side, free in part.free.items())),
                part.tag,
                tuple(sorted(part.totals.items())),
                len(part.retained.mods),
                part.guaranteed_blocked,
                part.forced,
            )
        )
    return tuple(parts), outcomes.fractures


def _added(outcomes, wanted_ids: frozenset[str]) -> dict[str, Fraction]:
    """For each id of `wanted_ids`, the exact chance that one use of the action adds that mod (drawn, or forced by an essence)."""
    shown = outcomes.distribution(lambda mod: mod.id if mod.id in wanted_ids else None)
    chance: dict[str, Fraction] = {}
    for outcome, each in shown.items():
        for label, _ in outcome:
            if isinstance(label, str):
                chance[label] = chance.get(label, Fraction(0)) + each
    for share, part in outcomes.components:
        forced = getattr(part, "forced", None)
        if forced in wanted_ids:
            chance[forced] = chance.get(forced, Fraction(0)) + share
    return chance


def tier_lines(
    ab: Abstraction, action: Action, states: Sequence[CompressedState], weights: Sequence[float]
) -> list[TierLine]:
    """The tier line of every wanted family that `action` can add at some of `states`, mixed by `weights`; none when it adds none.

    The policy takes `action` at each of `states`, so the game does not refuse it there. A family whose mod the action forces at every
    one of the states (an essence's own mod) gets no line: it comes every time, there is no chance of a tier to show, and the page says
    that mod by its essence, not by a tier of the ladder (#895). Any other action of the same route that can draw the family keeps its line.
    """
    families = wanted_families(ab, frozenset().union(*(state.flags.influences for state in states)))
    if not families:
        return []
    ids = frozenset(mod_id for family in families for mod_id in family.ladder)
    adds = action.adds(ab.data, None)
    if adds.named is not None and not adds.draws and not ids & set(adds.named):
        return []  # the action adds only the mods it names, and none of them is in a wanted family
    if adds.imprints and adds.named is None and not adds.draws:
        return []  # a restore puts back the mods of an imprint, rolled before: it rolls no tier (crafter on R17's restore, #1597)
    total = math.fsum(weights)
    sums: list[dict[int, list[float]]] = [{} for _ in families]
    rolled: list[dict[int, list[float]]] = [{} for _ in families]  # the part of each tier's chance whose roll meets the target
    seen: dict[Hashable, list[tuple[int, int, float, float | None]]] = {}  # per draw, its chances as floats (`_added`)
    always: set[str] | None = None  # the mods the action forces at every state taken so far (None: no state yet)
    for state, weight in zip(states, weights, strict=True):
        ask()  # the report's memory net (#1381): a step of thousands of states asks the game data for each
        if weight <= 0.0:
            continue
        try:  # the policy takes this action at this state, so the game does not refuse it here: a refusal would be a defect, not a state to skip
            outcomes = ab._prepare(state, action).outcomes
        finally:
            ab._prepared_by.clear()  # a policy of thousands of states must not keep a pool for each (the walk clears it after each state too)
        here = {getattr(part, "forced", None) for _, part in outcomes.components}
        here = set() if None in here else here  # some part of the use forces nothing
        always = here if always is None else always & here
        signature = _signature(outcomes)
        found = None if signature is None else seen.get(signature)
        if found is None:
            chance = _added(outcomes, ids)
            # each chance as the float it is summed as, made once per draw: the exact fractions can be thousands of bits long, and a step of
            # thousands of states turned the same ones into floats again for each state (#2328)
            found = [
                (k, tier, float(chance[mod_id]), float(chance[mod_id] * family.meets[mod_id]) if mod_id in family.meets else None)
                for k, family in enumerate(families) for mod_id, tier in family.ladder.items() if mod_id in chance
            ]  # fmt: skip
            if signature is not None:
                seen[signature] = found
        for k, tier, share, meets in found:
            sums[k].setdefault(tier, []).append(weight * share)
            if meets is not None:
                rolled[k].setdefault(tier, []).append(weight * meets)
    lines = []
    for family, per_tier, per_roll in zip(families, sums, rolled, strict=True):
        if not per_tier or (always and not always.isdisjoint(family.ladder)):
            continue
        shares = {tier: math.fsum(each) / total for tier, each in per_tier.items()}
        shown = sorted(tier for tier in {*shares, *family.wanted} if shares.get(tier, 0.0) > 0.0 or tier in family.wanted)
        lines.append(
            TierLine(
                family.text,
                tuple(
                    TierShare(tier, shares.get(tier, 0.0), tier in family.wanted, math.fsum(per_roll[tier]) / total if tier in per_roll else None)
                    for tier in shown
                ),
                max(0.0, 1.0 - math.fsum(shares.values())),
                family.tiered,
            )
        )
    return lines
