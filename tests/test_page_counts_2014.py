"""#2014 point 1: one count of a good read two ways on R17's hinted page, "about 3,625" Orbs of Alteration on the buy list and the price
block and "≈ 3,620 uses" at the step: the buy list and the prices rounded a count to whole units (`units_text`, a market's depth), the steps
to three significant digits. A count of what the plan uses is now said one way on every line (`prices.price_marks.uses_text`), so the
figures of one good agree to the digits shown; a market's depth keeps its own words.

On the fixture amulet of `test_finish_steps_1234` (a bench craft, then about 13.35 Intrinsic Catalysts). Rules: OR-7, OR-46.
"""

import re
from html import unescape

from test_finish_steps_1234 import CRAFTED, D, _plan

from crafting_system.cli._report import build_report
from crafting_system.cli._route_view import route_page
from crafting_system.prices.price_marks import units_text, uses_text


def _text(page: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", page))


def test_one_count_of_a_good_reads_the_same_on_the_buy_list_the_prices_and_the_step():
    plan = _plan(CRAFTED, ("bench-craft", "catalyst"))
    (step,) = plan.finish_steps
    said = uses_text(float(step.uses))
    assert said == "13.3"  # 13.35 to three significant digits, as the step's own count
    text = _text(route_page(build_report(plan, D), D))
    assert f"Intrinsic Catalyst: 2 c each, you use about {said} (step 3)" in text  # the buy list
    assert f"the plan buys about {said}" in text  # the price block
    assert f"≈ {said} on average" in text  # the step
    assert "you use about 13 " not in text and "the plan buys about 13 " not in text


def test_a_marked_prices_statement_says_the_count_as_the_buy_list_does():
    from crafting_system.cli._marking import price_inputs
    from crafting_system.cli._price_marks import PriceUse
    from crafting_system.prices.price_marks import PriceMark

    use = PriceUse("Orb of Alteration", 0.178, "poe.ninja daily rows", 1_089_198.0, 3624.6, (PriceMark("depth", "a thin market"),))
    (said,) = price_inputs((use,))
    assert said.statement.endswith("The plan expects to buy about 3,620 of it.")  # as the buy list and the step: "about 3,620", "≈ 3,620"
    assert uses_text(float("inf")) == units_text(float("inf"))  # a count not computed never raises: its callers word it


def test_the_rounding_of_a_count_and_of_a_markets_depth():
    assert [uses_text(value) for value in (3624.6, 36.8, 9.531, 2.0, 1.0, 0.2)] == ["3,620", "36.8", "9.53", "2", "1", "0.2"]
    assert units_text(1_089_198) == "1,089,198"  # a market's depth: every unit, as poe.ninja counts it
