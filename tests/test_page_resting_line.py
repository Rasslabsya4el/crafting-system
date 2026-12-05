"""The third most common stop of 22 fresh readers on pages of generated targets (`.claude/scratch/handoff-wide2-reads.md`): a stand-in price
carrying most of the cost, and counts no market holds (essences 668 to 67,042, "rare beast of any kind" at 1 c; #1695, #1680, #865, #1655,
#1682). "In short" says it in one plain line when such prices carry over `STAND_IN_SHARE` of the cost, with the share and the count.

No number of a plan changes: the line reads the page's own figures. Rules: OR-7, OR-8, OR-23, OR-46.
"""

from types import SimpleNamespace

from crafting_system.cli._price_marks import PriceUse
from crafting_system.cli._route_player import STAND_IN_SHARE, player_text, resting_line
from crafting_system.cli._route_view import _View
from crafting_system.prices.price_marks import PriceMark

RECIPE = PriceMark("recipe", "priced from the vendor recipe: one third of Deafening Essence of Spite; Deafening Essence of Spite: price on 7,672 units")
STAND_IN = PriceMark("stand-in", "a stand-in price, read from no listing")


def view(start: str = "Pig-Faced Bascinet"):
    return SimpleNamespace(
        plan=SimpleNamespace(start_price=SimpleNamespace(name=start)), money=_View.money, plan_name=lambda name: name, start_words=lambda: f"{start}, normal",
    )


def test_a_stand_in_that_carries_most_of_the_cost_is_said_with_its_share_and_its_count():
    essence = PriceUse("Shrieking Essence of Spite", 0.8, "vendor upgrade recipe, Allflame, 2026-07-31", None, 67_042.0, (RECIPE,))
    exalted = PriceUse("Exalted Orb", 1.36, "poe.ninja daily rows, Allflame, 2026-07-31", 97_635.0, 227.0, ())
    line = resting_line(view(), (essence, exalted), {}, 55_231.0)
    assert line.startswith("Most of the cost rests on prices no market reading backs: ≈ 53,600 c of ≈ 55,200 c (97%) is 67,000 Shrieking Essence of Spite at 0.8 c each")
    assert "(priced from the vendor recipe: one third of Deafening Essence of Spite)" in line  # the first reason, not the planner's depth
    assert "Nothing shows the market holds that many over the whole craft: about 67,000 Shrieking Essence of Spite in all (the market's count is not recorded)" in line
    assert "Exalted" not in line  # a market price the reading holds is no part of it


def test_a_count_past_the_market_seen_is_said_and_small_parts_are_not():
    beasts = PriceUse("rare beast of any kind", 1.0, "a fixed price", None, 1_617.0, (STAND_IN,), paid_as="Chaos Orb")
    leech = PriceUse("Farric Wolf Alpha", 2.0, "poe.ninja daily rows", 399.0, 401.0, ())  # past the 399 seen, 802 c of 3,000: said
    line = resting_line(view(), (beasts, leech), {}, 3_000.0)
    assert "about 1,620 rare beast of any kind in all (no market count exists for them)" in line
    assert "about 401 Farric Wolf Alpha in all (more than the market was seen to hold (399 units))" in line
    assert resting_line(view(), (beasts,), {}, 1_617.0 / STAND_IN_SHARE * 1.01) == ""  # under the share: no line
    # a start item on a stand-in price is part of it (readers of w0256: a 20 c hand price, 75% of the cost, was not in "In short"), by the
    # name step 1 buys it by, and with no count past a market: it is bought one at a time
    start = PriceUse("Pig-Faced Bascinet", 20.0, "a price set by hand", None, 1.0, (STAND_IN,))
    line = resting_line(view(), (start,), {}, 26.6)
    assert line.startswith("Most of the cost rests on prices no market reading backs: 20 c of 26.6 c (75%) is 1 Pig-Faced Bascinet, normal at 20 c each")
    assert "Nothing shows" not in line
    unmarked = PriceUse("Pig-Faced Bascinet", 20.0, "poe.ninja daily rows", 50.0, 1.0, ())
    assert resting_line(view(), (unmarked,), {}, 26.6) == ""  # a start price a market reading backs is said in its own step


def test_the_beasts_stand_in_names_its_source_and_date():
    assert player_text("a fixed price the planner sets: no price list holds them").startswith("a set price of about what the cheapest red beasts")
