"""A start option searched in rounds stops at the answer's total as one searched at once does (#2155; OR-13, OR-39, OR-40).

`_starts.break_even` plans a start option with no price as if bought at the answer's total, with `make_plan(beaten_at=total)`: a search whose
lower figure reaches that total ends at once (`_envelope.Beaten`) and the plan at the lowest price gets the time (#2152). Before #2155 that
figure reached the search only when the offers were searched at once; a start whose offers split into rounds (`_plan.widened_plan`, every
default method on the toy boots of `test_break_even_shares_2152`) searched each round on to its share. Now each round's search stops at the
lower of its plan in hand and the caller's figure (`_plan.held_figure`), and rounds that were all beaten by the caller's figure end the run as
`Beaten`, not as "no plan".
"""

from test_break_even_shares_2152 import SPEED, price_file, target, TOY

import crafting_system.cli  # noqa: F401 - names the presenter of plans (`planner.present_with`, issue #882)
from crafting_system.budget import Budget, running
from crafting_system.planner import _rounds, _starts
from crafting_system.planner import _plan as plan_module
from crafting_system.planner._envelope import Beaten
from crafting_system.planner._fractured_starts import fractured_mod_starts
from crafting_system.planner._plan import beaten_by_caller, held_figure
from crafting_system.planner._start_options import StartContext


# The answer's total the toy is bought at. Since #656 (#2248) the bought fractured boots are drawn first (OR-43) and the plan at the lowest
# price costs 0.813 c with the listing's bound (#2207), 2.46 c without it: a total of 1 c no longer lies under it, so the row is worked out
# only under a total below both, 0.5 c (was 1 c).
TOTAL = 0.5


def test_a_start_option_searched_in_rounds_whose_bound_reaches_the_answer_is_not_searched_on(monkeypatch):
    """The real search, every default method (rounds) on the toy boots: bought at a total of `TOTAL` Chaos, every round's bound at the start
    already shows that no plan of its offers costs less, so each ends knowing the start alone, the run ends as `Beaten`, and the row is worked
    out by the plan at the lowest price."""
    calls, widened = [], []
    real, real_widen = _starts.make_plan, _rounds.widen

    def spy(*args, **kwargs):
        try:
            plan = real(*args, **kwargs)
        except Beaten as stop:
            calls.append(("beaten", kwargs["start_price_of"].chaos, stop.states))
            raise
        calls.append(("plan", kwargs["start_price_of"].chaos, plan.mean_remaining))
        return plan

    def widen_spy(*args, **kwargs):
        found = real_widen(*args, **kwargs)
        widened.append(found.records)
        return found

    monkeypatch.setattr(_starts, "make_plan", spy)
    monkeypatch.setattr(_rounds, "widen", widen_spy)
    (candidate,) = [each for each in fractured_mod_starts(StartContext(TOY, target(), price_file())).candidates if each.key == f"fractured:{SPEED}"]
    with running(Budget.in_states(2_000_000).start()) as run:  # counted in states, so each round says the states it knew
        (row,) = _starts.break_evens_in_shares(TOY, target(), price_file(), [candidate], TOTAL, methods=None)
    assert run.bindings == []

    (first, second) = calls
    assert first[:2] == ("beaten", TOTAL)
    rounds = widened[0]
    assert len(rounds) > 1 and beaten_by_caller(rounds)  # searched in rounds, each beaten by the total or with no plan of its offers at all
    # since #656 (#2248) the bought fractured start is a listing whose other mods are drawn first (OR-43), and the draw alone may already finish
    # the item, so every round has a plan to bound: each is beaten by the total (before #656 the rounds that could not reach the goal from the
    # clean item ended with no plan)
    assert {record.status for record in rounds} == {_rounds.BEATEN}
    assert all((record.states or 0) <= 1 for record in rounds) and first[2] <= len(rounds)  # no state past the start known
    assert second[0] == "plan" and second[1] == _starts.LOWEST_PRICE and second[2] > TOTAL
    assert row.break_even == 0.0


def test_the_figure_a_round_stops_at_is_the_lower_of_its_plan_in_hand_and_the_caller_s():
    assert held_figure(None, None) is None
    assert held_figure(5.0, None) == 5.0 and held_figure(None, 3.0) == 3.0 and held_figure(5.0, 3.0) == 3.0 and held_figure(2.0, 3.0) == 2.0


def test_only_rounds_that_each_showed_no_cheaper_plan_end_as_beaten():
    def record(status):
        return _rounds.RoundRecord(("chaos-orb",), 1, status, "", 1.0, None, 0.0)

    assert beaten_by_caller([record(_rounds.BEATEN), record(_rounds.NONE)])
    assert not beaten_by_caller([record(_rounds.NONE)])  # no plan at all is said as such
    assert not beaten_by_caller([record(_rounds.BEATEN), record(_rounds.STOPPED)])  # a stopped round proved nothing
    assert not beaten_by_caller([])
    assert plan_module.beaten_by_caller is beaten_by_caller


def test_a_total_above_the_start_s_plan_still_gives_its_plan_in_rounds():
    """At a total of 1,000 Chaos the rounds' plan (about 81 c of crafting) is below it: a plan comes back, never `Beaten`."""
    (candidate,) = [each for each in fractured_mod_starts(StartContext(TOY, target(), price_file())).candidates if each.key == f"fractured:{SPEED}"]
    with running(Budget.in_states(2_000_000).start()):
        (row,) = _starts.break_evens_in_shares(TOY, target(), price_file(), [candidate], 1_000.0, methods=None)

    assert row.mean_remaining is not None and 0.0 < row.mean_remaining < 1_000.0
    assert row.break_even == 1_000.0 - row.mean_remaining
