"""#1501 option A: a route page marks every good a plan buys past its price's market reading, and every large purchase no market count backs,
in a player's words, and calls the plan's average cost a lower figure. No cost changes. Worked on an invented plan's priced goods (the 13
reference pages are its check: R20's alphas and its rare beasts, R17's arachnids and vendor-recipe essences), never tuned to them.

Rules: OR-7, OR-8, OR-46; the realism rails of the owner's notes.
"""

from types import SimpleNamespace

from crafting_system.cli._price_marks import PriceUse
from crafting_system.cli._route_player import PAST_MARKET, UNPRICED_SHARE, market_line, resting_line
from crafting_system.prices.price_marks import PriceMark


def use(name, chaos, uses, depth=None, supply=None, marks=(), paid_as=None):
    return PriceUse(name, chaos, "invented", depth, uses, tuple(marks), supply=supply, paid_as=paid_as)


MARK = PriceMark("a stand-in price with no market behind it", "invented")


def view():
    return SimpleNamespace(
        plan=SimpleNamespace(start_price=SimpleNamespace(name="Toy Boots")), plan_name=lambda name: name, money=lambda chaos: f"{chaos:g} c",
        start_words=lambda: "Toy Boots",
    )


WHOLE = 100_000.0
START = use("Toy Boots", 40.0, 3.0, depth=1.0, supply="1 units listed")  # the start item: bought one listing at a time, never marked
TRADED = use("Essence", 25.0, 6180.0, depth=3894.0, supply="3,894 units traded that day")  # past a day's trade: the case #1501 was opened on
UNDER = use("Essence", 25.0, 2046.0, depth=3894.0, supply="3,894 units traded that day")  # under it: not marked
WOLF = use("Wolf", 2.0, 3066.0, depth=399.0, supply="at least 399 listings seen that day (poe.ninja counts no further)")  # past a capped count
BEAST = use("Beast", 1.0, 12603.0, marks=(MARK,), paid_as="Chaos Orb")  # no market count, 12.6% of the cost
SMALL = use("Recipe essence", 0.01, 150.0, marks=(MARK,))  # no market count, a negligible share: not marked whatever its count
CHAOS = use("Chaos Orb", 1.0, 9000.0)  # the unit every price is in: no depth, no mark


def test_a_plan_bought_past_a_day_s_trade_has_a_lower_figure_and_says_the_player_pays_more_or_waits():
    line, named = market_line(view(), (START, TRADED, CHAOS), {}, WHOLE)
    assert line.startswith("The average cost above is too low, so read it as a lower figure of the craft's cost: over the whole craft the plan buys about 6,180 Essence against 3,894 units traded that day: ")
    assert PAST_MARKET in line and "the craft costs more than this page says" in line and named == {"Essence"}


def test_a_capped_count_or_an_unpriced_purchase_says_only_that_the_market_may_not_hold_it():
    line, named = market_line(view(), (START, WOLF, BEAST, SMALL, CHAOS, UNDER), {}, WHOLE)
    assert line.startswith("The average cost above may be too low, so read it as a lower figure of the craft's cost: ")
    assert "about 3,070 Wolf against at least 399 listings seen that day (poe.ninja counts no further): past the count of listings seen, which stops there, so the market may not hold that many" in line
    assert "about 12,600 Beast, whose price no market count backs: nothing shows the market holds that many" in line
    assert PAST_MARKET not in line and "may cost more" in line and named == {"Wolf", "Beast"}
    for absent in ("Toy Boots", "Recipe essence", "Chaos Orb", "Essence against"):
        assert absent not in line, absent
    assert UNPRICED_SHARE == 0.05


def test_a_plan_that_buys_within_every_market_reading_gets_no_line():
    assert market_line(view(), (START, UNDER, SMALL, CHAOS), {}, WHOLE) == ("", frozenset())


def test_the_resting_line_leaves_to_the_market_line_only_the_goods_it_names():
    other = use("Other", 20.0, 60.0, marks=(MARK,))  # no depth, marked: the resting line's own "count not recorded" (checker's probe)
    goods = (BEAST, WOLF, other)
    alone = resting_line(view(), goods, {}, 2000.0)
    assert "Wolf in all" in alone and "Other in all" in alone
    kept = resting_line(view(), goods, {}, 2000.0, said=frozenset({"Wolf", "Beast"}))
    assert "Wolf in all" not in kept and "Other in all" in kept
