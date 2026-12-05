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


def plain_listings():
    """The plain listings of ADR-0064 (`listing_support`): a Magic and a Rare toy base bought unopened, each with its free draw and with the
    draw paid as the orb that makes a Normal base that rarity (#1522, `test_start_listing_paid.searched_at`)."""
    from listing_support import magic_toy, prices, rare_toy
    from listing_support import target as listing_target
    from test_start_listing_paid import searched_at

    from crafting_system.targets import start_price_key

    magic = magic_toy()
    aim = listing_target(magic, actions="alteration-orb, augmentation-orb")
    key = start_price_key(magic, aim)
    yield "magic free", magic, aim, prices(key)
    yield "magic paid", magic, aim, searched_at(prices(key), key, "normal")
    rare = rare_toy()
    aim = listing_target(rare, rarity="rare", actions="alchemy-orb, chaos-orb", wanted=("ToyP1", "ToyS1"))
    key = start_price_key(rare, aim)
    yield "rare free", rare, aim, prices(key)
    yield "rare paid", rare, aim, searched_at(prices(key), key, "normal")


@pytest.mark.parametrize("world", list(range(4)), ids=["magic free", "magic paid", "rare free", "rare paid"])
def test_the_plain_listings_floor_is_above_its_draw_and_never_above_the_exact_value(world):
    """Checker round 1: the rule holds for the plain listings of ADR-0064 too, free or paid draw; on the Rare toy (an erasing Chaos Orb) it is
    tight. Every offer that is no draw nor the restart is refused at the listing (infinite floor)."""
    from crafting_system.cli import make_plan

    _name, data, aim, file = list(plain_listings())[world]
    plan = make_plan(data, aim, file)
    floors = OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item)
    exact = plan.solution.values[plan.start]
    draw = position(floors, lambda action: getattr(action, "opens_listing", False))

    assert plan.start.flags.unopened
    assert floors.lower(draw, UNOPENED) < floors.at(UNOPENED) * (1 + 1e-12) <= exact * (1 + 1e-9)
    assert floors.at(UNOPENED) > floors.entries[draw].priced.cost  # before #2207 the listing's floor was the draw's price at most
    assert all(
        floors.lower(entry.index, UNOPENED) == float("inf")
        for entry in floors.entries
        if not getattr(entry.priced.offer.action, "opens_listing", False) and not isinstance(entry.priced.offer.action, BuyStartItem)
    )


def test_a_table_over_the_same_states_starts_from_the_last_one_and_gives_the_same_checked_figure():
    """WARM START of the missing mods' table (#2207): a second table over the same states starts from the first's converged h and is checked
    as any table is (h <= T h, no tolerance): the same figure at the listing, never above the exact value (the Rare listing toy of
    `test_missing_mods`, whose abstraction keeps the junk slots the table needs)."""
    from test_missing_mods import listing_plan

    from crafting_system.planner import _missing_mods

    _data, aim, _entries, plan = listing_plan("rare")
    _missing_mods._WARM.clear()
    cold_said, warm_said = [], []
    cold = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), say=cold_said.append)
    warm = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), say=warm_said.append)

    assert cold.off is None and warm.off is None
    assert "from the last table" not in cold_said[-1] and "from the last table" in warm_said[-1]
    assert warm.start == pytest.approx(cold.start, rel=1e-9) and warm.start <= plan.solution.values[plan.start] * (1 + 1e-9)


def test_a_warm_table_from_a_round_of_fewer_offers_is_never_off_where_a_cold_one_is_on():
    """Checker round 2: the h of a round without the Orb of Alteration lies above the fixed point of the round with it; its descent stops
    short and the check fails, so the table starts again from 0 (the magic amulet of `test_missing_mods`): on, and at most the exact value."""
    from test_missing_mods import imprinted, no_imprints
    from pattern_support import exact_values

    from crafting_system.planner import _missing_mods

    ab, first, offers = no_imprints()
    fewer = [offer for offer in offers if offer.label != "Orb of Alteration"]
    _missing_mods._WARM.clear()
    _missing_mods.missing_mods_table(OfferFloors(ab, first, fewer, imprinted.START))
    assert _missing_mods._WARM  # the round of fewer offers left its h
    table = _missing_mods.missing_mods_table(OfferFloors(ab, first, offers, imprinted.START))
    exact = exact_values(ab, first, imprinted.pattern_offers(None))

    assert table.off is None
    assert all(table.lower(state) <= value * (1 + 1e-9) for state, value in exact.items())
    _missing_mods._WARM.clear()
