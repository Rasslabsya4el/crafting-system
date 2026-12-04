"""#1944: one round's time past its share takes at most half of the next round's share (`_rounds.NEXT_KEEPS`); the rest comes off the rounds
after it. On a hand clock: no time a machine takes decides anything."""

from types import SimpleNamespace

import pytest

from crafting_system.budget import Budget
from crafting_system.planner import _plan, _rounds

GROUPS = tuple(_rounds.Group((i,), (kind,), frozenset({"junk", kind})) for i, kind in enumerate("abc"))


def _widen(overrun: float):
    """Three rounds on a clock of 600 s: round 1 (a) makes the first plan and takes its share plus `overrun`; the calls of rounds 2 and 3."""
    now, calls = [0.0], []

    def run(chosen, call):
        calls.append((chosen, call, now[0]))
        if chosen == ("a",):
            now[0] += 200.0 + overrun  # its share: 600 s over the 3 rounds left
        else:
            now[0] += 1.0
        return SimpleNamespace(search=SimpleNamespace(lower=1.0, touched=1), mean_remaining=100.0 if chosen == ("a",) else 90.0)

    _rounds.widen(
        GROUPS, tuple("abc"), run, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.CLOSED, ""), left=lambda: 600.0 - now[0], clock_now=lambda: now[0],
    )  # fmt: skip
    return calls


def test_a_round_that_ran_over_its_share_takes_at_most_half_of_the_next_round_s_share():
    # Round 1 has no plan in hand and gives way at its share once it holds one (`Share`): 200 s. It ran 300 s past it, to 500 s. Round 2
    # then shares the 100 s left with round 3: 50 s; had round 1 kept to its share it would have had 400 / 2 = 200 s, and it keeps at least
    # half of that, 100 s, all the time left (`RoundCall.floor`)
    calls = _widen(300.0)
    (_, second, began), (_, third, _) = calls[1], calls[2]
    assert began == 500.0 and second.floor == pytest.approx(100.0) and second.searches == 2
    assert third.floor is None  # round 2 kept to its share: nothing of round 1's overrun reaches round 3's floor
    # an overrun of 100 s: round 2's share, 300 / 2 = 150 s, is already more than half of 200 s: the floor changes nothing
    calls = _widen(100.0)
    assert calls[1][1].floor == pytest.approx(100.0)
    clock = SimpleNamespace(budget=Budget(seconds=600.0), left=lambda: 300.0)
    assert _plan.search_net(clock, 2, held=True, floor=100.0).seconds == pytest.approx(150.0)
    # no overrun: no floor
    assert _widen(0.0)[1][1].floor is None


def test_the_floor_raises_a_share_within_the_time_left_and_the_room_past_it_keeps_half_of_what_is_after():
    # 100 s left, 2 rounds: a share of 50 s; a floor of 80 s raises it to 80 s, and the room a nearly done build or a falling plan may take
    # past it (`Net.late`) is at most half of the 20 s after it: 10 s, a late of 1/8. A floor above the time left gives all of it, and no room.
    clock = SimpleNamespace(budget=Budget(seconds=600.0), left=lambda: 100.0)
    plain, raised, whole = (_plan.search_net(clock, 2, held=True, floor=floor) for floor in (None, 80.0, 500.0))
    assert (plain.seconds, plain.late) == (50.0, 0.5)
    assert (raised.seconds, raised.late) == (80.0, pytest.approx(0.125))
    assert (whole.seconds, whole.late) == (100.0, 0.0)
    assert _plan.search_net(clock, 2, floor=80.0).late == 0.0  # no plan in hand: no room past the share, floor or not


def test_counted_in_states_no_round_has_a_floor():
    now, calls = [0.0], []

    def run(chosen, call):
        calls.append(call)
        now[0] += 1000.0  # the clock moves; a run counted in states reads none of it
        return SimpleNamespace(search=SimpleNamespace(lower=1.0, touched=10), mean_remaining=100.0 if chosen == ("a",) else 90.0)

    _rounds.widen(
        GROUPS, tuple("abc"), run, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.CLOSED, ""), left=lambda: pytest.fail("counted in states: no time read"), clock_now=lambda: now[0],
        meter=_rounds.StatesMeter(600),
    )  # fmt: skip
    assert [call.floor for call in calls] == [None, None, None]


def test_the_search_s_minimum_never_passes_the_round_s_room_and_a_floors_call_keeps_none():
    # `_envelope_plan.search_seconds`: a share of 10 s with room for a quarter more (`late` 0.25, a room of 12.5 s). A build and problem that
    # took 12 s leave the search what is left of the room, 0.5 s, not its minimum of 5 s (OR-40); one that took 4 s leaves 6 s, more than
    # the minimum; one that took 8 s leaves 4.5 s of the room, less than the minimum; one that took 6 s leaves the minimum, 5 s. A floors call
    # (`Net.search_after` False) keeps no minimum: its build keeps its whole net.
    from crafting_system.planner import _envelope, _envelope_plan

    net = _envelope.Net(seconds=10.0, held=True, late=0.25)
    assert [_envelope_plan.search_seconds(net, used) for used in (12.0, 4.0, 8.0, 6.0)] == [0.5, 6.0, 4.5, 5.0]
    floors = _envelope.Net(seconds=10.0, held=True, late=0.25, search_after=False)
    assert _envelope_plan.keeps(net) == 0.5 and _envelope_plan.keeps(floors) == 0.0
    assert _envelope_plan.build_net(net) == 7.5 and _envelope_plan.build_net(floors) == 10.0
