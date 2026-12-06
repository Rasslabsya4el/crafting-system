"""Rounds cut by their share run again in the time the run has left once the queue ends (#2298, OR-39, OR-40, OR-55, OR-59, `_rounds.widen`).

Before #2298 a round its share of the time cut, whose offers no later round held, was searched once for good: a run whose queue then ended
with time left ended early, and whether that round had finished hung on the machine's load (R11's hour: 387.04 and 392.03 c on main, 370.30 c
when its bench crafts' round ran again in the scratch test of `.claude/scratch/h114b`).

The worlds are hand-worked: offer 0 is the base, whose round makes the plan of 10; each other offer is a group of its own. The rounds'
searches are stand-ins that raise or return what a round does; the run has a time net whose clock never moves (600 s always left), so every
round shares the time and the queue ends with time left.
"""

from types import SimpleNamespace

import pytest

from crafting_system.planner import _rounds

LEFT = 600.0


def _plan(cost: float):
    return SimpleNamespace(search=SimpleNamespace(lower=cost, touched=None), mean_remaining=cost)


def _groups(*sizes: int):
    """The base (offer 0), then one group per size, each of that many offers, numbered on."""
    groups, at = [_rounds.Group((0,), ("base",), frozenset({"junk"}))], 1
    for n, size in enumerate(sizes):
        groups.append(_rounds.Group(tuple(range(at, at + size)), (f"g{n + 1}",), frozenset({"junk"})))
        at += size
    return tuple(groups), at


def _widen(groups, count, search, left=lambda: LEFT):
    return _rounds.widen(
        groups, tuple(range(count)), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.CLOSED, ""), left=left, clock_now=lambda: 0.0,
    )  # fmt: skip


def _world(rerun, first_lower=4.0, stop_words="the search stopped at the time limit of 150 s (150 s spent)"):
    """The base gives 10; offer 1's round (base and offer 1) is stopped by its share at `first_lower` the first time, and the second time
    does what `rerun(call)` does; offer 2's round is beaten by the plan in hand; the last round, of every offer, is stopped by its share."""
    seen, calls, tries = [], [], {"g1": 0}

    def search(chosen, call):
        seen.append(chosen)
        calls.append(call)
        if chosen == (0,):
            return _plan(10.0)
        if chosen == (0, 1, 2):
            raise _rounds.Stopped(stop_words, 3.0)
        if chosen == (0, 1):
            tries["g1"] += 1
            if tries["g1"] == 1:
                raise _rounds.Stopped(stop_words, first_lower)
            return rerun(call)
        raise _rounds.Beaten(call.upper)

    groups, count = _groups(1, 1)
    return groups, count, search, seen, calls


def test_a_round_its_share_cut_runs_again_in_the_time_left_and_its_cheaper_plan_is_the_answer():
    groups, count, search, seen, calls = _world(lambda call: _plan(6.0))
    widened = _widen(groups, count, search)
    # the queue (base, g1 stopped, g2 beaten), the last round of every offer (stopped in its share), then g1 again on the offers it held, then
    # the last round again (it holds the most offers, so it comes last)
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2), (0, 1), (0, 1, 2)]
    assert widened.plan.mean_remaining == 6.0
    rerun = widened.records[4]
    assert rerun.status == _rounds.CLOSED and rerun.kinds == ("g1",) and not rerun.carried and not rerun.closed
    assert "its round 2 ran again in the time the run had left after its last round" in rerun.reason
    assert "it ran again in the time left, as round 5" in widened.records[1].reason
    assert rerun.rerun == 1 and rerun.document()["rerun_of_round"] == 2 and "rerun_of_round" not in widened.records[1].document()
    assert _rounds.round_line(5, rerun).endswith("(with the methods round 2 held)")
    assert not _rounds.cut_by_share(rerun)  # a round runs again once
    assert calls[4].upper == 10.0 and calls[4].held and calls[4].searches == 2  # cut against the plan in hand; it shares the time left with the last round's rerun
    assert calls[5].upper == 6.0 and calls[5].searches == 1  # the last round again, cut against the rerun's cheaper plan, with all that is left
    assert not _rounds.all_closed(widened.records)  # a rerun proves its own offers only: nothing is said proved over every method


def test_a_rerun_never_makes_the_plan_dearer():
    groups, count, search, seen, _ = _world(lambda call: _plan(12.0))
    widened = _widen(groups, count, search)
    assert seen[-2:] == [(0, 1), (0, 1, 2)] and widened.plan.mean_remaining == 10.0
    assert widened.records[4].upper == 12.0  # its own plan is stated; the answer keeps the cheaper plan in hand


def test_a_rerun_ends_at_once_when_its_lower_figure_cannot_beat_the_plan_in_hand():
    groups, count, search, seen, calls = _world(lambda call: (_ for _ in ()).throw(_rounds.Beaten(call.upper)))
    widened = _widen(groups, count, search)
    assert seen[-2:] == [(0, 1), (0, 1, 2)] and calls[4].upper == 10.0
    assert widened.records[4].status == _rounds.BEATEN and widened.plan.mean_remaining == 10.0


def test_a_cut_round_whose_stated_figure_already_reaches_the_plan_in_hand_is_not_run_again():
    # on the same offers a rerun's plan costs no less than the figure its round stated: 10, the plan in hand's. It is read as beaten instead
    groups, count, search, seen, _ = _world(lambda call: _plan(6.0), first_lower=10.0)
    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2)]
    assert widened.records[1].status == _rounds.BEATEN and widened.records[1].beaten_later


def test_nothing_runs_again_when_no_round_was_cut():
    seen = []

    def search(chosen, call):
        seen.append(chosen)
        if chosen == (0,):
            return _plan(10.0)
        raise _rounds.Beaten(call.upper)

    groups, count = _groups(1, 1)
    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2)]  # the last round of every offer closes: every round closed
    assert _rounds.all_closed(widened.records) and len(widened.records) == 4


def test_nothing_runs_again_with_no_time_net_or_no_time_left():
    groups, count, search, seen, _ = _world(lambda call: _plan(6.0))
    widened = _widen(groups, count, search, left=lambda: None)  # no time net: no share cut anything
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2)] and widened.plan.mean_remaining == 10.0
    groups, count, search, seen, _ = _world(lambda call: _plan(6.0))
    widened = _widen(groups, count, search, left=lambda: LEFT if len(seen) < 4 else 0.0)  # the last round used the time up
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2)] and widened.plan.mean_remaining == 10.0
    assert [record.status for record in widened.records].count(_rounds.UNTRIED) == 0  # a rerun not reached is no round of its own


@pytest.mark.parametrize("words", [
    "the search stopped at the memory limit of 6,144 MB (6,200 MB held)",  # `budget.Binding.words`
    "the process held 10,000 MB, the limit is 5,000 MB",  # `_envelope.Search._memory_words`
    "the process held 1,000 MB and the pricing of the plan after the stop takes about 1 MB more, the limit is 1,001 MB",
    "this process and its workers held 7,000 MB, the limit is 6,144 MB; the workers were stopped",  # `parallel`'s workers' net
    "the search stopped at the time limit of 150 s; the bound's build it cut with was stopped too: the process held 9 MB, the limit is 8 MB",
])
def test_a_round_the_memory_net_stopped_is_not_run_again(words):
    groups, count, search, seen, _ = _world(lambda call: _plan(6.0), stop_words=words)
    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2)] and widened.plan.mean_remaining == 10.0
    assert not _rounds.cut_by_share(widened.records[1])


def test_a_round_stopped_after_lowering_the_plan_runs_again():
    # #2141's second finding: a round its share stopped after it lowered the plan joins no base; its group is in no later round. Since #2336
    # it is set aside, so the closing round holds it again with every offer; that round's share stops it here too, and the round runs again
    # once the queue ends
    seen = []

    def search(chosen, call):
        seen.append(chosen)
        if chosen == (0,):
            return _plan(10.0)
        if chosen == (0, 1, 2):
            raise _rounds.Stopped("the search stopped at the time limit of 150 s", 2.0)
        if chosen == (0, 1):
            return SimpleNamespace(search=SimpleNamespace(lower=2.0, touched=None), mean_remaining=8.0 if seen.count((0, 1)) == 1 else 5.0, cut=True)
        raise _rounds.Beaten(call.upper)

    groups, count = _groups(1, 1)
    widened = _rounds.widen(
        groups, tuple(range(count)), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.STOPPED, "the search stopped at the time limit of 150 s") if getattr(plan, "cut", False) else (_rounds.CLOSED, ""),
        left=lambda: LEFT, clock_now=lambda: 0.0,
    )  # fmt: skip
    assert seen == [(0,), (0, 1), (0, 2), (0, 1, 2), (0, 1), (0, 1, 2)] and widened.plan.mean_remaining == 5.0


def test_the_reruns_go_fewest_offers_first_and_share_the_time_left():
    # g1 holds 3 offers and stated the lowest figure (1, a weak build's); g2 holds 1 offer and stated 8. Lowest figure first would run the
    # biggest model first; fewest offers first runs g2 first, with half the time left (two reruns left), then g1 with all that is left
    groups, count = _groups(3, 1)
    big, small = groups[1].positions, groups[2].positions
    seen, calls, tries = [], [], {}

    def search(chosen, call):
        seen.append(chosen)
        calls.append(call)
        if chosen == (0,):
            return _plan(10.0)
        tries[chosen] = tries.get(chosen, 0) + 1
        if chosen == (0, *big):
            raise _rounds.Stopped("the search stopped at the time limit of 150 s", 1.0)
        if chosen == (0, *small):
            if tries[chosen] == 1:
                raise _rounds.Stopped("the search stopped at the time limit of 150 s", 8.0)
            return _plan(9.0)
        raise AssertionError(chosen)  # g2's round is stopped, so the last round of every offer is never due

    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, *big), (0, *small), (0, *small), (0, *big)]
    assert [call.searches for call in calls[-2:]] == [2, 1]
    assert calls[-1].upper == 9.0  # the small rerun's cheaper plan cuts the big one's prices
    assert widened.plan.mean_remaining == 9.0
    assert _rounds.rerun_order([1, 2], widened.records, 10.0) == [2, 1]
    # the time ends after the first rerun: the second is not run, and is no round "not tried" of its own (its round says how it was cut)
    seen.clear(), calls.clear(), tries.clear()
    widened = _widen(groups, count, search, left=lambda: LEFT if len(seen) < 4 else 0.0)
    assert seen == [(0,), (0, *big), (0, *small), (0, *small)] and len(widened.records) == 4 and _rounds.UNTRIED not in [record.status for record in widened.records]


def test_rerun_order_skips_what_reaches_the_plan_within_the_gap_and_breaks_ties_by_figure_then_place():
    record = lambda offers, lower: _rounds.RoundRecord(("x",), offers, _rounds.STOPPED, "stopped", lower, None, 0.0, carried=False)  # noqa: E731
    records = [record(5, 3.0), record(2, 6.0), record(2, 4.0), record(2, 9.95), record(2, None)]
    assert _rounds.rerun_order(range(5), records, 10.0) == [4, 2, 1, 3, 0]  # no figure first among equals: nothing is known it cannot gain
    assert _rounds.rerun_order(range(5), records, 10.0, gap=0.01) == [4, 2, 1, 0]  # 9.95 reaches 10 within 1%
    assert _rounds.rerun_order(range(5), records, None) == [4, 2, 1, 3, 0]


# The closing round (#1095) at the queue's end: one share of the time left with the reruns waiting behind it, not all of it (#2298)


def _closing_world(cut: int, closing, reruns=lambda chosen, call: _plan(6.0)):
    """The base gives 10; `cut` groups of one offer each are stopped by their share at 4 the first time (their reruns do what `reruns` does);
    two more groups are beaten, so every round ended and the closing round of every offer is due. It does what `closing(call, nth)` does on
    its `nth` run (from 1)."""
    groups, count = _groups(*([1] * (cut + 2)))
    every = tuple(range(count))
    seen, calls, tries = [], [], {}

    def search(chosen, call):
        seen.append(chosen)
        calls.append(call)
        tries[chosen] = tries.get(chosen, 0) + 1
        if chosen == (0,):
            return _plan(10.0)
        if chosen == every:
            return closing(call, tries[chosen])
        if chosen in ((0, count - 2), (0, count - 1)):
            raise _rounds.Beaten(call.upper)
        if tries[chosen] == 1:
            raise _rounds.Stopped("the search stopped at the time limit of 150 s", 4.0)
        return reruns(chosen, call)

    return groups, count, every, search, seen, calls


def _stops(call, nth):
    raise _rounds.Stopped("the search stopped at the time limit of 300 s", 3.0)


@pytest.mark.parametrize("cut", [0, 1, 3])
def test_the_closing_round_has_one_share_of_the_time_left_with_the_rounds_waiting_to_run_again(cut):
    # T = 600 s left and n = `cut` rounds waiting: the closing round shares the time over n + 1 (600, 300, 150 s); with none waiting it has
    # all of it, as before #2298
    groups, count, every, search, seen, calls = _closing_world(cut, _stops)
    _widen(groups, count, search)
    at = seen.index(every)
    assert calls[at].searches == cut + 1 and calls[at].held and calls[at].upper == 10.0
    assert LEFT / calls[at].searches == {0: 600.0, 1: 300.0, 3: 150.0}[cut]


def test_with_no_round_waiting_the_closing_round_takes_all_the_time_and_is_not_run_again():
    groups, count, every, search, seen, calls = _closing_world(0, _stops)
    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, 1), (0, 2), every] and calls[-1].searches == 1
    assert widened.records[-1].carried and len(widened.records) == 4  # the run's own net cut it, not a share: nothing left to run it again in


def test_a_closing_round_that_ends_in_its_share_proves_the_plan_and_nothing_runs_again():
    for ends in (lambda call, nth: (_ for _ in ()).throw(_rounds.Beaten(call.upper)), lambda call, nth: _plan(10.0)):
        groups, count, every, search, seen, calls = _closing_world(3, ends)
        widened = _widen(groups, count, search)
        assert seen[-1] == every and seen.count(every) == 1 and calls[-1].searches == 4  # its share, and the run ends there
        assert _rounds.all_closed(widened.records) and widened.plan.mean_remaining == 10.0
        assert all(record.rerun is None for record in widened.records)


def test_a_closing_round_its_share_cut_is_set_aside_and_a_rerun_then_lowers_the_plan():
    groups, count, every, search, seen, calls = _closing_world(1, _stops)
    widened = _widen(groups, count, search)
    # base, g1 stopped, g2 and g3 beaten, the closing round stopped in its share (300 s), g1 again (6: cheaper), then the closing round again
    assert seen == [(0,), (0, 1), (0, 2), (0, 3), every, (0, 1), every]
    closing = widened.records[4]
    assert closing.status == _rounds.STOPPED and not closing.carried and not closing.closed  # set aside, as any round its share stopped
    assert "it ran again in the time left, as round 7" in closing.reason
    assert widened.plan.mean_remaining == 6.0 and calls[5].searches == 2 and calls[6].searches == 1 and calls[6].upper == 6.0
    assert widened.records[6].rerun == 4 and not widened.records[6].carried and not _rounds.all_closed(widened.records)


def test_the_closing_round_run_again_that_closes_gives_the_whole_proof():
    # stopped in its share, the closing round runs again last with what is left; there it closes: its proof covers every offer, as the
    # closing round's would have in its share
    groups, count, every, search, seen, calls = _closing_world(1, lambda call, nth: _stops(call, nth) if nth == 1 else _plan(6.0), reruns=lambda chosen, call: _plan(8.0))
    widened = _widen(groups, count, search)
    assert seen == [(0,), (0, 1), (0, 2), (0, 3), every, (0, 1), every]
    assert widened.plan.mean_remaining == 6.0 and _rounds.all_closed(widened.records)
    assert widened.records[4].held_again and widened.records[4].closed and widened.records[6].closed and widened.records[5].closed


def test_a_counted_run_with_no_round_waiting_is_unchanged():
    # counted in states (the records and goldens): the closing round with no round waiting has the whole states left, as before #2298
    groups, count, every, search, seen, calls = _closing_world(0, lambda call, nth: _plan(10.0))
    meter = _rounds.StatesMeter(1_000)
    widened = _rounds.widen(
        groups, tuple(range(count)), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.CLOSED, ""), left=lambda: LEFT, clock_now=lambda: 0.0, meter=meter,
    )  # fmt: skip
    assert seen == [(0,), (0, 1), (0, 2), every] and calls[-1].searches == 1 and calls[-1].states == 1_000
    assert _rounds.all_closed(widened.records) and len(widened.records) == 4


def test_a_closing_round_that_lowers_the_plan_and_is_cut_runs_again_and_its_closing_proves_the_plan():
    # cut by its share after it lowered the plan to 8, the closing round is not set aside (a round that lowered the plan never is) but no later
    # round held its offers: it runs again last, and closing there it proves the plan over every offer
    def closing(call, nth):
        return SimpleNamespace(search=SimpleNamespace(lower=3.0, touched=None), mean_remaining=8.0) if nth == 1 else (_ for _ in ()).throw(_rounds.Beaten(call.upper))

    groups, count, every, search, seen, calls = _closing_world(1, closing, reruns=lambda chosen, call: (_ for _ in ()).throw(_rounds.Beaten(call.upper)))
    widened = _rounds.widen(
        groups, tuple(range(count)), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.STOPPED, "the search stopped at the time limit of 300 s") if plan.mean_remaining == 8.0 else (_rounds.CLOSED, ""),
        left=lambda: LEFT, clock_now=lambda: 0.0,
    )  # fmt: skip
    assert seen == [(0,), (0, 1), (0, 2), (0, 3), every, (0, 1), every] and calls[4].searches == 2
    assert widened.plan.mean_remaining == 8.0 and widened.records[4].status == _rounds.STOPPED and widened.records[4].carried
    assert calls[6].upper == 8.0 and _rounds.all_closed(widened.records)


# A rerun starts only when its share is at least what its round had at its cut (audit 194 order 5: shares of 6 to 61 s against rounds cut at
# more than that; the one rerun that ever lowered a plan had 374 s for a round cut at 117 s)


def test_worth_rerunning_drops_what_its_share_would_cut_sooner_and_gives_its_time_to_the_others():
    # 660 s over three (the closing round's share with two reruns): 220 s, under g1's 300 s at its cut; g1 drops, and 660 s over two is 330 s
    assert _rounds.worth_rerunning([2, 1], [20.0, 300.0], 660.0, closing=True) == [2]
    assert _rounds.worth_rerunning([2, 1], [20.0, 300.0], 660.0) == [2, 1]  # 330 s each, without the closing round
    assert _rounds.worth_rerunning([2, 1], [20.0, 300.0], 30.0) == [2] and _rounds.worth_rerunning([2, 1], [20.0, 300.0], 15.0) == []
    assert _rounds.worth_rerunning([2, 1], [20.0, 300.0], None) == []
    # one at a time, the most first: the two rounds of 1,000 s drop, and the 350 s one then has all 900 s (all three at once: 300 s each)
    assert _rounds.worth_rerunning([1, 2, 3], [350.0, 1000.0, 1000.0], 900.0) == [1]
    assert _rounds.worth_rerunning([1, 2, 3], [350.0, 1000.0, 1000.0], 900.0, closing=True) == [1]


def test_a_rerun_whose_share_is_less_than_its_round_had_at_its_cut_does_not_start():
    # 1,000 s. base 10 s (plan 10), g1 (2 offers) cut at 300 s, g2 (1 offer) cut at 20 s, g3 beaten in 10 s: 660 s left at the queue's end.
    # Shared three ways (the closing round, g1, g2) each would get 220 s, under g1's 300 s: g1 drops, and the closing round has 330 s (two
    # shares). Cut there, it leaves 330 s: over g2, g1 and the closing round (110 s each) the closing round drops (330 s), then g1 (165 s
    # each, under 300): g2 runs again alone (it had 20 s) and lowers the plan to 6 in 20 s. 310 s are left: over g1 and the closing round
    # (155 s), the closing round drops, and g1 has all 310 s, over its 300 s: it starts (and makes 7, not cheaper). 290 s are then left
    # for the closing round, under its 330 s: it does not start
    now, seen, calls, tries = [0.0], [], [], {}
    groups = (_rounds.Group((0,), ("base",), frozenset()), _rounds.Group((1, 2), ("g1",), frozenset()), _rounds.Group((3,), ("g2",), frozenset()),
              _rounds.Group((4,), ("g3",), frozenset()))  # fmt: skip
    every = (0, 1, 2, 3, 4)

    def search(chosen, call):
        seen.append(chosen)
        calls.append(call)
        tries[chosen] = tries.get(chosen, 0) + 1
        if chosen == (0,):
            now[0] += 10.0
            return _plan(10.0)
        if chosen == (0, 4):
            now[0] += 10.0
            raise _rounds.Beaten(call.upper)
        if chosen == every:
            now[0] += 330.0
            raise _rounds.Stopped("the search stopped at the time limit of 330 s", 3.0)
        if tries[chosen] == 1:
            now[0] += 300.0 if chosen == (0, 1, 2) else 20.0
            raise _rounds.Stopped("the search stopped at the time limit", 4.0)
        now[0] += 20.0
        return _plan(6.0 if chosen == (0, 3) else 7.0)

    widened = _rounds.widen(
        groups, tuple(range(5)), search, upper_of=lambda plan: plan.mean_remaining, mean_of=lambda plan: plan.mean_remaining,
        ended=lambda plan: (_rounds.CLOSED, ""), left=lambda: 1000.0 - now[0], clock_now=lambda: now[0],
    )  # fmt: skip
    assert seen == [(0,), (0, 1, 2), (0, 3), (0, 4), every, (0, 3), (0, 1, 2)]
    assert calls[4].searches == 2 and calls[5].searches == 1 and calls[6].searches == 1  # the closing round's two shares; each rerun alone
    assert widened.plan.mean_remaining == 6.0 and now[0] == 710.0
    words = "not run again in the time left: its share there would have been less than it had at its cut"
    assert words in widened.records[4].reason and words not in widened.records[1].reason  # the closing round did not start; g1 did
    assert len(widened.records) == 7 and not _rounds.all_closed(widened.records)
