"""The route page faults the crafter found on R13 (#1885), each pinned as a rule of the page on a toy planned through the planner's entry:

1. a start over in two orbs (an Orb of Scouring, then the Orb of Transmutation of the next row) reads as one action: its row gives the
   price of both orbs and sends the player to the second orb's row to read what it made; that row says its orb is the start over's
   second, used there, never to be used again (R13 read "Scouring, then Transmutation, then go to step 12 (Orb of Transmutation)");
2. a card after a Regal Orb holds the item's own count of mods: items that hold three mods, some with two prefixes and some with two
   suffixes, are two cards, never one that reads two to four ("any mod / any mod or empty" over "a resistance / ... or empty");
3. a rolled mod of the family of a mod the target asks as a bench craft says why it matters: the bench refuses that craft beside it;
4. the page head names no planner word and no reference craft's id ("The planner's plan", "Given route: R13, Reddit guide").
"""

import dataclasses
import html
import re

from listing_support import prices, toy
from test_growth_reset_closure import _page_text

from crafting_system.cli import build_report
from crafting_system.cli._route_view import GUIDE_SHOWN, PLAN_SHOWN, PLANNER_LABEL, guide_name, route_page, shown_label
from crafting_system.planner import plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target, start_price_key


def test_a_start_over_in_two_orbs_reads_as_one_action_with_the_price_of_both():
    text = _page_text()  # Scouring 1 c, Transmutation 0.2 c: the start over is step 6, its Transmutation step 7
    short = text[text.index("What to do") : text.index("What you are making")]
    assert "Start over on the same item: Orb of Scouring, then Orb of Transmutation (1.2 c for both): both orbs here, one of each." in short
    assert "Then go to step 7, which says what to do with what the Orb of Transmutation made." in short
    # the second orb's line reads what the start over's orb made, with no price of its own (#1961: "do not use it again (0.2 c a use)")
    assert "Orb of Transmutation, the second orb of the start over of step 6: already used there; nothing is used here, read what it made. Look at the item:" in short
    assert "do not use it again" not in short and "0.2 c a use" not in short
    assert "then go to step 7 (Orb of Transmutation)" not in text  # the reading of two Transmutations
    row = text[text.index("6. Start over on the same item", text.index("What you are making")) :]
    row = row[: row.index("7. Orb of Transmutation")]
    assert "Then the Orb of Transmutation: makes a normal item magic" in row  # what both orbs do
    assert "then the Orb of Transmutation, once; what it made is read under step 7" in row
    assert "The Orb of Transmutation, 0.2 c a use, is in this step: both orbs 1.2 c a start over" in row
    assert "7. Orb of Transmutation, the second orb of the start over of step 6 What it does" in text


def test_a_one_orb_start_over_names_no_second_orb():
    text = _page_text("  mods:\n    - mod: ToyA\n      values: [1]\n      fractured: true\n")
    assert "for both" not in text and "the second orb of the start over" not in text


# a magic boots base whose Regal Orb lands three mods on either side: A (wanted) and a junk prefix J, C (wanted) and junk suffixes D and E;
# the target asks A, B and C, so a Regal that misses B leaves a three-mod item that starts over, whichever side its third mod took
SIDES = """\
base: Toy Listing Boots
item_level: 86
start_item:
  rarity: magic
start: bought
requirements:
  - family: ToyA
    min_tier: any
  - family: ToyB
    min_tier: any
  - family: ToyC
    min_tier: any
"""


def _sides_page() -> str:
    data = toy({"ToyA": 3, "ToyB": 1, "ToyJ": 3}, {"ToyC": 2, "ToyD": 4, "ToyE": 3})
    aim = parse_target(SIDES, data, source="toy-sides.yaml")
    aim = dataclasses.replace(aim, actions=("alteration-orb", "augmentation-orb", "regal-orb", "transmutation-orb", "scouring-orb"))
    entries = prices(start_price_key(data, aim))
    entries.prices["Orb of Scouring"] = PriceEntry(1.0, "fixture")
    plan = plan_target(data, aim, entries)
    return route_page(build_report(plan, data), data)


def _cards_of_regal(page: str) -> list[tuple[list[str], list[str]]]:
    """The cards drawn under the Regal Orb's row, as (prefixes, suffixes) slot texts."""
    row = page[page.index(". Regal Orb</h3>") :]
    row = row[: row.index("</h3>", row.index("</h3>") + 5)] if row.count("</h3>") > 1 else row
    cards = []
    for card in re.findall(r"Prefixes</div>(.*?)Suffixes</div>(.*?)(?=</div></div>|Prefixes</div>|$)", row, flags=re.S):
        slots = [[html.unescape(text) for text in re.findall(r'<div class="s [^"]*">(.*?)<', part)] for part in card]
        cards.append((slots[0], slots[1]))
    return cards


def test_a_card_after_a_regal_holds_its_items_own_count_of_mods():
    cards = _cards_of_regal(_sides_page())
    assert cards, "the Regal Orb's row draws no card"
    for prefixes, suffixes in cards:
        slots = prefixes + suffixes
        least = sum(1 for slot in slots if slot != "empty" and not slot.endswith(" or empty"))
        most = least + sum(1 for slot in slots if slot.endswith(" or empty"))
        assert not (any(s.endswith(" or empty") for s in prefixes) and any(s.endswith(" or empty") for s in suffixes)), (prefixes, suffixes)
        assert most - least <= 1, (prefixes, suffixes)  # items that all hold one count: that count, never a spread of it


def test_the_page_head_names_no_planner_word_and_no_reference_id():
    assert shown_label(PLANNER_LABEL) == PLAN_SHOWN == "Best plan found"
    assert shown_label("Given route: R13, Reddit guide") == f"{GUIDE_SHOWN} (Reddit guide)"
    assert guide_name("R14 completed with restart, Reddit guide") == "completed with restart, Reddit guide"
    assert guide_name("Toy route") == "Toy route" and guide_name("R5 boots") == "R5 boots"  # a player's own name is kept
    text = _page_text()  # one section, the plan's: its head is the item; the two-section page is the golden of a given route that differs
    assert "The planner's plan" not in text and "Given route" not in text


class _Reader:
    """The two answers `_View._noun` asks of a "blocks" key: a wanted mod's line (side, text, note) and its short name."""

    def __init__(self, note: str) -> None:
        self.note = note

    def leaf(self, index: int):
        return ("prefix", "(24-32)% increased Elemental Damage with Attack Skills", self.note)


def _blocks_words(note: str, family: str) -> str:
    from types import SimpleNamespace

    from crafting_system.cli._route_view import _View

    view = SimpleNamespace(reader=_Reader(note), leaf_name=lambda index: "Elemental Damage with Attack Skills")
    view.crafted_leaf = lambda index: _View.crafted_leaf(view, index)
    return _View._noun(view, ("blocks", 0, family))


def test_a_rolled_mod_of_a_crafted_wanted_mod_s_family_says_the_bench_refuses_the_craft_beside_it():
    said = _blocks_words("crafted", "#% increased Elemental Damage with Attack Skills")
    assert said == (
        "#% increased Elemental Damage with Attack Skills (of the family of the crafted Elemental Damage with Attack Skills asked: the bench "
        "will not craft that while this one is on the item)"
    )
    # a wanted mod that rolls (R24's Movement Speed): the rolled one of another tier takes its place, as before
    assert _blocks_words("T1", "#% increased Elemental Damage with Attack Skills").endswith("(it takes the place of the Elemental Damage with Attack Skills asked)")


def test_a_start_over_whose_second_orb_s_row_is_also_reached_from_elsewhere_sends_the_player_to_use_it_there(monkeypatch):
    """Checker on #1885: where another step also sends items to the Transmutation's row, that row is a step of its own (no "second orb"
    title); the start over then gives the price of both and sends the player there to use the orb once, never "then Transmutation, then go
    to step 7 (Orb of Transmutation)"."""
    from crafting_system.cli._route_view import _View

    monkeypatch.setattr(_View, "wipe_senders", lambda self, step: [])
    text = _page_text()
    short = text[text.index("What to do") : text.index("What you are making")]
    assert "Start over on the same item: Orb of Scouring, then Orb of Transmutation (1.2 c for both): the Orb of Scouring here, then go to step 7 and use its Orb of Transmutation once." in short
    assert "the second orb of the start over" not in text and "Orb of Transmutation (0.2 c a use). After each use" in short


def test_the_draw_of_a_bought_listing_costs_nothing_and_reads_as_the_items_checked():
    """#1961 point 2 (OR-18): the row that reads what a bought listing came with uses nothing; its cost says so and how many items are
    checked there, never a price "a use", "1 uses on average" and "free for the step" (R13 step 2 read "free: the listing's price is paid
    in step 1 a use; 1 uses on average; free for the step")."""
    text = _page_text()
    row = text[text.index("2. Check the mods the bought item came with", text.index("What you are making")) :]
    row = row[: row.index("Result of row 1")]
    cost = row[row.index(" Cost ") :]
    assert cost.startswith(" Cost free: nothing is used here; the item was bought in step 1"), cost
    assert " a use" not in cost and "uses on average" not in cost and "for the step" not in cost


def test_the_draw_of_a_listing_bought_again_by_restarts_says_how_many_items_are_checked():
    """#1961 point 2: where restarts buy the listing again, the draw's cost says so and counts the items checked, in items, not in uses."""
    from test_growth_reset_closure import _toy_plans

    from crafting_system.cli import build_report

    data, _, restarting = _toy_plans()  # no Orb of Scouring priced: a miss buys the listing again
    page = route_page(build_report(restarting, data), data)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    row = text[text.index("2. Check the mods the bought item came with", text.index("What you are making")) :]
    cost = row[row.index(" Cost ") : row.index("Result of row 1")]
    said = re.fullmatch(r" Cost free: nothing is used here; the item was bought in step 1 \(and again by each restart\); you check ≈?([\d.]+) items here in a whole craft on average ", cost)
    assert said is not None and float(said.group(1)) > 1, cost
