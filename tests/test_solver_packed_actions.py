"""`pack_model` keeps no `Action` of its caller and keys its kernels by a hash (#1963), with the same graph as before.

`PackedModel.actions[a]` rebuilds action `a` from the graph: the caller's label and cost, its outcomes in the caller's order with
repeated successors merged at their first position and zero weights dropped. The kernels are the ones the tuple-keyed dedup gave
(the same numbering, the same arrays), also when two distributions share a hash; and once `pack_model` returns, no `Action` the
model made is alive, which is where a PoE2 rare search held about 0.5 GB of its 1.7 GB (reference craft 1).
"""

import gc
import random

import numpy as np
import pytest

from crafting_system.solver import Action, Outcome, PackedBuilder, TabularModel, pack_model
from crafting_system.solver import _packed

from test_solver_packed import BIG, random_model


def merged(action: Action) -> tuple[Outcome, ...]:
    """The caller's outcomes, repeated successors merged at their first position, zero weights dropped."""
    found: dict = {}
    for state, weight in action.outcomes:
        if weight:
            found[state] = found.get(state, 0) + weight
    return tuple(Outcome(state, weight) for state, weight in found.items())


def messy_model(seed: int) -> TabularModel:
    """Random actions whose outcomes repeat successors, carry zero weights and come in no sorted order."""
    rng = random.Random(seed)
    n = rng.randint(3, 25)
    goal = n - 1
    table = {}
    for s in range(goal):
        actions = []
        for a in range(rng.randint(1, 4)):
            targets = [rng.randrange(n) for _ in range(rng.randint(1, 7))]
            weights = [rng.choice([0, 1, 2, 3, 7, BIG]) for _ in targets]
            weights[0] = weights[0] or 1
            actions.append(Action(("m", s, a), round(rng.uniform(0.1, 9), 3), tuple(zip(targets, weights))))
        actions.append(Action("finish", 40.0, ((goal, 1), (s, 2))))
        table[s] = actions
    return TabularModel([goal], table)


def tuple_keyed_kernels(model: TabularModel, packed) -> list[int]:
    """The kernel of every action as the dedup keyed by `tuple(sorted((successor, weight)))` numbered them (before #1963)."""
    kernels: dict[tuple, int] = {}
    found = []
    for state in packed.states:
        if model.is_goal(state):
            continue
        for action in model.actions(state):
            edges: dict[int, int] = {}
            for outcome in action.outcomes:
                if outcome.weight:
                    target = packed.index[outcome.state]
                    edges[target] = edges.get(target, 0) + outcome.weight
            found.append(kernels.setdefault(tuple(sorted(edges.items())), len(kernels)))
    return found


@pytest.mark.parametrize("seed", range(60))
@pytest.mark.parametrize("make", [random_model, messy_model], ids=["random", "messy"])
def test_every_packed_action_is_the_callers_action_rebuilt_in_its_order(make, seed):
    model = make(seed)
    packed = pack_model(model, [0])
    graph = packed.graph
    assert len(packed.actions) == graph.num_actions
    for i, state in enumerate(packed.states):
        offered = [] if model.is_goal(state) else list(model.actions(state))
        rebuilt = [packed.actions[a] for a in range(graph.act_ptr[i], graph.act_ptr[i + 1])]
        assert len(rebuilt) == len(offered)
        for got, action in zip(rebuilt, offered):
            assert got.label == action.label and got.cost == action.cost and got.extra_inputs == ()
            assert got.outcomes == merged(action)  # states and exact weights, in the caller's order
            assert all(type(weight) is int for _, weight in got.outcomes)
    assert packed.actions[-1] == packed.actions[len(packed.actions) - 1]
    assert packed.actions[0:2] == [packed.actions[0], packed.actions[1]]
    with pytest.raises(IndexError):
        packed.actions[len(packed.actions)]


@pytest.mark.parametrize("seed", range(60))
@pytest.mark.parametrize("make", [random_model, messy_model], ids=["random", "messy"])
def test_kernels_are_numbered_as_the_tuple_keyed_dedup_numbered_them(make, seed):
    model = make(seed)
    packed = pack_model(model, [0])
    assert packed.graph.act_kernel.tolist() == tuple_keyed_kernels(model, packed)


def same_graph(a, b) -> bool:
    fields = ("goal", "act_ptr", "act_tag", "act_cost", "act_kernel", "k_ptr", "k_succ", "k_wt", "k_prob")
    return all(np.array_equal(getattr(a, f), getattr(b, f)) for f in fields) and a.k_big == b.k_big


@pytest.mark.parametrize("seed", range(20))
def test_kernels_whose_hashes_collide_are_told_apart_edge_by_edge(seed, monkeypatch):
    model = messy_model(seed)
    expected = pack_model(model, [0])
    monkeypatch.setattr(_packed, "hash", lambda _: 7, raising=False)  # every distribution in one bucket
    got = pack_model(model, [0])
    assert same_graph(got.graph, expected.graph)
    assert list(got.actions) == list(expected.actions)


def test_a_hash_bucket_grows_from_one_kernel_to_a_list():
    builder = PackedBuilder()
    kernels: dict = {}
    first = _packed._shared_kernel(builder, kernels, [0, 1], [1, 2])
    assert _packed._shared_kernel(builder, kernels, [0, 1], [1, 2]) == first
    big = _packed._shared_kernel(builder, kernels, [0, 1], [BIG, BIG])
    assert big != first and _packed._shared_kernel(builder, kernels, [0, 1], [BIG, BIG]) == big
    assert len(kernels) == 2 and builder.kernels == 2


class FreshActions:
    """A model that makes new `Action` objects on every call and keeps none (as the PoE2 search does)."""

    def __init__(self, n: int) -> None:
        self.n = n

    def is_goal(self, state: int) -> bool:
        return state == self.n

    def actions(self, state: int):
        yield Action(("step", state), 1.0, tuple(Outcome(t, 1 + t % 3) for t in range(state, self.n + 1)))
        yield Action(("back", state), 2.0, ((0, 1), (state + 1, 1), (0, 4)))


def live_actions() -> int:
    gc.collect()
    return sum(1 for obj in gc.get_objects() if type(obj) is Action)


def test_pack_model_keeps_none_of_the_models_actions():
    before = live_actions()
    packed = pack_model(FreshActions(40), [0])
    assert live_actions() == before
    assert packed.actions[0] == Action(("step", 0), 1.0, tuple(Outcome(t, 1 + t % 3) for t in range(41)))
    assert packed.actions[1].outcomes == ((0, 5), (1, 1))
