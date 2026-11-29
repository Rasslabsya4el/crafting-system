"""Two stops of the second whole read (read13/tally2.md, 527bef2a): R20's readers.

* Step 2 "Check the mods the Awakener's Orb gave … whatever mods it came with, go on with Essence of Horror" named no action: when every
  item of the first draw goes on to one step, whatever it came with, the step says there is nothing to check and that nothing is used.
* Steps 6 and 11 named no line for an item holding a lower tier of a wanted mod (neither "unwanted" nor "no … mod of any roll"): a list
  whose items may hold one says how such an item reads its lines (`LOWER_TIER_RULE`).
"""

from pathlib import Path
from types import SimpleNamespace

from crafting_system.actions import DRAW_LABEL
from crafting_system.cli._route_view import LOWER_TIER_RULE, _View


def step(label, *edges):
    return SimpleNamespace(action=SimpleNamespace(label=label), edges=edges)


def edge(kind, to):
    return SimpleNamespace(kind=kind, to=to)


def test_a_first_draw_that_goes_one_way_has_nothing_to_check():
    one = edge("step", 2)
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("step", 2))) is one  # every item to step 3, whatever it holds
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("step", 4))) is None  # two places: the player reads which
    assert _View.draw_one_way(step(DRAW_LABEL, one, edge("failure", 0))) is None  # a listing that is lost: something to check
    assert _View.draw_one_way(step(DRAW_LABEL, edge("goal", None))) is None  # a listing that is already the target
    assert _View.draw_one_way(step("Exalted Orb", one)) is None  # any other step


def test_a_list_whose_items_may_hold_a_lower_tier_says_how_they_read_it():
    golden = (Path(__file__).parent / "golden" / "real_r10.html").read_text(encoding="utf-8")
    assert LOWER_TIER_RULE.strip().replace('"', "&quot;") in golden  # R10's essence list: its items may hold a lower Life
    assert '"of some roll"' in LOWER_TIER_RULE and '"unwanted"' in LOWER_TIER_RULE
