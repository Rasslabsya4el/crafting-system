"""A catalyst quality on the target does not make a base sold by an item-level range unpriceable (#1301, OR-37: catalysts are in the beta).

Before #1301 a target that asked catalyst quality was bought at its exact item level (`targets.floor.level_groups` makes every level its own
group for it), so a belt of 86 read the key "Leather Belt, item level 86, ..." while the price files hold "... item level 86-100": no start
price, so no plan at all. The bought base holds no quality: the catalysts are the plan's own last step (`planner._quality_finish`). So the
base is searched and priced over the levels of its mod pool, as without the quality (`targets.start_buy.item_level_window`), and the catalysts
are counted at the dearest level of that window, since the search may find a base of any of them at its price (no wider item's price stands
for an exact one: the price is of the item the search finds, OR-7, OR-8; the start's mod is the tier the price was taken for, OR-3).

The hand-worked numbers, from the gain law of `catalyst.gain_formula_and_rounding` (`f = max(1, 30 e^(-ilvl / 30) - 0.3)`; one catalyst adds
`floor(f)` points with chance `1 - frac(f)`, one more with chance `frac(f)`):

* item level 95 and above: `30 e^(-95 / 30) - 0.3 = 0.964`, held at `f = 1`: one catalyst adds exactly 1%, so 16% takes 16 catalysts. That is
  the dearest level of the window 86-100 (the gain falls with the level).
* item level 86: `f = 30 e^(-86 / 30) - 0.3 = 1.4066`: the mean is `E(0)` of `E(q) = 1 + 0.5934 E(q + 1) + 0.4066 E(q + 2)`, `E(16) = 0`,
  `E(15) = 1`: 11.58 (`expected_catalysts(86, 16)`), what a given belt of 86 (OR-6: the item it is) takes.

With a Rare belt that already holds its one wanted mod, bought at 7 Chaos under the ranged key, and an Abrasive Catalyst at 1.5 Chaos, the plan
costs 7 + 16 x 1.5 = 31 Chaos.
"""

import datetime
import math

import pytest
from targets_support import DATA, parse
from test_cli_offers import with_currency_names

from crafting_system.actions import expected_catalysts
from crafting_system.planner import PlanError, PlanSettings, plan_target
from crafting_system.prices import PriceFile
from crafting_system.prices.price_file import PriceEntry
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import buy_spec_of, start_price_key

D = with_currency_names(DATA)
BELT_PRICE, CATALYST = 7.0, 1.5
RANGED = "Leather Belt, item level 86-100, +(42-45)% to Lightning Resistance"
EXACT = "Leather Belt, item level 86, +(42-45)% to Lightning Resistance"
BELT = """\
base: Leather Belt
item_level: 86
requirements:
  - family: LightningResistance
    min_tier: 2
quality:
  type: abrasive
  min_percent: 16
start_item:
  rarity: rare
  mods:
    - mod: LightningResist7
      values: [45]
"""
SETTINGS = PlanSettings(recipe_starts=False, solver="envelope")


def _prices(**chaos: float) -> PriceFile:
    entry = lambda value: PriceEntry(value, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", "2026-10-30", 1e9))  # noqa: E731
    named = {"Abrasive Catalyst": CATALYST, **chaos}
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, {name: entry(value) for name, value in named.items()})


def _belt(start: str):
    return parse(BELT, header=False, start=start, methods=("catalyst",))


def test_the_gain_law_by_hand():
    assert 30 * math.exp(-95 / 30) - 0.3 < 1  # held at f = 1 from item level 95 on
    assert expected_catalysts(95, 16) == 16 and expected_catalysts(100, 16) == 16
    two = 30 * math.exp(-86 / 30) - 0.3 - 1  # frac(f) at 86 = 0.4066: the chance of +2
    one = 1 - two
    assert two == pytest.approx(0.4066, abs=5e-5)
    walk = {16: 0.0, 17: 0.0, 15: 1.0}
    for q in range(14, -1, -1):
        walk[q] = 1 + one * walk[q + 1] + two * walk[q + 2]
    assert float(expected_catalysts(86, 16)) == pytest.approx(walk[0], rel=1e-6) and walk[0] == pytest.approx(11.58, abs=0.005)


def test_the_bought_base_is_searched_over_its_pool_window_with_or_without_the_quality():
    target = _belt("bought")
    spec = buy_spec_of(D, target)
    assert start_price_key(D, target) == spec.name == RANGED  # main before #1301: EXACT, which no price file holds
    assert (spec.item_level_min, spec.item_level_max) == (86, None)  # the search asks 86 or more


def test_a_quality_target_on_a_base_priced_by_a_level_range_has_a_plan_its_price_plus_the_catalysts():
    plan = plan_target(D, _belt("bought"), _prices(**{RANGED: BELT_PRICE}), SETTINGS)

    assert plan.start_price.name == RANGED and plan.start_price.chaos == BELT_PRICE
    assert plan.mean_remaining == 0.0  # the start belt holds the wanted mod
    finish = plan.quality_finish
    assert finish.catalyst.label == "Abrasive Catalyst" and finish.uses == 16 and finish.counted_at == 95
    assert plan.total_mean == pytest.approx(16 * CATALYST, rel=1e-12)
    assert plan.start_price.chaos + plan.total_mean == pytest.approx(31.0, rel=1e-12)  # 7 + 16 x 1.5


def test_the_exact_key_alone_is_not_read_for_the_ranged_item():
    # the price of an exact belt of 86 is no price of the item the search finds (86 or more): the run asks for the ranged one by its name.
    # (How an exact start with no market is priced is #483's question; nothing here reads one item's price for another.)
    with pytest.raises(PlanError, match=r"no price for the start item 'Leather Belt, item level 86-100, "):
        plan_target(D, _belt("bought"), _prices(**{EXACT: BELT_PRICE}), SETTINGS)


def test_a_given_belt_is_the_item_it_is_and_its_catalysts_are_counted_at_its_own_level():
    plan = plan_target(D, _belt("given"), _prices(), SETTINGS)

    assert plan.start_price.chaos == 0.0
    assert plan.quality_finish.counted_at is None
    assert plan.quality_finish.uses == expected_catalysts(86, 16)
    assert plan.total_mean == pytest.approx(float(expected_catalysts(86, 16)) * CATALYST, rel=1e-12)  # 11.58 x 1.5


def test_a_start_option_bought_at_another_level_is_counted_over_the_window_of_its_own_level():
    # a start option of the planner's own (a base row of item level 84 for a target of 86, `planner._starts`: the target keeps its level, the
    # start item has the option's) is searched from its own level, so its window is that of item level 84, never the target's 86-100. In the
    # fixture data a belt's pool is the same from 84 to 100, so the window is 84-100: the levels counted start at 84 (one item per gain law)
    # and take in 85, which the target's window leaves out; the dearest is still 95. Where the pool of 84 is one level (the real belt data),
    # the window is 84 alone and the catalysts are counted at 84.
    import dataclasses

    from crafting_system.planner._quality_finish import bought_levels, plan_quality_finish
    from crafting_system.targets.start_buy import item_level_window

    target = _belt("bought")
    option = dataclasses.replace(target, start_item=target.start_item.changed(D, item_level=84))
    assert item_level_window(D, dataclasses.replace(target, item_level=84)) == (84, 100)
    levels = [item.item_level for item in bought_levels(D, option)]
    assert levels[:3] == [84, 85, 86] and levels[-1] == 95
    finish = plan_quality_finish(D, option, _prices())
    assert finish.counted_at == 95 and finish.uses == 16
