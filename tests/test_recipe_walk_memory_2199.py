"""A recipe's walk is guarded by the memory it holds, not by a count of the kernels it builds (#2199; OR-39, OR-40).

The walk of a draft (`_recipe._walk`) refused a draft once it had built 1.143 kernels beyond the plan's graph per MB of the run's memory net
(#1967): a count that assumed every kernel took an essence's 0.4 MB, so that the walk stayed under half the net. A craft whose kernels are
small was refused at a tenth of that: a reach of about 6,000 kernels at a 5,500 MB net, with the process at 0.7 GB. Now the walk asks the
memory itself (`parallel.own_mb`, at the pace of #2274) and refuses a draft once it has grown the process by `WALK_SHARE` of the net,
or filled it to `WALK_FULL` of the net, below the share where the search ends (`MEMORY_SHARE_FULL`).

The world is a ladder: 'Step' (1 c) takes rung i to rung i + 1, the target is rung 400, every rung looks the same. The plan and the only
recipe: one step, 'Step', otherwise again: 400 c, 405 c with the start item. The world counts the kernels it builds beyond the plan's graph
(`built`, which #1967's count read from a finished plan's world; nothing reads it now: it is kept so that the first test shows the old
count refusing this ladder), and the memory each kernel adds is patched.
"""

from __future__ import annotations

import math

import pytest
from test_short_recipe import look
from test_short_recipe_search import Planned

from crafting_system import parallel
from crafting_system.planner import DraftStep, NoShortRecipe, RecipeDraft, ShortRecipe, recipe_beside
from crafting_system.planner import _recipe
from crafting_system.planner._recipe import MEMORY_SHARE_FULL, WALK_FULL, WALK_SHARE

RUNGS = 400
NET = 100.0  # MB: the old count allowed 114 kernels a walk at this net; one walk may now grow the process by 50 MB


class Ladder(Planned):
    def __init__(self) -> None:
        rung = look([0])
        items = {i: (rung, False) for i in range(RUNGS)} | {RUNGS: (look([2]), True)}
        acts = {(i, "Step"): (1.0, [(i + 1, 1)]) for i in range(RUNGS)}
        plan = {i: ("Step", float(RUNGS - i)) for i in range(RUNGS)} | {RUNGS: (None, 0.0)}
        super().__init__(items, acts, 0, plan, plan_mean=RUNGS + 5.0)
        self.kernels = 0

    def use(self, state, action):
        self.kernels += 1
        return super().use(state, action)

    def built(self) -> int:  # what a finished plan's world says (#1967's count read it): every kernel here is beyond the plan's graph
        return self.kernels


def held_by_kernels(monkeypatch, world: Ladder, per_kernel: float, base: float = 10.0) -> None:
    """The process holds `base` MB and `per_kernel` MB more per kernel the world has given; every question of the pace is due."""
    monkeypatch.setattr(_recipe, "MEMORY_ASK_SECONDS", 0.0)
    monkeypatch.setattr(parallel, "own_mb", lambda under=None: base + per_kernel * world.kernels)


def test_a_reach_of_many_small_kernels_is_priced(monkeypatch):
    """400 kernels a walk, over three times the 114 the count allowed at a 100 MB net, but they hold no memory: the search prices the recipe."""
    world = Ladder()
    held_by_kernels(monkeypatch, world, 0.0)

    r = recipe_beside(world, catches=3, memory_mb=NET)

    assert isinstance(r, ShortRecipe), getattr(r, "reason", r)
    assert math.isclose(r.mean, RUNGS + 5.0)


def ladder_draft() -> RecipeDraft:
    return RecipeDraft((DraftStep(1, "Step", (), "again", None),), 1)


def test_a_walk_that_grows_the_process_past_its_share_of_the_net_is_refused_and_says_so(monkeypatch):
    """Each kernel holds 1 MB: the walk is refused once it has grown the process by over half the net (50 MB), as a broken rule of the draft
    ("reach too large", the search goes on with the next draft), before the process reaches 85% of the net, which ends the search."""
    world = Ladder()
    held_by_kernels(monkeypatch, world, 1.0)

    r = recipe_beside(world, ladder_draft(), catches=3, memory_mb=NET)

    assert isinstance(r, NoShortRecipe) and r.rule == "reach too large"
    assert "grew the process from 10 to 61 MB" in r.reason and "past the 60 MB one walk may fill" in r.reason
    assert world.kernels == WALK_SHARE * NET + 1  # asked at each kernel: stopped at the first reading past the room


def test_a_walk_leaves_a_fifth_of_the_net_free_and_the_search_goes_on(monkeypatch):
    """The process holds 50 MB as the walk starts: half the net more would pass 85 MB, where the search ends (`memory_full`). The walk
    stops at 80 MB (`WALK_FULL`) instead: the draft is refused, said as a broken rule of the draft, under the search's own stop."""
    world = Ladder()
    held_by_kernels(monkeypatch, world, 1.0, base=50.0)

    r = recipe_beside(world, ladder_draft(), catches=3, memory_mb=NET)

    assert isinstance(r, NoShortRecipe) and r.rule == "reach too large"
    assert "past the 80 MB one walk may fill" in r.reason
    assert 50.0 + world.kernels == WALK_FULL * NET + 1 < MEMORY_SHARE_FULL * NET


def test_a_process_already_near_its_net_leaves_the_stop_to_the_net(monkeypatch):
    """The process holds 82 MB, past `WALK_FULL` (80 MB), as the walk starts, and its kernels add little (memory kept from an earlier walk
    is reused): the draft is priced, not refused for memory the walk never grew; the net's own stop at 85 MB stays the guard."""
    world = Ladder()
    held_by_kernels(monkeypatch, world, 0.001, base=82.0)  # 400 kernels a walk: 0.4 MB, under the 85 MB stop

    r = recipe_beside(world, ladder_draft(), catches=3, memory_mb=NET)

    assert isinstance(r, ShortRecipe), getattr(r, "reason", r)


def test_memory_that_cannot_be_read_refuses_no_walk(monkeypatch):
    world = Ladder()
    monkeypatch.setattr(_recipe, "MEMORY_ASK_SECONDS", 0.0)
    monkeypatch.setattr(parallel, "own_mb", lambda under=None: None)

    assert isinstance(recipe_beside(world, ladder_draft(), catches=3, memory_mb=NET), ShortRecipe)


@pytest.mark.parametrize("per_kernel", [0.0, 0.05])
def test_the_same_draft_within_its_share_is_priced(monkeypatch, per_kernel):
    world = Ladder()
    held_by_kernels(monkeypatch, world, per_kernel)  # 400 kernels of 0.05 MB a walk: 20 MB, under the 50 MB room

    r = recipe_beside(world, ladder_draft(), catches=3, memory_mb=NET)

    assert isinstance(r, ShortRecipe), getattr(r, "reason", r)
    assert math.isclose(r.mean, RUNGS + 5.0)


def test_a_draft_the_time_budget_ended_before_is_not_named_as_a_broken_rule(monkeypatch):
    """Every walk of a draft is refused ("reach too large"), the plan's routing is then turned into signs step by step, and the time budget
    ends there, before the base it gives is priced: the search says the last rule a draft broke, not "the last draft broke this rule: not
    priced" (R14 at a 12,288 MB net, #2199)."""
    from crafting_system.planner import _recipe_search

    world = Ladder()
    held_by_kernels(monkeypatch, world, 0.001)
    monkeypatch.setattr(_recipe, "walk_ceiling", lambda held0: held0)  # no room: every walk of a draft is refused at its first question
    clock = [0.0]
    monkeypatch.setattr(_recipe_search.time, "monotonic", lambda: clock[0])
    convert = _recipe_search._convert

    def out_of_time(*args, **kwargs):
        got = convert(*args, **kwargs)
        clock[0] = 1e9  # the budget ends while the plan's routing is turned into signs
        return got

    monkeypatch.setattr(_recipe_search, "_convert", out_of_time)

    r = recipe_beside(world, catches=3, memory_mb=NET, seconds=60.0)

    assert isinstance(r, NoShortRecipe)
    assert "the last draft broke this rule: reach too large: the recipe's reach grew the process" in r.reason
    assert "not priced" not in r.reason


def test_a_walk_stops_at_the_search_time_budget(monkeypatch):
    """A walk freed of the kernel count can run for minutes on a large craft (R14: 1,288,216 pairs in about 420 s), past the search's
    budget, which was read only between two prices. The walk now reads the budget at the pace of its memory questions and stops there: the
    draft is not priced and named as no broken rule. The clock here is the kernels built: one second a kernel, a budget of 1,000 s."""
    from crafting_system.planner import _recipe_search

    world = Ladder()
    held_by_kernels(monkeypatch, world, 0.0)
    monkeypatch.setattr(_recipe_search.time, "monotonic", lambda: float(world.kernels))

    r = recipe_beside(world, catches=3, memory_mb=NET, seconds=1000.0)

    assert isinstance(r, NoShortRecipe)
    assert world.kernels <= 1000 + 1  # no kernel built past the budget's end (one pair asks at most one)
    assert "not priced" not in r.reason and any("time budget" in line for line in r.searched)
