"""The floor of an unopened bought listing is its draw over the floors of what it draws, not the draw's price alone (#2207, OR-43).

Only a draw works at an unopened listing L, and its outcomes are opened items of a class the offers' floors know, so V*(L) >= c(draw) + E F(o)
(`planner/_offer_floor.py`, THE LISTING). Before #2207 the class UNOPENED had the floor 0 and the draw its price alone: where the missing mods'
table was off, a bound's model valued a bought fractured Rare at its draw's price (R10: 17.00 c, the start price, against a plan of 39.95 c), and
`_pattern_bound.offers_floor` gave 0 for every group, so the rounds could not be ordered by their floors (R10: main's figures 15.80, 10.22 and
4.09; the listing's all 0).

The world is the toy boots of `test_fractured_listing_draw_656` (Chaos Orb alone, 1 c): the bought fractured Speed, the Life wanted. U is the Life
leaf; the Chaos Orb is an erasing reroll that lands in E with the chance q, so rho = 1 / q (less SLACK). The draw (0.1 c) is the Chaos Orb's law on
the listing: with chance q it holds the Life (in E: floor 0), else it is outside E in the start's shape (floor rho). By hand,
F(L) = 0.1 + (1 - q) / q (less SLACK on the second term), which is the plan's exact mean: the floor is tight here.
"""

import pytest
from test_fractured_listing_draw_656 import CHAOS_ONLY, PRICE, price_file, q, target
from vendor_starts_support import TOY

from crafting_system.planner import plan_target
from crafting_system.planner._offer_floor import OUTSIDE, UNOPENED, OfferFloors
from crafting_system.planner._offer_kinds import SLACK
from crafting_system.planner._offers import BuyStartItem
from crafting_system.planner._pattern_bound import offers_floor

DRAW = 0.1  # DRAW_COST_SHARE of the Chaos Orb's 1 c (ADR-0064)


def planned():
    plan = plan_target(TOY, target(), price_file(), CHAOS_ONLY)
    floors = OfferFloors(plan.abstraction, plan.start, plan.offers, target().start_item)
    return plan, floors


def position(floors: OfferFloors, which) -> int:
    return next(entry.index for entry in floors.entries if which(entry.priced.offer.action))


def test_the_listings_floor_is_its_draw_over_the_floors_of_what_it_draws_by_hand():
    chance = q()
    plan, floors = planned()
    hand = DRAW + (1 - chance) / chance * (1 - SLACK)

    assert plan.start.flags.unopened and floors.klass(plan.start.flags, plan.start.fractured, plan.start.status, plan.start.imprints, plan.start.slots) == UNOPENED
    assert floors.rho == pytest.approx(1 / chance * (1 - SLACK), rel=1e-12)
    assert floors.at(UNOPENED) == pytest.approx(hand, rel=1e-12)  # before #2207: 0
    draw = position(floors, lambda action: getattr(action, "opens_listing", False))
    restart = position(floors, lambda action: isinstance(action, BuyStartItem))
    assert floors.lower(draw, UNOPENED) == pytest.approx(hand, rel=1e-12)  # before #2207: 0.1, the draw's price
    assert floors.lower(restart, UNOPENED) == pytest.approx(PRICE + hand, rel=1e-12)  # before #2207: the start price and the draw's price
    assert floors.at(OUTSIDE) == floors.rho  # the opened item's floor is unchanged


def test_the_listings_floor_stays_a_lower_bound_of_the_plans_exact_mean():
    plan, floors = planned()
    exact = plan.solution.values[plan.start]

    assert floors.at(UNOPENED) <= exact
    assert floors.at(UNOPENED) == pytest.approx(exact, rel=1e-6)  # tight on this toy: each roll starts over by itself


def test_the_rounds_order_a_listing_start_by_its_own_floor_not_by_zero():
    """`offers_floor` is what the rounds order the groups by once a plan is in hand (#1135): at a listing it was 0 for every group."""
    plan, floors = planned()

    figure = offers_floor(plan.abstraction, plan.start, plan.offers, target().start_item)

    assert figure == pytest.approx(floors.at(UNOPENED), rel=1e-12) and figure > DRAW
