"""#1501 option A: a route page marks every good a plan buys past its price's market reading, and every large purchase no market count backs,
in a player's words, and calls the plan's average cost a lower figure. No cost changes. Worked on an invented plan's priced goods (the 13
reference pages are its check: R20's alphas and its rare beasts, R17's arachnids and vendor-recipe essences), never tuned to them.

Rules: OR-7, OR-8, OR-46; the realism rails of the owner's notes.
"""

from types import SimpleNamespace

from crafting_system.cli._price_marks import PriceUse
from crafting_system.cli._route_player import BIG_UNPRICED, PAST_MARKET, market_line, resting_line
from crafting_system.prices.price_marks import PriceMark


def use(name, chaos, uses, depth=None, supply=None, marks=(), paid_as=None):
    return PriceUse(name, chaos, "invented", depth, uses, tuple(marks), supply=supply, paid_as=paid_as)


MARK = PriceMark("a stand-in price with no market behind it", "invented")


def view():
    return SimpleNamespace(
        plan=SimpleNamespace(start_price=SimpleNamespace(name="Toy Boots")), plan_name=lambda name: name, money=lambda chaos: f"{chaos:g} c",
        start_words=lambda: "Toy Boots",
    )


GOODS = (
    use("Toy Boots", 40.0, 3.0, depth=1.0, supply="1 units listed"),  # the start item: bought one listing at a time, never marked
    use("Wolf", 2.0, 3066.0, depth=399.0, supply="at least 399 listings seen that day (poe.ninja counts no further)"),
    use("Essence", 25.0, 2046.0, depth=3894.0, supply="3,894 units traded that day"),  # under the day's trade: not marked
    use("Beast", 1.0, 12603.0, marks=(MARK,), paid_as="Chaos Orb"),  # no market count, a large purchase
    use("Recipe essence", 1.65, 99.0, marks=(MARK,)),  # no market count, under `BIG_UNPRICED`: not marked
    use("Chaos Orb", 1.0, 500.0),  # the unit every price is in: no depth, no mark
)


def test_the_page_marks_goods_bought_past_the_market_and_large_unpriced_purchases_and_calls_the_cost_a_lower_figure():
    line = market_line(view(), GOODS, {})
    assert line.startswith("The average cost is a lower figure: over the whole craft the plan buys ")
    assert "about 3,066 Wolf against at least 399 listings seen that day" in line
    assert "about 12,603 Beast, whose price no market count backs" in line
    assert PAST_MARKET in line and "you will pay more or wait" in line
    for absent in ("Toy Boots", "Essence against", "Recipe essence", "Chaos Orb"):
        assert absent not in line, absent
    assert BIG_UNPRICED == 100


def test_a_plan_that_buys_within_every_market_reading_gets_no_line():
    assert market_line(view(), (GOODS[0], GOODS[2], GOODS[4], GOODS[5]), {}) == ""


def test_the_resting_line_leaves_the_counts_to_the_market_line():
    goods = (use("Beast", 1.0, 12603.0, marks=(MARK,), paid_as="Chaos Orb"), use("Wolf", 2.0, 3066.0, depth=399.0, supply="at least 399 listings"))
    alone = resting_line(view(), goods, {}, 20000.0)
    assert "Nothing shows the market holds that many" in alone
    assert "Nothing shows the market holds that many" not in resting_line(view(), goods, {}, 20000.0, said=True)
