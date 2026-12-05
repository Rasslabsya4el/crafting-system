"""The stages after a walk stopped at the memory net keep under it (ticket #2243; OR-39, OR-40).

A walk the memory net stopped was followed by the pricing of the plan it held (its upper graph built and solved) and the merge of the answer,
and none of them asked the net: a stop at 12,289 MB of a 12,288 MB net went on to 15,135 MB, the pricing's solve on the 4.9 million states the
walk had found taking most of it. Now the net keeps free, while the search walks, the room those stages take on the graph as it stands
(`_envelope.Search._after_mb`, from its states and actions), and says so when that room is what stops it; and the stop's pricing is asked
before it is built: when it would pass the net and an earlier plan was priced, that plan is the answer and the stop says why.

The memory the search reads is patched (`_envelope.resident_mb`), and the room per state is set by the test so that it matters on a search of
a hundred states. On the code before #2243 the first test's search never stops (the process holds less than its net) and the second prices
the graph past its net.
"""

import pytest
from coarse_support import abstraction
from test_packed_walk_light import START_ITEM, make_offers
from test_planner_blocking_crafts import S, _prices, data, target  # noqa: F401  (the belt world and its fixtures)

from crafting_system import budget, parallel
from crafting_system.budget import MEMORY, NO_PLAN, Budget
from crafting_system.planner import _envelope
from crafting_system.planner._envelope import Net, Search
from crafting_system.planner._envelope_plan import envelope_limits, envelope_result
from crafting_system.planner import PlanSettings, _offers, plan_target
from crafting_system.planner._limits import BUDGET
from crafting_system.planner._plan import bind_search


def held(monkeypatch, mb: float) -> None:
    """Every reading of the memory says `mb`: the search's (`_envelope.resident_mb`), the bound's build's (`parallel.held_mb`) and the run's
    clock's (`budget.process_mb`), so the test reads nothing of the process it runs in (a CI shard holds more than these nets)."""
    monkeypatch.setattr(_envelope, "resident_mb", lambda under=None: mb)
    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: mb)
    monkeypatch.setattr(budget, "process_mb", lambda pid=None: mb)


@pytest.fixture
def polled(monkeypatch):
    monkeypatch.setattr(_envelope, "POLL_SECONDS", 0.0)  # the walk asks its net at every tip: the test reads no clock


def test_the_walk_keeps_room_for_the_pricing_after_its_stop_and_says_so(polled, monkeypatch):
    """The process holds 1,000 MB of a 1,001 MB net; the stages after a stop take 1 MB per 95 states (the test's figure): the search stops once
    its graph is that large, with its plan in hand, and its stop line names the pricing it kept the room for."""
    ab = abstraction()
    start = ab.compress(START_ITEM)
    free = envelope_result(ab, start, make_offers())
    assert free.info["envelope"].exact and free.info["envelope"].touched > 100  # with no net the search goes past the room it is given below
    held(monkeypatch, 1_000.0)
    monkeypatch.setattr(_envelope, "AFTER_STATE_BYTES", 2**20 / 95, raising=False)  # (not raising: on the code before #2243 the search runs on)
    monkeypatch.setattr(_envelope, "AFTER_ACTION_BYTES", 0, raising=False)
    found = envelope_result(ab, start, make_offers(), net=Net(memory_mb=1_001.0))
    info = found.info["envelope"]
    assert not info.exact and not info.held  # the walk left the room: the plan it walked to is priced, not an older one
    assert info.stopped == "the process held 1,000 MB and the pricing of the plan after the stop takes about 1 MB more, the limit is 1,001 MB"
    assert info.touched * (1.0 + _envelope.AFTER_SLACK) / 95 >= 1.0  # stopped once the room was due, and not before it
    assert found.solution.values[start] >= free.solution.values[start] - 1e-9  # a plan in hand, never cheaper than the exact one
    # the plan's page names the memory limit, with the room kept, not the time limit the run did not reach (OR-13)
    assert info.memory_kept is not None and info.memory_kept[0] == 1_000.0
    clock = Budget(seconds=600.0, memory_mb=1_001.0).start()
    bind_search(clock, info)
    (binding,) = clock.bindings
    assert binding.limit == MEMORY and binding.given == 1_001.0 and binding.reached == 1_000.0
    assert "the memory limit of 1,001 MB (1,000 MB held, and 1 MB kept free to work out the cost of the plan after the stop)" in binding.words()


def test_the_room_check_before_the_arrays_grow_keeps_the_pricing_s_room_too(monkeypatch):
    """`_room_check` (the kernel arrays' growth, #839) adds the same room: a growth that fits under the net but leaves less than the pricing
    takes is refused with words that say so."""
    search = Search.__new__(Search)
    search.net = Net(memory_mb=1_000.0)
    search._round = None
    search.states = [object()] * 1_000
    search.stats = _envelope.SearchStats()
    monkeypatch.setattr(_envelope, "resident_mb", lambda under=None: 900.0)
    monkeypatch.setattr(_envelope, "AFTER_STATE_BYTES", 2**20 / 10)  # 100 MB for the 1,000 states
    monkeypatch.setattr(_envelope, "AFTER_ACTION_BYTES", 0)
    with pytest.raises(_envelope.MemoryNet) as refused:
        search._room_check(10.0)
    assert "would leave less than the 110 MB the pricing of the plan after the stop takes under the limit of 1,000 MB" in str(refused.value)
    monkeypatch.setattr(_envelope, "AFTER_STATE_BYTES", 2**20 / 1_000)  # 1 MB: the growth fits with its room
    search._room_check(10.0)


def test_a_stop_s_pricing_that_would_pass_the_net_gives_way_to_the_plan_priced_before(polled, monkeypatch):
    """The process reads under its net until the search knows 95 states, and 10,000 MB of a 5,000 MB net after: the walk stops there, and the
    pricing of the graph it walked to would pass the net. The plan priced before (the first plan's) is the answer, the stop says the memory
    net, and the search's line says why the plan of the stop was not priced."""
    searches: list[Search] = []
    made = Search.__init__

    def keep(self, *args, **kwargs):
        made(self, *args, **kwargs)
        searches.append(self)

    monkeypatch.setattr(Search, "__init__", keep)
    monkeypatch.setattr(_envelope, "resident_mb", lambda under=None: 10_000.0 if searches and len(searches[-1].states) >= 95 else 1.0)
    priced: list[int] = []
    graph = Search._graph

    def watched(self, mode):
        built = graph(self, mode)
        if mode == "upper":
            priced.append(built.n)
        return built

    monkeypatch.setattr(Search, "_graph", watched)
    said: list[str] = []
    ab = abstraction()
    start = ab.compress(START_ITEM)
    found = envelope_result(ab, start, make_offers(), net=Net(memory_mb=5_000.0, seconds=1_000.0), progress=said.append)
    info = found.info["envelope"]
    assert info.held and not info.exact
    assert info.stopped == "the process held 10,000 MB, the limit is 5,000 MB"
    assert all(n < 95 for n in priced)  # no upper graph was built once the memory stood past the net
    kept = [line for line in said if "could not be priced within the memory limit" in line]
    assert len(kept) == 1 and "past the limit of 5,000 MB" in kept[0] and "the last plan that could is kept" in kept[0]
    assert found.solution.values[start] == pytest.approx(info.upper, rel=1e-6)
    assert info.held_why == "memory" and info.memory_kept is None  # the process itself was past the net: its peak names it
    (stopped,) = [limit for limit in envelope_limits(info) if limit.what == "The search was stopped"]
    assert "working out the cost of the last plan it had would have passed the memory limit, so the plan shown is the one before it" in stopped.why


def test_through_the_planner_s_entry_a_run_whose_search_the_room_stopped_names_the_memory_limit(data, target, monkeypatch):  # noqa: F811
    """The belt of `test_planner_blocking_crafts` through `plan_target`, its process said to hold 1,000 MB of a 1,001 MB net, the room per state
    set so that the search of its plan stops at it: the answer is a plan, and the run's limits name the memory limit with the room kept, not
    the time limit the run did not reach (the rounds' stop, `_plan`, reads the clock, which sees the process under the net)."""
    monkeypatch.setattr(_offers, "BLOCKING_CRAFTS", True)
    monkeypatch.setattr(_envelope, "POLL_SECONDS", 0.0)
    held(monkeypatch, 1_000.0)
    monkeypatch.setattr(_envelope, "AFTER_STATE_BYTES", 2**20 / 3, raising=False)  # 1.1 MB on four states: the plan's search stops at it
    monkeypatch.setattr(_envelope, "AFTER_ACTION_BYTES", 0, raising=False)
    settings = PlanSettings(recipe_starts=False, start_price=S, solver="envelope", budget=Budget(seconds=10_000.0, memory_mb=1_001.0))
    plan = plan_target(data, target, _prices(), settings)
    stops = [limit for limit in plan.limits if limit.kind == BUDGET]
    assert plan.search is not None and plan.search.memory_kept is not None  # the plan's own search was stopped by the room
    assert len(stops) == 1 and any("memory limit of 1,001 MB" in name and "kept free" in name for name in stops[0].names)
    assert not any(NO_PLAN in name for name in stops[0].names)
