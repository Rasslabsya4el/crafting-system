"""A reference to another part of the route page resolves against the page as rendered (#1753; readers of R24 and R20, 2026-11-29).

R24 step 9: a pick line sent the reader "under 'Where the item goes'", the label of the planner's decision field, while the step shows that
list as "After each use". R20: the usual path read step 2's way on from its "Then" field, which has no link there (the way on is the row
right below, shown by the caption "After it → step 3"), stopped at step 2 and printed "steps 2 → back to 2".

The rule: a field a line names is the step's actual label; each arrow of the usual path follows the step's actual way on; a reference that
does not resolve is not printed. The page lint keeps it on every page it reads (`check_in_page_references`, `tests/oracle/page_lint.py`):
the golden pages in CI, the heavy pages of `test_cli_route_page_heavy`. The reference pages are judged by the last test here when
`CRAFTING_REFERENCE_PAGES` names a folder of their `.html` files (built from saved plans on the server; a full plan of R20 takes 15
minutes, no CI shard builds it).
"""

import os
from pathlib import Path

import pytest
from oracle import page_lint

from dataclasses import replace

from crafting_system.cli._route_player import onward_link, usual_path
from crafting_system.cli._route_view import DECIDE, THEN, Field, Line, Outcome, StepRow, _resolve_names

TAIL = ". (The arrows follow the commonest result of each step; the plan loops, so this is not the whole play.)"


def row(number, *outcomes, then=None, caption=""):
    player = (Field(THEN, (then,)),) if then is not None else ()
    return StepRow(number, f"step {number}", (), None, f"s{number}", outcomes=outcomes, player=player, caption=caption)  # type: ignore[arg-type]


def loop_rows(second):
    return [
        row(1),
        second,
        row(3, Outcome("a", 0.8, "use it again"), Outcome("b", 0.2, "go to step 4", 4)),
        row(4, Outcome("c", 0.6, "done"), Outcome("", 0.4, "go to step 3", 3)),
        row(5),
        row(6),
    ]


def test_a_step_whose_way_on_is_the_row_below_is_followed_by_its_caption():
    # R20 step 2: "Then" says where without a link; the caption inside its card says "After it → step 3"
    second = row(2, then=Line("whatever mods it came with, go on with Essence of Horror"), caption="After it → step 3")
    assert onward_link(second) == 3
    assert usual_path(loop_rows(second)) == "Usual path: steps 2 → 3 again and again → 4 → done" + TAIL


def test_a_link_of_the_then_field_wins_over_the_caption():
    second = row(2, then=Line("then Orb of Scouring", "#s4", "→ step 4"), caption="After it → step 3")
    assert onward_link(second) == 4
    assert usual_path(loop_rows(second)).startswith("Usual path: steps 2 → 4 → done.")


def test_a_step_with_no_way_on_shown_ends_the_path_with_no_back_to():
    second = row(2, then=Line("whatever mods it came with, go on"), caption="After it")
    assert onward_link(second) is None
    assert usual_path(loop_rows(second)) == "Usual path: steps 2" + TAIL
    assert "back to" not in usual_path(loop_rows(row(2)))


def test_a_path_that_comes_back_says_back_to_the_step_it_names():
    rows = loop_rows(row(2, then=Line("then Chaos Orb", "#s3", "→ step 3")))
    rows[3] = row(4, Outcome("c", 0.3, "done"), Outcome("", 0.7, "go to step 2", 2))
    # a loop of commonest results says what leaves it, and where the item is finished (crafter on R17: "→ back to 8" never ended)
    rows[3] = replace(rows[3], final=True)
    assert usual_path(rows) == (
        "Usual path: steps 2 → 3 again and again → 4 → back to 2. (The arrows follow the commonest result of each step, so this is not the "
        "whole play.) The item goes round this loop until a result the arrows do not follow takes it out: ≈100% of the times it leaves end with "
        "the item finished. The item is finished at step 4."
    )
    rows[2] = row(3, Outcome("a", 1.0, "use it again"))  # a step that only stays: no way on, no "back to 3"
    assert usual_path(rows) == "Usual path: steps 2 → 3 again and again" + TAIL


def test_a_commonest_result_with_no_link_that_is_not_the_end_is_not_said_done():
    # items that look alike go on differently: no one step, no link, and not the end (checker)
    rows = loop_rows(row(2, then=Line("then Chaos Orb", "#s3", "→ step 3")))
    rows[3] = row(4, Outcome("c", 0.6, "items that look alike go on differently: go to step 3 on ≈30%, done on ≈30%"), Outcome("", 0.4, "go to step 3", 3))
    assert usual_path(rows) == "Usual path: steps 2 → 3 again and again → 4" + TAIL


PICK = f'any of +(55-60) to maximum Life: none is a mod the target asks; taken on ≈65% of unveils; where the item goes then is under "{DECIDE}"'


def _pick_text(fields):
    return next(field for field in fields if field.label == "Pick from the offer").lines[0].text


def test_a_pick_line_names_the_list_by_the_label_the_step_shows():
    pick = Field("Pick from the offer", (Line(PICK),))
    player = _resolve_names((pick, Field("After each use", (Line("1. anything else: done"),))))
    assert _pick_text(player).endswith('where the item goes then is under "After each use"')
    planner = _resolve_names((pick, Field(DECIDE, (Line("check the item from the top"),))))
    assert _pick_text(planner) == PICK  # the planner's record shows the decision field under that label


def test_a_named_field_the_step_does_not_show_is_not_printed():
    alone = _resolve_names((Field("Pick from the offer", (Line(PICK),)),))
    assert _pick_text(alone) == "any of +(55-60) to maximum Life: none is a mod the target asks; taken on ≈65% of unveils"
    other = _resolve_names((Field("Pick from the offer", (Line('first; then see under "Tier odds"'),)),))
    assert _pick_text(other) == "first"
    lead = _resolve_names((Field("Pick from the offer", (Line('see under "Tier odds" for it; then the rest'),)),))
    assert _pick_text(lead) == "then the rest"
    assert _resolve_names((Field("Pick from the offer", (Line('see under "Tier odds"'),)),)) == ()  # a line that was only the reference goes


PAGES = os.environ.get("CRAFTING_REFERENCE_PAGES", "")


@pytest.mark.skipif(not PAGES, reason="set CRAFTING_REFERENCE_PAGES to a folder of reference pages built on the server")
def test_every_quoted_field_name_and_usual_path_arrow_of_the_reference_pages_resolves():
    pages = sorted(Path(PAGES).glob("*.html"))
    assert pages, PAGES
    faults = {path.name: page_lint.check_in_page_references(page_lint.read_page_file(path)) for path in pages}
    assert not any(faults.values()), {name: [str(fault) for fault in found] for name, found in faults.items() if found}


def test_a_loop_with_no_step_that_finishes_says_only_that_a_rarer_result_leaves_it():
    rows = loop_rows(row(2, then=Line("then Chaos Orb", "#s3", "→ step 3")))
    rows[3] = row(4, Outcome("c", 0.3, "go to step 5", 5), Outcome("", 0.7, "go to step 2", 2))
    said = usual_path(rows)
    assert "The item goes round this loop until a result the arrows do not follow takes it out: ≈100% of the times it leaves go to step 5." in said
    assert said.startswith("Usual path: steps 2 → 3 again and again → 4 → back to 2. (The arrows")


def test_a_loop_names_where_its_rarer_results_go_by_their_share_of_the_exits_weighted_by_the_uses_of_their_steps():
    # crafter on R17: "the item is finished at step 12" while almost every exit of the loop 8 → 7 → 5 went to the imprint steps
    rows = loop_rows(row(2, then=Line("then Chaos Orb", "#s3", "→ step 3")))
    rows[1] = replace(rows[1], uses=1.0)
    rows[2] = replace(row(3, Outcome("a", 0.8, "use it again"), Outcome("b", 0.15, "go to step 4", 4), Outcome("x", 0.05, "go to step 5", 5)), uses=10.0)
    rows[3] = replace(row(4, Outcome("c", 0.004, "go to step 6", 6), Outcome("d", 0.096, "go to step 5", 5), Outcome("", 0.9, "go to step 2", 2)), uses=1.5)
    rows[5] = replace(rows[5], final=True)
    said = usual_path(rows)
    # exits: step 5 from step 3 0.5 and from step 4 0.144; step 6 0.006: of 0.65 in all
    assert "takes it out: ≈99% of the times it leaves go to step 5 and < 1% to step 6. The item is finished at step 6." in said


def test_the_way_out_that_finishes_the_item_is_named_however_rare():
    rows = loop_rows(row(2, then=Line("then Chaos Orb", "#s3", "→ step 3")))
    exits = [Outcome(str(n), 0.1, f"go to step {n}", n) for n in (5, 6)] + [Outcome("z", 0.001, "done", final=True)]
    rows[2] = row(3, Outcome("a", 0.5, "use it again"), Outcome("b", 0.299, "go to step 4", 4), *exits)
    rows[3] = row(4, Outcome("", 1.0, "go to step 2", 2))
    rows.extend(row(n, Outcome("q", 1.0, "go to step 2", 2)) for n in (7, 8, 9))
    rows[2] = replace(rows[2], outcomes=rows[2].outcomes + tuple(Outcome(str(n), 0.1, f"go to step {n}", n) for n in (7, 8, 9, 10)))
    rows.append(row(10, Outcome("q", 1.0, "go to step 2", 2)))
    said = usual_path(rows)
    assert "< 1% end with the item finished and ≈" in said and "% to another step." in said


def test_the_commonest_way_on_sums_the_list_lines_that_go_to_one_step():
    # crafter on R17: step 5 sent 53% of its uses to step 11 over many lines, 43% to step 8 on one line; the arrow named step 8
    rows = loop_rows(row(2, Outcome("a", 0.43, "go to step 4", 4), *(Outcome(str(k), 0.1, "go to step 3", 3) for k in range(5)), Outcome("z", 0.07, "go to step 5", 5)))
    assert usual_path(rows).startswith("Usual path: steps 2 → 3 again and again")
