"""The envelope search on random graphs (ticket #377, OR-12, OR-13): the exact optimum, a smaller expansion for a strong bound, and a control that fails.

The search (`planner/_envelope.py`) is generic, so it is tested on random stochastic shortest path graphs with cycles and a restart
(`tests/envelope_support.py`), where the optimum is known by a dense solve that shares no code with it:

* with a lower bound `alpha * V*` (and `alpha * Q*` for every offer) for `alpha` from 1 (perfect) to 0 (no information), the mean the search ends
  with is the dense optimum, and the plan it names is an optimal action at every state it reaches;
* the strong bound expands fewer states than the full graph reaches and builds fewer kernels than there are (state, offer) pairs; the weak bound
  expands at least as many and still ends exact;
* the control: a lower bound raised above the exact value at some offers (`planted`) makes the search end on a plan that costs more than the optimum, and the same check
  that passes for `alpha <= 1` catches it. A test of the cut that no wrong cut could fail would prove nothing;
* the bound it reports, `lower`, never passes the exact value and does not fall from round to round; a net ends the search with the best plan it can
  execute and says it is not exact; a given start item has no restart to fall back on, and then a net that ends it before its first plan has
  closed ends it with an error that says so (the upper side and the stop at a proved gap are `tests/test_envelope_gap_stop.py`, #826).

The crafting problem on a real route (the plan and the mean against the full walk) is `tests/test_cli_envelope_real.py`.
"""

import math

import numpy as np
import pytest
from envelope_support import ExplicitProblem, dense_optimum, q_value, random_graph

from crafting_system.planner import _envelope as envelope
from crafting_system.planner._envelope import FALL_LIMIT, Net, NoPolicy, Search, resident_mb
from crafting_system.solver import policy_reach, solve_packed

SEEDS = range(12)
SIZE = 60
TOLERANCE = 1e-8


def run(seed: int, alpha: float, planted: float = 0.0, **options):
    graph = random_graph(seed, SIZE)
    value, _ = dense_optimum(graph)
    problem = ExplicitProblem(graph, value, alpha, planted)
    options.setdefault("guard", not planted)  # the controls plant a wrong bound and watch what it does; `test_cli_envelope_guard.py` has the guard on
    search = Search(problem, **options)
    return graph, value, problem, search.run()


def answer(result):
    """The mean the graph the search ended with is solved to, and the offer it takes at each state its policy reaches."""
    solved = solve_packed(result.graph, merge=False)
    reach = policy_reach(result.graph, solved.action, 0)
    plan = {result.states[i]: int(result.graph.act_tag[solved.action[i]]) for i in reach.tolist() if solved.action[i] >= 0}
    return float(solved.value[0]), plan


def check_exact(graph, value, result) -> None:
    """The ends of the search are the dense optimum: the mean, and an optimal offer at every state the plan reaches."""
    assert result.exact
    mean, plan = answer(result)
    assert mean == pytest.approx(value[0], rel=TOLERANCE)
    for state, offer in plan.items():
        assert q_value(graph, value, state, offer) <= value[state] * (1 + TOLERANCE), (state, offer)
    assert result.lower <= value[0] * (1 + 1e-12)
    assert result.lower == pytest.approx(value[0], rel=1e-6)  # pinned: LB = UB


@pytest.mark.parametrize("alpha", [1.0, 0.98, 0.7, 0.3, 0.0])
@pytest.mark.parametrize("seed", SEEDS)
def test_the_search_returns_the_exact_optimum(seed, alpha):
    graph, value, problem, result = run(seed, alpha)
    check_exact(graph, value, result)
    history = result.stats.lower_history
    assert all(a <= b * (1 + 1e-9) + 1e-12 for a, b in zip(history, history[1:])), history  # a consistent bound only rises
    assert result.stats.largest_fall <= 1e-9
    assert history[-1] <= value[0] * (1 + 1e-9)


def test_a_strong_bound_expands_fewer_states_than_the_full_graph():
    expanded = realized = reachable = pairs = 0
    for seed in SEEDS:
        graph, value, problem, result = run(seed, 0.99)
        check_exact(graph, value, result)
        full = graph.reachable()
        assert result.stats.expanded <= len(full)
        expanded += result.stats.expanded
        reachable += len(full)
        realized += result.stats.realized
        pairs += sum(len(graph.actions[s]) for s in full)
        assert len(set(problem.asked)) == len(problem.asked)  # a kernel is built once per (state, offer)
    assert expanded < 0.75 * reachable, (expanded, reachable)
    assert realized < 0.6 * pairs, (realized, pairs)


def test_a_weak_bound_expands_more_and_is_still_exact():
    strong = weak = 0
    for seed in SEEDS:
        graph, value, _, near = run(seed, 0.99)
        _, _, _, far = run(seed, 0.05)
        check_exact(graph, value, far)
        strong += near.stats.expanded
        weak += far.stats.expanded
        assert far.stats.expanded <= len(graph.reachable())
    assert weak > strong


def test_no_information_at_all_still_ends_on_the_optimum():
    for seed in SEEDS:
        graph, value, _, result = run(seed, 0.0)
        check_exact(graph, value, result)


def test_a_lower_bound_above_the_exact_value_is_caught():
    """The control: the check that every run above passes fails when the bound is planted above the exact value."""
    wrong = 0
    for seed in SEEDS:
        graph, value, _, result = run(seed, 1.0, planted=1.5)
        try:
            check_exact(graph, value, result)
        except AssertionError:
            wrong += 1
    assert wrong >= 3, wrong  # the cut believes a state costs more than it does, and ends on a dearer plan or a lower bound above the optimum


def test_a_planted_bound_shows_as_a_fall_of_the_lower_bound_in_most_runs():
    falls = [run(seed, 1.0, planted=1.5)[3].stats.largest_fall for seed in SEEDS]
    assert sum(fall > FALL_LIMIT for fall in falls) >= 6, falls  # what `envelope_result` refuses on; the dense comparison above is what catches the rest


def test_a_lower_bound_a_little_above_the_exact_value_is_caught_too():
    wrong = sum(_fails(seed, 1.0, 0.3) for seed in SEEDS)
    assert wrong >= 1, wrong


def _fails(seed: int, alpha: float, planted: float) -> bool:
    graph, value, _, result = run(seed, alpha, planted)
    try:
        check_exact(graph, value, result)
    except AssertionError:
        return True
    return False


def test_an_incumbent_gives_an_upper_bound_from_the_first_round_and_changes_nothing():
    for seed in SEEDS:
        graph = random_graph(seed, SIZE)
        value, _ = dense_optimum(graph)
        result = Search(ExplicitProblem(graph, value, 0.9), incumbent=lambda s, g=graph: [g.mover[s]]).run()
        check_exact(graph, value, result)
        first = result.stats.first_upper
        assert first is not None
        assert first >= value[0] * (1 - 1e-9)  # the policy of the incumbent (with a restart at every tip) can be executed: it costs no less than the optimum


def test_a_net_ends_the_search_on_an_executable_plan_and_says_it_is_not_exact():
    stopped = refused = 0
    for seed in SEEDS:
        graph = random_graph(seed, SIZE)
        value, _ = dense_optimum(graph)
        try:
            result = Search(ExplicitProblem(graph, value, 0.5), net=Net(states=20)).run()
        except NoPolicy as error:  # stopped before any policy that can be executed closed: no plan, and the error says why
            assert "limit is 20" in str(error)
            refused += 1
            continue
        if result.exact:
            continue
        stopped += 1
        assert result.stopped and "limit is 20" in result.stopped
        mean, _ = answer(result)
        assert math.isfinite(mean)
        assert result.lower <= value[0] * (1 + 1e-9)
        assert mean >= value[0] * (1 - 1e-9)  # a policy that can be executed costs at least the optimum
    assert stopped >= 3, (stopped, refused)


def test_a_given_start_item_has_no_restart_so_a_search_stopped_before_its_first_plan_closed_says_there_is_no_plan():
    graph = random_graph(3, SIZE)
    value, _ = dense_optimum(graph)
    problem = ExplicitProblem(graph, value, 0.5, restart=None)
    with pytest.raises(NoPolicy, match="no restart"):
        Search(problem, net=Net(seconds=0.0)).run()  # the time net ends the first plan's chain at the start
    closed = Search(ExplicitProblem(graph, value, 0.5, restart=None), net=Net(states=8)).run()  # beside the clock's rule the state net waits for the first round: the first plan closed (#826)
    assert not closed.exact and "limit is 8" in closed.stopped and not closed.restarts
    assert answer(closed)[0] >= value[0] * (1 - 1e-9) and closed.lower <= value[0] * (1 + 1e-9)


def test_a_run_counted_in_states_asks_its_count_at_every_state_of_the_first_plan_and_of_a_round():
    """#1101: under a count alone (`Net.pieces` set) the first plan's chain and a round stop once the states known reach the net, asked at every
    state (the same on any machine): a blind bound's chain walked the whole graph whatever N was (R10: 20,791 states and 11 GB at N = 300).
    #1105: a kernel whose new states would pass the net is left unmade, so the count never passes it."""

    def known(net: Net) -> tuple[int, str]:
        try:
            result = Search(ExplicitProblem(graph, value, 0.0), net=net).run()
        except NoPolicy as error:  # stopped before a plan closed: it says by what
            return error.states, str(error)
        return result.stats.touched, result.stopped or ""

    shorter = 0
    for seed in SEEDS:
        graph = random_graph(seed, 400)
        value, _ = dense_optimum(graph)
        (whole, _), (counted, said) = known(Net(states=8)), known(Net(states=8, pieces=800))  # the clock's rule: the chain is whole; a count
        assert "limit is 8" in said and counted <= min(8, whole)
        shorter += counted < whole
    assert shorter >= 3, shorter  # the chain over a blind bound is cut where the count reaches the net


def test_a_run_counted_in_states_stops_inside_a_round_where_its_count_reaches_the_net():
    """#1101: past the first plan, a round under a count alone is cut at the state where the states known reach the net (asked at every state,
    not when the clock polls); on the clock's rule the round would run to its end and know more."""

    def known(net: Net) -> tuple[int, int, str]:
        try:
            result = Search(ExplicitProblem(graph, value, 0.5), net=net).run()
        except NoPolicy as error:
            return error.states, -1, str(error)
        return result.stats.touched, result.stats.rounds, result.stopped or ""

    cut = 0
    for seed in SEEDS:
        graph = random_graph(seed, 400)
        value, _ = dense_optimum(graph)
        for states in (20, 40, 80):
            (whole, rounds, _), (counted, counted_rounds, said) = known(Net(states=states)), known(Net(states=states, pieces=100 * states))
            assert counted <= whole and (f"limit is {states}" in said or counted < states)
            cut += counted_rounds >= 1 and counted < whole and counted_rounds < rounds  # a round, after the first plan, ended inside
    assert cut >= 5, cut


def test_a_net_of_seconds_and_of_memory_stops_between_rounds():
    graph = random_graph(5, SIZE)
    value, _ = dense_optimum(graph)
    with pytest.raises(NoPolicy, match="time limit of 0 seconds"):  # stopped after the first round, before the start was looked at
        Search(ExplicitProblem(graph, value, 0.5), net=Net(seconds=0.0)).run()
    if resident_mb() is None:
        pytest.skip("the memory of this process cannot be read here, so the memory net is silent")
    with pytest.raises(NoPolicy, match="MB"):
        Search(ExplicitProblem(graph, value, 0.5), net=Net(memory_mb=0.001)).run()


def test_a_goal_at_the_start_is_solved_at_once():
    graph = random_graph(1, SIZE)
    value, _ = dense_optimum(graph)
    graph.goal.add(0)
    problem = ExplicitProblem(graph, np.zeros_like(value), 1.0)
    result = Search(problem).run()
    assert result.exact and result.stats.expanded == 0 and answer(result)[0] == 0.0


class _KeyedProblem(ExplicitProblem):
    """The explicit problem whose kernels are shared by a key: the true one (the kernel itself), or one that lies (the offer alone)."""

    lies: bool = False

    def kernel_key(self, state: int, position: int):
        if self.lies:
            return position  # two states with one offer then share a kernel they do not have
        return (position, frozenset(self.graph.actions[state][position].items())) if position in self.graph.actions[state] else None


@pytest.mark.parametrize("seed", SEEDS[:3])
def test_every_shared_kernel_is_checked_when_asked_and_a_true_key_changes_no_answer(seed, monkeypatch):
    monkeypatch.setattr(envelope, "CHECK_SHARED", True)
    graph = random_graph(seed, SIZE)
    value, _ = dense_optimum(graph)
    search = Search(_KeyedProblem(graph, value, 0.7), guard=True)
    result = search.run()
    check_exact(graph, value, result)
    assert search.stats.verified == search.hits  # every kernel shared by its key was built again and compared (#886)


def test_a_key_that_lies_is_caught_by_the_full_check_and_never_sampled_in_a_run(monkeypatch):
    graph = random_graph(SEEDS[0], SIZE)
    value, _ = dense_optimum(graph)
    lying = _KeyedProblem(graph, value, 0.0)
    lying.lies = True
    monkeypatch.setattr(envelope, "CHECK_SHARED", True)
    with pytest.raises(ValueError, match="share the kernel key"):
        Search(lying, guard=False).run()
    monkeypatch.setattr(envelope, "CHECK_SHARED", False)
    unchecked = Search(lying, guard=False)
    try:
        unchecked.run()
    except (ValueError, ArithmeticError):  # a lying key gives a wrong graph: whatever the run does with it, it checked nothing
        pass
    assert unchecked.stats.verified == 0


@pytest.mark.parametrize("seed", SEEDS)
def test_a_plan_in_hand_at_or_below_the_optimum_ends_the_search_with_a_lower_figure_that_reaches_it(seed):
    # #1069: `beaten_at` is the certified upper figure of a plan the caller holds; the search ends once no plan of its offers costs less (`Beaten`)
    graph, value, _, result = run(seed, 0.7)
    with pytest.raises(envelope.Beaten) as beaten:
        run(seed, 0.7, beaten_at=value[0])
    assert value[0] <= beaten.value.lower * (1 + 2e-6) and beaten.value.lower <= value[0] * (1 + 1e-9)
    above = run(seed, 0.7, beaten_at=value[0] * 1.01)[3]  # a plan in hand 1% dearer than the optimum: the search finds the optimum as before
    check_exact(graph, value, above)


def test_the_memory_net_is_asked_before_the_kernel_arrays_grow_and_the_search_stops_before_they_do(monkeypatch):
    # #839: the arrays grow by half again; the net is asked with that growth before it is taken. A process said to hold 1,000 MB under a limit
    # of 1,000.0001 MB passes every check of the net until the first growth (any growth takes more than 0.0001 MB): the search stops there
    monkeypatch.setattr(envelope, "resident_mb", lambda under=None: 1_000.0)
    monkeypatch.setattr(envelope, "AFTER_STATE_BYTES", 0)  # the room the pricing after a stop takes (#2243) is not what this test reads
    monkeypatch.setattr(envelope, "AFTER_ACTION_BYTES", 0)
    value, _ = dense_optimum(random_graph(SEEDS[0], SIZE))
    first = envelope.Kernels.__init__

    def small(self, room=None):  # arrays of 4 slots, so this small graph makes them grow
        first(self, room)
        self.ptr, self.succ, self.wt, self.prob = self.ptr[:4], self.succ[:4], self.wt[:4], self.prob[:4]

    monkeypatch.setattr(envelope.Kernels, "__init__", small)
    assert run(SEEDS[0], 0.7)[3].exact  # with no memory net the arrays grow as they need
    grown = []
    real = envelope.Kernels._room
    monkeypatch.setattr(envelope.Kernels, "_room", lambda self, k, e: grown.append((k, e, len(self.ptr), len(self.succ))) or real(self, k, e))
    with pytest.raises(envelope.NoPolicy) as refusal:  # refused at the first growth, before any plan: the search says it stopped, with its lower figure
        run(SEEDS[0], 0.7, net=envelope.Net(memory_mb=1_000.0001))
    assert "were to grow" in refusal.value.stopped and refusal.value.lower <= value[0] * (1 + 1e-6)
    k, e, ptr, succ = grown[-1]
    assert k + 2 > ptr or e + 2 > succ  # the last call wanted a growth, and the net refused it before it was taken
    assert len({(p, q) for *_, p, q in grown}) == 1  # no array grew
