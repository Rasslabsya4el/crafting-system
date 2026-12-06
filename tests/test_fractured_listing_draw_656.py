"""A bought fractured Rare is a Rare with random other mods (OR-43, #656): the plan opens it with a draw of them, not as the fractured mod alone.

The toy boots of `vendor_starts_support`, planned with the Chaos Orb alone (1 Chaos), so every figure is worked by hand from the Chaos Orb's own
chance (`Outcomes.chance_all`). The target asks 30% Movement Speed and Life; the start is bought holding the Speed fractured.

* Before #656 the listing was the fractured mod alone: only Chaos Orbs until a roll keeps the Speed and adds the Life, C = 1 / q.
* Now the listing's other mods are drawn first, by the Chaos Orb's law on that item (`DRAW_COST_SHARE` of the cheapest orb, 0.1 Chaos): with
  chance q they already hold the Life, else Chaos Orbs: C = 0.1 + (1 - q) / q, one Chaos less the draw's 0.1. A restart is never worth its price
  (each roll starts over by itself), so this is the plan's exact mean.

The draw carries the approximate claim of OR-43 (the market's spread of those mods is not read). A bought Rare that also lists a mod that is not
fractured names its mods, and is not drawn (ADR-0064).
"""

import dataclasses

import pytest
from vendor_starts_support import TOY, prices, toy_target

from crafting_system.actions import DRAW_LABEL, ChaosOrb, OpenListing, unopened_listing
from crafting_system.actions.listing import FRACTURED_LISTING_CLAIM
from crafting_system.cli._marking import approximate_inputs
from crafting_system.items import ExplicitMod, ItemError, Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.prices.provenance import HAND_SET, Provenance
from crafting_system.targets import start_price_key

SPEED, LIFE = "MovementVelocity5", "IncreasedLife1"
PRICE = 5.0
TARGET = f"""\
base: Toy Boots
item_level: 86
start_item:
  rarity: rare
  mods:
    - mod: {SPEED}
      values: [30]
      fractured: true
start: bought
requirements:
  - family: MovementVelocity
    mod: {SPEED}
  - family: IncreasedLife
    mod: {LIFE}
"""
CHAOS_ONLY = PlanSettings(methods=("chaos-orb",), recipe_starts=False)


def target():
    return toy_target(TARGET, methods=None)


def price_file():
    base = prices()
    entry = PriceEntry(PRICE, "hand-set", None, None, Provenance(HAND_SET, "Test", "2026-12-05"))
    return dataclasses.replace(base, prices={**base.prices, start_price_key(TOY, target()): entry})


def q() -> float:
    return float(ChaosOrb().outcomes(TOY, target().start_item).chance_all({SPEED, LIFE}))


def test_a_bought_rare_holding_only_fractured_mods_is_an_unopened_listing_that_keeps_them():
    listing = unopened_listing(TOY, target().start_item)

    assert listing is not None and listing.unopened and listing.rarity is Rarity.RARE
    assert [mod.mod_id for mod in listing.mods] == [SPEED] and listing.mods[0].fractured


def test_a_bought_rare_that_also_lists_a_mod_not_fractured_names_its_mods_and_is_not_drawn():
    start = target().start_item.changed(TOY, mods=(*target().start_item.mods, ExplicitMod(LIFE, (10,))))

    assert unopened_listing(TOY, start) is None
    with pytest.raises(ItemError):
        start.changed(TOY, unopened=True)


def test_the_draw_is_the_chaos_orbs_law_on_the_listing_and_keeps_the_fractured_mod():
    listing = unopened_listing(TOY, target().start_item)
    opened = listing.changed(TOY, unopened=False)

    drawn = OpenListing(Rarity.RARE, keeps_fractured=True).outcomes(TOY, listing)

    assert drawn.chance_all({SPEED, LIFE}) == ChaosOrb().outcomes(TOY, opened).chance_all({SPEED, LIFE})
    assert [mod.mod_id for mod in drawn.retained.mods] == [SPEED] and drawn.retained.rarity is Rarity.RARE  # the fractured mod is kept
    assert FRACTURED_LISTING_CLAIM in OpenListing(Rarity.RARE, keeps_fractured=True).claims(TOY)
    assert FRACTURED_LISTING_CLAIM not in OpenListing(Rarity.RARE).claims(TOY)


def test_the_plan_opens_the_fractured_listing_with_its_draw_and_costs_what_the_hand_count_says():
    chance = q()
    before, after = 1 / chance, 0.1 + (1 - chance) / chance

    plan = plan_target(TOY, target(), price_file(), CHAOS_ONLY)

    assert plan.start.flags.unopened and plan.simulated_start.mods[0].fractured
    assert DRAW_LABEL in {offer.label for offer in plan.offers}
    assert plan.mean_remaining + plan.finish_value == pytest.approx(after, rel=1e-9)
    assert before - after == pytest.approx(0.9, rel=1e-9)  # the listing that already holds the Life is now counted
    assert plan.start_price.chaos == PRICE
    assert FRACTURED_LISTING_CLAIM in {each.claim for each in approximate_inputs(plan, plan.policy, TOY)}  # OR-43: marked approximate


@pytest.mark.parametrize("rarity", ["normal", "nonunique", "magic"])
def test_a_price_stating_another_rarity_still_opens_the_fractured_listing_with_the_free_draw(rarity):
    """Checker F1: no orb makes a fractured item, so a start price whose stated rarity is not Rare charges no Alchemy or Scouring: the listing is
    the market's fractured Rare whatever the row says (OR-43), and the plan is the hand count's."""
    chance = q()
    base = price_file()
    key = start_price_key(TOY, target())
    stated = dataclasses.replace(base.prices[key], detail={"rarity": rarity})
    orbs = {name: PriceEntry(1.0, "fixture", None, None, None) for name in ("Orb of Alchemy", "Orb of Scouring")}
    plan = plan_target(TOY, target(), dataclasses.replace(base, prices={**base.prices, **orbs, key: stated}), CHAOS_ONLY)

    assert DRAW_LABEL in {offer.label for offer in plan.offers}
    assert plan.mean_remaining + plan.finish_value == pytest.approx(0.1 + (1 - chance) / chance, rel=1e-9)
