"""#2053: the search's note of a plan proved within a gap, and the proof sentence of a search that left imprints out by its rule, said in a
player's words on the route page.

The `crafter` read on #2014's fixture page "The search stopped once the plan was proved close to the cheapest (the search stopped by itself,
after weighing 20 items along the way, ..., buying the start item again wherever it had not looked) ... no way of crafting this item,
including the ones the search did not look at, costs less than 2.98 ... 2.98 comes from a simplified count of the item ... the search raised
it with the steps it did look at", in Chaos where the page says c, beside a "not proved" label and a plan that never buys another start item;
and "it made an imprint only of an item worth coming back to" on a plan with no imprint step. Now:

* the note says what was proved and over which methods: the plan is close to the cheapest plan *of the methods offered*, and no plan made of
  those methods costs less than the lower figure (OR-59: never a proof over every way of crafting the item);
* it names no restart (the search's tips restart in its own figures only; a restart the plan makes is a step of it), no count of the
  search's items, no "simplified count", and says a cost as the page does ("3.00 c");
* the imprint sentence says a rule of the search ("it would imprint only an item worth coming back to"), not a deed.

On the coarse fixture amulet bought at 5 c (whose search restarts at its tips), through the planner's entry (`plan_target`). Rules: OR-46, OR-59.
"""

import dataclasses
import re
from html import escape

import pytest
from coarse_support import CRAFTS, REMOVE
from coarse_support import DATA as COARSE
from test_cli_approximate import PRICES as APPROX_PRICES
from test_cli_approximate import TARGET as APPROX_TARGET
from test_envelope_gap_stop_plan import at_once

from crafting_system.cli import _route_card
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_player import how_sure
from crafting_system.cli._route_view import Page, build_section, planner_limit_line, route_input
from crafting_system.planner import PROOF_BEST_FOUND, PlanSettings, plan_target, proof_words
from crafting_system.planner._limits import IMPRINTS, SOLVE, Limit
from crafting_system.planner._offers import offer_of
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

METHODS = ("chaos-orb", "remove-crafted-mods", *(craft.label(COARSE) for craft in CRAFTS))


@pytest.fixture(scope="module")
def proved_within():
    """The coarse amulet's plan, its search stopped by itself at a proved gap of at most 20%."""
    names = set()
    for action in (*CRAFTS, REMOVE):
        names |= set(offer_of(action, action.label(COARSE), COARSE).resources)
    prices = dataclasses.replace(APPROX_PRICES, prices={name: PriceEntry(2.0, "test") for name in names})
    target = parse_target(APPROX_TARGET.replace("start: given", "start: bought"), COARSE, source="t.yaml")
    settings = PlanSettings(recipe_starts=False, start_price=5.0, solver="envelope", budget=at_once(0.2), methods=METHODS)
    plan = plan_target(COARSE, target, prices, settings)
    assert not plan.search.exact and plan.search.within == 0.2 and plan.search.restarts  # a bought start: the search's tips restart
    return plan


def test_the_note_of_a_proof_within_a_gap_says_what_was_proved_over_the_methods_offered_in_a_players_words(proved_within, monkeypatch):
    plan = proved_within
    (cut,) = [limit for limit in plan.limits if limit.kind == SOLVE]
    assert cut.what == "The search stopped once the plan was proved close to the cheapest of the methods offered"
    said = planner_limit_line(plan, cut).text
    assert "more than the cheapest plan of the methods offered" in said and "no plan made of those methods costs less than" in said
    assert "within 20% of the cheapest plan of the methods offered" in said  # the gap the run allows, as the page says it
    # nothing of the search's own workings
    for word in ("weighing", "states", "rounds", "simplified count", "raised it with", "how that count is built", "including the ones the search"):
        assert word not in said, word
    assert "start item again" not in said and "restart" not in said  # the search's restarts are not the plan's
    assert " Chaos" not in said and re.search(r"\d c (on average )?after the start item", said)  # a cost as the page says it
    monkeypatch.setattr(_route_card, "_implicits", lambda *_args: ())  # the coarse fixture's data has no text for the amulet's implicit mod
    page = render_page(Page("x", (build_section(route_input(plan), COARSE),)))
    assert escape(said) in page


def test_the_imprint_proof_sentence_says_a_rule_of_the_search_not_an_imprint_made(proved_within):
    limit = Limit(IMPRINTS, "Imprinted only when the item is worth coming back to", "why", "The plan is the best found.", labels=("Imprint",))
    plan = dataclasses.replace(proved_within, limits=(*proved_within.limits, limit))
    words = proof_words(plan)
    assert words.case == PROOF_BEST_FOUND
    assert "it would imprint only an item worth coming back to" in words.sentence and "made an imprint" not in words.sentence
    assert "it would imprint only an item worth coming back to" in how_sure(plan)


def test_a_plan_saved_with_the_older_title_of_the_note_still_reads_as_proved_within_its_gap(proved_within):
    """A plan file written before #2053 holds the note titled "... close to the cheapest" with no "of the methods offered": the proof read
    off its limits (no search record) still finds the gap the run allowed (checker on #2053)."""
    from crafting_system.cli._route_proof import PROVED_WITHIN, proof_of

    old = tuple(
        dataclasses.replace(limit, what="The search stopped once the plan was proved close to the cheapest") if limit.kind == SOLVE else limit
        for limit in proved_within.limits
    )
    saved = dataclasses.replace(proved_within, limits=old, packed=None)  # no search record, as a plan read back from its file may be
    proof = proof_of(saved)
    assert proof.how == PROVED_WITHIN and proof.gap == pytest.approx(0.2)
