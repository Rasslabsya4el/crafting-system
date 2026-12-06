"""#1813: a pool forks only the workers its memory net has room for, each counted as one copy of this process (`parallel.fork_room`).

R14 in launch mode (6 workers, a 12,288 MB net, a 16 GB scope) was killed by the scope at minute 135: its search forked six workers from a
5.3 GB process, and within 4 s the scope's 16 GB were taken (the kernel's record: 17.1 GB of anonymous pages, 5.27 GB of them the planner's
own process). A forked worker shares its parent's pages until either side writes one, and reading a Python object writes its count, so a worker
that walks the parent's objects copies their pages at about 1.6 GB a second; the net's readings, half a second apart, came after the copies.
So the fork itself is asked first: what this process and its live workers hold, plus one copy of this process per worker, stays under the net.

Since #2074 a worker is charged the share of this process its kind of pool was measured to hold of its own (`parallel.worker_share`); before
any worker of the run was measured, which is every case here (the suite forgets the shares before each test, and the one search that forks
twice notes none), the charge is still one full copy, so these counts stand (`tests/test_fork_charge_2074.py` holds the measured ones).

The counts here are hand-made (`held_mb`, `budget.process_mb`) except in the two tests that read this machine's own memory.
"""

import dataclasses
import multiprocessing
import sys

import pytest
from test_planner_blocking_crafts import S, _prices, data, target  # noqa: F401  (the fixtures)

from crafting_system import budget, parallel
from crafting_system.abstraction import _build_ahead
from crafting_system.budget import Budget
from crafting_system.parallel import WorkerPool
from crafting_system.planner import PlanSettings, _offers, _packed, plan_target
from crafting_system.planner._envelope import Net, Search

pytestmark = pytest.mark.skipif(not parallel.can_inherit(), reason="no fork here: a spawned worker holds no copy of its parent (OR-57)")


def make_base(offset: int) -> dict:
    return {"offset": offset}


def add_offset(piece: int) -> int:
    return piece + parallel.context()["offset"]


def _memory(monkeypatch, held: float, own: float) -> None:
    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: held)
    monkeypatch.setattr(budget, "process_mb", lambda pid=None: own)


def test_a_fork_is_asked_for_one_copy_of_this_process_per_worker(monkeypatch):
    _memory(monkeypatch, held=5_300.0, own=5_300.0)
    assert parallel.fork_room(6) == 6  # no net: the workers asked for
    with parallel.memory_net(12_288.0):
        assert parallel.fork_room(6) == 1  # R14's search: 5,300 MB held and 6,988 MB of room, one copy of 5,300 MB
        _memory(monkeypatch, held=1_100.0, own=1_000.0)
        assert parallel.fork_room(6) == 6  # room for eleven copies: the six asked for
        assert parallel.fork_room(20) == 11
        _memory(monkeypatch, held=11_500.0, own=1_000.0)
        with pytest.raises(parallel.MemoryNetReached, match="11,500 MB.*12,288 MB.*1,000 MB: no worker was forked"):
            parallel.fork_room(6)


def test_a_pool_with_no_room_for_a_worker_forks_none_and_says_so(monkeypatch):
    _memory(monkeypatch, held=9_000.0, own=2_000.0)
    with parallel.memory_net(10_000.0):
        with WorkerPool(make_base, (0,), workers=3) as pool:
            with pytest.raises(parallel.MemoryNetReached, match="no worker was forked"):
                pool.map(add_offset, [1, 2, 3], chunk=1)
            assert pool._executor is None and not multiprocessing.active_children()
    assert parallel._frozen[0] == 0  # nothing was frozen for a fork that did not happen


def test_a_pool_forks_the_workers_it_has_room_for_and_gives_the_list_of_a_loop(monkeypatch):
    _memory(monkeypatch, held=1_000.0, own=1_000.0)
    with parallel.memory_net(3_500.0):  # room for two copies of 1,000 MB
        with WorkerPool(make_base, (7,), workers=4) as pool:
            assert pool.map(add_offset, [1, 2, 3, 4, 5], chunk=1) == [8, 9, 10, 11, 12]
            assert pool.workers == 2 and pool._executor._max_workers == 2


def walks(piece: int) -> int:
    rows = parallel.context()
    return sum(row[1] for row in rows) + piece  # reading each row writes its count: the worker copies the pages of its parent's rows


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
def test_on_this_machine_a_net_with_room_for_one_copy_forks_one_worker():
    rows = [(i, i, str(i)) for i in range(1_500_000)]  # about 250 MB of objects, which a worker walking them copies
    held, own = parallel.held_mb(), budget.process_mb()
    net = held + 1.5 * own
    with parallel.memory_net(net):
        with WorkerPool(lambda: rows, (), workers=4) as pool:
            results = pool.map(walks, [0, 1, 2, 3], chunk=1)
            assert pool.workers == 1, (held, own, net)
    assert results == [sum(range(1_500_000)) + piece for piece in range(4)]


def _search(seed: int, net: Net | None, **options):
    from envelope_support import ExplicitProblem, dense_optimum, random_graph

    graph = random_graph(seed, 400)
    value, _ = dense_optimum(graph)
    search = Search(ExplicitProblem(graph, value, 0.3), net=net, **options)
    return search, search.run()


def test_a_search_whose_net_has_no_room_for_a_worker_goes_on_as_one_process(monkeypatch):
    _memory(monkeypatch, held=900.0, own=500.0)
    net = Net(memory_mb=1_000.0)  # held is under the net: the search is not stopped, only its forks are
    with parallel.memory_net(net.memory_mb):  # the search's net is the run's, as `_envelope_plan.envelope_result` sets it
        _, alone = _search(2, net, workers=1)
        pooled, ahead = _search(2, net, workers=3, ahead_always=True)
    assert (ahead.states, ahead.lower, ahead.upper, ahead.stopped) == (alone.states, alone.lower, alone.upper, alone.stopped)
    assert ahead.stats.rounds == alone.stats.rounds and ahead.stats.kernels == alone.stats.kernels
    assert pooled.ahead.pooled == 1 and "no worker was forked" in pooled.ahead.stopped  # tried once, and no pool again in this search


class _Executors:
    """The process pools the planner made, by their number of workers."""

    def __init__(self, monkeypatch) -> None:
        self.made: list[int] = []
        real = parallel.ProcessPoolExecutor
        made = self.made

        class Counted(real):
            def __init__(self, *args, **kwargs):
                made.append(kwargs["max_workers"])
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(parallel, "ProcessPoolExecutor", Counted)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
def test_through_the_entry_a_net_with_no_room_for_a_copy_forks_no_worker_and_plans_as_one_process(data, target, monkeypatch):  # noqa: F811
    # Through the planner's entry, on the hand-worked belt of the blocking crafts (#886), each pass of the bound's build asking for a pool
    # (`ALWAYS`), three workers, on this machine's own memory: a net with room for half a copy of this process forks none, and the plan is the
    # plan of one process; a net with room for many copies forks the three.
    monkeypatch.setattr(_offers, "BLOCKING_CRAFTS", True)
    monkeypatch.setattr(_build_ahead, "ALWAYS", True)
    said: list[str] = []
    monkeypatch.setattr(_packed, "PROGRESS", said.append)  # the phases of the plan, as the entry says them (`_entry.say_progress_to`)
    settings = PlanSettings(recipe_starts=False, start_price=S, solver="envelope")
    monkeypatch.setenv(parallel.WORKERS_ENV, "1")
    alone = plan_target(data, target, _prices(), settings)
    monkeypatch.setenv(parallel.WORKERS_ENV, "3")
    held, own = parallel.held_mb(), budget.process_mb()
    plans = {}
    for room, copies in (("none", 0.5), ("many", 40.0)):
        executors = _Executors(monkeypatch)
        said.clear()
        netted = dataclasses.replace(settings, budget=Budget(aim_seconds=None, seconds=None, memory_mb=held + copies * own))
        plans[room] = (plan_target(data, target, _prices(), netted), list(executors.made), list(said))
    plan, made, words = plans["none"]
    assert made == [] and any("no worker was forked" in line for line in words)
    assert plan.mean_remaining == alone.mean_remaining and plan.solution.policy == alone.solution.policy
    plan, made, _ = plans["many"]
    assert made and set(made) == {3}
    assert plan.mean_remaining == alone.mean_remaining and plan.solution.policy == alone.solution.policy


def test_a_pool_with_room_for_one_worker_takes_every_submit(monkeypatch):
    # R14's own case (5,300 MB of 12,288): one worker forks, and the search's and the build's windows are submitted to it one after the other
    _memory(monkeypatch, held=1_000.0, own=1_000.0)
    with parallel.memory_net(2_500.0):
        with WorkerPool(make_base, (7,), workers=4) as pool:
            futures = [pool.submit(add_offset, piece) for piece in (1, 2, 3)]
            assert pool.gather(futures) == [8, 9, 10] and pool.workers == 1


def test_a_search_with_room_for_one_worker_forks_one_and_is_the_search_of_one_process(monkeypatch):
    _memory(monkeypatch, held=500.0, own=500.0)
    net = Net(memory_mb=1_200.0)  # room for one copy
    # its pools' workers are not noted: the charge stays a full copy (since #2326 a worker beside a parent of any size is noted, and the
    # measured charge of this hand-sized parent would leave room for all three)
    monkeypatch.setattr(parallel, "record_worker", lambda *args, **kwargs: None)
    executors = _Executors(monkeypatch)
    with parallel.memory_net(net.memory_mb):
        _, alone = _search(3, net, workers=1)
        pooled, ahead = _search(3, net, workers=3, ahead_always=True)
    assert (ahead.states, ahead.lower, ahead.upper, ahead.stopped) == (alone.states, alone.lower, alone.upper, alone.stopped)
    assert ahead.stats.kernels == alone.stats.kernels
    assert pooled.ahead.stopped is None and pooled.ahead.pooled >= 1 and set(executors.made) == {1}


def _pair(value: int) -> int:
    return value * 2


def test_the_risk_pair_with_no_room_for_a_worker_runs_here_and_gives_the_same_pair(monkeypatch):
    # a stop at the fork is not a stop of the work: nothing was forked, and one process holds no copy, so the pair is computed here as with
    # one worker (before, the raise ended the figures with the memory net where `CRAFTING_WORKERS=1` computed them)
    from crafting_system.risk import _evaluate

    monkeypatch.setenv(parallel.WORKERS_ENV, "2")
    _memory(monkeypatch, held=9_000.0, own=2_000.0)
    with parallel.memory_net(10_000.0):
        assert _evaluate._both((_pair, (3,), {}), (_pair, (5,), {})) == (6, 10)


def test_the_risk_jobs_with_no_room_for_a_worker_run_here_and_give_the_same_list(monkeypatch):
    from crafting_system.risk import _regen

    monkeypatch.setenv(parallel.WORKERS_ENV, "3")
    _memory(monkeypatch, held=9_000.0, own=2_000.0)
    with parallel.memory_net(10_000.0):
        assert _regen.run_jobs([(_pair, (n,), {}) for n in (1, 2, 3)]) == [2, 4, 6]
