"""#2117: a good priced by hand from a search's cheapest listings, bought past the listings the price averaged, is judged against the
listings that search found, and says both counts in a player's words.

The checker on #2115/#2116: the step's market sentence and the facts card's "more than the market showed" list spliced the hand-set
supply words after "against": "against the mean of the 5 cheapest of the 164 listings its search found ...: more than the market
showed", read as the market holding 5, though 164 were seen. Now `PriceUse.market` gives the count and words such a purchase is judged
against: the 164 listings found, with the 5 the price averaged; a purchase within them is no news. Invented goods, never a reference's
numbers (no reference page buys a hand-set good past 5 today). Rules: OR-8, OR-46.
"""

from types import SimpleNamespace

from items_support import DATA

from crafting_system.actions import Restore
from crafting_system.cli._price_marks import PriceUse
from crafting_system.cli._route_player import PAST_MARKET, market_line
from crafting_system.cli._route_view import priced_lines
from crafting_system.planner._offers import Offer, PricedOffer

GOOD = "Hand-set Talisman"
FOUND = "the 164 listings its search found (the price is the mean of the 5 cheapest)"


def hand_set(uses: float) -> PriceUse:
    return PriceUse(GOOD, 10.0, "set by hand from trade listings", 5.0, uses, (), None, "the mean of the 5 cheapest of the 164 listings its search found", found=164)


def test_a_hand_set_price_is_judged_against_the_listings_its_search_found():
    assert hand_set(20.0).market() == (164.0, FOUND)
    plain = PriceUse("Orb", 1.0, "poe.ninja", 246.0, 300.0, (), None, "246 listings seen that day")
    assert plain.market() == (246.0, "246 listings seen that day")
    averaged_all = PriceUse(GOOD, 10.0, "set by hand", 5.0, 9.0, (), None, "the mean of the 5 cheapest listings its search found", found=5)
    assert averaged_all.market() == (5.0, "the mean of the 5 cheapest listings its search found")  # the search found no more than it averaged


def test_the_step_and_the_facts_card_say_both_counts_and_judge_against_the_found_ones():
    restore = Restore(1)  # any action: only the parts are read
    priced = PricedOffer(Offer(restore.label(DATA), restore, {GOOD: 1}), 10.0, ((GOOD, 1, 10.0, "set by hand"),))
    assert priced_lines(DATA, priced, {GOOD: hand_set(20.0)}, 20.0) == [f"1 × {GOOD} 10 c"]  # 20 of 164 found: no news
    (_, line) = priced_lines(DATA, priced, {GOOD: hand_set(200.0)}, 200.0)
    assert line.startswith(f"{GOOD}: this step buys about 200 in a run, the plan about 200 in all, against {FOUND} in the market reading of its price: more than the market showed")
    view = SimpleNamespace(plan=SimpleNamespace(start_price=SimpleNamespace(name="Toy Boots")), plan_name=lambda name: name, money=lambda chaos: f"{chaos:g} c", start_words=lambda: "Toy Boots")
    assert market_line(view, (hand_set(20.0),), {}, 1_000.0) == ("", frozenset())
    said, named = market_line(view, (hand_set(200.0),), {}, 1_000.0)
    assert f"about 200 {GOOD} against {FOUND}" in said and PAST_MARKET in said and named == {GOOD}
