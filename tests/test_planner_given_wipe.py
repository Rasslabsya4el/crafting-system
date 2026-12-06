"""A given Normal start with no mod starts over by one Orb of Scouring on the same item (OR-6, OR-42, ticket #1691).

A given start item (OR-6) is never bought again, so before #1691 a plan from it had no way back to the start at all. Where it is a Normal item
with no mod, one Orb of Scouring gives it back: that wipe is its restart (`planner.WipeToStart`, label `restart`), priced at the Orb of
Scouring and legal only where the model's own Scouring takes the item exactly back to the start. Each plan goes through the planner's one entry
(`plan_target`) on R12's fixture amulet made a given Normal start, and its mean is checked against a figure worked by hand from one draw's
chance `p`: the only method is an Orb of Alchemy, which takes a Normal item only, so the plan alchemises the start and, on a miss, wipes it:
`V = (a + (1 - p) s) / p`, with `a` the Alchemy's price and `s` the Scouring's.
"""

import dataclasses
import datetime
import random

import pytest
from cli_support import R12
from targets_support import DATA

import crafting_system.cli  # noqa: F401 - names the presenter of plans (`planner.present_with`, issue #882)
from crafting_system.abstraction import Goal
from crafting_system.actions import AlchemyOrb
from crafting_system.items import Influence, Rarity
from crafting_system.planner import RESTART, PlanError, PlanSettings, WipeToStart, plan_target
from crafting_system.planner._offers import restarts_at
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import StartKind, load_target

SCOURING, ALCHEMY = 0.05, 0.1  # Chaos
DAY = "2026-10-30"


def prices(scouring: float | None = SCOURING) -> PriceFile:
    names = {"Orb of Alchemy": ALCHEMY, **({"Orb of Scouring": scouring} if scouring is not None else {})}
    entries = {name: PriceEntry(chaos, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", DAY, 1e9)) for name, chaos in names.items()}
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, entries)


def given_normal_start():
    r12 = load_target(R12, DATA)
    bare = r12.start_item.changed(DATA, rarity=Rarity.NORMAL, mods=())
    return dataclasses.replace(r12, start_item=bare, start=StartKind.GIVEN)


def plan(target, scouring: float | None = SCOURING, **settings):
    return plan_target(DATA, target, prices(scouring), PlanSettings(recipe_starts=False, methods=("alchemy-orb",), **settings))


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


def test_a_given_normal_start_is_wiped_by_one_scouring_and_never_bought_again():
    target = given_normal_start()
    p = chance(target)
    assert 0 < p < 1

    found = plan(target)

    assert found.start_price.given and found.start_price.chaos == 0
    assert found.mean_remaining == pytest.approx((ALCHEMY + (1 - p) * SCOURING) / p, rel=1e-9)
    (restart,) = [priced for priced in found.offers if priced.label == RESTART]
    assert isinstance(restart.offer.action, WipeToStart)  # never the re-buy
    assert restart.cost == pytest.approx(SCOURING) and restart.parts == (("Orb of Scouring", 1, SCOURING, "poe.ninja"),)
    assert dict(restart.offer.resources) == {"Orb of Scouring": 1}


def test_the_wipe_is_priced_at_the_scouring_whatever_it_costs():
    target = given_normal_start()
    p = chance(target)

    found = plan(target, scouring=0.4)

    assert found.mean_remaining == pytest.approx((ALCHEMY + (1 - p) * 0.4) / p, rel=1e-9)


def test_with_no_price_for_the_scouring_there_is_no_restart_and_the_plan_says_why():
    target = given_normal_start()

    with pytest.raises(PlanError, match="no policy"):  # one Alchemy and no way back: no plan reaches the target for sure
        plan(target, scouring=None)
    rerolled = plan_target(DATA, target, prices(None), PlanSettings(recipe_starts=False, methods=("alchemy-orb", "chaos-orb")))

    assert RESTART not in {priced.label for priced in rerolled.offers}
    assert any(RESTART in limit.labels and "Orb of Scouring" in limit.what + limit.why + " ".join(limit.names) for limit in rerolled.limits)


def test_a_bought_start_keeps_its_re_buy_and_gets_no_wipe():
    target = dataclasses.replace(given_normal_start(), start=StartKind.BOUGHT)

    found = plan(target, start_price=10.0)

    (restart,) = [priced for priced in found.offers if priced.label == RESTART]
    assert not isinstance(restart.offer.action, WipeToStart) and restart.cost == pytest.approx(10.0)


def test_a_given_start_that_holds_a_mod_has_no_restart():
    """R12's own start, a Rare amulet with a fractured suffix: one Scouring leaves it Magic, not the start, so it is never wiped back."""
    r12 = dataclasses.replace(load_target(R12, DATA), start=StartKind.GIVEN)

    found = plan_target(DATA, r12, prices(), PlanSettings(recipe_starts=False, methods=("chaos-orb",)))

    assert RESTART not in {priced.label for priced in found.offers}


def test_the_wipe_is_legal_only_where_one_scouring_gives_the_start_back():
    """The law the wipe keeps, read by the model's own Scouring at a state, never per craft: a Rare item with mods comes back to the start; a
    corrupted one (the orb takes none), one with a fractured mod (the Scouring keeps it) and one with an influence the start lacks (the Scouring
    keeps it) do not; the start itself is not wiped."""
    target = given_normal_start()
    found = plan(target)
    ab, start = found.abstraction, found.start
    wipe = next(priced.offer.action for priced in found.offers if priced.label == RESTART)
    rare = AlchemyOrb().outcomes(DATA, target.start_item).sample(random.Random(3))
    assert rare.rarity is Rarity.RARE and rare.mods

    assert restarts_at(ab, wipe, ab.compress(rare), start)
    assert not restarts_at(ab, wipe, start, start)
    assert not restarts_at(ab, wipe, ab.compress(rare.changed(DATA, corrupted=True)), start)
    fractured = load_target(R12, DATA).start_item  # the same amulet, Rare with a fractured Lightning Resistance
    assert any(entry.fractured for entry in fractured.mods)
    assert not restarts_at(ab, wipe, ab.compress(fractured), start)
    assert not restarts_at(ab, wipe, ab.compress(rare.changed(DATA, influences=frozenset({Influence.SHAPER}))), start)


def test_the_page_says_the_wipe_as_a_start_over_on_the_same_item_at_the_scouring_s_price():
    import html
    import re

    from crafting_system.cli import build_report
    from crafting_system.cli._route_view import route_page

    found = plan(given_normal_start())
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", route_page(build_report(found, DATA), DATA))))

    assert "Start over on the same item: Orb of Scouring, back to the start item" in text
    assert "1 × Orb of Scouring 0.05 c" in text
    assert "bought again" not in text and "give the item up" not in text and "a new one is" not in text


def test_where_the_wipe_is_illegal_the_search_leaves_its_tips_dead_ends_and_never_uses_it(monkeypatch):
    """The search's upper side with a restart legal at some states only: with Alchemy and Chaos the plan needs no restart, so a wipe made
    illegal everywhere gives exactly the plan with no restart at all (an unpriced Scouring), one illegal at half the states a mean between that
    and the plan with the wipe everywhere it is legal."""
    from crafting_system.planner import _envelope_plan, _plan, _prune

    methods = PlanSettings(recipe_starts=False, methods=("alchemy-orb", "chaos-orb"))
    target = given_normal_start()
    free = plan_target(DATA, target, prices(), methods).mean_remaining
    none = plan_target(DATA, target, prices(None), methods).mean_remaining
    assert free < none

    def patched(keep):
        def at(abstraction, action, state, start):
            return restarts_at(abstraction, action, state, start) and (not isinstance(action, WipeToStart) or keep(state))

        for module in (_envelope_plan, _plan, _prune):
            monkeypatch.setattr(module, "restarts_at", at)

    patched(lambda state: False)
    assert plan_target(DATA, target, prices(), methods).mean_remaining == pytest.approx(none, rel=1e-9)
    patched(lambda state: hash(state) % 2 == 0)
    half = plan_target(DATA, target, prices(), methods).mean_remaining
    assert free * (1 - 1e-9) <= half <= none * (1 + 1e-9)


def test_the_short_recipe_of_a_given_normal_start_wipes_the_same_item_at_the_scouring_s_price():
    """The short recipe (#1816) on the plan of a given Normal start (#2176): its start over is the plan's restart, one Orb of Scouring on the
    item in hand, priced at the orb, said as that wipe and never as a new start item; and the recipe's world reads the real wipe's law
    (`offer_action` through `PlanWorld.restarts_at`): legal on a Rare the Alchemy made, not on a corrupted one nor on the start itself."""
    from crafting_system.cli._recipe_text import recipe_text
    from crafting_system.planner import RECIPE_START_OVER, DraftStep, RecipeDraft, short_recipe
    from crafting_system.planner._recipe_plan import plan_world

    target = given_normal_start()
    p = chance(target)
    found = plan(target)
    alchemy = next(priced.label for priced in found.offers if priced.label != RESTART)
    recipe = short_recipe(found, RecipeDraft((DraftStep(0, alchemy, (), RECIPE_START_OVER),), 0))

    assert recipe.mean == pytest.approx((ALCHEMY + (1 - p) * SCOURING) / p, rel=1e-9)  # the given start costs 0
    assert recipe.restart_wipe == ("Orb of Scouring",) and recipe.restart_price == pytest.approx(SCOURING)
    text = recipe_text(recipe)
    assert "start over: Orb of Scouring on this item (0.050 c), back to the start item" in text
    assert "new start item" not in text

    world = plan_world(found)
    rare = AlchemyOrb().outcomes(DATA, target.start_item).sample(random.Random(3))
    ab = found.abstraction
    assert world.restarts_at(ab.compress(rare))
    assert not world.restarts_at(ab.compress(rare.changed(DATA, corrupted=True)))
    assert not world.restarts_at(found.start)


def test_a_bought_start_s_recipe_still_buys_a_new_start_item():
    from crafting_system.cli._recipe_text import recipe_text
    from crafting_system.planner import RECIPE_START_OVER, DraftStep, RecipeDraft, short_recipe

    found = plan(dataclasses.replace(given_normal_start(), start=StartKind.BOUGHT), start_price=10.0)
    alchemy = next(priced.label for priced in found.offers if priced.label != RESTART)
    recipe = short_recipe(found, RecipeDraft((DraftStep(0, alchemy, (), RECIPE_START_OVER),), 0))

    assert recipe.restart_wipe == () and recipe.restart_price == pytest.approx(10.0)
    assert "start over with a new start item" in recipe_text(recipe)
