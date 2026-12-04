"""A plan of a search a limit stopped, whose solve certifies its values only less closely than one part in a million, is shown with
that error stated (#1930; OR-32's note, OR-33, OR-13); the whole search's plan keeps the refusal (#1906).

No PoE2 search is known to give such a solve today, so the solve after the walk here is a stub that cannot certify: the real
`solve_packed`'s values, certified only to `BOUND`, and refused (`ConvergenceError`) as the solver refuses, when the caller
accepts less (`refuse_above`, default the solver's one part in a million). The search is `test_planner_entry.py`'s first proof
under `test_planner_limits.py`'s states net of 100 (a stopped search with a plan) or with no net (the whole search).
"""

import dataclasses

import pytest
from test_planner_entry import MOVEMENT_SPEED_AND_RUIN, data, ruin_priced, snapshot  # noqa: F401 (fixtures)

from crafting_system.budget import Budget
from crafting_system.solver import ConvergenceError, solve_packed
from crafting_system_poe2.planner import PlanRefused, plan_target
from crafting_system_poe2.planner import entry

BOUND = 0.002  # what the stub certifies: 0.2%, above OR-32's one part in a million and within its 1%


def certifying_only(bound: float):
    def solve(graph, *, refuse_above=None, **kwargs):
        solution = solve_packed(graph, **kwargs)
        if bound > (1e-6 if refuse_above is None else max(refuse_above, 1e-6)):
            raise ConvergenceError(f"the policy iteration certifies only a relative bound of {bound:.3g}", bound)
        return dataclasses.replace(solution, error_bound=bound)

    return solve


def test_a_stopped_search_whose_solve_cannot_certify_gives_its_plan_with_the_error_stated(data, ruin_priced, monkeypatch):
    certified = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100), desecration=False)
    assert certified.stopped is not None and certified.error_bound <= entry.CERTIFIED
    assert certified.lines()[0] == f"best plan found, not proved: mean cost {certified.mean_cost:.4g} Exalted Orbs."

    monkeypatch.setattr(entry, "solve_packed", certifying_only(BOUND))
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100), desecration=False)
    assert plan.stopped is not None and plan.error_bound == BOUND
    assert plan.mean_cost == certified.mean_cost and plan.steps == certified.steps  # the same plan, its error stated
    value = plan.mean_cost - plan.start_price  # the base is a price; the start's value carries the error
    low, high = plan.start_price + value * (1 - BOUND), plan.start_price + value * (1 + BOUND)
    assert plan.mean_range() == (low, high)
    lines = plan.lines()
    assert lines[0] == f"best plan found, not proved: mean cost {plan.mean_cost:.4g} Exalted Orbs, between {low:.4g} and {high:.4g}."
    assert lines[1] == (
        "Its figures are certified only to within 0.20% of themselves, not to one part in a million: the search stopped at a "
        f"limit, and its solve over the {plan.states:,} states it kept could not certify them more closely (OR-32)."
    )
    assert lines[2].startswith("The search stopped at the limit of 100 states")  # the limit, named as before (OR-13)
    assert not any("exact" in line for line in lines)


def test_the_whole_search_whose_solve_cannot_certify_is_still_refused(data, ruin_priced, monkeypatch):
    monkeypatch.setattr(entry, "solve_packed", certifying_only(BOUND))
    with pytest.raises(PlanRefused, match=r"certified relative error of 0\.002, where a plan's mean is certified to one part in a mill"):
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), desecration=False)


def test_a_stopped_search_whose_solve_certifies_less_closely_than_one_percent_is_refused(data, ruin_priced, monkeypatch):
    monkeypatch.setattr(entry, "solve_packed", certifying_only(0.05))
    with pytest.raises(
        PlanRefused,
        match=r"^the search stopped at the limit of 100 states.*certified relative error of 0\.05, where the plan of a search a limit "
        r"stopped is shown with an error of at most 1% stated, OR-32\), so no plan is given",
    ):
        plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100), desecration=False)
