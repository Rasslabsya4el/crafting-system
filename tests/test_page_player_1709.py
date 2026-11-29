"""The route page as a player reads it (#1709): rules of the readable lane (`.claude/scratch/handoff-readable.md`) put into the page code.

Through the planner's entry (`make_plan`) on the toy boots of `listing_support` (the plans of `test_page_one_item_tpage9`), and on units:
- rule 6: a step's numbered list says its rows in item terms, and a count of other mods said as free slots takes the same items;
- rule 1, 3, 17: "In short" splits the cost and the facts card is a shopping list naming every purchase;
- rule 4: the search log is off the page; each "not covered" line says what the plan still guarantees (OR-13);
- rule 7: each result card has its caption inside it; rule 9: tier spans; rule H3: the usual path;
- the page lint still reads each step's goal (OR-31) from the record the player's page keeps of it.

Rules: OR-13, OR-15, OR-16, OR-31, OR-46.
"""

import re

import numpy as np
from test_page_one_item_tpage9 import listed_step, toy_plan, toy_view  # noqa: F401  (fixtures)

from crafting_system.cli._route_card import _spanned, _tier_list
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_player import GUARANTEE_WORDS, usual_path
from crafting_system.cli._route_view import Outcome, Page, StepRow, build_section, route_input
from oracle.page_lint import read_page


def test_each_row_of_a_steps_list_is_said_in_item_terms_and_takes_the_same_items(toy_view):
    step = listed_step(toy_view)
    rows = toy_view.decisions(step)
    said = toy_view.decision_said(step)
    assert len(said) == len(rows) and said[-1] == ""  # the last row is "anything else"
    for (words, _, _, _), player in zip(rows, said, strict=True):
        if words:
            # a player's words: "free", and "an unwanted prefix", never "another prefix" (readers of #1725 counted wanted, crafted and veiled mods as "another")
            assert player and "open " not in player and "another " not in player and "other prefix" not in player and "other suffix" not in player
    # the free-slot words are a substitution only where they take the same items: the rows still part every item a use leaves
    items = toy_view.decision_items(step)
    seen = [state for states in items for state in states]
    assert len(seen) == len(set(seen))


def test_the_page_opens_with_in_short_and_a_shopping_list_and_names_every_purchase(toy_plan):
    data, plan = toy_plan
    section = build_section(route_input(plan), data, None)
    top = section.top
    assert top.short[0].startswith("Average cost ")
    assert any(text.startswith("How sure: ") for text in top.short)
    labels = [label for label, _ in top.facts]
    assert labels[0] == "Buy" and "How to read a card" in labels
    bought = dict(top.facts)["Buy"]
    for row in section.rows:  # every resource a step pays is on the shopping list
        if row.price and row.number > 1:
            assert any(f"(step {row.number})" in line or f" {row.number})" in line or f" {row.number} and" in line or f"{row.number}," in line for line in bought), (row.number, bought)
    assert all(row.short for row in section.rows)  # every step has its line of "What to do"


def test_the_search_log_is_off_the_page_and_each_not_covered_line_says_what_the_plan_still_guarantees(toy_plan):
    data, plan = toy_plan
    section = build_section(route_input(plan), data, None)
    html = render_page(Page("toy", (section,)))
    visible = html.split('<details class="sf">')[0]  # the planner's full record of the search is kept closed below the list (OR-13, OR-59)
    assert "Batch " not in visible and "How the methods were searched" not in visible and "What this answer leaves out" not in visible
    for line in section.top.not_covered:
        assert GUARANTEE_WORDS.search(line), line


def test_each_result_card_has_its_caption_inside_it_and_the_lint_reads_each_steps_goal(toy_plan):
    data, plan = toy_plan
    section = build_section(route_input(plan), data, None)
    html = render_page(Page("toy", (section,)))
    page = read_page(html)
    for row, step in zip(section.rows, page.routes[0].steps, strict=True):
        cards = [card for card in (step.after, *step.branches) if card is not None]
        if row.outcomes:
            # a result of several kinds of item draws a card per kind, each captioned (#1725)
            assert len(cards) == sum(len(outcome.looks) or 1 for outcome in row.outcomes) and all(card.caption.startswith("Result ") for card in cards)
        goal = [field for field in row.fields if field.label == "Goal"]
        if goal:  # the planner's record of the goal reaches the lint, not the player
            assert [line.text for line in step.lines("Goal")] == [line.text for line in goal[0].lines]
            assert ">Goal<" not in html


def test_a_line_that_accepts_several_tiers_of_one_ladder_shows_its_span():
    assert _spanned(["+(100-114) to maximum Life", "+(115-129) to maximum Life"]) == "+(100-129) to maximum Life"
    assert _spanned(["30% increased Movement Speed", "35% increased Movement Speed"]) == "(30-35)% increased Movement Speed"
    # a hybrid's tiers span each figure alike: a line of "#" was no line a player could match (#917, readers of unseen pages)
    assert _spanned(["+(10-20) to Strength / +(5-8) to Dexterity", "+(21-30) to Strength / +(9-12) to Dexterity"]) == "+(10-30) to Strength / +(5-12) to Dexterity"
    assert _spanned(["+(10-20) to Strength / +(5-8) to Dexterity", "+(21-30) to Strength / +(9-12) to Intelligence"]) is None  # two hybrids
    assert _spanned(["+(10-20) to Strength", "(5-8)% increased Damage"]) is None  # two ladders
    assert [_tier_list(t) for t in ([1], [1, 2], [1, 2, 3], [1, 3, 4])] == ["T1", "T1 or T2", "T1 to T3", "T1, T3 or T4"]


def test_a_long_page_has_a_usual_path_along_the_commonest_result_of_each_step():
    def row(number, *outcomes):
        return StepRow(number, f"step {number}", (), None, f"s{number}", outcomes=outcomes)  # type: ignore[arg-type]

    rows = [
        row(1),
        row(2, Outcome("a", 0.9, "use it again"), Outcome("b", 0.1, "go to step 3", 3)),
        row(3, Outcome("c", 0.7, "go to step 4", 4), Outcome("", 0.3, "go to step 2", 2)),
        row(4, Outcome("d", 0.6, "done"), Outcome("", 0.4, "go to step 2", 2)),
        row(5), row(6),
    ]
    path = usual_path(rows)
    assert path.startswith("Usual path: steps 2 again and again → 3 → 4 → done.")
    assert usual_path(rows[:4]) == ""  # a short page needs none


def test_a_cost_split_is_the_start_plus_the_crafting(toy_plan):
    data, plan = toy_plan
    section = build_section(route_input(plan), data, None)
    found = re.search(r"Average cost ≈? ?([\d.,]+) c", section.top.short[0])
    assert found is not None
    total = plan.start_price.chaos + plan.risk.mean.value
    assert np.isclose(float(found.group(1).replace(",", "")), total, rtol=0.05)



def test_the_kinds_the_not_covered_list_sorts_by_are_the_planners_own():
    """The player's list sorts the limits by kind names it holds as words (no private planner name): they must stay the planner's (OR-13)."""
    from crafting_system.cli import _route_player as player
    from crafting_system.planner import _limits

    assert (player.CORRUPTING, player.OPT_IN) == (_limits.CORRUPTING, _limits.OPT_IN)
    assert set(player._NOT_TRIED) <= {_limits.OPT_IN, _limits.NOT_BUILT, _limits.STRANDS, _limits.LISTING_GAP, _limits.NOT_NAMED}
    assert set(player._GAPS) == {_limits.MODEL_GAP, _limits.LISTING_GAP}
    assert set(player._DROPPED) <= {getattr(_limits, name) for name in dir(_limits) if name.isupper() and isinstance(getattr(_limits, name), str)}
