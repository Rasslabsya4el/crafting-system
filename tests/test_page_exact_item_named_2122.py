"""#2122: a start price read from a wider item's search says which item "the exact item" is.

The crafter on R14 (#2115's branch): the start's price line names the wider item it was read for ("Thicket Bow, any rarity but unique, item
level 78 or more, Hunter influence: 9.8 Chaos, ... the mean of the 5 cheapest of the 164 listings its search found ...; price of a wider
item; the exact item has 0 listings"), so "164" against "0" read as a contradiction: the page never said that the exact item is the magic
item level 78-79 bow. Now the stand-in's words on the page name the exact item, as the price file keys it. The text report, whose line is
said as the exact item's key already, keeps its words.

End to end on R12 through the trade command and the planner's entry, as `test_no_start_price_1808` does (the exact Paua Amulet has no
listing, the price is read from any amulet base). Rules: OR-8, OR-46.
"""

from html import escape

from test_no_start_price_1808 import START, ExactHasNone, plan, prices_path, trade  # noqa: F401  (fixture)
from targets_support import DATA

from crafting_system.cli._report import build_report, render_text
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_view import Page, build_section, route_input
from crafting_system.prices import load_price_file, price_marks


def test_the_page_names_the_exact_item_whose_listings_a_wider_price_stands_in_for(tmp_path, prices_path, capsys):
    assert trade(tmp_path, ExactHasNone()) == 0
    capsys.readouterr()
    saved = load_price_file(prices_path)
    entry = saved.prices[START]
    assert [mark.reason for mark in price_marks(entry, saved, None)][-1] == "price of a wider item; the exact item has 0 listings"  # the text's
    assert [mark.reason for mark in price_marks(entry, saved, None, exact=START)][-1] == f"price of a wider item; the exact item ({START}) has 0 listings"
    answer = plan(prices_path)
    text = render_text(build_report(answer, DATA), None, target_name="r12")
    assert "the exact item has 0 listings" in text and "the exact item (" not in text  # the text's line starts with the exact item's key
    page = render_page(Page("x", (build_section(route_input(answer), DATA),)))
    assert escape(f"the exact item ({START}) has 0 listings") in page
    assert escape("; the exact item has 0 listings") not in page
