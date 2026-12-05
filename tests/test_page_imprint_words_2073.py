"""The item's imprint in a list's words, defined once on the page (#2073 point 3, OR-16, OR-46).

R17's page said "an imprint of the item kept" on 86 lines (154 on the print of 5 Dec, `.claude/scratch/t1718/base/R17.plain:1788`) and
defined it nowhere; step 13 sent the same item to step 14 or step 8 only on that phrase, and "an imprint that holds Dex, an imprint that
holds Crit and an imprint that holds ES" read as three imprints. The lists now say "an imprint saved" / "no imprint saved", what one
imprint holds in one phrase ("an imprint that holds A, B and C"), and the legend ("How to read a card") says once what an imprint saved
is, at which step it is made, and what the restore does.

Through the planner's entry on the invented plan of `test_page_one_imprint_step_2119` (a magic Paua Amulet, a Craicic Croaker and its
restore).
"""

from test_page_one_imprint_step_2119 import plan  # noqa: F401  (fixture)
from targets_support import DATA

from crafting_system.cli._route_view import IMPRINT_HOLDS, IMPRINT_SAVED, _one_imprint, _View, build_section, route_input


def test_one_imprint_holding_several_mods_is_said_once():
    assert _one_imprint(["a free prefix", f"{IMPRINT_HOLDS}A", f"{IMPRINT_HOLDS}B", "no C", f"{IMPRINT_HOLDS}D"]) == [
        "a free prefix", f"{IMPRINT_HOLDS}A, B and D", "no C"
    ]
    assert _one_imprint([f"{IMPRINT_HOLDS}A", "no C"]) == [f"{IMPRINT_HOLDS}A", "no C"]
    assert _one_imprint(["no imprint that holds A", "no imprint that holds B"]) == ["no imprint that holds A", "no imprint that holds B"]


def test_the_lists_say_an_imprint_saved_and_the_legend_says_once_what_it_is_and_what_restoring_does(plan):  # noqa: F811
    view = _View(route_input(plan), DATA, None, "", True)
    said = [words for step in view.flow.steps if step.action is not None for words in view.decision_said(step)]
    assert any(IMPRINT_SAVED in words for words in said)  # the plan's lists read whether the item has an imprint
    assert not any("imprint of the item kept" in words for words in said)
    assert not any(words.count(IMPRINT_HOLDS) > 1 for words in said)  # one imprint, one phrase

    section = build_section(route_input(plan), DATA)
    legend = dict(section.top.facts)["How to read a card"]
    lines = [line for line in legend if '"an imprint saved"' in line]
    assert len(lines) == 1, legend
    restore = next(row.number for row in section.rows if row.title.startswith("Restore the item to its imprint"))
    made = [row.number for row in section.rows if row.title.startswith("Imprint with the Craicic Croaker")]
    assert made and f"The restore (step {restore})" in lines[0] and f"step {made[0]}" in lines[0]
    assert "uses the imprint up" in lines[0]
