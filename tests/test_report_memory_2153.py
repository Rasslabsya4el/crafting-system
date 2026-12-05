"""The guide's route read on a site plan builds none of the plan's actions (#2153).

R17's night run of 5 Dec made its plan (28,666.16 c), then its report stopped at the run's 12 GB memory net. Its saved plan, loaded in a fresh
process, holds 2.1 GB; the guide's route read on it grew by 1.5 to 1.7 GB a minute, to 12.5 GB in six and a half minutes: the divergences of
the route were read through the plan's policy as a mapping (`_reach.policy_states`, `PackedPolicy.__getitem__`), which built the action of every
state of the plan's policy with all its outcomes and held each one for the rest of the run, about a million of them. They are now read on the
policy's arrays (`_route_packed.policy_divergences`), and the route's action at a state it does not reach by its first rule the game allows
(`route_label`, no kernel built): the same 599,978 divergences, read in about three minutes, the whole comparison with the guide holding at most 1.0 GB more than the plan (3.1 GB at its peak).

Here the plan is the envelope search's on a small hand-made target (`test_route_reach`'s "two leaves": 199 states in its policy). The
divergences are checked against a reading by hand: the plan's policy walked breadth first through its actions built one by one, and the
route's action the first rule whose action the game allows. Nothing here reads the clock or the memory.
"""

import pytest
from targets_support import DATA

from crafting_system.actions import NotApplicableError, OutOfScopeError
from crafting_system.cli import evaluate_route
from crafting_system.planner import PackedPolicy, offer_action

from test_route_reach import ROUTES, judged, read, worlds  # noqa: F401 (a fixture)


@pytest.fixture(scope="module")
def two_leaves(worlds):  # noqa: F811
    target, prices = worlds["two leaves"]
    plan = judged(target, prices)
    assert isinstance(plan.policy, PackedPolicy) and len(plan.policy) == 199  # the site's kind of plan, with a policy of many states
    return plan


def by_hand(plan, route) -> list[tuple]:
    """`(state, the plan's action, the route's)` at every state of the plan's policy where they differ, breadth first from the start through
    the plan's actions built one by one, the route's action the first matching rule whose action the game allows (a gap is no divergence)."""
    walked = plan.policy.walked
    graph, mine = walked.graph, plan.policy.action_array
    by_label = {priced.label: priced for priced in plan.offers}
    found, order, seen = [], [plan.start], {plan.start}
    for state in order:
        i = walked.index[state]
        if plan.is_goal(state) or mine[i] < 0:
            continue
        ours = walked.offers[int(graph.act_tag[mine[i]])]
        theirs = None
        for rule in route.rules:
            if not rule.when.matches(state, DATA):
                continue
            if rule.do == "restart":
                theirs = "restart"
                break
            try:
                offer_action(plan.abstraction, by_label[rule.do], state, plan.start)
            except (NotApplicableError, OutOfScopeError):
                if route.skip_refused:
                    continue
                break
            theirs = rule.do
            break
        if theirs is not None and theirs != ours.label:
            found.append((state, ours.label, theirs))
        for successor, weight in offer_action(plan.abstraction, ours, state, plan.start).outcomes:
            if weight > 0 and successor not in seen:
                seen.add(successor)
                order.append(successor)
    return found


@pytest.mark.parametrize("name", list(ROUTES))
def test_the_divergences_on_a_packed_plan_are_read_without_building_its_actions(two_leaves, monkeypatch, name):
    plan = two_leaves
    route = read(ROUTES[name], plan)
    expected = by_hand(plan, route)

    def built(self, state):
        raise AssertionError("an action of the plan's policy was built to read the guide's route")

    monkeypatch.setattr(PackedPolicy, "__getitem__", built)
    result = evaluate_route(plan, route, DATA)

    assert [(d.state, d.solver_action, d.route_action) for d in result.divergences] == expected
    assert result.divergence == (result.divergences[0] if result.divergences else None)


def test_chaos_until_the_mod_parts_from_the_plan_at_198_of_its_199_states(two_leaves):
    """The plan rerolls with Harvest where the route uses Chaos: the count `by_hand` gives, pinned."""
    plan = two_leaves
    found = evaluate_route(plan, read(ROUTES["chaos until the mod"], plan), DATA).divergences

    assert len(found) == 198
    assert {(d.solver_action, d.route_action) for d in found} >= {("Harvest Reforge Lightning", "Chaos Orb")}


@pytest.mark.parametrize("skip", [False, True])
def test_a_rule_the_game_refuses_off_the_routes_reach_is_skipped_or_ends_the_reading_as_by_hand(two_leaves, monkeypatch, skip):
    """The game refuses the Chaos Orb on every item but the start (planted, as `test_route_reach` does): at a state of the plan the route does
    not reach, a strict route names no action there (no divergence) and under `skip_refused` its next rule (`restart`) is its action."""
    plan = two_leaves
    route = read(("skip_refused: true\n" if skip else "") + "rules:\n  - do: Chaos Orb\n  - do: restart\n", plan)
    chaos = next(priced for priced in plan.offers if priced.label == "Chaos Orb").offer.action
    kind = type(plan.abstraction)
    for name in ("kernel_key", "kernel"):
        real = getattr(kind, name)

        def refusing(self, state, action, real=real):
            if action is chaos and state != plan.start:
                raise NotApplicableError("the game refuses it here")
            return real(self, state, action)

        monkeypatch.setattr(kind, name, refusing)
    expected = by_hand(plan, route)

    found = [(d.state, d.solver_action, d.route_action) for d in evaluate_route(plan, route, DATA).divergences]

    assert found == expected
    assert ("restart" in {theirs for _, _, theirs in found}) is skip  # strict: the refused Chaos Orb ends the rules there, no divergence
