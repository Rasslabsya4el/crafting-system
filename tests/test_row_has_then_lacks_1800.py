"""A row of a step's list says what the item has first, then what it lacks, each lack with its own "no" (#1800, OR-15).

R24 step 6 printed "no (25-30)% increased Movement Speed / ... · T1, +(13-14)% chance to Suppress Spell Damage · T1 and all three prefixes
full": a strict reader read it as two negations ("no A, B and C" as no A, no B and no C), three more as ambiguous. The rule is the row's
join (`has_then_lacks`), the same order the flat words keep (`_words`: alone, then "with", then "without"), not R24's row.

Units on the join, and through the planner's entry on the toy boots of `listing_support` (with a target of its own): every row the page says
is joined so.
"""

import dataclasses

from items_support import DATA  # noqa: F401  (the fixture's data loads the rules the toy plans read)
from listing_support import prices, rare_toy

from crafting_system.cli import _route_view, make_plan
from crafting_system.cli._route_view import _joined_said, _View, has_then_lacks, route_input
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

MS = "(25-30)% increased Movement Speed · T1"
SUPPRESS = "+(13-14)% chance to Suppress Spell Damage · T1"


def test_a_lack_said_first_goes_after_what_the_item_has():
    assert has_then_lacks([f"no {MS}", SUPPRESS, "all three prefixes full"]) == f"{SUPPRESS}, all three prefixes full and no {MS}"


def test_each_lack_keeps_its_own_no_and_a_row_of_one_kind_keeps_its_order():
    assert has_then_lacks(["no Mine Damage T1", "exactly one unwanted suffix", "no Burning Damage T1"]) == (
        "exactly one unwanted suffix, no Mine Damage T1 and no Burning Damage T1"
    )
    assert has_then_lacks(["none of Fire Resistance / Cold Resistance · T1", "exactly one free prefix"]) == (
        "exactly one free prefix and none of Fire Resistance / Cold Resistance · T1"
    )
    assert has_then_lacks(["no A", "no B"]) == "no A and no B"
    assert has_then_lacks([SUPPRESS, "a free prefix"]) == f"{SUPPRESS} and a free prefix"
    assert has_then_lacks([f"no {MS}"]) == f"no {MS}"


TARGET = """\
base: Toy Listing Boots
item_level: 86
start_item:
  rarity: rare
start: given
requirements:
  - family: ToyS1
    min_tier: any
  - at_least: 1
    of:
      - family: ToyP1
        min_tier: any
      - family: ToyP2
        min_tier: any
"""


def test_every_row_the_page_says_names_what_the_item_has_before_what_it_lacks(monkeypatch):
    """Through the planner's entry: ToyS1 and one of two prefixes on the toy boots, by Chaos, Exalted and Annulment. A row of its list reads
    "two free suffixes and no ToyS1 mod of any roll" (before #1800: "no ToyS1 mod of any roll and two free suffixes")."""
    data = rare_toy()
    aim = dataclasses.replace(parse_target(TARGET, data, source="toy-has-lacks.yaml"), actions=("chaos-orb", "exalted-orb", "annulment-orb"))
    priced = prices(None)
    extra = {name: PriceEntry(1.0, "fixture") for name in ("Exalted Orb", "Orb of Annulment", "Chaos Orb")}
    plan = make_plan(data, aim, dataclasses.replace(priced, prices={**priced.prices, **extra}))
    joined: list[tuple[list[str], str]] = []

    def kept(parts):
        said = has_then_lacks(parts)
        joined.append((list(parts), said))
        return said

    monkeypatch.setattr(_route_view, "has_then_lacks", kept)
    view = _View(route_input(plan), data, None, "", True)
    said = [words for step in view.flow.steps if step.action is not None for words in view.decision_said(step) if words]
    # the row that names the mod parting it says it with what the item has, before what it lacks (`_joined_said`)
    assert said and "two free suffixes and an unwanted suffix that is +# to ToyS2, and no ToyS1 mod of any roll" in said
    assert "two free suffixes and no ToyS1 mod of any roll" in said
    mixed = [(parts, words) for parts, words in joined if any(p.startswith("no ") for p in parts) and not all(p.startswith("no ") for p in parts)]
    assert mixed
    for parts, words in mixed:
        has = [part for part in parts if not part.startswith(("no ", "none of "))]
        lacks = [part for part in parts if part.startswith(("no ", "none of "))]
        assert words.startswith(has[0]) and words.endswith(lacks[-1]), words


def test_a_mod_that_parts_a_row_is_named_before_what_the_row_lacks():
    """Checker on #1800: the words that name the mod parting a row (`_joined_said`) were added after the row's lacks, "... and no MS T1 and
    an unwanted prefix that is A", two negations again; they go with what the item has, and the lacks stay last."""
    said = has_then_lacks(["no MS T1", "exactly one unwanted prefix", "Suppress T1"])
    assert _joined_said(said, "an unwanted prefix that is A or B") == (
        "exactly one unwanted prefix and Suppress T1, the unwanted prefix being A or B, and no MS T1"
    )
    assert _joined_said(said, "Life T1 and an unwanted prefix that is A") == (
        "exactly one unwanted prefix and Suppress T1 and Life T1, the unwanted prefix being A, and no MS T1"
    )
    assert _joined_said("two free suffixes and no ToyS1 mod of any roll", "an unwanted suffix that is ToyS2") == (
        "two free suffixes and an unwanted suffix that is ToyS2, and no ToyS1 mod of any roll"
    )
    assert _joined_said("no A and no B", "an unwanted prefix that is C") == "an unwanted prefix that is C, and no A and no B"
    assert _joined_said("exactly one unwanted prefix", "an unwanted prefix that is A") == "exactly one unwanted prefix, the unwanted prefix being A"


def test_a_comma_inside_a_parts_brackets_is_left_as_it_is():
    said = "A, B (if there, not fractured) and no X"
    assert _joined_said(said, "an unwanted prefix that is N") == "A and B (if there, not fractured) and an unwanted prefix that is N, and no X"
