"""#2141 (board H104): a plan found sooner must not make the answer dearer (`_rounds.widen`, the last round that holds every offer).

A group searched with a plan in hand that it cannot beat is set aside: no later round holds it. The same group searched before any plan closes
into the base. So, on one code, the base a later group is searched on hung on the minute the first plan appeared, and the only round that held
the set-aside groups with the rest again was due only when every round so far had closed, which a heavy craft never sees (a round gives way,
or its share stops it). The control craft gave 27,612 c or 82,892 c in one hour by how busy the machine was: a middling plan in hand sooner,
seven later groups each searched without a set-aside one ended at once, and the run stopped at minute 45 of 60.

Through the planner's entry, on the hand-worked belt of `test_planner_blocking_crafts.py` (its module text: an Exalted Orb alone costs
16e/3 + 2S, after the filler craft 3(c + e) + 2S), at S = 0.1, e = 0.75 and an Orb of Alteration at c = 0.05, with the Chaos Orb (1 c): the
cheapest plan of Chaos alone is 3.29 (searched), of Chaos and the Exalted Orb 3.1985 (searched), and with the bench crafts 3(0.8) + 0.2 = 2.60.
Three groups in this order: the Chaos Orb, the bench crafts, the Exalted Orb. The Chaos round stands for a heavy craft's first round: on a quiet
machine it makes its plan and its share stops it there (it does not close); on a busy one its build is not complete within its share and it
gives way with no plan, running again once a plan is in hand.
"""

import dataclasses

import pytest
from test_planner_blocking_crafts import _prices, belt, data  # noqa: F401 (the fixture)
from test_planner_blocking_crafts import TARGET

from crafting_system.planner import PlanSettings, _growth, _rounds, plan_target
from crafting_system.planner import _plan as planner_plan
from crafting_system.planner._envelope import YIELDED

S, E, C = 0.1, 0.75, 0.05
METHODS = ("chaos-orb", "exalted-orb", "bench-craft")
DEAR, CHEAP = 3.198471519647009, 3 * (C + E) + 2 * S  # Chaos then the Exalted Orb (searched); the filler first, then the Exalted Orb
STOP = "the memory net of 12,288 MB was reached"


def _labels(offers) -> set[str]:
    return {offer.label for offer in offers}


@pytest.fixture
def belt_in_three(tmp_path, data, monkeypatch):  # noqa: F811
    """The belt with the three groups in their order; returns a function that plans it on a quiet or a busy machine, the last round that
    holds every offer stopped by its net when asked."""
    path = tmp_path / "belt.yaml"
    path.write_text(TARGET, encoding="utf-8")
    target = belt(path, data, METHODS)
    prices = _prices(C)
    prices.prices["Exalted Orb"] = dataclasses.replace(prices.prices["Exalted Orb"], chaos=E)
    real_make, real_end = planner_plan._make_plan, planner_plan.round_end
    machine = {"busy": False, "last_stopped": False}
    chaos_rounds = []

    def three(offers, named, added):
        kinds = {"chaos": [], "bench": [], "exalt": []}
        for i, offer in enumerate(offers):
            kinds["chaos" if offer.label == "Chaos Orb" else "exalt" if offer.label == "Exalted Orb" else "bench"].append(i)
        return tuple(_rounds.Group(tuple(positions), (kind,), frozenset({"junk", kind})) for kind, positions in kinds.items())

    def make(*args, round_call=None, offers=None, **kwargs):
        if round_call is not None and not round_call.floors:
            labels = _labels(offers or ())
            if labels == {"Chaos Orb"}:
                chaos_rounds.append(round_call)
                if machine["busy"] and len(chaos_rounds) == 1:  # its build not complete within its share: it gives way with no plan (#1268)
                    raise _rounds.Stopped(YIELDED, None)
            elif machine["last_stopped"] and {"Chaos Orb", "Exalted Orb"} <= labels and any("Filling" in label for label in labels):
                raise _rounds.Stopped(STOP, 1.0)  # the round of every offer meets its net (#1091's case)
        return real_make(*args, round_call=round_call, offers=offers, **kwargs)

    def end(plan):
        status, reason = real_end(plan)
        if _labels(plan.offers) <= {"Chaos Orb", "restart"} and status == _rounds.CLOSED:
            return _rounds.STOPPED, "its share of the time ended its search"  # a heavy first round does not close
        return status, reason

    monkeypatch.setattr(_growth, "GROWS", False)
    monkeypatch.setattr(_rounds, "round_groups", three)
    monkeypatch.setattr(_rounds, "by_floor", lambda groups, figure: list(groups))  # the order as given
    monkeypatch.setattr(planner_plan, "_make_plan", make)
    monkeypatch.setattr(planner_plan, "round_end", end)

    def plan_on(busy: bool, last_stopped: bool = False):
        machine.update(busy=busy, last_stopped=last_stopped)
        chaos_rounds.clear()
        return plan_target(data, target, prices, PlanSettings(recipe_starts=False, start_price=S, solver="envelope", methods=METHODS))

    return plan_on


def test_a_plan_found_sooner_does_not_make_the_answer_dearer(belt_in_three):
    busy = belt_in_three(busy=True)
    assert busy.mean_remaining == pytest.approx(CHEAP, rel=1e-9)  # the bench round made the first plan and joined the base
    quiet = belt_in_three(busy=False)
    assert quiet.mean_remaining <= busy.mean_remaining * (1.0 + 1e-9)
    assert quiet.mean_remaining == pytest.approx(CHEAP, rel=1e-9)  # main: 3.1985, the bench crafts set aside and never searched again
    chaos, bench, exalt, last = quiet.search.widening
    assert chaos.status == _rounds.STOPPED and chaos.carried  # the round that keeps the old last round from being due
    assert bench.status in (_rounds.CLOSED, _rounds.BEATEN) and bench.offers == 5  # searched against the 3.29 in hand: set aside ...
    assert exalt.offers == 2 and exalt.upper == pytest.approx(DEAR, rel=1e-6)  # ... so the Exalted Orb was searched without them
    assert last.offers == 6 and last.status == _rounds.CLOSED and last.upper == pytest.approx(CHEAP, rel=1e-9)  # every offer, at the end
    assert bench.carried and bench.closed  # the last round held its group with every offer and closed
    assert not quiet.search.exact  # the Chaos round did not close: no proof over every method is claimed


def test_a_last_round_of_every_offer_that_meets_its_net_leaves_the_plan_in_hand(belt_in_three):
    quiet = belt_in_three(busy=False, last_stopped=True)
    assert quiet.mean_remaining == pytest.approx(DEAR, rel=1e-6)  # what main answers: no dearer
    last = quiet.search.widening[-1]
    assert last.offers == 6 and last.status == _rounds.STOPPED and last.reason == STOP
    assert not quiet.search.widening[1].closed  # the bench crafts stay set aside: nothing proved their plans with the Exalted Orb


def _widen(run, groups, offers, left=lambda: 600.0):
    return _rounds.widen(
        groups, offers, run, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: plan.ended, left=left, clock_now=lambda: 0.0,
    )  # fmt: skip


def _plan(cost: float, ended=(_rounds.CLOSED, "")):
    from types import SimpleNamespace

    return SimpleNamespace(search=SimpleNamespace(lower=cost, touched=1), mean_remaining=cost, ended=ended)


GROUPS = tuple(_rounds.Group((i,), (kind,), frozenset({"junk", kind})) for i, kind in enumerate("mgh"))
GAVE = (_rounds.STOPPED, "its search made a plan")


def test_after_a_round_that_gave_way_the_set_aside_groups_meet_in_a_last_round_of_every_offer():
    # m makes the plan of 10 and gives way; g and h each beat nothing with m, and cost 2 together (the module text's G and H)
    seen = []

    def run(chosen, call):
        seen.append(chosen)
        if chosen == ("m",):
            return _plan(10.0, GAVE)
        if set(chosen) >= {"g", "h"}:
            return _plan(2.0)
        raise _rounds.NoPlan("no plan cheaper than the plan in hand")  # closed with no plan of its own: g is set aside

    widened = _widen(run, GROUPS, tuple("mgh"))
    assert seen == [("m",), ("m", "g"), ("m", "h"), ("m", "g", "h")] and widened.plan.mean_remaining == 2.0
    assert [record.offers for record in widened.records] == [1, 2, 2, 3] and widened.records[-1].kinds == ("g",)  # (h, the last of the queue, joined the base)
    assert all(record.carried for record in widened.records[1:])  # the last round closed with every offer
    assert not _rounds.all_closed(widened.records)  # the first round did not close: nothing proved over every method


def test_a_round_stopped_after_lowering_the_plan_is_held_by_the_last_round_only_while_time_is_left():
    # m makes the first plan (closed); g lowers it to 8 and its share stops it: carried, in no later round's base; h cannot beat 8
    seen, clock = [], [600.0]

    def run(chosen, call):
        seen.append(chosen)
        if chosen == ("m",):
            return _plan(10.0)
        if chosen == ("m", "g"):
            clock[0] -= 300.0
            return _plan(8.0, (_rounds.STOPPED, "its share ended its search"))
        if chosen == ("m", "h"):
            raise _rounds.NoPlan("no cheaper plan")
        return _plan(5.0)

    widened = _widen(run, GROUPS, tuple("mgh"), left=lambda: clock[0])
    assert seen[-1] == ("m", "g", "h") and widened.plan.mean_remaining == 5.0  # every offer, in a last round
    seen.clear()
    clock[0] = 600.0

    def spent(chosen, call):  # the same rounds, and h's round uses the last of the time: no round after it, and no line for one
        if chosen == ("m", "h"):
            clock[0] = 0.0
        return run(chosen, call)

    widened = _widen(spent, GROUPS, tuple("mgh"), left=lambda: clock[0])
    assert seen == [("m",), ("m", "g"), ("m", "h")] and widened.plan.mean_remaining == 8.0 and len(widened.records) == 3


def test_a_last_round_that_misses_a_group_a_refusal_set_aside_does_not_count_the_set_aside_groups_closed():
    # b is refused, and c after it: b leaves the base (#1080). d is beaten with the plan in hand and set aside; e, the queue's last, is beaten
    # and joins the base. The last round holds d with the base (a, c, e) but not b: it closes, yet a plan joining d with b was in no round,
    # so d stays set aside, named with its figure
    groups = tuple(_rounds.Group((i,), (kind,), frozenset({"junk", kind})) for i, kind in enumerate("abcde"))
    seen = []

    def run(chosen, call):
        seen.append(chosen)
        if "b" in chosen:
            raise ValueError("the policy is improper")
        if chosen == ("a",):
            return _plan(10.0)
        raise _rounds.Beaten(10.0, None)

    widened = _widen(run, groups, tuple("abcde"))
    assert seen[-1] == ("a", "c", "d", "e") and widened.records[-1].status == _rounds.BEATEN
    assert not widened.records[3].carried and not widened.records[3].closed and not _rounds.all_closed(widened.records)
