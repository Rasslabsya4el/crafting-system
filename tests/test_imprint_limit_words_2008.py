"""#2008: the limit of the imprints worth making named the planner's labels of the imprints it left out ("Imprint with the Fenumal Plagued
Arachnid, Imprint with the Fenumal Plagued Arachnid, replacing imprint 1" on R17's hinted plan), where the steps name the imprint in a
player's words: one beast, no slot number. The search now notes an imprint it leaves out by the purchase (`Imprint.made_label`), so the
limit names each beast once, on the text report (`limit_text`) and on the route page (`limit_line`), and its guarantee is in a player's
words, so the page says it under "What this plan does not cover" (the planner's "state" kept it off as search log).

On the small amulet pool of `test_pattern_imprint.py` (an imprint and its replacing twin under the cap of one), through the envelope search.
Rules: OR-15, OR-46.
"""

from types import SimpleNamespace

from test_pattern_imprint import START, abstraction, priced_offers

from crafting_system.abstraction import PRUNED_IMPRINT
from crafting_system.cli._route_player import not_covered
from crafting_system.cli._route_view import limit_line
from crafting_system.planner._envelope_plan import envelope_result
from crafting_system.planner._limits import IMPRINTS, limit_text, pruning_limits

BEAST = "Imprint with the Craicic Croaker"


def _limit():
    ab = abstraction(1)
    ab.imprints_worth_saving = True
    labels = [priced.label for priced in priced_offers(1) if priced.label.startswith("Imprint")]
    assert len(labels) == 2  # a new imprint and the one that replaces the imprint held: two offers, one purchase
    envelope_result(ab, ab.compress(START), priced_offers(1))
    assert ab.prunings.labels(PRUNED_IMPRINT) == (BEAST,)
    (limit,) = [limit for limit in pruning_limits(ab.prunings) if limit.kind == IMPRINTS]
    return limit


def test_the_limit_names_the_imprint_once_by_its_beast_on_the_text_and_the_page():
    limit = _limit()
    assert limit.labels == (BEAST,)
    text = limit_text(limit)
    assert text.startswith(f"Imprinted only when the item is worth coming back to: {BEAST} (")
    assert "replacing imprint" not in text and text.count(BEAST) == 1
    line = limit_line(limit).text
    assert line.startswith(f"Imprinted only when the item is worth coming back to: {BEAST} (") and "replacing imprint" not in line


def test_the_page_says_the_limit_under_what_the_plan_does_not_cover():
    limit = _limit()
    view = SimpleNamespace(
        plan_kinds=lambda: set(), proof=None, page_limit_list=lambda: (limit,), plain=lambda label: label, limit_line=limit_line,
    )  # fmt: skip
    (said,) = not_covered(view)
    assert said.startswith(f"Imprinted only when the item is worth coming back to: {BEAST}")
    assert "An imprint made at another point of the craft could make the plan cheaper" in said
