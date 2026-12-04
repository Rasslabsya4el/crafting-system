"""#2074: a pool's fork room charges a worker the share of its parent that workers of its kind were measured to hold of their own, never under
the share a worker copies at once (`parallel.FLOOR_SHARE`) and a full copy before any was measured; a pool cut to fewer workers says so.

Since #1813 a worker was charged a full copy of its parent, while workers of R06 and R24 held 3% to 19% of it (H100: `.claude/scratch/h100`):
a 7 to 10 GB parent under a 12,288 MB net forked 0 to 2 workers, and the four-hour plans came out dearer (R24 2,184.44 against 2,119.45,
R06 1,114.91 against 1,057.26). The figures below are the measured ones of those runs and of R14 and R20 (H91), worked by hand.
"""

import sys

import pytest

from crafting_system import budget, parallel
from crafting_system.parallel import WorkerPool

pytestmark = pytest.mark.skipif(not parallel.can_inherit(), reason="no fork here: a spawned worker holds no copy of its parent (OR-57)")

NET = 12_288.0


def make_base(offset: int) -> dict:
    return {"offset": offset}


def add_offset(piece: int) -> int:
    return piece + parallel.context()["offset"]


def _memory(monkeypatch, held: float, own: float) -> None:
    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: held)
    monkeypatch.setattr(budget, "process_mb", lambda pid=None: own)


def test_the_share_starts_at_a_full_copy_follows_the_largest_measured_and_never_falls_under_the_floor():
    assert parallel.worker_share("keys") == (1.0, "no worker of this kind measured yet: a full copy")
    parallel.record_worker("keys", 90.0, 298.0)  # R24's first pool: a parent under 1 GB notes nothing (the interpreter's own pages)
    assert parallel.worker_share("keys")[0] == 1.0
    parallel.record_worker("keys", 725.0, 5_290.0)  # R24 at 08:45: 0.137
    share, why = parallel.worker_share("keys")
    assert share == parallel.FLOOR_SHARE == 0.35 and "the floor" in why and "14%" in why
    parallel.record_worker("keys", 1_509.0, 2_978.0)  # R06's keys build at 08:11: 0.507, the pool the net stopped
    parallel.record_worker("keys", 620.0, 4_426.0)  # a later, smaller one: the largest stays
    assert parallel.worker_share("keys") == (pytest.approx(1_509.0 / 2_978.0), "the most a worker of this kind copied at once in this run")
    assert parallel.worker_share("search")[0] == 1.0  # another kind is charged its own measure
    parallel.forget_workers()
    assert parallel.worker_share("keys")[0] == 1.0


@pytest.mark.parametrize(
    ("measured", "held", "own", "fits"),
    [
        # R06 late: a 4,426 MB parent, its workers measured at 0.14 -> the floor, 1,549 MB a worker: 7,862 MB of room hold 5 (#1813's charge: 1)
        ((620.0, 4_426.0), 4_426.0, 4_426.0, 5),
        # R06 with its keys build's 0.507 (1,509 beside 2,978): 2,243 MB a worker, 3 of 6
        ((1_509.0, 2_978.0), 4_426.0, 4_426.0, 3),
        # R14's search of #1813 (5,300 MB of 12,288) with small workers measured before: the floor, 1,855 MB a worker, 3 (not the six that took
        # 10.7 GB in 4 s: 3 x 1.8 GB copied at once is 10.7 GB with the parent, under the net)
        ((500.0, 4_000.0), 5_300.0, 5_300.0, 3),
        # R14 with its workers measured (3,379 beside 5,311: 0.636): 3,372 MB a worker, 2
        ((3_379.0, 5_311.0), 5_300.0, 5_300.0, 2),
        # R20's round 5, in one process since #1813 (parent 6,322 MB), with its workers measured (3,930 beside 4,529: 0.868): 5,486 MB, 1
        ((3_930.0, 4_529.0), 6_322.0, 6_322.0, 1),
        # R08 (its peak 644 MB, recount-1204): a parent under 1 GB notes no share, and even a full copy leaves room for 18: all six fork
        ((600.0, 644.0), 644.0, 644.0, 6),
    ],
)
def test_the_room_counts_each_worker_at_its_kind_s_share(monkeypatch, measured, held, own, fits):
    parallel.record_worker("kind", *measured)
    _memory(monkeypatch, held=held, own=own)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "kind") == fits


def test_before_any_measure_the_room_is_1813_s(monkeypatch):
    _memory(monkeypatch, held=5_300.0, own=5_300.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "never measured") == 1
        assert parallel.fork_room(6) == 1  # no kind named: the start value too


def test_a_pool_forked_fewer_than_asked_says_so_with_its_figures_and_a_whole_pool_says_nothing(monkeypatch):
    said: list[str] = []
    parallel.say_to(said.append)
    parallel.record_worker("kind", 620.0, 4_426.0)
    _memory(monkeypatch, held=4_426.0, own=4_426.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "kind") == 5
        assert parallel.fork_room(4, "kind") == 4
    assert said == [
        "a pool forks 5 of the 6 workers asked for: this process and its workers held 4,426 MB, the limit is 12,288 MB, and a forked worker is "
        "charged 35% of this process's 4,426 MB (the floor, what a worker copies at once (the most a worker of this kind copied was 14%)): "
        "1,549 MB"
    ]
    with parallel.memory_net(NET):
        _memory(monkeypatch, held=12_000.0, own=1_000.0)
        with pytest.raises(parallel.NoRoomToFork, match="12,000 MB.*12,288 MB.*: 350 MB: no worker was forked"):
            parallel.fork_room(6, "kind")
    assert len(said) == 1  # (the stop says itself, through its caller)


def test_a_pool_is_charged_its_factory_s_measure(monkeypatch):
    said: list[str] = []
    parallel.say_to(said.append)
    _memory(monkeypatch, held=1_000.0, own=1_000.0)
    with parallel.memory_net(3_500.0):  # a full copy: room for 2; at the floor (350 MB): room for 7
        with WorkerPool(make_base, (7,), workers=4) as pool:
            parallel.record_worker(pool.kind, 100.0, 1_100.0)
            assert pool.map(add_offset, [1, 2, 3, 4, 5], chunk=1) == [8, 9, 10, 11, 12]
            assert pool.workers == 4 and pool.kind.endswith("test_fork_charge_2074.make_base")
        parallel.forget_workers()
        with WorkerPool(make_base, (7,), workers=4) as pool:
            assert pool.map(add_offset, [1, 2, 3, 4, 5], chunk=1) == [8, 9, 10, 11, 12]
            assert pool.workers == 2
    assert len(said) == 1 and said[0].startswith("a pool forks 2 of the 4 workers asked for")


def walks(piece: int) -> int:
    rows = parallel.context()
    return sum(row[1] for row in rows) + piece  # reading each row writes its count: the worker copies the pages of its parent's rows


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
def test_on_this_machine_a_pool_under_a_net_notes_what_its_workers_held_of_their_own(monkeypatch):
    monkeypatch.setattr(parallel, "SHARE_FROM_MB", 0.0)  # this test's parent is small: noted all the same
    monkeypatch.setattr(parallel, "COPY_SECONDS", 0.0)  # measured at the wait's first look
    rows = [(i, i, str(i)) for i in range(1_500_000)]  # about 250 MB of objects, which a worker walking them copies in part
    parent = budget.process_mb()
    with parallel.memory_net(parallel.held_mb() + 40.0 * parent):
        with WorkerPool(lambda: rows, (), workers=2) as pool:
            assert pool.map(walks, [0, 1, 2, 3], chunk=1) == [sum(range(1_500_000)) + piece for piece in range(4)]
            kind = pool.kind
    share, why = parallel.worker_share(kind)
    assert why != "no worker of this kind measured yet: a full copy"
    assert 0.0 < parallel._shares[kind] < 2.0, (parallel._shares[kind], parent)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
def test_a_pool_with_no_net_measures_nothing():
    rows = [(i, i, str(i)) for i in range(10_000)]
    with WorkerPool(lambda: rows, (), workers=2) as pool:
        pool.map(walks, [0, 1], chunk=1)
        kind = pool.kind
    assert parallel.worker_share(kind)[0] == 1.0


def test_the_planner_s_progress_sink_hears_a_cut_pool(monkeypatch):
    from crafting_system.planner import say_progress_to

    said: list[str] = []
    before = say_progress_to(said.append)
    try:
        _memory(monkeypatch, held=5_300.0, own=5_300.0)
        with parallel.memory_net(NET):
            assert parallel.fork_room(6, "kind") == 1
    finally:
        say_progress_to(before)
    assert len(said) == 1 and said[0].startswith("a pool forks 1 of the 6 workers asked for")
    assert parallel.say_to(None) is before


class _Clock:
    """`parallel._now` moved by hand."""

    def __init__(self) -> None:
        self.t = 1_000.0

    def __call__(self) -> float:
        return self.t


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
@pytest.mark.parametrize("lived", [3.0, 10.0, 60.0])
def test_a_pool_is_measured_once_at_ten_seconds_or_at_its_end_when_it_lived_less(monkeypatch, lived):
    # a pool looked at 10 s after its fork is measured then (what its workers copied at once and one window of work), once; one that ends
    # sooner is measured at its end, the same figure (R24 on 938e5aa3: short pools of a kind never measured forked 3 of 6 at a full copy); one
    # that lived longer with no look after 10 s is not measured at its end, when its workers hold what they made too
    monkeypatch.setattr(parallel, "SHARE_FROM_MB", 0.0)
    clock = _Clock()
    monkeypatch.setattr(parallel, "_now", clock)
    noted: list[float] = []
    real = parallel.record_worker
    monkeypatch.setattr(parallel, "record_worker", lambda kind, own, parent: (noted.append(own), real(kind, own, parent)))
    rows = [(i, i, str(i)) for i in range(10_000)]
    with parallel.memory_net(parallel.held_mb() + 40.0 * budget.process_mb()):
        with WorkerPool(lambda: rows, (), workers=2) as pool:
            pool.map(walks, [0, 1], chunk=1)  # forked at t, looked at as it waits: under 10 s on the clock, nothing yet
            assert noted == []
            if lived == 10.0:
                clock.t += lived
                pool.map(walks, [0, 1], chunk=1)  # the first look at 10 s: measured
                assert len(noted) == 2
                pool.map(walks, [0, 1], chunk=1)  # and never again
                assert len(noted) == 2
            else:
                clock.t += lived  # no look after the fork's first seconds, and the pool ends
            kind = pool.kind
    assert len(noted) == {3.0: 2, 10.0: 2, 60.0: 0}[lived]
    assert (parallel.worker_share(kind)[0] == 1.0) is (lived == 60.0)


def test_a_pool_abandoned_in_its_first_seconds_is_measured(monkeypatch):
    monkeypatch.setattr(parallel, "SHARE_FROM_MB", 0.0)
    rows = [(i, i, str(i)) for i in range(10_000)]
    with parallel.memory_net(parallel.held_mb() + 40.0 * budget.process_mb()):
        with WorkerPool(lambda: rows, (), workers=2) as pool:
            pool.map(walks, [0, 1], chunk=1)
            kind = pool.kind
            pool.abandon()
    assert parallel.worker_share(kind)[1] != "no worker of this kind measured yet: a full copy" or not sys.platform.startswith("linux")
