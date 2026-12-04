"""The ladder's probe (#2078, `bound.py`'s docstring, `entry._bounded`): under a time net the first search at or above a plan's upper
figure walks only `PROBE_SHARE` of the walk time left. A probe that ends is that search; one that stops gives a followable plan whose
upper figure, when lower, is the next search's ceiling, and otherwise the same search walks again with all the time left. Either
way the plan is the whole search's: the same mean as the ladder without a probe, and no word of a stop.

The tests stop the probe's walk by hand (`Search._clock_over` patched for the probe's walk only, which they mark with an end of its
walk no clock reaches), so what they check holds on any machine: on a fast one a probe of 20% of a 600 s net would end these small
searches before any stop.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves; the dated snapshot without its `bases`).
"""

import pytest
from test_planner_entry import data  # noqa: F401 (data: the fixture)
from test_planner_price_bound import SMALL_RARE
from test_planner_rare import BASE, snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system.budget import TIME, Budget
from crafting_system_poe2.planner import entry, limits, plan_target
from crafting_system_poe2.planner.bound import upper_figure
from crafting_system_poe2.planner.search import Binding, Search

NET = Budget(aim_seconds=None, seconds=600.0, memory_mb=None)
PROBE_END = 1e12  # the end of the probe's walk the tests give: no clock reaches it, so only the patched stop below ends the probe


def probing(monkeypatch, stop_after: int | None) -> list[tuple[int, float | None]]:
    """The probe's walk stopped once it built `stop_after` states (None: at its first ask); the list fills with each search's
    (states built, mean or None when refused) as the ladder makes it, the probe's marked by its end of walk."""
    monkeypatch.setattr(entry, "_probe_until", lambda clock: PROBE_END)
    real = Search._clock_over

    def clock_over(self):
        if self.walk_until == PROBE_END:
            if stop_after is None or self.built >= stop_after:
                return Binding(limits.STAGE, TIME, 600.0, self.clock.elapsed())
            return None
        return real(self)

    monkeypatch.setattr(Search, "_clock_over", clock_over)
    searches: list[tuple[int, float | None]] = []
    solved = entry._solved_plan

    def traced(*args):
        try:
            plan = solved(*args)
        except Exception:
            searches.append((-1, None))
            raise
        searches.append((plan.states, upper_figure(plan.mean_cost, plan.start_price, plan.error_bound)))
        return plan

    monkeypatch.setattr(entry, "_solved_plan", traced)
    return searches


@pytest.fixture(scope="module")
def without_probe(data, snapshot):
    """The ladder under the same net with no probe: the whole search's plan (it ends long before the net)."""
    patch = pytest.MonkeyPatch()
    patch.setattr(entry, "PROBE_SHARE", None)
    try:
        return plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=False)
    finally:
        patch.undo()


def test_a_probe_that_ends_is_the_search_it_stands_for(data, snapshot, without_probe):
    """A probe of the default share ends these searches well within it: the same plan and the same number of searches."""
    plan = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=False)
    assert without_probe.stopped is None and plan.stopped is None
    assert plan.mean_cost == without_probe.mean_cost and plan.solves == without_probe.solves and plan.states == without_probe.states


def test_a_probe_stopped_at_once_walks_again_with_all_the_time(data, snapshot, without_probe, monkeypatch):
    """The probe stopped at its first ask finds no plan (a refusal a limit made): the same search walks again with all the time left,
    one search more than without the probe, and the plan is the whole search's, with no word of a stop (OR-13 says a stop only where
    one shaped the plan)."""
    searches = probing(monkeypatch, None)
    plan = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=False)
    assert plan.solves == without_probe.solves + 1
    assert plan.stopped is None and plan.mean_cost == pytest.approx(without_probe.mean_cost, rel=1e-12)
    assert plan.states == without_probe.states and searches[-1][0] == without_probe.states


@pytest.mark.parametrize("stop_after", [2, 5, 10, 20])
def test_a_probe_stopped_midway_gives_the_whole_searchs_plan(data, snapshot, without_probe, monkeypatch, stop_after):
    """The probe stopped after a few built states gives a followable plan or none; whether its figure tightens the ceiling or not,
    the ladder ends on a search that held every offer the bound keeps and reached no limit: the same mean as without the probe,
    no stop said, and no more states built in that last search than without the probe."""
    searches = probing(monkeypatch, stop_after)
    plan = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=False)
    assert plan.stopped is None and plan.mean_cost == pytest.approx(without_probe.mean_cost, rel=1e-9)
    assert plan.solves == without_probe.solves + 1 == len(searches)
    assert searches[-1][0] <= without_probe.states


def test_no_probe_without_a_time_net(data, snapshot, monkeypatch):
    """With no time net there is no share to walk: no probe, whatever `PROBE_SHARE` is."""
    unlimited = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=Budget.unlimited(), desecration=False)
    monkeypatch.setattr(entry, "PROBE_SHARE", None)
    off = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=Budget.unlimited(), desecration=False)
    assert unlimited.solves == off.solves and unlimited.mean_cost == off.mean_cost and unlimited.stopped is None


def test_a_probes_tighter_figure_is_the_next_ceiling_and_prunes_more(data, snapshot, monkeypatch):
    """With desecration the first plan's figure (10.43) is loose against the mean (7.34): the probe stopped after 200 built states
    gives a plan of figure near the mean, the next search walks under it and builds fewer states than the search at the first plan's
    figure, and the mean is the whole search's (to 1e-12: a ceiling under the figure drops an offer, and the solve's last digit moves)."""
    patch = pytest.MonkeyPatch()
    patch.setattr(entry, "PROBE_SHARE", None)
    try:
        whole = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=True)
    finally:
        patch.undo()
    searches = probing(monkeypatch, 200)
    plan = plan_target(SMALL_RARE, snapshot, data, base_price=BASE, budget=NET, desecration=True)
    (_, first), (_, probe), (last, _) = searches
    assert probe < first and last < whole.states
    assert plan.stopped is None and plan.mean_cost == pytest.approx(whole.mean_cost, rel=1e-12)
