"""A round that began with no plan and ended with one on a bound not complete does not end the growth (#2259, `_rounds.widen`).

Main ended the growth after any growth round whose bound's build did not complete "because the sets the plan names are past what its share
builds": a statement about a step's sets. A round that began with no plan (the seed) read no step, so nothing is past its share; its plan is
read like any plan in hand, from its dearest step's first piece. On a loaded machine a veiled seed's build stopped at its quarter, the round
gave way with 1,934.84 c, and the growth ended there, where the next round's first piece gives 1,262.33 c.

The G/H world of `test_growth.py` (its rounds on a hand-made search, `_rounds.widen`): the seed holds the base's tool alone and gives way
with its plan of 10 on a bound whose build did not complete; the step that waits for A and B names G and H, whose round gives 2. The belt
of the planner's entry grows no round past its seed (its seed holds every adder its target names), so the case is the hand-made search's.
"""

from types import SimpleNamespace

from test_growth import _g_h_world, _Plan

from crafting_system.planner import _rounds
from crafting_system.planner._growth import Grower

CUT = "the time limit of 75 seconds was reached"


def _run(step_cut: bool):
    table, offers, plan_of = _g_h_world()
    seen = []

    def run(chosen, call):
        labels = tuple(sorted(offer.label for offer in chosen))
        seen.append(labels)
        plan = plan_of(chosen)
        if labels == ("base",) or (step_cut and len(labels) == 3):  # the round's bound's build did not complete
            return _Plan(**{**vars(plan), "search": SimpleNamespace(lower=1.0, bound_stopped=CUT), "cut": True})
        if call.upper is not None and plan.mean_remaining >= call.upper:
            raise _rounds.Beaten(call.upper)
        return plan

    def ended(plan):
        if getattr(plan, "cut", False):
            return (_rounds.STOPPED, "its search made a plan, it had used its share") if plan.mean_remaining > 2.0 else (_rounds.STOPPED, CUT)
        return (_rounds.CLOSED, "")

    grower = Grower(table, ())
    grower.seed = lambda: ((0,), "the seed")
    groups = (_rounds.Group((0, 1, 2), ("all",), frozenset({"junk"})),)
    widened = _rounds.widen(
        groups, offers, run, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining, ended=ended,
        left=lambda: None, clock_now=lambda: 0.0, grow=grower,
    )  # fmt: skip
    return widened, seen


def test_a_seed_that_ended_with_a_plan_on_a_bound_not_complete_does_not_end_the_growth_its_plan_is_read():
    widened, seen = _run(step_cut=False)
    seed, grown = widened.records[0], widened.records[1]
    assert seed.growth == "the seed" and seed.status == _rounds.STOPPED and "the growth of the methods ended here" not in seed.reason
    assert seen[1] == ("G", "H", "base") and grown.growth.startswith("the plan's dearest step not yet read")  # its dearest step's piece
    assert widened.plan.mean_remaining == 2.0


def test_a_step_s_round_whose_build_did_not_complete_still_ends_the_growth():
    widened, _seen = _run(step_cut=True)
    step = widened.records[1]
    assert step.growth.startswith("the plan's dearest step not yet read") and step.status == _rounds.STOPPED
    assert "the growth of the methods ended here" in step.reason and "build did not complete" in step.reason
