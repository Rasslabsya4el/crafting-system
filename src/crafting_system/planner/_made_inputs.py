"""The start item made by an Awakener's Orb opens with the orb's own outcome, and its inputs may be made to hold wanted mods (ticket #1549).

A Rare start item of two influences the market has no line for is made by an Awakener's Orb on two Rare items of the target's base, one of
each influence (`_made_start`, #1523). The orb keeps one influenced mod of each input and rerolls the rest (ADR-0032). So the plan does not
open the made item with an Orb of Alchemy's roll (`actions.listing`): it opens it with `actions.AwakenedListing`, the orb's outcome on the two
inputs, and the choice of inputs is the choice of that opening, made by the one search at the unopened start like any other choice:

* **The bought inputs** (`made_openings`, the first opening): the two items the price file names, each holding some influenced mod. Their price
  is the start price, so this opening costs what the free draw of a bought listing costs (`DRAW_COST_SHARE` of the cheapest paid offer).
* **Inputs made to hold a wanted mod**: for each influenced mod of either input's influence that meets a requirement of the target on its own
  (at its lowest roll, since the orb rerolls a kept mod's value), an opening whose input of that influence holds that mod alone, so the orb keeps
  it, and the other input either bought or made to hold a wanted mod too. The market lists no such input, so each is made: `solve_input`
  searches it with the target's offers from the bought item of its influence (an unopened Rare listing read as an Orb of Alchemy's roll, ADR-0064,
  bought again at the price of that good), to the state whose influenced mods are that mod alone (the want of `AwakenersOrb`, ADR-0062). The
  opening then costs the free draw's share plus the mean of each made input's plan (`fold_inputs`), its parts say each input is made from a
  hand-priced Rare, and the plan's limits say the inputs have no listed price (OR-13, OR-59).
* **When kept mods cannot last** (`kept_mods_last` false) no input is made: a requirement whose every mod is an essence's own mod, which no
  draw gives the item, is met only by an essence, and an essence on a Rare item removes every mod that is not fractured (claim
  `essence.rare_item_reforged_like_chaos`; an influenced item holds no fractured mod in 3.29, ADR-0032), so no mod the orb keeps reaches the
  finished item and the made inputs could only cost more. The bought inputs' opening is the one opening then.

The inputs' searches are folded into the openings as the Awakener's Orb's donors are folded into the orb (`_awakener`: one `Donor` per opening,
its bounds the sums of its inputs', so `whole_lower` holds for the target and its inputs together).
"""

import dataclasses
import time
from collections.abc import Callable, Sequence

from crafting_system.abstraction import Abstraction, Goal, Wanted
from crafting_system.actions import AwakenedListing, AwakenersOrb, NotApplicableError, OutOfScopeError, drawable_mod_ids, influence_mods, open_listing, unopened_listing
from crafting_system.actions.essence import forced_mod_id
from crafting_system.data import GameData
from crafting_system.items import ExplicitMod, Influence, Item, Rarity
from crafting_system.targets import KOfN, Requirement, Target

from ._awakener import Donor, _applies_to_donors, no_donor_limit
from ._limits import CONSUMES, Limit
from ._offers import DRAW_COST_SHARE, FREE_ACTION_SHARE, RESTART, BuyStartItem, Offer, PricedOffer, offer_of
from ._start_types import MadeStart

MADE_INPUT_SOURCE = "made by its own plan from a hand-priced Rare (no listed price)"


def _leaves(target: Target) -> tuple[Requirement, ...]:
    found: list[Requirement] = []

    def walk(node) -> None:
        if isinstance(node, KOfN):
            for member in node.of:
                walk(member)
        else:
            found.append(node)

    for requirement in target.requirements:
        walk(requirement)
    return tuple(found)


def lens_of(data: GameData, target: Target) -> frozenset[str]:
    """The families the target names: a kept mod of one of them is told apart by mod (`AwakenedListing.lens`)."""
    found: set[str] = set()
    for leaf in _leaves(target):
        if leaf.family is not None:
            found.add(leaf.family)
        for mod_id in leaf.mod_ids:
            if mod_id in data.mods:
                found.update(data.mods[mod_id].families)
    return frozenset(found)


def kept_mods_last(data: GameData, target: Target) -> bool:
    """Whether a mod the orb keeps can reach the finished item: false when a requirement's every mod is an essence's own mod that no draw gives
    the made item (see the module text)."""
    item = target.start_item.changed(data, mods=(), rarity=Rarity.RARE, unopened=False)
    drawable = drawable_mod_ids(data, item)
    forced = {forced_mod_id(data, essence, target.base_id) for essence in data.essences.values()} - {None}
    for leaf in _leaves(target):
        if leaf.mod_ids and all(mod_id in forced and mod_id not in drawable for mod_id in leaf.mod_ids):
            return False
    return True


def kept_rolls_read(data: GameData, target: Target, made: MadeStart) -> bool:
    """Whether the made start opens with the orb's outcome (`AwakenedListing`) rather than an Orb of Alchemy's roll (`actions.listing`).

    Not when kept mods cannot last (`kept_mods_last`): every plan then passes an essence that removes every mod the orb kept, and an essence's
    outcome reads only the item's base, level and influences, so each opened state costs the same from there and the plan and its cost are
    those of the Alchemy roll; the orb's outcome would only cost its draw, a mixture of a few hundred pool draws on a big base (#1549, the
    measurement on R20 that took 14 GB). Not either when a requirement with a roll limit names a mod of either input's influence: the orb rerolls
    a kept mod's value, which the model refuses under a roll limit (`AwakenersOrb`, "Limit").
    """
    if not made.influences or not kept_mods_last(data, target):
        return False
    held = {mod_id for influence in made.influences for mod_id in influence_mods(data, target.base_id, target.item_level, influence)}
    families = {family for mod_id in held for family in data.mods[mod_id].families}
    for leaf in _leaves(target):
        if leaf.min_roll is not None and any(roll is not None for roll in leaf.min_roll):
            if leaf.mod_ids & held or (leaf.family is not None and leaf.family in families):
                return False
    return True


def wanted_mods(data: GameData, target: Target, influence: Influence) -> tuple[str, ...]:
    """The influenced mods of `influence` an input on the target's base can hold that meet a requirement of the target alone, at their lowest
    roll (the orb rerolls a kept mod's value, so a mod counts only when every roll meets it), in data order."""
    leaves = _leaves(target)
    found = []
    for mod_id in influence_mods(data, target.base_id, target.item_level, influence):
        values = tuple(min(stat.min, stat.max) for stat in data.mods[mod_id].stats)
        held = target.start_item.changed(data, mods=(ExplicitMod(mod_id, values),), unopened=False)
        if any(leaf.is_met_by(held) for leaf in leaves):
            found.append(mod_id)
    return tuple(found)


def made_openings(data: GameData, target: Target, made: MadeStart) -> tuple[AwakenedListing, ...]:
    """The openings of the made start item (see the module text): the bought inputs' first, then each choice of made inputs."""
    receiver, donor = made.influences
    lens = lens_of(data, target)
    plain = AwakenedListing(receiver, donor, lens=lens)
    if not kept_mods_last(data, target):
        return (plain,)
    receivers = (None, *wanted_mods(data, target, receiver))
    donors = (None, *wanted_mods(data, target, donor))
    return (plain, *(AwakenedListing(receiver, donor, r, d, lens) for r in receivers for d in donors if (r, d) != (None, None)))


def priced_openings(data: GameData, target: Target, made: MadeStart, listing: Item, priced: Sequence[PricedOffer]) -> tuple[PricedOffer, ...]:
    """The openings priced as the free draw of a bought listing is (`_offers.listing_draw`); a made input's run is added by `fold_inputs`."""
    paid = [entry.cost for entry in priced if entry.offer.resources and entry.cost > 0]
    free_cost = DRAW_COST_SHARE * min(paid) if paid else FREE_ACTION_SHARE
    return tuple(
        PricedOffer(offer_of(action, action.label(data), data, listing, shares=False), free_cost, ()) for action in made_openings(data, target, made)
    )


def _input_goods(made: MadeStart) -> dict[Influence, tuple[str, float]]:
    """The bought input of each influence: its price name and price (`MadeStart.goods`, the receiver's first)."""
    by_name = {name: chaos for name, _, chaos, _ in made.goods}
    receiver, donor = made.influences
    return {receiver: (made.receiver, by_name[made.receiver]), donor: (made.donor, by_name[made.donor])}


def solve_input(
    target_abstraction: Abstraction,
    influence: Influence,
    mod_id: str,
    restart_cost: float,
    priced: Sequence[PricedOffer],
    *,
    net=None,
    gap: float = 0.0,
    gap_after: float | None = None,
) -> tuple[Donor, object]:
    """Search the input of `influence` that holds `mod_id` alone, from the bought Rare of that influence (see the module text); returns its
    `Donor` (its action the `AwakenersOrb` whose want it meets) and the search's `PackedResult`. Raises what `envelope_result` raises."""
    from ._envelope_plan import envelope_result

    began = time.perf_counter()
    ab = target_abstraction
    data = ab.data
    orb = AwakenersOrb(ab.base_id, ab.item_level, influence, mod_id)  # its want is the input's (ADR-0062): influenced mods `mod_id` alone
    (need,) = orb.inputs(data)
    bought = Item.build(data, base_id=ab.base_id, item_level=ab.item_level, rarity=Rarity.RARE, influences=frozenset({influence}))
    listing = unopened_listing(data, bought)
    assert listing is not None
    draw = open_listing(Rarity.RARE)
    offers = [p for p in priced if _applies_to_donors(p)]
    paid = [p.cost for p in offers if p.offer.resources and p.cost > 0]
    opening = PricedOffer(offer_of(draw, draw.label(data), data, listing, shares=False), DRAW_COST_SHARE * min(paid) if paid else FREE_ACTION_SHARE, ())
    restart = PricedOffer(Offer(RESTART, BuyStartItem(listing), {}, shares=False), restart_cost, ())
    enabled = [*(p.offer.action for p in offers if (reads := p.offer.action.reads(data)).junk or reads.item_state), draw, orb]
    model = Abstraction(
        data, Goal((Wanted(frozenset({mod_id})),)), ab.base_id, ab.item_level, enabled, metamods=ab.models_metamods, allow_inputs=False,
        weights=ab._weights,
    )
    start = model.compress(listing)
    want = model.donor_key(model.compress(need.want), orb)
    packed = envelope_result(
        model, start, (*offers, opening, restart), net=net, gap=gap, gap_after=gap_after, goal=lambda state: model.donor_key(state, orb) == want
    )
    info = packed.info["envelope"]
    upper = float(packed.solution.values[start])
    lower = upper if info.exact else min(float(info.lower), upper)
    donor = Donor(orb, lower, upper, bool(info.exact), info.stopped, len(packed.solution.policy), time.perf_counter() - began, mod_id)
    return donor, packed


def solve_inputs(
    target_abstraction: Abstraction,
    openings: Sequence[PricedOffer],
    made: MadeStart,
    priced: Sequence[PricedOffer],
    *,
    net: Callable[[int], object] | None = None,
    stop: Callable[[], tuple[float, float | None]] | None = None,
    spend: Callable[[int], None] | None = None,
) -> tuple[dict[tuple[Influence, str], Donor], tuple[Limit, ...]]:
    """Each made input the openings name, searched once (`solve_input`); an input no plan makes is left out, said (`no_donor_limit`, OR-13).

    `net`, `stop` and `spend` are those of `_awakener.solve_donors`: an equal share of the time left with the target, the target's stop, and the
    states each search knew."""
    from crafting_system.solver import ConvergenceError

    from ._envelope import NoPolicy
    from ._envelope_plan import BoundError

    goods = _input_goods(made)
    wanted: list[tuple[Influence, str]] = []
    for p in openings:
        action = p.offer.action
        for influence, mod_id in ((action.receiver, action.receiver_mod), (action.donor, action.donor_mod)):
            if mod_id is not None and (influence, mod_id) not in wanted:
                wanted.append((influence, mod_id))
    found: dict[tuple[Influence, str], Donor] = {}
    left_out: list[Limit] = []
    for done, (influence, mod_id) in enumerate(wanted):
        searches = len(wanted) - done + 1
        gap, gap_after = (0.0, None) if stop is None else stop()
        try:
            donor, packed = solve_input(
                target_abstraction, influence, mod_id, goods[influence][1], priced, net=None if net is None else net(searches), gap=gap, gap_after=gap_after
            )
        except (NoPolicy, BoundError, ConvergenceError, OutOfScopeError, NotApplicableError) as error:
            if spend is not None:
                spend(getattr(error, "states", 0))
            left_out.append(no_donor_limit(f"An input of {influence.value} made to hold {mod_id}", str(error)))
            continue
        if spend is not None:
            spend(packed.info["envelope"].touched)
        found[(influence, mod_id)] = donor
    return found, tuple(left_out)


def fold_inputs(
    openings: Sequence[PricedOffer], inputs: dict[tuple[Influence, str], Donor], made: MadeStart
) -> tuple[tuple[PricedOffer, ...], tuple[Donor, ...]]:
    """The openings with each made input's mean added (a part of its own, said as made from a hand-priced Rare) and one `Donor` per opening that
    makes an input (its bounds the sums of its inputs'); an opening whose input no plan makes is left out."""
    goods = _input_goods(made)
    out: list[PricedOffer] = []
    donors: list[Donor] = []
    for p in openings:
        action = p.offer.action
        sides = [(influence, mod_id) for influence, mod_id in ((action.receiver, action.receiver_mod), (action.donor, action.donor_mod)) if mod_id is not None]
        if not sides:
            out.append(p)
            continue
        if any(side not in inputs for side in sides):
            continue
        made_ones = [inputs[side] for side in sides]
        parts = tuple(
            (f"{goods[influence][0]}, made to hold {mod_id}", 1, inputs[(influence, mod_id)].upper, MADE_INPUT_SOURCE) for influence, mod_id in sides
        )
        upper = sum(d.upper for d in made_ones)
        out.append(dataclasses.replace(p, cost=p.cost + upper, parts=(*p.parts, *parts)))
        donors.append(
            Donor(
                action, sum(d.lower for d in made_ones), upper, all(d.exact for d in made_ones), next((d.stopped for d in made_ones if d.stopped), None),
                sum(d.states for d in made_ones), sum(d.seconds for d in made_ones), ", ".join(d.mod for d in made_ones),
            )
        )
    return tuple(out), tuple(donors)


def made_input_limits(donors: Sequence[Donor]) -> tuple[Limit, ...]:
    """What a plan that offers made inputs says (OR-13, OR-59): an input holding a wanted mod has no listed price; it is made from the bought
    Rare, whose price is a hand-set stand-in, by its own plan, which the steps do not draw."""
    if not donors:
        return ()
    return (
        Limit(
            CONSUMES,
            "An Awakener's Orb input made to hold a wanted mod",
            "no price list holds a Rare item of one influence with a chosen influenced mod, so the plan may make one: from the bought Rare of that "
            "influence (a hand-set price), by its own run of the plan's actions to the item whose influenced mod is that one alone; its cost is that "
            "run's average, and its steps are not drawn",
            "The costs count each made input at its own plan's average cost, from a hand-priced Rare.",
        ),
    )
