"""A round its share stopped after it lowered the plan in hand is set aside, and the last round holds it again with every offer (#2336, OR-13,
OR-39, OR-59, `_rounds.widen`).

Before #2336 such a round (not the one that made the first plan) was neither in the base nor set aside: no later round held its offers, though
the plan in hand was made of them, and the closing round that holds the set-aside groups was never due (`_rounds._all_ended` read the
round as open). A later round then ended at once, beaten by a plan it could not hold, and its line said it held "the methods of the rounds
before it". The control craft of #2336 (run B): the side-swap round closed and joined the base; the Exalted Orb round (base and the Exalted
Orb, 4 offers) was stopped with a plan of 1.097 X; the Annulment round (base and the Orb of Annulment, 4 offers: no Exalted Orb) ended at once
"no plan with these methods costs less than 1.097 X", while the plan of essence, Exalted Orb and Orb of Annulment costs X.

The world here is that run's shape, on hand-worked numbers, a run with no net: offer 0 the essence (its plan costs 20), offer 1 the side-swaps
(15), offer 2 the Exalted Orb (with the base: 10.97, its round stopped by its share), offer 3 the Orb of Annulment (no plan of it with the base
under 10.97), offer 4 a group beaten by every plan; any round that holds offers 2 and 3 together finds the plan of 10.
"""

from dataclasses import replace
from types import SimpleNamespace

from crafting_system.planner import _rounds

KINDS = ("essence", "side-swap", "exalted", "annulment", "fossil")
GROUPS = tuple(_rounds.Group((i,), (kind,), frozenset({"junk"})) for i, kind in enumerate(KINDS))


def _plan(cost: float, stopped: bool = False):
    return SimpleNamespace(search=SimpleNamespace(lower=cost - 1.0, touched=None), mean_remaining=cost, stopped=stopped)


def _world():
    seen = []

    def search(chosen, call):
        seen.append(chosen)
        if 2 in chosen and 3 in chosen:
            return _plan(10.0)
        if chosen == (0,):
            return _plan(20.0)
        if chosen == (0, 1):
            return _plan(15.0)
        if chosen == (0, 1, 2):
            return _plan(10.97, stopped=True)  # its share stopped it after it lowered the plan
        if chosen == (0, 1, 3):
            raise _rounds.Beaten(10.97)  # a true figure over its own offers: no plan of the essence, the side-swaps and Annulment under 10.97
        raise _rounds.Beaten(call.upper)

    widened = _rounds.widen(
        GROUPS, tuple(range(len(GROUPS))), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.STOPPED, "the time limit of its share was reached") if plan.stopped else (_rounds.CLOSED, ""),
        left=lambda: None, clock_now=lambda: 0.0,
    )  # fmt: skip
    return widened, seen


def test_a_round_stopped_after_lowering_the_plan_is_set_aside_and_the_last_round_finds_the_cheaper_plan():
    widened, seen = _world()
    assert seen[:5] == [(0,), (0, 1), (0, 1, 2), (0, 1, 3), (0, 1, 4)]
    exalted = widened.records[2]
    assert exalted.status == _rounds.STOPPED and exalted.upper == 10.97
    # before #2336: carried, never held again, and the answer stayed at 10.97 with no round holding the Exalted and the Annulment Orb together
    assert seen[-1] == (0, 1, 2, 3, 4)  # the closing round holds the set-aside groups with the base: every offer
    assert widened.plan.mean_remaining == 10.0
    assert exalted.held_again and exalted.closed  # the closing round held its offers again and closed (here it made the answer)


def test_no_round_says_it_held_the_methods_of_a_round_set_aside_before_it():
    widened, _ = _world()
    annulment = widened.records[3]
    assert annulment.status == _rounds.BEATEN and annulment.lower == 10.97
    line = _rounds.round_line(4, replace_carried(annulment))
    assert "no plan with them costs less than 10.97 Chaos" in line
    assert "the methods of the rounds before it;" not in line  # it did not hold the Exalted Orb round's offers
    assert "with the methods carried from the rounds before it, not those of a round set aside" in line


def replace_carried(record):
    """The record as it stood before the closing round relabelled it (set aside, not yet held again)."""
    return replace(record, carried=False, held_again=False)
