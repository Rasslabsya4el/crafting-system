"""#1758 point 3: the usual path never sends the item to restore an imprint before a step that makes one.

The rule, with no craft named: the "Usual path" line follows each step's commonest way on. An item holds no imprint until it passes a step
that makes one, and none again after a restore (where the item holds one imprint at most). So at each step the path reads the ways of the
items that hold an imprint or not as the path's item does there; the commonest way over all the step's items mixes in items that come back
holding an imprint, and on R17's page it sent the item from the Annulment to "Restore the item to its imprint (made at step 8)" before step
8 ("4 → 7 → 14 → 8 → 11 → back to 7"): a player looked for an imprint he did not hold yet.

An invented plan, through the planner's entry: `test_page_one_imprint_step_2119`'s magic Paua Amulet (Alterations, Augmentations, a Regal
Orb, Annulments, a Craicic Croaker at 0.05 c and its restore), with the planner's default rule that imprints only an item worth coming back
to. Its path read "2 → 6 → 4 → back to 2" with step 6 the restore and step 4 the imprint. Rules: OR-15, OR-46.
"""

import re

import pytest
from cli_support import price_file
from targets_support import DATA
from test_page_one_imprint_step_2119 import METHODS, PRICES, TARGET

from crafting_system.cli._route_player import ImprintWays, usual_path
from crafting_system.cli._route_view import Outcome, StepRow, build_section, route_input
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

RESTORE = "Restore the item to its imprint"
IMPRINT = "Imprint with the Craicic Croaker"


@pytest.fixture(scope="module")
def section():
    prices = price_file()
    for name, chaos in PRICES:
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    plan = plan_target(DATA, parse_target(TARGET, DATA, source="amulet.yaml"), prices, PlanSettings(recipe_starts=False, solver="envelope", methods=METHODS))
    return build_section(route_input(plan), DATA)


def _path(section) -> str:
    (line,) = [line for line in section.top.short if line.startswith("Usual path:")]
    return line


def _arrows(line: str) -> list[int]:
    chain = line.split(".")[0].removeprefix("Usual path: steps ")
    return [int(part.split()[-1] if part.startswith("back to") else part.split()[0]) for part in chain.split(" → ") if part != "done"]


def test_the_plan_imprints_and_restores_and_the_items_of_a_step_come_both_with_and_without_an_imprint(section):
    titles = [row.title for row in section.rows]
    assert any(title.startswith(IMPRINT) for title in titles) and any(title.startswith(RESTORE) for title in titles)


def test_the_usual_path_names_no_restore_before_a_step_that_makes_an_imprint(section):
    restores = {row.number for row in section.rows if row.title.startswith(RESTORE)}
    imprints = {row.number for row in section.rows if row.title.startswith(IMPRINT)}
    made = False
    for number in _arrows(_path(section)):
        assert made or number not in restores, _path(section)
        made = made or number in imprints
        if number in restores:
            made = False


def test_the_loop_of_an_item_with_no_imprint_leaves_it_by_the_ways_such_an_item_takes(section):
    """The loop's ways out are those of the items the loop holds: none of them restores, since none of those items holds an imprint."""
    line = _path(section)
    restores = {row.number for row in section.rows if row.title.startswith(RESTORE)}
    for number in restores:
        assert not re.search(rf"to step {number}\b", line.split("until a result takes it out of them")[1]), line


def _row(number: int, title: str, outcomes=(), uses=1.0) -> StepRow:
    return StepRow(number, title, (), None, f"s{number}", outcomes=tuple(outcomes), uses=uses)


def _out(chance: float, to: int | None, place: str = "") -> Outcome:
    return Outcome("", chance, place or f"go to step {to}", to)


def test_a_step_reads_the_ways_of_items_that_hold_an_imprint_as_the_path_s_item_does():
    """Six invented rows: 2 rolls, 3 makes an imprint, 4 restores it, 5 rolls on, 6 finishes. Over all its items, step 2's commonest way is
    the restore (items that hold an imprint); an item with none goes to the imprint. After it, the item holds one and goes to the restore."""
    rows = [
        _row(1, "Buy"),
        _row(2, "Roll", [_out(0.6, 4), _out(0.3, 3), _out(0.1, 6)]),
        _row(3, IMPRINT, [_out(1.0, 5)]),
        _row(4, RESTORE, [_out(1.0, 3)]),
        _row(5, "Roll on", [_out(1.0, 2)]),
        _row(6, "Finish", [_out(1.0, None, "done")]),
    ]
    assert usual_path(rows).startswith("Usual path: steps 2 → 4 → 3 → 5 → back to 2.")  # the mixed ways: a restore first
    ways = {(2, False): {(3, ""): 0.3, (6, ""): 0.05}, (2, True): {(4, ""): 0.6, (6, ""): 0.05}, (5, True): {(2, ""): 1.0}}
    imprints = ImprintWays(frozenset({3}), frozenset({4}), True, ways)
    line = usual_path(rows, imprints)
    assert line.startswith("Usual path: steps 2 → 3 → 5 → 2 → 4 → back to 3."), line
    assert "goes round steps 3, 5, 2 and 4" in line, line
    assert "to step 6" in line  # the loop's way out is the finishing step 6 the items with an imprint take


def test_a_plan_with_no_imprint_keeps_the_path_of_its_rows():
    rows = [_row(1, "Buy"), *[_row(n, "Roll", [_out(0.7, n + 1), _out(0.3, 2)]) for n in range(2, 7)], _row(7, "Finish", [_out(1.0, None, "done")])]
    assert usual_path(rows, None) == usual_path(rows)
    assert usual_path(rows).startswith("Usual path: steps 2 → 3 → 4 → 5 → 6 → 7 → done.")


def _flow_view(finish_row):
    """A hand-made flow of three steps (numbered from 0, rows from 1): step 1 rolls (a goal, a way to step 2 and a stay), step 2 imprints,
    step 3 rolls with an edge that has no per-item shares."""
    from types import SimpleNamespace

    from crafting_system.actions.contract import ImprintMove
    from crafting_system.cli._route_flow import Edge, Step

    free, held = SimpleNamespace(imprints=()), SimpleNamespace(imprints=("an imprint",))
    roll, imprint, other = SimpleNamespace(label="roll"), SimpleNamespace(label="imprint"), SimpleNamespace(label="other")
    moves = {"roll": None, "imprint": ImprintMove(restore=False, index=None, held=1), "other": None}
    steps = (
        Step(0, (), None, "start", (), None, None),
        Step(1, (), roll, None, (Edge("goal", None, 0.2, (free, held), shares=(0.15, 0.05)), Edge("forward", 2, 0.5, (free,), shares=(0.5,)), Edge("again", 1, 0.3, (held,), shares=(0.3,))), 1.0, 1.0),
        Step(2, (), imprint, None, (Edge("forward", 1, 1.0, (held,), shares=(1.0,)),), 1.0, 1.0),
        Step(3, (), other, None, (Edge("forward", 1, 0.5, (free,), shares=(0.5,)), Edge("forward", 2, 0.5, (free,))), 1.0, 1.0),
    )
    plan = SimpleNamespace(offer_of=lambda action: SimpleNamespace(offer=SimpleNamespace(action=SimpleNamespace(imprint_move=lambda: moves[action.label]))))
    return SimpleNamespace(flow=SimpleNamespace(steps=steps), plan=plan, finish_row=finish_row)


def test_the_finished_items_go_to_the_finish_steps_where_the_plan_has_them_as_the_row_s_list_says():
    """checker: a goal edge read as "done" where the row's list says "go to step N" (the finish steps) would end the path unsaid."""
    from crafting_system.cli._route_player import imprint_ways

    ways = imprint_ways(_flow_view(finish_row=6))
    assert ways.made == {3} and ways.restores == frozenset() and ways.one_held
    assert ways.ways[(2, False)] == {(6, ""): 0.15, (3, ""): 0.5}
    assert ways.ways[(2, True)] == {(6, ""): 0.05, (2, "use it again"): 0.3}
    assert imprint_ways(_flow_view(finish_row=None)).ways[(2, False)][(None, "done")] == 0.15


def test_a_step_with_an_edge_of_no_per_item_shares_is_read_from_the_row_s_list_whole():
    from crafting_system.cli._route_player import imprint_ways

    ways = imprint_ways(_flow_view(finish_row=None)).ways
    assert (4, False) not in ways and (4, True) not in ways
