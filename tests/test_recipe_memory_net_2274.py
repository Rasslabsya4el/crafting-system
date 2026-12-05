"""The short recipe search asks its memory net often enough to stop under it (#2274; OR-39, OR-40).

The search's walks and weighings asked the run's memory net (`_recipe.memory_full`, 85% of the net) only every 200 pairs or looks. On a large
craft one pair's kernel takes about half a second to build, so 200 pairs passed between two questions while the process grew by gigabytes:
R06's recipe search stopped with "too large for the memory limit (12,288 MB)" at 14,910 MB (`.claude/scratch/t2274/R06-main.out`). Now each
of them asks by time as well (`MemoryPace`: every 200 calls, and once `MEMORY_ASK_SECONDS` has passed), so what the process grows between two
questions is bounded by the time between them.

The memory the search reads is patched (`parallel.own_mb`): each kernel the world gives adds 1 MB, and the clock of the pace is set so that
every question is due. Before #2274 the walk asked every 200 pairs and the weighing once a look, after all the look's kernels were built.
"""

from test_short_recipe_search import four_fixes

from crafting_system import parallel
from crafting_system.planner import NoShortRecipe, ShortRecipe, recipe_beside
from crafting_system.planner import _recipe
from crafting_system.planner._recipe import MEMORY_SHARE_FULL, MemoryPace

NET = 100.0  # MB: the search stops once the process holds 85 MB (`MEMORY_SHARE_FULL`)
KERNEL_MB = 1.0  # what each kernel the world gives adds to the process


def growing(monkeypatch, world, base: float) -> list:
    """The process holds `base` MB and `KERNEL_MB` more per kernel the world has given; every reading of the net says so."""
    given = [0]
    use = world.use

    def counted(state, action):
        given[0] += 1
        return use(state, action)

    world.use = counted
    held: list = []

    def own_mb(under=None):
        held.append(base + KERNEL_MB * given[0])
        return held[-1]

    monkeypatch.setattr(parallel, "own_mb", own_mb)
    return held


def test_the_search_stops_within_one_kernel_of_its_share_of_the_net(monkeypatch):
    monkeypatch.setattr(_recipe, "MEMORY_ASK_SECONDS", 0.0)  # every question is due by time: the test reads no clock
    world = four_fixes()
    held = growing(monkeypatch, world, 80.0)

    r = recipe_beside(world, catches=3, memory_mb=NET)

    assert isinstance(r, NoShortRecipe) and r.reason == "too large for the memory limit (100 MB)"
    limit = MEMORY_SHARE_FULL * NET
    stop = next(x for x in held if x >= limit)
    assert held[-1] == stop  # the first reading at the share is the last: the search asked no more and built no more
    assert stop <= limit + KERNEL_MB  # the stated margin: at most one kernel past the share, under the net itself
    assert stop < NET


def test_with_room_the_same_search_finds_its_recipe(monkeypatch):
    monkeypatch.setattr(_recipe, "MEMORY_ASK_SECONDS", 0.0)
    world = four_fixes()
    growing(monkeypatch, world, 0.0)

    assert isinstance(recipe_beside(world, catches=3, memory_mb=1e6), ShortRecipe)


def test_the_pace_asks_by_count_and_by_time(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(_recipe.time, "monotonic", lambda: clock[0])
    pace = MemoryPace(every=3)

    assert [pace.due() for _ in range(6)] == [False, False, True, False, False, True]  # by count, with no time passing
    clock[0] += _recipe.MEMORY_ASK_SECONDS
    assert pace.due()  # by time, between two counts
    assert not pace.due()  # asked: the time is counted again from here


def test_the_solve_starts_only_under_the_share_and_the_search_says_why_it_stopped(monkeypatch):
    """The process already holds more than 85% of the net when the plan's own routing is to be priced: the solve (`_recipe._solve`, whose
    arrays and factors no pace can stop once begun) is not started, and the search stops with its sentence and the note of the stop."""
    from crafting_system.cli._recipe_text import recipe_text

    monkeypatch.setattr(parallel, "own_mb", lambda under=None: 90.0)  # 90 MB of a 100 MB net: past the share from the start

    r = recipe_beside(four_fixes(), catches=3, memory_mb=NET)

    assert isinstance(r, NoShortRecipe) and r.reason == "too large for the memory limit (100 MB)"
    assert "the search stopped: too large for the memory limit (100 MB)" in r.searched
    assert "What the search did:" in recipe_text(r)
    assert not any("the plan's own routing, one step per action" in line for line in r.searched)  # the seed walk (it asks no net) was not priced
