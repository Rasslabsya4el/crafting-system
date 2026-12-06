"""The pool's wait reads the memory by time and stops before the workers pass the memory net, not one look after (ticket #2289).

A wait (`WorkerPool._wait`) read the memory of this process and its workers every half second, and stopped at the first reading past the net:
the workers grow at the pace of their work between two readings, so the stop came up to one interval's growth past the net (R06's first plan's
chain: six workers making label distributions stopped at 14,096 MB against a 12,288 MB net, its scope at 15,974 MiB of 16 GB; the looks came
up to 3.2 s apart while the executor's thread unpacked the workers' results). The wait now looks every `LOOK_SECONDS` while a memory net is
watched, and stops once the memory plus the most it grew over one interval between two looks reaches the net (`parallel._Pace`).

Every memory reading here is made by hand: a look's figure is the next of a climb, for the growth figure and the readings alike.
"""

import threading

import pytest

from crafting_system import parallel
from crafting_system.parallel import WorkerPool


def make_base(offset: int) -> dict:
    return {"offset": offset}


def sleeps(piece: int) -> int:
    threading.Event().wait(30)  # a worker still at work while the wait reads the memory
    return piece


def naps(piece: int) -> int:
    threading.Event().wait(1.0)
    return piece


class Climb:
    """Hand-made memory that climbs by a step at each look of the wait: each look reads the upper figure once (`_upper_sum`, which moves the
    climb on), and past it the proportional sum (`_proportional_sum`) of the same look. The growth figure (`_growth_figure`, #2289) is read
    once when the wait starts (the climb's first figure) and once at each look before its reading (the figure that look will read)."""

    def __init__(self, monkeypatch, figures: list[float]) -> None:
        self.figures, self.at, self.looks, self.started = figures, 0, 0, False
        monkeypatch.setattr(parallel, "fork_room", lambda workers, kind=None: workers)  # the fork's own question (#1813) is not this test's
        monkeypatch.setattr(parallel, "_growth_figure", self.growth, raising=False)
        monkeypatch.setattr(parallel, "_upper_sum", self.upper)
        monkeypatch.setattr(parallel, "_proportional_sum", lambda: self.figures[self.at])

    def growth(self) -> tuple[str, float]:
        if not self.started:
            self.started = True
            return "group", self.figures[0]
        return "group", self.figures[min(self.at + 1, len(self.figures) - 1)]

    def upper(self) -> float:
        self.at, self.looks = min(self.at + 1, len(self.figures) - 1), self.looks + 1
        return self.figures[self.at]


def test_workers_growing_toward_the_net_are_stopped_before_they_pass_it(monkeypatch):
    """1,000 MB a look toward a 12,500 MB net: the wait stops at the 12,000 MB look, whose growth since the last would take the next past
    the net; read only against the net, it stopped at the next look, 13,000 MB, 500 MB past it."""
    climb = Climb(monkeypatch, [9_000.0, 10_000.0, 11_000.0, 12_000.0, 13_000.0, 14_000.0])
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            with pytest.raises(parallel.MemoryNetReached) as stopped:
                pool.map(sleeps, [1, 2], chunk=1)
    assert climb.figures[climb.at] == 12_000.0  # the stop came at the limit, not past it
    words = str(stopped.value)
    assert "held 12,000 MB and once grew 1,000 MB between two looks" in words and "could pass the limit of 12,500 MB before the next look" in words


def test_memory_that_holds_still_under_the_net_is_not_stopped(monkeypatch):
    """Memory that stays 200 MB under the net forecasts no growth: the workers finish, as they did before."""
    Climb(monkeypatch, [12_300.0])
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            assert pool.map(naps, [1, 2], chunk=1) == [1, 2]


def test_a_memory_past_the_net_is_said_as_before(monkeypatch):
    """A jump past the net within one look (a forecast of nothing at the first look) is stopped at that look with the reading as before."""
    Climb(monkeypatch, [9_000.0, 13_000.0])
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            with pytest.raises(parallel.MemoryNetReached, match="held 13,000 MB, the limit is 12,500 MB; the workers were stopped"):
                pool.map(sleeps, [1, 2], chunk=1)


def test_the_wait_looks_at_the_memory_by_time_while_a_net_is_watched(monkeypatch):
    """A worker at work for a second: the wait reads the memory every `LOOK_SECONDS` (0.1 s), not every half second."""
    climb = Climb(monkeypatch, [1_000.0])
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            assert pool.map(naps, [1, 2], chunk=1) == [1, 2]
    assert climb.looks >= 4  # about ten looks in the second the workers took; at the half second's pace, two


def test_without_a_net_nothing_is_forecast_and_no_look_is_made(monkeypatch):
    """A run with no memory net: the wait reads no memory and stops for none (the workers finish)."""
    climb = Climb(monkeypatch, [99_000.0])
    with WorkerPool(make_base, (0,), workers=2) as pool:
        assert pool.map(naps, [1, 2], chunk=1) == [1, 2]
    assert climb.looks == 0


def test_the_callers_stop_is_still_asked_at_its_own_pace(monkeypatch):
    """The memory's looks come five times as often, the caller's `stop` (a search's own net, #1340) is asked every `WATCH_SECONDS` as before."""
    Climb(monkeypatch, [1_000.0])
    asked = []
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            futures = [pool.submit(naps, [1]), pool.submit(naps, [2])]
            pool.gather(futures, stop=lambda: asked.append(1))
    assert 1 <= len(asked) <= 3  # about two in the second the workers took


def test_a_growth_figure_whose_source_changes_forecasts_no_growth(monkeypatch):
    """The group's figure unread at one look (a worker ending): the resident sum, gigabytes above it since each worker counts the pages it
    shares in full, is not taken for growth, and memory that holds still under the net is not stopped (checker, #2289)."""
    Climb(monkeypatch, [9_000.0])
    sources = iter([("group", 9_000.0), ("resident", 40_000.0), ("group", 9_000.0)] + [("resident", 40_000.0)] * 1_000)
    monkeypatch.setattr(parallel, "_growth_figure", lambda: next(sources))
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            assert pool.map(naps, [1, 2], chunk=1) == [1, 2]


def test_a_look_with_no_growth_figure_forecasts_no_growth(monkeypatch):
    Climb(monkeypatch, [9_000.0])
    figures = iter([("group", 1_000.0), None] + [("group", 9_000.0)] * 1_000)
    monkeypatch.setattr(parallel, "_growth_figure", lambda: next(figures))
    with parallel.memory_net(12_500.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            assert pool.map(naps, [1, 2], chunk=1) == [1, 2]


def test_the_most_grown_over_one_interval_is_kept_for_the_looks_after_it(monkeypatch):
    """A jump of 1,500 MB in one interval (the looks came seconds apart while a large result was unpacked), then 100 MB a look: the wait stops
    at the first look within 1,500 MB of the 12,050 MB net, 10,600 MB, since such an interval may come again; forecast from the last
    interval alone (100 MB) it read on to the net."""
    climb = Climb(monkeypatch, [9_000.0, 10_500.0, 10_600.0, 10_700.0, 10_800.0] + [10_800.0 + 100.0 * step for step in range(1, 20)])
    with parallel.memory_net(12_050.0):
        with WorkerPool(make_base, (0,), workers=2) as pool:
            with pytest.raises(parallel.MemoryNetReached, match="held 10,600 MB and once grew 1,500 MB"):
                pool.map(sleeps, [1, 2], chunk=1)
    assert climb.figures[climb.at] == 10_600.0
