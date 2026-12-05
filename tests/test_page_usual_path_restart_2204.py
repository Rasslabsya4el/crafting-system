"""#2204: the "Usual path" line follows the item that goes on where the commonest result gives it up, and names the restart loop as such.

The rule, with no craft named: the usual path is each step's commonest way on, except where that way goes to a restart row (the item
given up and the start item bought again): there the path takes the commonest way that goes on, and the line says, after the arrows,
which step gives the item up how often and where it starts again. Before, a step whose miss is commoner than its hit (a Fracturing Orb
missing three uses in four) made the line "steps 2 → 3 → 5 → back to 2", the restart loop, and the way of an item that goes on was never
shown. A loop with no restart in it is said as before. Rules: OR-15, OR-46.
"""

from crafting_system.cli._route_player import usual_path
from crafting_system.cli._route_view import Field, Line, Outcome, StepRow
from crafting_system.cli._route_player import THEN


def _row(number, title, *outcomes, then=None):
    player = (Field(THEN, (Line(then[0], f"#s{then[1]}", f"→ step {then[1]}"),)),) if then else ()
    return StepRow(number, title, (), None, f"s{number}", outcomes=outcomes, player=player)  # type: ignore[arg-type]


def _out(chance, to=None, place=""):
    return Outcome("", chance, place or f"go to step {to}", to)


ROWS = [
    _row(1, "Buy the base"),
    _row(2, "Essence", _out(0.7, 3), _out(0.3, None, "use it again")),
    _row(3, "Fracturing Orb", _out(0.25, 6), _out(0.75, 5, "give the item up and start again: step 5")),
    _row(4, "Annulment", _out(1.0, 6)),
    _row(5, "Restart: buy the base again", then=("then go to step 2", 2)),
    _row(6, "Exalted Orb", _out(0.4, 7), _out(0.6, None, "use it again")),
    _row(7, "Bench craft", _out(1.0, None, "done")),
]


def test_a_step_whose_commonest_result_restarts_is_followed_by_the_way_that_goes_on():
    line = usual_path(ROWS)
    assert line.startswith("Usual path: steps 2 → 3 → 6 again and again → 7 → done."), line
    assert "(The arrows follow the commonest result of each step that does not give the item up; the plan loops" in line
    assert line.endswith(" At step 3, ≈75% of the ways on give the item up for the restart at step 5 (it starts again at step 2); the arrows follow the item that goes on."), line


def test_a_step_whose_every_way_on_restarts_keeps_the_restart_loop():
    rows = [*ROWS[:2], _row(3, "Fracturing Orb", _out(1.0, 5, "give the item up and start again: step 5")), *ROWS[3:]]
    line = usual_path(rows)
    assert line.startswith("Usual path: steps 2 → 3 → 5 → back to 2."), line
    assert "give the item up for the restart" not in line


def test_a_loop_with_no_restart_is_said_as_before():
    rows = [*ROWS[:2], _row(3, "Fracturing Orb", _out(0.25, 6), _out(0.75, 2)), *ROWS[3:]]
    line = usual_path(rows)
    assert line.startswith("Usual path: steps 2 → 3 → back to 2. (The arrows follow the commonest result of each step, so"), line


def test_the_share_given_up_counts_every_restart_way_of_the_step():
    rows = [*ROWS[:2], _row(3, "Fracturing Orb", _out(0.25, 6), _out(0.45, 5), _out(0.30, 4)), _row(4, "Restart: buy the base again", then=("then go to step 2", 2)), ROWS[4], *ROWS[5:]]
    line = usual_path(rows)
    assert "At step 3, ≈75% of the ways on give the item up for the restart at step 5 (it starts again at step 2)" in line, line
