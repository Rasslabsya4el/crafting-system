"""The PoE2 planner's run limits (#1881; OR-39, OR-40, OR-13, OR-33): `plan_target(..., budget=...)` stops its search at a time, memory
or states net, gives the best plan over the states it searched and says which limit stopped it, or is refused with "no plan found yet"
and the limit; with no budget it takes the machine's planner settings (`crafting.toml`'s `[planner]`, `crafting_system.config`).

Target and prices: `test_planner_entry.py`'s first proof (`MOVEMENT_SPEED_AND_RUIN` at the snapshot with Greater Essence of Ruin priced),
whose whole search knows 135 states (751 before #1896's smaller rare key) and whose plan costs 284.601 Exalted Orbs (hand-worked there). A states net
(`Budget.in_states`) gives the same plan on every machine; the walk is breadth-first from the start, and builds a state's actions only
while the states it knows are no more than the net, so it knows at most the net plus the outcomes of the last state it built.
"""

import dataclasses
import math

import pytest
from test_planner_entry import MOVEMENT_SPEED_AND_RUIN, data, ruin_priced, snapshot  # noqa: F401 (data, ruin_priced, snapshot: fixtures)

from crafting_system.budget import STATES, Budget, default_memory_mb, running
from crafting_system.config import MEMORY_SHARE_SETTING, load_config
from crafting_system_poe2.planner import NOT_PROVED, PlanRefused, budget_of, plan_target

FULL_MEAN = 284.60103416413943  # the whole search's plan (test_planner_entry.test_first_proof_...)


@pytest.fixture(scope="module")
def full(data, ruin_priced):
    return plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), desecration=False)


def holds_its_mean(plan) -> None:
    """Each step's mean is its price plus its outcomes' means (a goal 0, a state the plan does not act in absent): the plan is one
    the player can follow, and its mean is that plan's, not a bound."""
    expected = {step.state: step.expected for step in plan.steps}
    for step in plan.steps:
        after = sum(float(chance) * expected.get(state, 0.0) for state, chance in step.outcomes)
        assert step.expected == pytest.approx(step.price + after, rel=1e-9)
    assert plan.mean_cost == pytest.approx(plan.start_price + plan.steps[0].expected, rel=1e-12)


def test_with_no_limit_reached_the_plan_is_the_whole_searchs_and_names_no_stop(data, ruin_priced, full):
    assert full.stopped is None and full.states == 135
    assert full.mean_cost == pytest.approx(FULL_MEAN, rel=1e-9)
    roomy = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(135), desecration=False)
    assert roomy.stopped is None and roomy.mean_cost == full.mean_cost
    assert not any("stopped" in line for line in roomy.lines())


def test_a_states_net_ends_with_the_best_plan_over_the_states_searched_and_says_which_limit(data, ruin_priced, full):
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100), desecration=False)
    assert plan.label == NOT_PROVED
    stop = plan.stopped
    assert (stop.stage, stop.limit, stop.given, stop.reached) == ("the search", STATES, 100, 113)
    assert plan.states == 113 < full.states
    assert plan.lines()[1] == (
        "The search stopped at the limit of 100 states (113 reached): the plan is the best found over the 8 states it built, "
        "and a state past them starts again on a new base."
    )
    holds_its_mean(plan)
    assert plan.mean_cost == pytest.approx(522.7181699999998, rel=1e-9) and plan.mean_cost > full.mean_cost
    assert any(step.move.restart for step in plan.steps)


def test_a_larger_net_never_gives_a_dearer_plan(data, ruin_priced, full):
    means = [plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(n), desecration=False).mean_cost for n in (100, 120, 130)]
    assert all(later <= earlier * (1 + 1e-9) for earlier, later in zip(means, means[1:])) and means[-1] >= full.mean_cost * (1 - 1e-9)


def test_a_net_reached_before_any_plan_is_refused_with_the_limit(data, ruin_priced):
    with pytest.raises(PlanRefused) as refused:
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(75), desecration=False)
    reason = str(refused.value)
    assert reason.startswith("the search stopped at the limit of 75 states (83 reached): no plan found yet; no plan from a normal ")
    assert "over the 6 states it built (of the 83 it knew)" in reason and "Offered: Orb of Transmutation" in reason
    assert "no sequence of the offered actions reaches" not in reason  # not unreachable: stopped


@pytest.mark.parametrize(
    ("budget", "words"),
    [
        (Budget(aim_seconds=None, seconds=0.0, memory_mb=None, gap=0.0), "the time limit of 0 s"),
        (Budget(aim_seconds=None, seconds=None, memory_mb=1.0, gap=0.0), "the memory limit of 1 MB"),
    ],
)
def test_the_time_and_memory_nets_stop_the_search_and_say_so(data, ruin_priced, budget, words):
    """A net already passed at the start (0 s; 1 MB, below what any Python process holds): the search builds nothing."""
    with pytest.raises(PlanRefused, match=f"^the search stopped at {words} .*: no plan found yet; .* over the 0 states it built"):
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=budget, desecration=False)


def test_a_time_net_not_reached_changes_nothing(data, ruin_priced, full):
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget(aim_seconds=None, seconds=3600.0, memory_mb=None), desecration=False)
    assert plan.stopped is None and plan.mean_cost == full.mean_cost


def test_with_no_budget_the_machines_planner_settings_are_the_limits(data, ruin_priced, tmp_path, monkeypatch):
    """OR-40: the limit is a setting of the machine the run is on. A settings file with a memory limit of 1 MB stops the run."""
    settings = tmp_path / "crafting.toml"
    settings.write_text("[planner]\nmemory_limit_mb = 1\n", encoding="utf-8")
    monkeypatch.setenv("CRAFTING_CONFIG", str(settings))
    with pytest.raises(PlanRefused, match="^the search stopped at the memory limit of 1 MB"):
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, desecration=False)


def test_the_settings_read_as_limits(tmp_path):
    default = budget_of(load_config(env={}, project_root=tmp_path))  # no settings file: the built-in defaults
    assert (default.seconds, default.memory_mb, default.aim_seconds, default.states) == (600.0, default_memory_mb(), None, None)
    settings = tmp_path / "set.toml"
    settings.write_text('[planner]\ntime_limit_seconds = "none"\nmemory_limit_mb = 2048\n', encoding="utf-8")
    config = load_config(env={"CRAFTING_CONFIG": str(settings)}, project_root=tmp_path)
    assert (budget_of(config).seconds, budget_of(config).memory_mb) == (None, 2048.0)
    assert budget_of(dataclasses.replace(config, memory_limit_mb=MEMORY_SHARE_SETTING)).memory_mb == default_memory_mb()
    assert budget_of(dataclasses.replace(config, memory_limit_mb=None)).memory_mb is None


def test_a_run_that_holds_a_clock_keeps_its_own(data, ruin_priced):
    """A caller that runs the plan inside its own run (`budget.running`, one clock per run) keeps that run's limits."""
    with running(Budget.in_states(100).start()):
        plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), desecration=False)
    assert plan.stopped is not None and plan.stopped.given == 100 and math.isfinite(plan.mean_cost)


def test_a_time_net_reached_mid_walk_gives_the_plan_found_and_says_so(data, ruin_priced, full, monkeypatch):
    """The clock read as past a net of 60 s before the 51st state's build (a stand-in for a slow machine, so the test does not wait;
    the question asked before each state's build, `Search.over`): the walk ends there, the plan over those states is given with its
    exact mean, and its second line names the time limit."""
    from crafting_system.budget import TIME, Binding

    from crafting_system_poe2.planner.search import STAGE, Search

    asked = []

    def over(self):
        asked.append(self.built)
        return Binding(STAGE, TIME, 60.0, 61.0) if len(asked) > 50 else None

    monkeypatch.setattr(Search, "over", over)
    plan = plan_target(
        MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget(aim_seconds=None, seconds=60.0, memory_mb=None), price_bound=False, desecration=False
    )  # one walk, not the price bound's ladder (#2047)
    assert plan.stopped.limit == TIME and len(asked) == 51
    assert plan.lines()[1] == (
        "The search stopped at the time limit of 60 s (61 s spent): the plan is the best found over the 50 states it built, "
        "and a state past them starts again on a new base."
    )
    holds_its_mean(plan)
    assert plan.mean_cost >= full.mean_cost
