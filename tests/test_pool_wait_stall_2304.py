"""The pool's wait keeps the cyclic garbage collector off while it watches the memory, so no unpacked result stalls its looks (ticket #2304).

With #2289 the wait (`WorkerPool._wait`) looks at the memory every `LOOK_SECONDS` and stops once the memory plus the most it grew over one
interval between two looks reaches the net; what stayed late was the first interval longer than every earlier one. The intervals stretched
while the executor's thread unpacked the workers' results: the new objects set off the collector's full collections, each of which walks every
object made since the fork, the results kept among them, without letting go of the interpreter (by hand, `.claude/scratch/t2304/gil_probe2.py`:
0.2 s at the first result, 2.1 s at the eighth; R06's looks 1.3 to 3.2 s apart, its workers 660 MiB past a 12,288 MB net at scope level).

The memory readings here are made by hand, and so is the length of the stall: a result notes, as this process unpacks it, whether the collector
is on, and where it is, holds the interpreter as long as a full collection did (`Stalling`).
"""

import gc
import threading

import pytest

from crafting_system import parallel
from crafting_system.parallel import WorkerPool

seen: list[bool] = []  # whether the collector was on as each result was unpacked in this process


def make_base(offset: int) -> dict:
    return {"offset": offset}


def _note_unpacked(value: int) -> int:
    seen.append(gc.isenabled())
    return value


class Noted:
    """A result that notes, as this process unpacks it, whether the collector is on."""

    def __init__(self, value: int) -> None:
        self.value = value

    def __reduce__(self):
        return _note_unpacked, (self.value,)


def noted(piece: int) -> Noted:
    threading.Event().wait(0.3)  # the wait has begun before the result comes back
    return Noted(piece)


def _hold_interpreter(seconds: float) -> None:
    """Hold the interpreter for about `seconds`: a loop in C that lets no other thread of this process run, as a full collection does."""
    started, count = parallel._now(), 1_000_000
    sum(range(count))
    took = max(parallel._now() - started, 1e-6)
    sum(range(int(count * seconds / took)))


def _unpack_stalling(piece: int) -> int:
    if gc.isenabled():  # the collector's full collection that this result's new objects set off (a stand-in of its length, below)
        _hold_interpreter(1.5)
    return piece


class Stalling:
    """A result whose unpacking in this process, with the collector on, holds the interpreter for 1.5 s: the full collection that R06's label
    distributions set off once the results kept had grown (`gil_probe2.py`: 1.5 s at the sixth result of 330,000 entries). Its length is
    stood in by a loop in C, so the test holds no gigabytes; that the collector's walk is what stalled is the probe's finding."""

    def __init__(self, piece: int) -> None:
        self.piece = piece

    def __reduce__(self):
        return _unpack_stalling, (self.piece,)


def stalling(piece: int) -> object:
    threading.Event().wait(1.0 if piece == 0 else 30.0)  # one result after a second of looks; the other workers still at work
    return Stalling(piece)


def _quiet(monkeypatch) -> None:
    monkeypatch.setattr(parallel, "fork_room", lambda workers, kind=None: workers)  # the fork's own question (#1813) is not this test's
    monkeypatch.setattr(parallel, "_upper_sum", lambda: 1_000.0)
    monkeypatch.setattr(parallel, "_proportional_sum", lambda: 1_000.0)
    monkeypatch.setattr(parallel, "_growth_figure", lambda: ("group", 1_000.0))


@pytest.mark.skipif(not parallel.can_inherit(), reason="the workers are forked here")
def test_results_are_unpacked_with_the_collector_off_while_a_memory_net_is_watched(monkeypatch):
    _quiet(monkeypatch)
    seen.clear()
    assert gc.isenabled()
    with parallel.memory_net(12_288.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            assert [result.value if isinstance(result, Noted) else result for result in pool.map(noted, [1, 2, 3, 4], chunk=1)] == [1, 2, 3, 4]
    assert seen == [False] * 4
    assert gc.isenabled()  # on again once the wait ends


@pytest.mark.skipif(not parallel.can_inherit(), reason="the workers are forked here")
def test_without_a_net_the_collector_is_left_as_it_was(monkeypatch):
    _quiet(monkeypatch)
    seen.clear()
    with WorkerPool(make_base, (0,), workers=2) as pool:
        assert pool.map(noted, [1, 2], chunk=1) == [1, 2]
    assert seen == [True, True]


@pytest.mark.skipif(not parallel.can_inherit(), reason="the workers are forked here")
def test_a_caller_that_turned_the_collector_off_keeps_it_off(monkeypatch):
    _quiet(monkeypatch)
    gc.disable()
    try:
        with parallel.memory_net(12_288.0):
            with WorkerPool(make_base, (0,), workers=2) as pool:
                assert pool.map(noted, [1, 2], chunk=1) == [1, 2]
        assert not gc.isenabled()
    finally:
        gc.enable()


@pytest.mark.skipif(not parallel.can_inherit(), reason="the workers are forked here")
def test_the_collector_is_on_again_after_a_stop_at_the_net(monkeypatch):
    _quiet(monkeypatch)
    monkeypatch.setattr(parallel, "_upper_sum", lambda: 20_000.0)
    monkeypatch.setattr(parallel, "_proportional_sum", lambda: 20_000.0)
    with parallel.memory_net(12_288.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            with pytest.raises(parallel.MemoryNetReached):
                pool.map(noted, [1, 2], chunk=1)
    assert gc.isenabled()


@pytest.mark.skipif(not parallel.can_inherit(), reason="the workers are forked here")
def test_the_wait_stops_at_the_net_and_not_after_a_stall_of_unpacking(monkeypatch):
    """Memory that climbs 1,000 MB a second by the clock toward a net 1.6 s away; a result comes back after a second of looks every
    `LOOK_SECONDS` (about 100 MB grown between two), and its unpacking would hold the interpreter 1.5 s with the collector on. The wait keeps the
    collector off, its looks keep their pace, and it stops under the net. With the collector on the next look came 1.5 s later and read about
    2,500 MB past it: an interval longer than every earlier one, which no forecast from them covers."""
    start = parallel._now()

    def figure() -> float:
        return 1_000.0 + 1_000.0 * (parallel._now() - start)

    readings: list[float] = []

    def read() -> float:
        readings.append(figure())
        return readings[-1]

    monkeypatch.setattr(parallel, "fork_room", lambda workers, kind=None: workers)
    monkeypatch.setattr(parallel, "_upper_sum", read)
    monkeypatch.setattr(parallel, "_proportional_sum", read)
    monkeypatch.setattr(parallel, "_growth_figure", lambda: ("group", figure()))
    with parallel.memory_net(2_600.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            start = parallel._now()
            with pytest.raises(parallel.MemoryNetReached):
                pool.map(stalling, [0, 1], chunk=1)
    assert readings[-1] < 2_600.0
