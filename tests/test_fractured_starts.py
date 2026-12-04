"""A start bought already holding a wanted mod, fractured: a priced start option, or a listed one with its break-even (ticket #354, #359).

"Done when" of the dispatcher's scope on #354, through the planner's entry (`plan_target`) on the toy boots of `vendor_starts_support`, planned
with the Chaos Orb alone, so every cost is worked by hand from the Chaos Orb's own chance (`Outcomes.chance_all`) and no search is read:

* the plain start is a bought Rare (2 Chaos) that comes with its mods drawn (a free check, counted at 0.1 Chaos), then Chaos Orbs at 1 Chaos
  until both mods are there: T = 2 + 0.1 + (1 - p) / p, p the chance a roll holds both;
* bought with the 30% Movement Speed fractured, only Chaos Orbs until the Life is there too: C = 1 / q, q the chance a roll keeps the fracture
  and adds the Life. A restart is never worth its price here (each roll starts over by itself), so the break-even T - C is exact.

1. A stated price under the break-even makes the bought start the plan, at its hand-worked cost:
   `test_a_stated_price_under_the_break_even_makes_the_bought_start_the_plan`.
2. Above it, the plain start stays: `test_a_stated_price_above_the_break_even_leaves_the_plain_start`.
3. No price: the plan is unchanged and the page names the start and its break-even: `test_with_no_price_the_plan_is_unchanged_and_the_page_says_the_break_even`.
4. A start that cannot hold the mod fractured offers no option: `test_a_mod_no_rare_of_the_base_rolls_offers_no_option` and
   `test_an_influenced_start_offers_no_fractured_option`.
"""

import dataclasses

import pytest
from vendor_starts_support import TOY, prices, toy_target

from crafting_system.actions.chaos import ChaosOrb
from crafting_system.cli import build_report, render_text
from crafting_system.cli._start_report import start_document
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_view import UNPRICED, Page, build_section, route_input
from crafting_system.items import ExplicitMod, Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._fractured_starts import STATED, fractured_mod_starts
from crafting_system.planner._start_options import StartContext
from crafting_system.planner._start_types import CANNOT_BE_FRACTURED, NOT_PRICED, SOURCE_FRACTURED_MOD
from crafting_system.prices import PriceEntry
from crafting_system.prices.provenance import HAND_SET, Provenance
from crafting_system.targets import buy_spec_of, start_price_key

SPEED, LIFE = "MovementVelocity5", "IncreasedLife1"
TARGET = f"""\
base: Toy Boots
item_level: 86
start_item:
  rarity: rare
  mods: []
start: bought
requirements:
  - family: MovementVelocity
    mod: {SPEED}
  - family: IncreasedLife
    mod: {LIFE}
"""
PLAIN_PRICE = 2.0
CHECK = 0.1  # the free check of the bought Rare's mods, counted at 0.1 Chaos (`Plan`'s free steps)
CHAOS_ONLY = PlanSettings(methods=("chaos-orb",))
SPEED_KEY = f"fractured:{SPEED}"
STATED_ON = Provenance(HAND_SET, "Test", "2026-10-30")  # OR-44: a number set by hand, marked so


def target():
    return toy_target(TARGET, methods=None)


def fractured_item():
    return target().start_item.changed(TOY, rarity=Rarity.RARE, mods=(ExplicitMod(SPEED, (30,), fractured=True),))


def fractured_key() -> str:
    return buy_spec_of(TOY, dataclasses.replace(target(), start_item=fractured_item())).name


def price_file(fractured: float | None = None):
    """The toy prices with the plain start at 2 Chaos and, when given, the fractured boots at a stated (hand-set) price."""
    base = prices()
    entries = dict(base.prices)
    entries[start_price_key(TOY, target())] = PriceEntry(PLAIN_PRICE, "fixture", None, None, STATED_ON)
    if fractured is not None:
        entries[fractured_key()] = PriceEntry(fractured, "hand-set", None, None, STATED_ON)
    return dataclasses.replace(base, prices=entries)


def hand():
    """(T, C, break-even) worked by hand from the Chaos Orb's chances (module text)."""
    p = float(ChaosOrb().outcomes(TOY, target().start_item).chance_all({SPEED, LIFE}))
    q = float(ChaosOrb().outcomes(TOY, fractured_item()).chance_all({SPEED, LIFE}))
    total = PLAIN_PRICE + CHECK + (1 - p) / p
    crafting = 1 / q
    return total, crafting, total - crafting


def row(plan, key):
    return next(each for each in plan.starts.considered if each.candidate.key == key)


def test_the_hand_count_is_what_the_plain_plan_costs_and_the_bought_start_is_far_cheaper_to_craft():
    total, crafting, even = hand()
    assert 1000 < total < 2000 and 5 < crafting < 7 and even == pytest.approx(total - crafting)  # the toy's numbers: about 1,636, 5.78, 1,630


def test_a_stated_price_under_the_break_even_makes_the_bought_start_the_plan():
    total, crafting, even = hand()
    price = even - 1.0

    plan = plan_target(TOY, target(), price_file(price), CHAOS_ONLY)

    chosen = plan.starts.chosen
    assert chosen.key == SPEED_KEY and chosen.source == SOURCE_FRACTURED_MOD and chosen.item == fractured_item()
    assert plan.start_price.chaos == price and plan.start_price.name == fractured_key()
    assert plan.mean_remaining + plan.finish_value == pytest.approx(crafting, rel=1e-9)
    assert plan.starts.total == pytest.approx(price + crafting, rel=1e-9) == pytest.approx(total - 1.0, rel=1e-9)
    assert row(plan, "plain").total == pytest.approx(total, rel=1e-9) and row(plan, "plain").outcome == "planned"
    assert chosen.price_mark.startswith(f"{STATED} (hand-set)")  # OR-44: a stated number is said to be one
    assert "fractured 30% increased Movement Speed" in chosen.label and plan.target.start_item.fractured_mods  # the buy spec is the fractured item's


def test_a_stated_price_above_the_break_even_leaves_the_plain_start():
    total, crafting, even = hand()

    plan = plan_target(TOY, target(), price_file(even + 1.0), CHAOS_ONLY)

    assert plan.starts.chosen.key == "plain" and plan.starts.total == pytest.approx(total, rel=1e-9)
    bought = row(plan, SPEED_KEY)
    assert bought.outcome == "planned" and bought.total == pytest.approx(total + 1.0, rel=1e-9)


def test_a_stated_price_above_the_plain_total_is_not_planned():
    total, _, _ = hand()

    plan = plan_target(TOY, target(), price_file(total + 1.0), CHAOS_ONLY)

    assert plan.starts.chosen.key == "plain" and row(plan, SPEED_KEY).outcome == "not planned"


def test_with_no_price_the_plan_is_unchanged_and_the_page_says_the_break_even():
    total, crafting, even = hand()

    plan = plan_target(TOY, target(), price_file(), CHAOS_ONLY)
    alone = plan_target(TOY, target(), price_file(), dataclasses.replace(CHAOS_ONLY, recipe_starts=False))

    assert plan.starts.chosen.key == "plain" and plan.start_price == alone.start_price
    assert plan.mean_remaining == pytest.approx(alone.mean_remaining, rel=1e-12) and plan.starts.total == pytest.approx(total, rel=1e-9)
    speed = row(plan, SPEED_KEY)
    assert speed.outcome == NOT_PRICED and speed.total is None and speed.candidate.price is None
    assert speed.mean_remaining == pytest.approx(crafting, rel=1e-9) and speed.break_even == pytest.approx(even, rel=1e-9)
    life = row(plan, f"fractured:{LIFE}")
    assert life.outcome == NOT_PRICED and 0 < life.break_even < speed.break_even  # the Life is the easier mod to roll, so it saves less

    words = f"cheaper than this plan if it costs under {even:,.2f} Chaos (crafting from it costs {crafting:,.2f} Chaos)"
    text = render_text(build_report(plan, TOY))
    assert f"not priced: bought: Toy Boots, item level 86-100, fractured 30% increased Movement Speed: {words}" in text
    page = render_page(Page("x", (build_section(route_input(plan), TOY),)))
    assert UNPRICED in page and "fractured 30% increased Movement Speed" in page and f"{even:,.2f}" in page
    options = {option["key"]: option for option in start_document(plan.starts)["options"]}
    assert options[SPEED_KEY]["outcome"] == NOT_PRICED and options[SPEED_KEY]["break_even_chaos"] == pytest.approx(even, rel=1e-9)


def test_a_mod_no_rare_of_the_base_rolls_offers_no_option():
    """An essence-only Life (no Rare of the base rolls it) is never bought fractured: no option, and the refusal says why."""
    mods = dict(TOY.mods)
    mods[LIFE] = dataclasses.replace(mods[LIFE], is_essence_only=True)
    data = dataclasses.replace(TOY, mods=mods)

    found = fractured_mod_starts(StartContext(data, toy_target(TARGET, data=data, methods=None), price_file()))

    assert [each.key for each in found.candidates] == [SPEED_KEY]
    (refusal,) = found.refused
    assert refusal.reason == CANNOT_BE_FRACTURED and "essence" in refusal.detail


def test_an_influenced_start_offers_no_fractured_option():
    influenced = toy_target(TARGET + "influence: [shaper]\n", methods=None)

    assert fractured_mod_starts(StartContext(TOY, influenced, price_file())).candidates == ()


def test_a_start_that_already_holds_a_fractured_mod_or_is_given_offers_none():
    holding = dataclasses.replace(target(), start_item=fractured_item())
    given = toy_target(TARGET.replace("start: bought\n", "start: given\n"), methods=None)

    for each in (holding, given):
        assert fractured_mod_starts(StartContext(TOY, each, price_file())).candidates == ()
