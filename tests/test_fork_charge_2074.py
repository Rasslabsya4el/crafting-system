"""#2074: a pool's fork room charges a worker `parallel.MARGIN` (1.5) times the share of its parent that workers of its kind were measured to
copy at once, never under `parallel.LEAST_SHARE` (0.20), and a full copy before any was measured; a pool cut to fewer workers says so.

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


def test_the_share_starts_at_a_full_copy_then_is_one_and_a_half_times_the_largest_copy_and_never_under_the_least():
    assert parallel.worker_share("keys") == (1.0, "no worker of this kind measured yet: a full copy")
    parallel.record_worker("keys", 90.0, 298.0)  # R24's first pool: a parent under 1 GB notes nothing (the interpreter's own pages)
    assert parallel.worker_share("keys")[0] == 1.0
    parallel.record_worker("keys", 500.0, 5_290.0)  # 0.095, x 1.5 = 0.142: under the least charge
    share, why = parallel.worker_share("keys")
    assert (parallel.MARGIN, parallel.LEAST_SHARE) == (1.5, 0.20)
    assert share == 0.20 and why == "the least charge (the most a worker of this kind copied at once was 9%)"
    parallel.record_worker("keys", 725.0, 5_290.0)  # R24 at 08:45: 0.137, x 1.5 = 0.206
    assert parallel.worker_share("keys") == (pytest.approx(1.5 * 725.0 / 5_290.0), "1.5 times the most a worker of this kind copied at once, 14%")
    parallel.record_worker("keys", 1_800.0, 5_300.0)  # R14's search of #1813: 0.34 at once, x 1.5 = 0.51
    parallel.record_worker("keys", 620.0, 4_426.0)  # a later, smaller one: the largest stays
    assert parallel.worker_share("keys")[0] == pytest.approx(1.5 * 1_800.0 / 5_300.0)
    assert parallel.worker_share("search")[0] == 1.0  # another kind is charged its own measure
    parallel.forget_workers()
    assert parallel.worker_share("keys")[0] == 1.0


@pytest.mark.parametrize(
    ("measured", "held", "own", "fits"),
    [
        # R24's late pools of the rule-off run (h100), beside 5.4 GB, copied at most 804 of 5,364 MB in 10 s (0.150): charged 0.225, 1,214 MB,
        # room for 5 of 6 (a constant 0.35 gave 3; #1813's full copy 1)
        ((804.0, 5_364.0), 5_400.0, 5_400.0, 5),
        # R06 late, beside 4,426 MB, its pools copying 555 of 4,240 MB (0.131): x 1.5 = 0.196, the least charge 0.20, 885 MB: all 6
        ((555.0, 4_240.0), 4_426.0, 4_426.0, 6),
        # R14's own pools copy up to 323 of 1,115 MB at 10 s (0.290): charged 0.435, 2,303 MB beside the 5,300 MB of #1813's search: 3 (the six
        # of #1813 took 10.7 GB in 4 s; three copying 1.8 GB each at once hold 10.7 GB with the parent, under the net)
        ((323.0, 1_115.0), 5_300.0, 5_300.0, 3),
        # a kind that copied what R14's search did at once (0.34): charged 0.51, 2,700 MB: 2
        ((1_800.0, 5_300.0), 5_300.0, 5_300.0, 2),
        # a kind measured low (30 of 1,100 MB: 0.027, the least charge 0.20) but only beside a parent under a third of #1813's 5,300 MB: charged
        # what R14's search copied at once, 0.34, 1,802 MB: 3 (at 0.20 six would fork, and six copying 0.34 at once hold 16.1 GB)
        ((30.0, 1_100.0), 5_300.0, 5_300.0, 3),
        # R20's round 5, in one process since #1813 (parent 6,322 MB), its kind copying what round 3 did (554 of 1,678 MB, 0.330): charged
        # 0.495, 3,131 MB: 1
        ((554.0, 1_678.0), 6_322.0, 6_322.0, 1),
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
    parallel.record_worker("kind", 620.0, 4_426.0)  # 0.140, charged 0.210: 930 MB of the 4,426 MB process
    _memory(monkeypatch, held=8_000.0, own=4_426.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "kind") == 4  # 4,288 MB of room
        assert parallel.fork_room(4, "kind") == 4
    assert said == [
        "a pool forks 4 of the 6 workers asked for: this process and its workers held 8,000 MB, the limit is 12,288 MB, and a forked worker is "
        "charged 21% of this process's 4,426 MB (1.5 times the most a worker of this kind copied at once, 14%): 930 MB"
    ]
    with parallel.memory_net(NET):
        _memory(monkeypatch, held=12_100.0, own=1_000.0)
        with pytest.raises(parallel.NoRoomToFork, match="12,100 MB.*12,288 MB.*: 210 MB: no worker was forked"):
            parallel.fork_room(6, "kind")
    assert len(said) == 1  # (the stop says itself, through its caller)


def test_a_pool_is_charged_its_factory_s_measure(monkeypatch):
    said: list[str] = []
    parallel.say_to(said.append)
    _memory(monkeypatch, held=1_000.0, own=1_000.0)
    with parallel.memory_net(3_500.0):  # a full copy: room for 2; at the least charge (200 MB): room for 12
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
    assert 0.0 < parallel._shares[kind][0] < 2.0, (parallel._shares[kind], parent)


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
