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


def fractured_listing():
    """(target, plan) of a bought fractured Rare whose abstraction keeps the junk slots the missing mods' table needs: the Rare toy boots of
    `listing_support` holding ToyP1 fractured, ToyS3 wanted, Chaos (1 c) and Exalted Orbs (3 c)."""
    from listing_support import prices, rare_toy
    from listing_support import target as listing_target

    from crafting_system.cli import make_plan
    from crafting_system.targets import start_price_key

    data = rare_toy()
    mods = "  mods:\n    - mod: ToyP1\n      values: [3]\n      fractured: true\n"
    aim = listing_target(data, rarity="rare", mods=mods, actions="chaos-orb, exalted-orb", wanted=("ToyP1", "ToyS3"))
    entries = prices(start_price_key(data, aim))
    entries.prices["Chaos Orb"] = type(entries.prices["Orb of Alteration"])(1.0, "fixture")
    entries.prices["Exalted Orb"] = type(entries.prices["Orb of Alteration"])(3.0, "fixture")
    return aim, make_plan(data, aim, entries, solver="object")


@pytest.mark.parametrize("world", list(range(4)), ids=["magic free", "magic paid", "rare free", "rare paid"])
def test_a_plain_listing_keeps_the_floors_and_the_round_order_of_main(world):
    """Dispatcher, 5 Dec: a plain listing (no fractured mod, ADR-0064) keeps main's path to the byte: the class of the listing has the floor 0,
    its draw its price and its restart its own, and the rounds are not ordered by floors (`offers_floor` 0): ordering a plain listing's groups by
    floor was measured worse (R08). Each assertion fails if one piece of #2207 reaches it."""
    from crafting_system.cli import make_plan

    _name, data, aim, file = list(plain_listings())[world]
    plan = make_plan(data, aim, file)
    floors = OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item)
    draw = position(floors, lambda action: getattr(action, "opens_listing", False))
    restart = position(floors, lambda action: isinstance(action, BuyStartItem))

    assert plan.start.flags.unopened and not plan.start.fractured
    assert floors.at(UNOPENED) == 0.0 and floors.draws == {} and floors.listing == 0.0
    assert floors.lower(draw, UNOPENED) == floors.entries[draw].cost
    assert floors.lower(restart, UNOPENED) == floors.entries[restart].cost
    assert offers_floor(plan.abstraction, plan.start, plan.offers, aim.start_item) == 0.0


# what main (19120727) gives for the rounds of the plain listing below, one group per kind of offer, the growth off: (kinds, offers, status,
# lower, upper) of each round, in their order. With the listing's floor on a plain listing (0ff838ca) the floors pass orders the groups by a
# figure (0.72, 0.69 c) where main has 0 for both, and the Scouring's round of 4 offers is not run: red.
MAIN_ROUNDS = [
    (("alteration-orb",), 1, "no plan", None, None),
    (("augmentation-orb",), 2, "no plan", None, None),
    (("regal-orb",), 3, "closed", 45.54874213826341, 45.54874213836477),
    (("scouring-orb",), 4, "closed", 45.54874213826341, 45.54874213836477),
    (("transmutation-orb",), 4, "closed", 45.4364779871531, 45.43647798742138),
    (("scouring-orb",), 5, "closed", 20.79222222216571, 20.79222222222222),
]


def test_through_the_entry_a_plain_listings_rounds_are_mains_in_order_and_figures(monkeypatch):
    """The plain magic listing of `test_growth_reset_closure` (bought unopened, Alteration, Augmentation, Regal, Transmutation, Scouring),
    its offers in one group per kind and searched in rounds: the same rounds in the same order with the same figures as main, and every
    floors figure the rounds order its groups by is 0, as on main (a fractured start option's own rounds may read its listing's floor)."""
    from test_growth_reset_closure import _three

    from crafting_system.planner import _growth, _pattern_bound, _rounds
    from crafting_system.planner import _plan as planner_plan

    def by_kind(data, goal, aim, grouped, route):
        kinds = list(dict.fromkeys(offer.kind for offer in grouped))
        return tuple(_rounds.Group(tuple(n for n, offer in enumerate(grouped) if offer.kind == kind), (kind,), frozenset()) for kind in kinds)

    figures = []

    def told(abstraction, start, priced, *rest, **named):
        figure = offers_floor(abstraction, start, priced, *rest, **named)
        if not start.fractured:
            figures.append(figure)
        return figure

    monkeypatch.setattr(planner_plan, "offer_groups", by_kind)
    monkeypatch.setattr(planner_plan, "offers_floor", told)
    monkeypatch.setattr(_growth, "GROWS", False)
    monkeypatch.setattr(_pattern_bound, "offers_floor", told)
    data, aim, entries = _three()
    plan = plan_target(data, aim, entries)
    rounds = [(record.kinds, record.offers, record.status, record.lower, record.upper) for record in plan.search.widening]

    assert plan.start.flags.unopened and not plan.start.fractured
    assert figures and all(figure == 0.0 for figure in figures)
    assert [row[:3] for row in rounds] == [row[:3] for row in MAIN_ROUNDS]
    assert [row[3:] for row in rounds] == [tuple(pytest.approx(x, rel=1e-12) if x is not None else None for x in row[3:]) for row in MAIN_ROUNDS]
    assert plan.solution.values[plan.start] == pytest.approx(20.79222222222222, rel=1e-12)


def test_a_plain_listing_builds_its_tables_from_zero_whatever_was_built_before():
    """The warm start is not a plain listing's: its table figure is the same to the last digit after a fractured listing's table was kept, and
    it keeps nothing (the Rare listing toy of `test_missing_mods`)."""
    from test_missing_mods import listing_plan

    from crafting_system.planner import _missing_mods

    _data, aim, _entries, plan = listing_plan("rare")
    _missing_mods._WARM.clear()
    alone = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item))
    assert not _missing_mods._WARM
    space = _missing_mods._Build(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), None).space
    _missing_mods._WARM[space] = {x: 1e6 for x in space[3]}  # a kept table of its very states: read, it would show
    again = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item))
    _missing_mods._WARM.clear()

    assert alone.off is None and again.off is None and again.start == alone.start


def test_a_fractured_rare_listing_reads_its_draw_and_never_above_the_exact_value():
    aim, plan = fractured_listing()
    floors = OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item)
    exact = plan.solution.values[plan.start]
    draw = position(floors, lambda action: getattr(action, "opens_listing", False))

    assert plan.start.flags.unopened and plan.start.fractured
    assert floors.entries[draw].cost < floors.at(UNOPENED) <= exact
    assert floors.at(UNOPENED) == pytest.approx(exact, rel=1e-9)  # tight on this toy


def test_a_table_over_the_same_states_starts_from_the_last_one_and_gives_the_same_checked_figure():
    """WARM START of the missing mods' table (#2207) at a fractured listing: a second table over the same states starts from the first's
    converged h and is checked as any table is (h <= T h, no tolerance): the same figure at the listing, never above the exact value."""
    from crafting_system.planner import _missing_mods

    aim, plan = fractured_listing()
    _missing_mods._WARM.clear()
    cold_said, warm_said = [], []
    cold = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), say=cold_said.append)
    warm = _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), say=warm_said.append)
    _missing_mods._WARM.clear()

    assert cold.off is None and warm.off is None
    assert "from the last table" not in cold_said[-1] and "from the last table" in warm_said[-1]
    assert warm.start == pytest.approx(cold.start, rel=1e-9) and warm.start <= plan.solution.values[plan.start] * (1 + 1e-9)


def test_a_start_that_is_no_listing_builds_every_table_from_zero_whatever_was_built_before(monkeypatch):
    """The warm start is for an unopened bought listing only (#2207, dispatcher): on any other start the bound's build and the search give the
    same table figure and the same plan to the last digit with and without a round of other offers built before them in the process (the
    magic amulet of `test_missing_mods`, its offers' floors on; the round before holds no Orb of Alteration: a warm start from it failed its
    check, checker round 2), and nothing is kept for a later table."""
    from test_missing_mods import imprinted, no_imprints

    from crafting_system.planner import _missing_mods, _pattern_bound
    from crafting_system.planner._envelope_plan import envelope_result
    from crafting_system.planner._pattern_bound import pattern_lower_bound

    monkeypatch.setattr(_pattern_bound, "MIN_OFFERS", 1)
    monkeypatch.setattr(_missing_mods, "ITERATIONS", 200)
    ab, first, offers = no_imprints()
    fewer = [offer for offer in offers if offer.label != "Orb of Alteration"]

    def run():
        bound = pattern_lower_bound(ab, first, offers, item=imprinted.START)
        result = envelope_result(ab, first, offers, item=imprinted.START, bound=bound)
        return bound.table.off, bound.table.start, result.solution.values[first]

    _missing_mods._WARM.clear()
    alone = run()
    pattern_lower_bound(ab, first, fewer, item=imprinted.START)
    after = run()

    assert alone[0] is None and after == alone  # exactly equal: no figure depends on the round built before
    assert not _missing_mods._WARM


def test_a_warm_table_at_a_listing_whose_check_fails_starts_again_from_zero():
    """Checker round 2: a warm h above this round's fixed point (as from a round of fewer offers) can stop short of it and fail the check;
    the table then starts again from 0 and is on (the fractured Rare listing toy)."""
    from crafting_system.planner import _missing_mods

    aim, plan = fractured_listing()

    def table(said=None):
        return _missing_mods.missing_mods_table(OfferFloors(plan.abstraction, plan.start, plan.offers, aim.start_item), say=said)

    _missing_mods._WARM.clear()
    cold = table()
    ((space, h),) = _missing_mods._WARM.items()
    _missing_mods._WARM[space] = {x: 10.0 * value + 1.0 for x, value in h.items()}  # far above the fixed point
    monkey_cap = _missing_mods.ITERATIONS
    try:
        _missing_mods.ITERATIONS = 1  # the descent stops after one pass: the check fails
        said = []
        again = table(said.append)
    finally:
        _missing_mods.ITERATIONS = monkey_cap
    _missing_mods._WARM.clear()

    assert cold.off is None and again.off is None
    assert again.start <= plan.solution.values[plan.start] * (1 + 1e-9)


def test_a_start_that_is_no_listing_reads_no_kept_table_even_of_its_own_states():
    """Checker round 3: the read is gated too. A table kept for the very states of a round with no listing (as a listing round could leave)
    is not read there: the figure is the cold one to the last digit (the magic amulet of `test_missing_mods`)."""
    from test_missing_mods import imprinted, no_imprints

    from crafting_system.planner import _missing_mods

    ab, first, offers = no_imprints()
    _missing_mods._WARM.clear()
    cold = _missing_mods.missing_mods_table(OfferFloors(ab, first, offers, imprinted.START))
    space = _missing_mods._Build(OfferFloors(ab, first, offers, imprinted.START), None).space
    _missing_mods._WARM[space] = {x: 1e6 for x in space[3]}  # far above any figure: read, it would show
    again = _missing_mods.missing_mods_table(OfferFloors(ab, first, offers, imprinted.START))
    _missing_mods._WARM.clear()

    assert cold.off is None and again.off is None and again.start == cold.start
