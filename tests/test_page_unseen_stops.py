"""The two most common stops of 22 fresh readers on the pages of 12 generated targets nobody tuned on (`.claude/scratch/handoff-wide2-reads.md`),
each a rule of the page code for any craft, on the toy boots of `test_page_one_item_tpage9` bought at a price given to the run:

* class 1 (22 of 22 reads; #1528, #1514, #1706, #1747, #1755): the page's text holds its heading once (the document title names the item
  and "crafting route"), no search log (batches, states, the closed record of the search), a row's link on the words "step N" it says,
  not a second "→ step N" after them, and a time or memory limit said as the limit and what the plan still is;
* class 2 (10 of 11 pages; #891, #1046): the start item's price says where it comes from, by its own record, and its date, or that it
  has none; the shopping list names the start item.

No number, chance, tier or step of a plan changes: these are words. Rules: OR-7, OR-8, OR-13, OR-46, OR-59.
"""

import dataclasses
import re

import pytest
from items_support import DATA  # noqa: F401  (the fixture's data loads the rules the toy plans read)
from listing_support import prices, rare_toy
from test_page_one_item_tpage9 import TARGET

from crafting_system.cli._route_html import _line, document_title, render_page
from crafting_system.cli._route_player import GUARANTEE_WORDS, budget_words
from crafting_system.cli._route_view import Line, Page, _player_source, build_section, route_input
from crafting_system.cli import make_plan
from crafting_system.planner._limits import Limit
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target
from oracle.page_lint import read_page

BOUGHT = TARGET.replace("start: given", "start: bought")


@pytest.fixture(scope="module")
def bought():
    data = rare_toy()
    aim = dataclasses.replace(parse_target(BOUGHT, data, source="toy-one-item.yaml"), actions=("chaos-orb", "exalted-orb", "annulment-orb"))
    priced = prices(None)
    extra = {name: PriceEntry(1.0, "fixture") for name in ("Exalted Orb", "Orb of Annulment", "Chaos Orb")}
    plan = make_plan(data, aim, dataclasses.replace(priced, prices={**priced.prices, **extra}), start_price=3.0)
    section = build_section(route_input(plan), data, None)
    return plan, section, render_page(Page("Toy Listing Boots (item level 86): Toy mods", (section,)))


# --- class 1 ------------------------------------------------------------------------------------------------------------------------


def test_the_heading_is_said_once_and_the_document_title_names_the_item():
    assert document_title("Elder Shaper Eternal Burgonet (item level 86): Area Damage T1") == "Elder Shaper Eternal Burgonet crafting route"
    assert document_title("toy") == "toy"  # a title with no item level part stays as it is
    assert document_title("Route to craft: Paua Amulet") == "Route to craft: Paua Amulet"


def test_the_page_text_holds_its_heading_once_and_no_search_log(bought):
    _, _, html = bought
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    heading = re.search(r"<h1>(.*?)</h1>", html).group(1)
    assert title != heading and html.count(heading) == 1
    assert '<details class="sf">' not in html and "Batch " not in html and "states" not in html.split("<main>", 1)[1]


def test_a_rows_link_is_on_the_words_step_n_it_says_with_no_arrow_after_them():
    line = Line("a lower tier of Armour: go to step 4 (≈8.5%)", href="#s4", anchor="→ step 4")
    assert _line(line) == 'a lower tier of Armour: go to <a href="#s4">step 4</a> (≈8.5%)'
    other = Line("then Orb of Transmutation", href="#s2", anchor="→ step 2")  # no "step 2" in the words: the arrow stays the link
    assert _line(other) == 'then Orb of Transmutation <a href="#s2">→ step 2</a>'
    near = Line("go to step 14 (≈1%)", href="#s1", anchor="→ step 1")  # "step 1" inside "step 14" is no place for the link
    assert "→ step 1</a>" in _line(near)


def test_a_time_limit_is_said_as_the_limit_and_what_the_plan_still_is():
    limit = Limit(
        "time-and-memory", "Stopped by a time or memory limit", "these stages reached it: {names}", "Each stage that stopped kept what it says here.",
        names=("the search for the cheapest plan stopped at the time limit of 600 s (604 s spent)", "the cost figures stopped at the time limit of 600 s (605 s spent)"),
    )
    said = budget_words(limit)
    assert said.startswith("The run stopped at its time limit (10 minutes), before every method was checked")
    assert "What each part that stopped kept: the cost figures" not in said  # a name with no "): " keeps nothing to quote
    assert "stage" not in said and GUARANTEE_WORDS.search(said)


def test_a_stopped_search_keeps_its_plan_and_names_no_figure_the_page_does_not_show():
    """#1908: the planner's words of a stopped search (`SEARCH_KEPT`) name "the figure below which no plan can cost"; the page of a stopped
    search shows no such figure (OR-59), so its note says only that the plan is kept. Another stage's words are quoted as they are."""
    from crafting_system.cli._route_player import PAGE_KEPT
    from crafting_system.planner import SEARCH_KEPT

    limit = Limit(
        "time-and-memory", "Stopped by a time or memory limit", "these stages reached it: {names}", "Each stage that stopped kept what it says here.",
        names=(f"the search for the cheapest plan stopped at the time limit of 300 s (301 s spent): {SEARCH_KEPT}", "the cost figures stopped at the time limit of 300 s (302 s spent): the cost figures it had not reached are not computed"),
    )
    said = budget_words(limit)
    assert "below which" not in said and "no plan can cost" not in said and "the best plan found so far is kept" not in said
    assert SEARCH_KEPT == "the best plan found so far is kept, with the figure below which no plan can cost"
    assert said.endswith("the exact mean of the plan shown. What each part that stopped kept: the cost figures it had not reached are not computed.")
    assert "the plan shown is the best found by then" in said  # what the search keeps, said once by the note's own sentence
    alone = dataclasses.replace(limit, names=limit.names[:1])
    assert budget_words(alone).endswith("its mean cost is the exact mean of the plan shown.")  # nothing left to quote: no "kept:" tail
    assert PAGE_KEPT[SEARCH_KEPT] == ""


def test_the_page_lint_still_reads_every_step(bought):
    _, section, html = bought
    assert len(read_page(html).routes[0].steps) == len(section.rows)


# --- class 2 ------------------------------------------------------------------------------------------------------------------------


def test_the_start_price_says_where_it_comes_from_and_that_it_has_no_date(bought):
    plan, section, _ = bought
    assert plan.start_price.source == "given on the command line"
    price = next(field for field in section.rows[0].player if field.label == "Price")
    said = [line.text for line in price.lines if line.text.startswith("where this price comes from: ")]
    assert said == ["where this price comes from: a price set by hand for this run, read from no trade listing (a stand-in); no date recorded: check the trade site before you buy"]
    facts = dict(section.top.facts)
    assert facts["Buy"][0].endswith("(step 1)") and facts["Buy"][0].startswith(plan.start_price.name.split(",")[0])
    assert any("(the item you buy): a price set by hand for this run" in line for line in facts["Prices are estimates"])


def test_a_price_records_words_say_a_hand_price_is_no_listing():
    assert _player_source("hand price, Allflame, 2026-07-31") == "a price set by hand, read from no trade listing (a stand-in), Allflame, 2026-07-31"
    assert _player_source("poe.ninja daily rows, Allflame, 2026-07-31") == "poe.ninja daily rows, Allflame, 2026-07-31"
