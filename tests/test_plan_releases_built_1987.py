"""A finished plan holds no action its limits' reach walk built (#1987, OR-39, OR-40).

`_plan.finished -> display_limits` asks the presenter for the reach and flow limits; the reach walk (`cli/_reach.reach_limit`) builds every
action of the policy, and a `PackedPolicy` keeps each action it builds. The plan is held for the rest of the run, so those actions (each with
its kernel's outcome states) stayed with it through every later round: 174 MB on R10, 294 MB on R05 (hand measurement of 2026-12-03,
board #1434 H89). The walk now builds them for its own time only (`PackedPolicy.built_for_now`): the plan, its limits and its page are the
same as when they were kept, and the page builds again what it reads.
"""

import contextlib

import pytest

from test_growth_reset_closure import _three

from crafting_system.cli import build_report
from crafting_system.cli._route_view import route_page
from crafting_system.planner import PackedPolicy, _plan, plan_target


def _plan_and_page(data, aim, entries):
    plan = plan_target(data, aim, entries)
    built = dict(plan.policy._built) if isinstance(plan.policy, PackedPolicy) else None
    return plan, built, route_page(build_report(plan, data), data)


@pytest.mark.parametrize("lumped", [False, True])
def test_a_finished_plan_s_policy_holds_no_built_action_and_the_plan_and_its_page_are_the_same(monkeypatch, lumped):
    if lumped:  # shown by its lumped chain (`Plan.view_policy`, the reach read on `packed.view`, the chain on `_item_chain`), as a big plan
        monkeypatch.setattr(_plan, "VIEW_FROM_STATES", 1)
    data, aim, entries = _three()
    plan, built, page = _plan_and_page(data, aim, entries)
    assert isinstance(plan.policy, PackedPolicy) and len(plan.policy) > 1 and plan.lumped is lumped
    assert built == {}  # what the entry hands back: no action of the policy is held

    monkeypatch.setattr(PackedPolicy, "built_for_now", lambda self: contextlib.nullcontext())  # as before #1987: the walk keeps them
    kept, kept_built, kept_page = _plan_and_page(data, aim, entries)
    if not lumped:
        assert len(kept_built) == len(kept.policy)  # the reach walk built every action of the policy, and they were held

    assert plan.solution.values[plan.start] == kept.solution.values[kept.start] and plan.limits == kept.limits
    assert list(plan.policy.offers()) == list(kept.policy.offers())
    assert {s: (a.label, a.cost, tuple(a.outcomes)) for s, a in plan.policy.items()} == {s: (a.label, a.cost, tuple(a.outcomes)) for s, a in kept.policy.items()}
    assert page == kept_page  # byte for byte: the page reads the policy later and builds again what it reads


def test_the_walk_lets_go_only_of_what_it_built_and_builds_an_action_asked_twice_once(monkeypatch):
    data, aim, entries = _three()
    policy = plan_target(data, aim, entries).policy
    first, *rest = list(policy)
    held = policy[first]  # a reader's action, built before the walk
    made = []
    build = _plan.offer_action

    def counted(*args, **kwargs):
        made.append(args[2])
        return build(*args, **kwargs)

    monkeypatch.setattr(_plan, "offer_action", counted)
    with policy.built_for_now():
        for state in rest:
            assert policy[state] is policy[state]
        assert policy[first] is held
    assert made == rest
    assert set(policy._built) == {policy.walked.index[first]} and policy[first] is held
