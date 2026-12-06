"""A run of one stage keeps the plan in hand when a later search dies, and the search that grew past the memory net asks it (#2312, OR-39,
OR-40, OR-59).

The every-method sweep of 6 Dec ran a target with `--time-limit 600 --memory-limit 6144` (one stage: a time limit given alone is the whole
run's) in an 8G scope: its growth held a plan at 369.19 c from 42 s, a later search grew past the scope, and the kernel killed the process at
590 s. Nothing in a process outlives that kill, and a run of one stage told its plans in hand to nobody (`PlanSettings.found` was asked only
by a run with a second limit), so the user got nothing. Now every run tells them, and the command writes each as it is told.

Through the planner's entry on the small belt of `test_planner_blocking_crafts`, worked by hand there (`test_second_time_limit`): round 1
(the Exalted Orb) closes at 203.33 Chaos, round 2 (the bench's two filler crafts) brings it to 183.00 Chaos. The death is a `BaseException`
raised where round 2's search starts, which no `except` of the planner catches, as no code runs after the kernel's kill. The entry sees a
run on the clock (600 s, 12,288 MB, no second limit); its stage's search runs with no net (`test_second_time_limit.stages`), so every figure
is the hand-worked one and nothing reads the real clock.
"""

import dataclasses
import json
from fractions import Fraction

import pytest
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_second_time_limit import FIRST, MACHINE, NO_NET, Shown, _settings, _target, stages  # noqa: F401 (fixture)

from crafting_system import budget as budget_module
from crafting_system import parallel
from crafting_system.abstraction import _kernel, integer_weights
from crafting_system.budget import Budget
from crafting_system.cli import _main
from crafting_system.planner import PROOF_BEST_FOUND, plan_cost, plan_target
from crafting_system.planner import _envelope


class Killed(BaseException):
    """The kernel's kill of the process, as far as the planner can tell: nothing after it runs."""


@pytest.fixture
def dies_at_search(monkeypatch):
    """`dies_at_search(n)`: the `n`-th envelope search of the run (counted from 1) dies as it starts."""
    real = _envelope.Search.run

    def set_up(n: int):
        started = [0]

        def run(self):
            started[0] += 1
            if started[0] == n:
                raise Killed()
            return real(self)

        monkeypatch.setattr(_envelope.Search, "run", run)
        return started

    return set_up


def one_stage(shown: Shown, budget: Budget = MACHINE, **rest):
    """A run of one stage (no second limit) whose plans in hand are told to `shown`."""
    return dataclasses.replace(_settings(None), budget=budget, second_limit_seconds=None, found=shown.append, **rest)


def test_a_run_of_one_stage_tells_each_cheaper_plan_its_rounds_hold(tmp_path, data, rounds, stages):
    seen = stages(first=NO_NET)
    shown = Shown()
    plan = plan_target(data, _target(tmp_path, data), _prices(), one_stage(shown))
    assert len(seen) == 1  # one stage
    assert shown.costs() == [203.33, 183.0]  # round 1's plan, then round 2's, each as its round ends
    assert round(plan_cost(plan), 2) == 183.0  # the answer is the run's, unchanged


def test_a_request_with_its_own_time_limit_tells_too(tmp_path, data, rounds, stages):
    # a request that names its own limit is a run of one stage (#1577): its plans in hand are told as any run's on the clock
    stages(first=NO_NET)
    shown = Shown()
    plan_target(data, _target(tmp_path, data), _prices(), dataclasses.replace(one_stage(shown), second_limit_seconds=14_400.0, time_limit_seconds=FIRST))
    assert shown.costs() == [203.33, 183.0]


@pytest.mark.parametrize("budget", [None, dataclasses.replace(MACHINE, seconds=None), Budget.in_states(100_000)], ids=["none", "no-time-net", "states"])
def test_a_run_off_the_clock_tells_nothing(tmp_path, data, rounds, budget):
    # its answer comes at its end, and what it prints is the same on every machine (the records and the command's tests)
    shown = Shown()
    plan = plan_target(data, _target(tmp_path, data), _prices(), one_stage(shown, budget=budget))
    assert shown == [] and round(plan_cost(plan), 2) == 183.0


def test_a_later_search_that_dies_leaves_the_plan_in_hand_written(tmp_path, data, rounds, stages, dies_at_search):
    stages(first=NO_NET)
    out = tmp_path / "out" / "belt.policy.json"
    out.parent.mkdir()
    shown = Shown()

    def show(plan):  # the command's own listener (`cli._main.show_plan_found`): the record is written as the plan is told
        shown.append(plan)
        _main.show_plan_found(plan, out, "belt.yaml", 42.0)

    started = dies_at_search(2)  # round 1's search ends with its plan; round 2's dies as it starts
    with pytest.raises(Killed):
        plan_target(data, _target(tmp_path, data), _prices(), dataclasses.replace(one_stage(Shown()), found=show))
    assert started[0] == 2 and shown.costs() == [203.33]
    record = json.loads(out.read_text(encoding="utf-8"))
    assert round(record["totals"]["mean_cost"]["value"], 2) == 203.33  # what the user has: the plan round 1 held
    assert record["proof"]["case"] == PROOF_BEST_FOUND  # said as the best so far, never as proved (OR-59)


def test_a_first_search_that_dies_leaves_nothing_told(tmp_path, data, rounds, stages, dies_at_search):
    stages(first=NO_NET)
    shown = Shown()
    dies_at_search(1)
    with pytest.raises(Killed):
        plan_target(data, _target(tmp_path, data), _prices(), one_stage(shown))
    assert shown == []  # no plan was held: nothing is told, and nothing is invented


# ---- the search that grew past the net asks it (#2312's first fault) -------------------------------------------------------------------
#
# The probe of the sweep's command on main a838cb1e (`.claude/scratch/t2312/probe.{mem,stacks}`, py-spy every 5 s): after the walk's round 2
# the process sat in `abstraction.integer_weights` of one draw kernel for 60 s, 4,284 MB for 30 s (the common denominator), then 4,359 to
# 7,332 MB in 15 s (one integer per outcome), and the kernel killed it at 547 s: nothing in `integer_weights` asked the net.


KERNEL = {"a": Fraction(1, 3), "b": Fraction(1, 6), "c": Fraction(1, 2)}


@pytest.fixture
def every_piece_asks(monkeypatch):
    """A net on the clock asks at every piece of work, not every 1,024 pieces and 0.25 s: a small kernel shows where the questions are."""
    monkeypatch.setattr(budget_module, "ASK_EVERY", 1)
    monkeypatch.setattr(budget_module, "ASK_SECONDS", 0.0)


def test_integer_weights_are_the_same_with_a_net_or_without(every_piece_asks):
    asked = []
    with budget_module.asking(lambda: asked.append(1)):
        under = integer_weights(KERNEL)
    assert under == integer_weights(KERNEL) == {"a": 2, "b": 1, "c": 3}
    assert len(asked) == 3 * len(KERNEL)  # once per denominator folded, per quotient made and per outcome scaled (#2318; the gcd is 1: no division)


def test_integer_weights_stop_at_the_net_and_make_nothing(every_piece_asks):
    asked = []

    def net():
        asked.append(1)
        return "the process held 7,000 MB, the limit is 6,144 MB" if len(asked) == 2 else None

    with pytest.raises(budget_module.NetReached, match="7,000 MB"), budget_module.asking(net):
        integer_weights(KERNEL)
    assert len(asked) == 2  # stopped at the question that said so, inside the common denominator's fold (#2318)


def test_integer_weights_count_their_pieces_by_the_size_of_the_integers(monkeypatch):
    # a weight as large as the common denominator is many pieces of work: the questions come by kilobytes made, not by outcomes (checker)
    monkeypatch.setattr(budget_module, "ASK_EVERY", 4)
    monkeypatch.setattr(budget_module, "ASK_SECONDS", 0.0)
    primes = [1_000_003, 1_000_033, 1_000_037, 1_000_039]
    big = {i: Fraction(1, p**700) for i, p in enumerate(primes)}  # coprime denominators: the common one has about 56,000 bits
    big[len(primes)] = 1 - sum(big.values())
    asked = []
    with budget_module.asking(lambda: asked.append(1)):
        integer_weights(big)
    small = []
    with budget_module.asking(lambda: small.append(1)):
        integer_weights({i: Fraction(1, 5) for i in range(5)})
    assert len(small) == 1  # 7 pieces (one denominator folded, its quotient, 5 outcomes; #2318), a question every 4
    assert len(asked) >= 4 * len(small)  # the same count of outcomes, several times the questions


def test_integer_weights_under_a_count_ask_nothing(every_piece_asks):
    # a run counted in states keeps its stop points on every machine: the weights count no state and ask no net
    with budget_module.counting(0):
        assert integer_weights(KERNEL) == {"a": 2, "b": 1, "c": 3}


ON_THE_CLOCK = Budget(aim_seconds=60.0, seconds=600.0, memory_mb=6_144.0, gap=0.01)


def test_a_later_search_whose_weights_pass_the_net_stops_there_with_the_plan_in_hand(tmp_path, data, rounds, monkeypatch, every_piece_asks):
    # a run of one stage on the clock under a 6,144 MB net; the memory reads 100 MB, except inside the integer weights of the second search's
    # kernels, where it reads 7,000 MB (the sweep's growth, by hand). Before #2312 nothing asked there: the run went on to 7,000 MB
    searches, inside = [0, 0], [False]
    real_run, real_weights = _envelope.Search.run, _kernel.integer_weights

    def run(self):
        searches[0] += 1
        searches[1] = searches[0]
        try:
            return real_run(self)
        finally:
            searches[1] = 0

    def weights(kernel):
        inside[0] = True
        try:
            return real_weights(kernel)
        finally:
            inside[0] = False

    def held_mb(under=None, paced=True):
        return 7_000.0 if inside[0] and searches[1] == 2 else 100.0

    monkeypatch.setattr(_envelope.Search, "run", run)
    monkeypatch.setattr(_kernel, "integer_weights", weights)
    monkeypatch.setattr("crafting_system.planner._envelope_plan.integer_weights", weights)
    monkeypatch.setattr(parallel, "held_mb", held_mb)
    shown = Shown()
    plan = plan_target(data, _target(tmp_path, data), _prices(), one_stage(shown, budget=ON_THE_CLOCK))
    assert searches[0] >= 2 and shown.costs()[0] == 203.33  # round 1's plan was told before round 2's search began
    info = plan.search
    stopped = [record for record in info.widening if record.reason and "7,000 MB" in record.reason]
    assert stopped, [record.reason for record in info.widening]  # round 2's search stopped at the memory net, in the weights' making
    assert "left unmade" in stopped[0].reason
    assert round(plan_cost(plan), 2) <= 203.33  # the answer keeps the plan in hand, or a cheaper one
