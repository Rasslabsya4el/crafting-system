"""Starting over by wiping the item in hand where one Orb of Scouring gives the start back (OR-42, ticket #1594).

The restart costs the cheaper of buying the start item again and wiping the same item (`planner.WipeToStart`): an Orb of Scouring, and for a
start a vendor recipe made the recipe's goods again but the base. The wipe is offered only where the model's own Scouring takes the item to
exactly what the start was (the imprints apart), and the page titles it as a wipe, the restart as a buy. Each plan goes through the planner's
one entry (`plan_target`) on R12's fixture amulet, made a bought Normal start, and its mean is checked against a figure worked by hand from one
draw's chance `p`: the only method is an Orb of Alchemy, which takes a Normal item only, so the plan alchemises the start and, on a miss,
starts over: `V = (a + (1 - p) r) / p`, with `r` the price of starting over (the wipe `s` where it is offered, else the start price `P`).
"""

import dataclasses
import datetime

import pytest
from cli_support import R12
from targets_support import DATA

import crafting_system.cli  # noqa: F401 - names the presenter of plans (`planner.present_with`, issue #882)
from crafting_system.abstraction import Goal
from crafting_system.actions import AlchemyOrb
from crafting_system.items import Influence, Rarity
from crafting_system.planner import RESTART, WIPE, PlanSettings, WipeToStart, plan_target
from crafting_system.planner._offers import wipe_lands
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import StartKind, load_target

SCOURING, ALCHEMY = 0.05, 0.1  # Chaos
START = 10.0  # the start amulet's price, Chaos
DAY = "2026-10-30"


def prices(scouring: float | None = SCOURING) -> PriceFile:
    names = {"Orb of Alchemy": ALCHEMY, **({"Orb of Scouring": scouring} if scouring is not None else {})}
    entries = {name: PriceEntry(chaos, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", DAY, 1e9)) for name, chaos in names.items()}
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, entries)


def normal_start():
    r12 = load_target(R12, DATA)
    bare = r12.start_item.changed(DATA, rarity=Rarity.NORMAL, mods=())
    return dataclasses.replace(r12, start_item=bare, start=StartKind.BOUGHT)


def plan(target, start_price: float = START, scouring: float | None = SCOURING):
    return plan_target(DATA, target, prices(scouring), PlanSettings(recipe_starts=False, methods=("alchemy-orb",), start_price=start_price))


def chance(target) -> float:
    """The chance that one Orb of Alchemy on the Normal start finishes the target: exact, from the draw seen through the leaves each mod passes."""
    goal = Goal.from_target(target)

    def leaves_of(mod_id: str) -> frozenset[int]:
        return frozenset(index for index, leaf in enumerate(goal.leaves) if mod_id in leaf.mod_ids)

    every = frozenset(range(len(goal.leaves)))
    total = 0.0
    for share, part in AlchemyOrb().outcomes(DATA, target.start_item).components:
        kept = frozenset().union(*(leaves_of(entry.mod_id) for entry in part.retained.mods))
        for outcome, each in part.distribution(lambda mod: leaves_of(mod.id)).items():
            if kept.union(*(passed for passed, _ in outcome)) == every:
                total += float(share * each)
    return total


def test_a_bought_normal_start_is_wiped_by_one_scouring_where_that_costs_less_than_buying_another():
    target = normal_start()
    p = chance(target)
    assert 0 < p < 1

    wiped = plan(target)

    assert wiped.mean_remaining == pytest.approx((ALCHEMY + (1 - p) * SCOURING) / p, rel=1e-9)
    offers = {priced.label: priced for priced in wiped.offers}
    assert offers[WIPE].cost == pytest.approx(SCOURING) and offers[WIPE].parts[0][0] == "Orb of Scouring"
    assert offers[RESTART].cost == pytest.approx(START)  # the buy stays offered: it is the way back where the wipe is refused


def test_where_the_wipe_costs_no_less_than_the_start_the_restart_buys_it_again_and_no_wipe_is_offered():
    target = normal_start()
    p = chance(target)

    bought = plan(target, start_price=0.04)  # under the Scouring's 0.05

    assert bought.mean_remaining == pytest.approx((ALCHEMY + (1 - p) * 0.04) / p, rel=1e-9)
    assert WIPE not in {priced.label for priced in bought.offers}


def test_with_no_price_for_the_scouring_the_restart_buys_the_start_again():
    target = normal_start()
    p = chance(target)

    bought = plan(target, scouring=None)

    assert bought.mean_remaining == pytest.approx((ALCHEMY + (1 - p) * START) / p, rel=1e-9)
    assert WIPE not in {priced.label for priced in bought.offers}


def test_a_start_that_holds_a_mod_of_its_own_is_never_wiped_back():
    """R12's own start, a Rare amulet with a fractured suffix: one Scouring leaves it Magic, not the bought Rare, so starting over buys it."""
    r12 = dataclasses.replace(load_target(R12, DATA), start=StartKind.BOUGHT)

    found = plan_target(DATA, r12, prices(), PlanSettings(recipe_starts=False, methods=("chaos-orb",), start_price=START))

    assert WIPE not in {priced.label for priced in found.offers}


def test_the_wipe_lands_on_the_start_only_where_one_scouring_gives_the_start_back():
    """The law the wipe keeps, read by the model's own Scouring at a state, never per craft: a Rare item with mods comes back to the start; a
    corrupted one (the orb takes none), one with a fractured mod (the Scouring keeps it) and one with an influence the start lacks (the Scouring
    keeps it) do not; the start itself is not wiped."""
    target = normal_start()
    wiped = plan(target)
    ab, start = wiped.abstraction, wiped.start
    wipe = next(priced.offer.action for priced in wiped.offers if priced.label == WIPE)
    assert isinstance(wipe, WipeToStart) and not wipe.remakes
    rare = AlchemyOrb().outcomes(DATA, target.start_item).sample(__import__("random").Random(3))
    assert rare.rarity is Rarity.RARE and rare.mods

    assert wipe_lands(ab, ab.compress(rare), start, wipe) == start
    assert wipe_lands(ab, start, start, wipe) is None
    assert wipe_lands(ab, ab.compress(rare.changed(DATA, corrupted=True)), start, wipe) is None
    fractured = load_target(R12, DATA).start_item  # the same amulet, Rare with a fractured Lightning Resistance
    assert any(entry.fractured for entry in fractured.mods)
    assert wipe_lands(ab, ab.compress(fractured), start, wipe) is None
    assert wipe_lands(ab, ab.compress(rare.changed(DATA, influences=frozenset({Influence.SHAPER}))), start, wipe) is None


def test_a_wiped_item_keeps_its_imprint_as_the_game_does_and_a_recipe_start_is_a_new_item_that_holds_none():
    """An Orb of Scouring changes the item and the item keeps its imprints (`actions/imprint.py`), so the wipe of a bought start lands on the
    start holding the imprint the wiped item held; a vendor recipe makes a new item, which no imprint of the old one serves
    (`imprint.not_for_derived_items`), so the wipe of a recipe start lands on the start itself."""
    import random

    target = normal_start()
    beasts = {"Craicic Croaker": 1.0}
    entries = dict(prices().prices)
    entries.update({name: PriceEntry(chaos, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", DAY, 1e9)) for name, chaos in beasts.items()})
    priced = dataclasses.replace(prices(), prices=entries)
    found = plan_target(DATA, target, priced, PlanSettings(recipe_starts=False, methods=("alchemy-orb", "imprint"), start_price=START))
    ab, start = found.abstraction, found.start
    assert ab.tracks_imprints
    wipe = next(p.offer.action for p in found.offers if p.label == WIPE)
    rare = AlchemyOrb().outcomes(DATA, target.start_item).sample(random.Random(3))
    held = rare.changed(DATA, imprints=(rare,))

    landed = wipe_lands(ab, ab.compress(held), start, wipe)

    assert landed is not None and landed != start and dataclasses.replace(landed, imprints=()) == start and landed.imprints
    remade = dataclasses.replace(wipe, remakes=True)
    assert wipe_lands(ab, ab.compress(held), start, remade) == start


def test_a_wipe_with_no_price_for_its_scouring_is_said_to_be_left_out():
    bought = plan(normal_start(), scouring=None)

    assert any(WIPE in limit.labels and "Orb of Scouring" in limit.names for limit in bought.limits)
