"""A start bought already holding a wanted mod, fractured: a priced start option, or a listed one with its break-even (ticket #354, #359).

"Done when" of the dispatcher's scope on #354, through the planner's entry (`plan_target`) on the toy boots of `vendor_starts_support`, planned
with the Chaos Orb alone, so every cost is worked by hand from the Chaos Orb's own chance (`Outcomes.chance_all`) and no search is read:

* the plain start is a bought Rare (2 Chaos) that comes with its mods drawn (a free check, counted at 0.1 Chaos), then Chaos Orbs at 1 Chaos
  until both mods are there: T = 2 + 0.1 + (1 - p) / p, p the chance a roll holds both;
* bought with the 30% Movement Speed fractured, a Rare with other random mods (OR-43, #656): its other mods are drawn first (0.1 Chaos, the
  Chaos Orb's law on that item), and with chance q they already hold the Life; else Chaos Orbs until the Life is there too:
  C = 0.1 + (1 - q) / q, q the chance a roll keeps the fracture and adds the Life (1 / q before #656, the listing held the fractured mod
  alone). A restart is never worth its price here (each roll starts over by itself), so the break-even T - C is exact.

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
from crafting_system.planner._fractured_starts import OTHER_MODS_CLAIM, STATED, fractured_mod_starts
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
    crafting = CHECK + (1 - q) / q  # the draw of the listing's other mods (#656), then Chaos Orbs where it missed the Life
    return total, crafting, total - crafting


def row(plan, key):
    return next(each for each in plan.starts.considered if each.candidate.key == key)


def test_the_hand_count_is_what_the_plain_plan_costs_and_the_bought_start_is_far_cheaper_to_craft():
    total, crafting, even = hand()
    assert 1000 < total < 2000 and 4 < crafting < 6 and even == pytest.approx(total - crafting)  # the toy's numbers: about 1,636, 4.88, 1,631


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
    # OR-43: a bought fractured item is a Rare with random other mods, marked approximate: in its row's words and in the plan's approximate inputs
    assert "with other random mods; approximate" in chosen.label and OTHER_MODS_CLAIM in plan.starts.claims
    text = render_text(build_report(plan, TOY))
    assert "the plan draws them as a Chaos Orb would roll them on that item" in render_page(Page("x", (build_section(route_input(plan), TOY),)))
    assert "approximate" in text.split("chosen: ", 1)[1].split("\n", 1)[0]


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

    words = f"on average cheaper than this plan if it costs under {even:,.2f} Chaos (crafting from it costs {crafting:,.2f} Chaos)"
    text = render_text(build_report(plan, TOY))
    assert f"not priced: Toy Boots, item level 86-100, fractured 30% increased Movement Speed (a Rare, its fractured mod tier 2, with other random mods; approximate: the plan draws them as a Chaos Orb rolls them): {words}" in text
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


MAGIC_TARGET = f"""\
base: Toy Boots
item_level: 86
start_item:
  rarity: normal
  mods: []
start: bought
requirements:
  - family: MovementVelocity
    mod: {SPEED}
  - family: ChaosResistance
    mod: ChaosResist1
"""
MAGIC_ORBS = PlanSettings(methods=("transmutation-orb", "alteration-orb", "augmentation-orb"))


def test_a_break_even_no_method_of_the_run_can_work_out_says_why_in_a_players_words():
    """V01's case (#354): the run's methods are the orbs of a Magic item, and the bought fractured item is a Rare, so no plan from it exists;
    the row says that, and never the planner's refusal with an empty list of missing prices."""
    magic = toy_target(MAGIC_TARGET, methods=None)
    prices_of = dataclasses.replace(price_file(), prices={**price_file().prices, start_price_key(TOY, magic): PriceEntry(1.0, "fixture", None, None, STATED_ON)})

    plan = plan_target(TOY, magic, prices_of, MAGIC_ORBS)

    speed = row(plan, SPEED_KEY)
    assert speed.outcome == NOT_PRICED and speed.break_even is None and speed.mean_remaining is None
    assert speed.note == "its break-even was not worked out: none of the methods this run may use works on that item, so no plan from it exists here"
    text = render_text(build_report(plan, TOY))
    assert "missing: \n" not in text and "missing:" not in text.split("not priced:", 1)[1].split("\n", 1)[0]
    assert "none of the methods this run may use works on that item" in text


def test_the_planners_refusal_with_nothing_missing_names_no_empty_list():
    from crafting_system.planner._plan import NoPricedAction

    magic = toy_target(MAGIC_TARGET.replace("rarity: normal", "rarity: rare"), methods=None)
    with pytest.raises(NoPricedAction, match=r"no method this run may use works on the start item$") as refused:
        plan_target(TOY, magic, price_file(), dataclasses.replace(MAGIC_ORBS, recipe_starts=False))
    assert refused.value.missing == ()


def test_the_unpriced_starts_change_nothing_of_the_answer_but_their_own_rows():
    """The break-even searches run after the answer and take nothing from it: the plan, its cost, its limits and its proof words are those
    of the run with the source off; the text differs only by the start rows."""
    from crafting_system.planner import _starts, proof_words

    on = plan_target(TOY, target(), price_file(), CHAOS_ONLY)
    off_sources = tuple(source for source in _starts.SOURCES if source is not fractured_mod_starts)
    original = _starts.SOURCES
    try:
        _starts.SOURCES = off_sources
        _starts.plan_with_starts.__kwdefaults__["sources"] = off_sources
        off = plan_target(TOY, target(), price_file(), CHAOS_ONLY)
    finally:
        _starts.SOURCES = original
        _starts.plan_with_starts.__kwdefaults__["sources"] = original

    assert off.starts is not None and not [each for each in off.starts.considered if each.unpriced]  # the vendor recipe keeps a start block
    assert on.start_price == off.start_price and on.mean_remaining == off.mean_remaining and on.finish_value == off.finish_value
    assert on.risk.mean.value == off.risk.mean.value and on.limits == off.limits
    assert proof_words(on).sentence == proof_words(off).sentence
    lines_on, lines_off = ([line for line in render_text(build_report(plan, TOY)).splitlines() if not line.startswith("Run time:")] for plan in (on, off))
    extra = [line for line in lines_on if line not in lines_off]
    assert extra and all(line.startswith("  not priced: ") for line in extra) and all(line in lines_on for line in lines_off)


def test_when_the_craft_s_limit_has_nothing_left_the_rows_say_so_and_the_answer_is_untouched(monkeypatch):
    """A heavy craft whose search takes its whole limit: the break-evens get no time, each row says it was not worked out because the limit
    had ended, and the answer is the one of a run with time to spare."""
    from crafting_system.budget import Budget
    from crafting_system.planner import _entry

    roomy = plan_target(TOY, target(), price_file(), dataclasses.replace(CHAOS_ONLY, budget=Budget(aim_seconds=None, seconds=3600.0, memory_mb=None)))
    real = _entry.with_break_evens
    monkeypatch.setattr(_entry, "with_break_evens", lambda data, target_, prices_, plan, budget, **kw: real(data, target_, prices_, plan, dataclasses.replace(budget, seconds=0.0), **kw))
    spent = plan_target(TOY, target(), price_file(), dataclasses.replace(CHAOS_ONLY, budget=Budget(aim_seconds=None, seconds=3600.0, memory_mb=None)))

    assert spent.mean_remaining == roomy.mean_remaining and spent.limits == roomy.limits and spent.start_price == roomy.start_price
    rows = [each for each in spent.starts.considered if each.unpriced]
    assert rows and all(each.break_even is None and each.note == "its break-even was not worked out: the run's limit had ended when its turn came" for each in rows)
    assert all(each.break_even is not None for each in roomy.starts.considered if each.unpriced)


def test_a_proved_answer_at_the_first_limit_gives_its_break_evens_only_what_is_left_of_that_limit(monkeypatch):
    """Checker F1: with a second limit set and the answer proved at the first, the break-evens get what is left of the first limit, never of the
    second (a proved plan returns at once, OR-39, OR-40)."""
    from crafting_system.budget import Budget
    from crafting_system.planner import _entry

    seen = []
    real = _entry.with_break_evens
    monkeypatch.setattr(_entry, "with_break_evens", lambda data, target_, prices_, plan, budget, **kw: seen.append(budget) or real(data, target_, prices_, plan, budget, **kw))
    settings = dataclasses.replace(CHAOS_ONLY, budget=Budget(aim_seconds=None, seconds=600.0, memory_mb=None), second_limit_seconds=3600.0)

    plan = plan_target(TOY, target(), price_file(), settings)

    (budget,) = seen
    assert 590.0 < budget.seconds <= 600.0
    assert all(each.break_even is not None for each in plan.starts.considered if each.unpriced)


def fake_plans(monkeypatch, crafting_at):
    """`make_plan` in `_starts` made to answer a crafting cost that depends on the start price, as restarts at that price would make it."""
    from types import SimpleNamespace

    from crafting_system.planner import _starts

    monkeypatch.setattr(_starts, "make_plan", lambda data, target_, prices_, *, start_price_of, **kw: SimpleNamespace(mean_remaining=crafting_at(start_price_of.chaos), finish_value=0.0, search=None))


def candidate():
    (found,) = [each for each in fractured_mod_starts(StartContext(TOY, target(), price_file())).candidates if each.key == SPEED_KEY]
    return found


def test_a_start_dear_to_craft_at_the_plans_total_but_cheap_with_cheap_restarts_is_not_called_never_cheaper(monkeypatch):
    """Checker F2, by hand: the plan costs 100; from the start bought at 100 crafting costs 120 (its restarts buy it again at 100), at 0.01 it
    costs 40. It may beat the plan below 60, so the row never says "at any price": it says under 60 at most, not worked out."""
    from crafting_system.planner._starts import break_even

    fake_plans(monkeypatch, lambda price: 120.0 if price >= 100.0 else 40.0)
    found = break_even(TOY, target(), price_file(), candidate(), 100.0)

    assert found.break_even is None and found.mean_remaining == 40.0
    assert found.note.startswith("it can be cheaper than this plan only if it costs under 60.00 Chaos")


def test_a_start_dear_to_craft_at_any_price_is_never_cheaper(monkeypatch):
    """By hand: crafting from it costs 150 at any price, more than the plan's 100: no price makes it cheaper."""
    from crafting_system.cli._start_report import break_even_words
    from crafting_system.planner._starts import break_even

    fake_plans(monkeypatch, lambda price: 150.0)
    found = break_even(TOY, target(), price_file(), candidate(), 100.0)

    assert found.break_even == 0.0 and break_even_words(found).startswith("not cheaper than this plan at any price")


def test_a_start_whose_plan_at_the_total_still_saves_gives_that_break_even(monkeypatch):
    from crafting_system.planner._starts import break_even

    fake_plans(monkeypatch, lambda price: 30.0)
    assert break_even(TOY, target(), price_file(), candidate(), 100.0).break_even == 70.0
