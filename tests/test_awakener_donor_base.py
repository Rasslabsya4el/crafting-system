"""An Awakener's Orb's second item is bought as a Normal base of its influence, and the plan pays the price file's price for it (#1002).

Before #1002 the donor's first base was free and each base bought again cost a stand-in of a tenth of the cheapest paid action, whatever the
price file said: a plan with an Awakener's Orb was priced too low. On the ring pool of `test_abstraction_awakener`, through the planner's entry
(`make_plan`), a Crusader ring that already holds its Crusader prefix and wants the Shaper suffix only an Awakener's Orb's donor brings: one
orb, kept pair (the Crusader prefix, the donor's Shaper suffix), meets the target at once, so the plan uses the orb exactly once.

* With the Shaper ring's base row priced at B, the plan's mean is the orb (3) + B + the donor's run from the bought base, and the donor's
  run never buys the base again at these prices (the run from a rare Shaper ring rerolls it by Chaos Orbs, at most a few Chaos, while a
  new base costs B and more): two prices B differ in the plan's mean by exactly their difference, and the orb's cost shows the base as a part.
* With no price for that base the stand-in stays, the first base included, and the plan says so (OR-13).
* The base row is read by the rules of a bought base start: a poe.ninja row on fewer than 5 recorded observations is not a row (ADR-0061),
  and a level above 86 reads the row of 86 (`_bought_starts.TOP_ROW_LEVEL`).
"""

import dataclasses
import datetime

import pytest
from test_abstraction_awakener import CRUS_P1, DATA, LEVEL, RING
from test_awakener_search import ORB, PLANNER_PRICES, RESTART_PRICE

from crafting_system.items import Influence
from crafting_system.planner._awakener import DONOR_PART
from crafting_system.planner._offers import second_base_names, second_base_price
from crafting_system.prices.price_file import PriceEntry, PriceFile, Provenance
from crafting_system.prices.provenance import OBSERVATIONS

TOLERANCE = 1e-9
METHODS = ("awakeners-orb", "chaos-orb", "transmutation-orb", "regal-orb")
STAND_IN = "A second item's base is a stand-in price"


def _base_name(level: int = LEVEL) -> str:
    return f"{DATA.base_items[RING].name} (ilvl {level}, Shaper)"


def _entry(chaos: float, observations: float | None = None) -> PriceEntry:
    return PriceEntry(chaos, "poe.ninja", None, None, Provenance("ninja-exchange", "Test", "2026-11-16", observations, OBSERVATIONS if observations else "units"))


def _prices(base: float | None, observations: float | None = None) -> PriceFile:
    entries = {name: _entry(cost) for name, (_, cost) in PLANNER_PRICES.items()}
    if base is not None:
        entries[_base_name()] = _entry(base, observations)
    return PriceFile("Test", datetime.datetime(2026, 11, 16, tzinfo=datetime.UTC), 300.0, entries)


def _data():
    from influence_support import INFLUENCE_DATA

    return dataclasses.replace(DATA, mods={**DATA.mods, **{k: m for k, m in INFLUENCE_DATA.mods.items() if m.domain == "crafted"}})


def _target(data):
    from crafting_system.targets import parse_target

    values = [min(stat.min, stat.max) for stat in data.mods[CRUS_P1].stats]
    text = (
        f"base: {RING}\nitem_level: {LEVEL}\ninfluence: [crusader]\n"
        "requirements:\n- family: ContractRingCrusP\n  min_tier: any\n- family: ContractRingShapS\n  mod: ContractRingShapS1\n"
        f"start_item:\n  rarity: rare\n  mods:\n    - mod: {CRUS_P1}\n      values: {values}\nstart: bought\n"
    )
    return dataclasses.replace(parse_target(text, data, source="<ring>"), actions=METHODS)


def _plan(base: float | None, observations: float | None = None):
    from crafting_system.cli import make_plan

    data = _data()
    return make_plan(data, _target(data), _prices(base, observations), start_price=RESTART_PRICE, with_risk=False)


def _orb(plan):
    (orb,) = [p for p in plan.offers if p.offer.action == ORB]
    return orb


def test_the_donors_base_is_paid_at_its_price_and_moves_the_plan_by_exactly_that_price():
    cheap, dear = _plan(50.0), _plan(80.0)
    for plan, base in ((cheap, 50.0), (dear, 80.0)):
        assert plan.packed.info["envelope"].exact
        orb = _orb(plan)
        assert [part[:3] for part in orb.parts[-2:-1]] == [(_base_name(), 1, base)]  # the base, a part of the orb's cost beside the donor's run
        assert orb.parts[-1][0] == DONOR_PART
        assert orb.cost == pytest.approx(sum(part[2] for part in orb.parts), rel=TOLERANCE)
        assert STAND_IN not in {limit.what for limit in plan.limits}
    # the orb is used once and the donor's run never buys the base again: the mean moves by the base's price, 30 Chaos, and nothing else
    assert dear.solution.values[dear.start] - cheap.solution.values[cheap.start] == pytest.approx(30.0, rel=TOLERANCE)
    run = _orb(cheap).parts[-1][2]
    assert _orb(dear).parts[-1][2] == pytest.approx(run, rel=TOLERANCE)
    assert cheap.solution.values[cheap.start] == pytest.approx(3.0 + 50.0 + run, rel=TOLERANCE)  # the orb, its donor's base, the donor's run


def test_a_base_with_no_price_keeps_the_stand_in_the_first_one_included_and_the_plan_says_so():
    plan = _plan(None)
    orb = _orb(plan)
    assert orb.second_base is not None and orb.second_base.name == _base_name() and orb.second_base.chaos is None
    assert orb.parts[-1][0] == DONOR_PART and _base_name() not in {part[0] for part in orb.parts}  # no price named: the stand-in is in the run
    (limit,) = [limit for limit in plan.limits if limit.what == STAND_IN]
    assert _base_name() in limit.why and "the first included" in limit.why
    priced = _plan(50.0)
    assert plan.solution.values[plan.start] < priced.solution.values[priced.start]  # the stand-in, 0.05 Chaos a base, is below the price


def test_a_thin_poe_ninja_row_is_not_a_price_of_the_base():
    """ADR-0061, as for a bought base start (`_bought_starts._without_thin_row`): a row on 4 observations is not a row, on 5 it is."""
    thin = second_base_price(_prices(50.0, observations=4), (_base_name(),), "ninja")
    assert thin.chaos is None
    kept = second_base_price(_prices(50.0, observations=5), (_base_name(),), "ninja")
    assert kept.chaos == 50.0 and kept.name == _base_name()


def test_the_bases_names_are_the_receivers_base_at_its_level_and_above_86_the_row_of_86():
    from crafting_system.actions import AwakenersOrb, ChaosOrb

    assert second_base_names(DATA, ORB) == (_base_name(),)
    high = AwakenersOrb(RING, 90, Influence.SHAPER, ORB.donor_mod)
    assert second_base_names(DATA, high) == (_base_name(90), _base_name(86))
    assert second_base_names(DATA, ChaosOrb()) == ()
    assert second_base_price(_prices(50.0), (_base_name(90), _base_name()), "ninja").name == _base_name()



def test_a_thin_markets_mark_on_the_base_goes_with_its_part():
    """OR-8: a base priced from a thin trade market keeps its mark beside its part of the orb's cost (`fold`)."""
    from crafting_system.planner._awakener import Donor, fold
    from crafting_system.planner._offers import SecondBase

    from test_awakener_search import priced

    base = SecondBase(_base_name(), 50.0, "trade", "thin market: 2 listings")
    donor = Donor(ORB, 60.0, 60.0, True, None, 3, 0.0, "", 50.0, base)
    (orb,) = [p for p in fold(priced(), [donor]) if p.offer.action == ORB]
    assert (_base_name(), "thin market: 2 listings") in orb.marks
    assert [part[:3] for part in orb.parts[-2:]] == [(_base_name(), 1, 50.0), (DONOR_PART, 1, 10.0)]
