"""The steps of a policy: one step per player action, with the exact mixture of the chances of its item states.

A step is the set of states on which the policy takes the same action, found by its label and nothing else
(OR-18): states with different actions branch, and neither a different chance nor a detail the search does not
track splits one action into several steps. States with no action (a dead end of a policy, a gap of a given
route) are steps too, one per reason. Steps are numbered in the order their first state is met breadth-first.

The states are item states, never the blocks of a lumped chain: a lumped view shows a block by one member, and
what a page says about an item (a mod lost, the tiers a draw can add) is a fact about one item. `Chain` is the
policy on item states as arrays: a state per row, and for each state the kernel it moves by, each kernel held once
(`Kernels`), so a state costs the same whatever the edges of its kernel (R04: 15,003 states, 4,038 kernels; copied per
state they were 48.7 million edges, ticket #689). `chain_of_policy` makes one from any policy mapping and `_route_chain`
makes one from the walked graph of a packed plan, without building an `Action` per state. `flow_of(chain)` is the one
place the steps are made.

The page on lumped chains (ticket #689, class C7 of #812). Nothing of the page reads a copy of the edges per state. The
solves run on two exact quotients of the chain, both lumpable (the states of a block move alike into every block, so a
block's visits are the sum of its states' and the chance of hitting a union of blocks is the same on the quotient):
the kernel classes (the states that share a kernel), whose visits give every state's own visits in one pass over the
kernels (`_solved`: v[s] = [s = start] + sum over the kernels k of (the visits of the states that move by k) x k's
chance into s); and the chain lumped with the labels of the steps (`_page_blocks`, `solver/_packed_lump.lump_states`),
on which the chance of entering each step is solved (`_entries`; R04's plan lumps to some hundreds of blocks, so one
inverse gives every step). The edges of the steps are read once per (kernel, step, loss class): the states of one share
their outcomes and, through `LossReader.classes`, what an outcome loses.

The chances of a step (OR-20). The states of one step need not have the same chance for an outcome, so the step
shows the mixture of them: for an outcome, the sum over the step's states of (expected visits of the state x its
chance) divided by the expected visits of the step. The weights are the expected visits from the start under the
policy itself: row `start` of N = (I - Q)^-1, where Q holds the chances among the states that have an action and can
reach a goal. They are the solution of the system (I - Q)^T v = e_start with each self-loop divided out so that no
`1 - p` is formed, by the one linear solve of the planner (`solver/_packed_linear.py`, #841): dense for at most `DENSE_LIMIT`
such states (inverted without a subtraction), else BiCGSTAB on the edge arrays (memory O(edges), never O(states^2)) to its first
stagnation, and when that answer's error estimate is above what is taken, the exact solve by the cycles of the chain (the
transposed one for the visits), whatever the number of states. The dense solve and the iteration are two ways to the same
numbers, a speed choice and no cut (a test lowers the limit and compares). What is shown is measured: its backward error and
the estimate of its error, never the residual BiCGSTAB claims of its own recurrence (tickets #584 and #600). The chances are
`Fraction`s of integer weights turned to float64 once (correctly rounded). From the same visits come the uses of a
step (the sum of the visits of its states, so `sum(uses x cost)` is the mean cost of the policy) and, for a step with
an action, the chance a run ever enters it: the chance of reaching a state of the step when the step's states
absorb, one solve of the same kind for each step, whatever the size of the policy (ticket #490). A step with dead
states in it (no action, or a state from which no run can finish) is entered the same way, with the edges that lead
into those states from the states that can finish, and from the dead states of other steps that go on to them, on the
right-hand side (ticket #620): a step with an action has `reached = None` only where a solve did not settle.
A state from which no run can ever reach a goal (it loops forever, or every way out ends in a state with no action) has no visits: a step whose states
are all of that kind has `uses = inf` and the plain mean of its states as its chances; in a step that also has
states that can finish, only those are counted.

`reach_of` gives the chance a run ever visits a state, N[start, s] / N[s, s], for any state of a chain of
any size (ticket #572), as a number and never as a bound: the diagonal of N comes from the cycles of the chain (`solver/_packed_chain.py`) and is
checked against the visits, which another method found.

Three things are stated, not hidden (OR-12, OR-13), and the chances and uses are as solved where they are shown:

* `Flow.measured` is False when the visits cannot be solved (a part of the chain that never leaves it, or no solve whose
  backward error is within `ACCEPT_RESIDUAL` could be made): the uses and visits are then not known, and
  the chances of a step with several states are the plain mean of them. The page says so on each step it applies to.
* `Flow.entered` is False when the chance of entering some step could not be solved to that residual (`Step.reached`
  is None for it). Uses, costs and chances do not depend on it, and it does not depend on the size of the policy.
* The digits. A chain whose cycles are stiff (a ring of states a run goes round millions of times) amplifies the rounding of the arithmetic:
  each solve estimates its own error (its backward error times the amplification it measures, `_packed_linear.forward_estimate`), and
  `flow_limits` says how many digits the largest of them supports once it passes `STIFF_ERROR` (`precision_of`). A self-loop costs nothing:
  it is divided out.

Both are `Limit` records (`flow_limits`, kind `STEPS`) written into `Plan.limits` when a plan is finished and shown, like every limit, by the text
report, the JSON and the goal card of the page; a given route's own chain gets its own on its section.

An edge groups the outcomes that lead to the same place: a goal, or the next step. `kind`: "goal", "failure"
(the item lost a wanted mod, the action is a restart, or the item lands in a step that restarts or that has no
action: it is thrown away or the route stops), "again" (the same step, nothing lost), "forward" (any other step).
Nothing is decided by what the item still costs to finish (PRES-6). What a use loses of the wanted mods is told by
the caller (`loss`), which keeps this module free of the compressed state. Pure, no I/O, deterministic.
"""

import math
import time
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from crafting_system.solver import Action
from crafting_system.solver._packed import BIG_TOTAL, expand_ranges
from crafting_system.solver import _packed_linear
from crafting_system.solver._packed_chain import ChainSolver, CyclesTooTangled, inverse_diagonal
from crafting_system.solver._packed_linear import DENSE_LIMIT, Terms, backward_error, forward_estimate, gth_inverse
from crafting_system.solver._packed_lump import lump_states
from crafting_system.solver._packed_solve import SHARE_MIN
from crafting_system.planner import STEPS, Limit, claim

from ._reach import policy_states
from ._report_net import ask

VISITS_TOLERANCE = 1e-12  # the relative residual BiCGSTAB aims at
ACCEPT_RESIDUAL = 1e-9  # the largest backward error of a solve that is shown when no better one could be made; above it the flow is not `measured`
AGREE = 1e-6  # the most the visits (iteration) and the same row from the cycles of the chain (direct) may differ for the visit chances to be shown
_GOAL = -1  # the target "a goal state" while steps are numbered from 0


@dataclass(frozen=True)
class Edge[S]:
    """Where some outcomes of a step's action lead.

    `kind`: "goal" the target reached (`to` is then None), "failure" a wanted mod lost, a restart, or a landing
    in a step that restarts or has no action, "again" the same step with nothing lost, "forward" any other step.
    `chance` is the chance per use of the action, mixed over the step's states by their expected visits; `states` are
    the states the outcomes land in (goal states for "goal"); `lost` is everything the loss reader said some of
    them loses (the wanted mods, sorted), empty when no use of the edge loses any.
    """

    kind: Literal["forward", "failure", "again", "goal"]
    to: int | None
    chance: float
    states: tuple[S, ...]
    lost: tuple = ()
    shares: tuple[float, ...] = ()  # per landing state, in the order of `states`: its part of `chance` (the branch's items by how often they come, #1526)


@dataclass(frozen=True)
class Step[S]:
    """One step of the route.

    `states`: the item states it stands for, in breadth-first order. `weights`: the expected visits of each
    of them from the start, the weights of the mixture (all 1.0 when the flow is not `measured`, or when none
    of the states can finish). `action`: the action of the step's first state, the label every state shares; None
    when there is no action here and then `reason` says why. `cost`: the cost per use, the mean over the states by
    their weights (the same number for every state of one offer). `edges`: one per distinct (target, whether a
    wanted mod is lost) pair, the goal first, then by step number; empty without an action. `uses`: the expected
    number of uses of the action in one run from the start (None without an action, or when the flow is not
    `measured`). `reached`: the chance a run ever enters the step.
    """

    number: int
    states: tuple[S, ...]
    action: Action[S] | None
    reason: str | None
    edges: tuple[Edge[S], ...]
    uses: float | None
    reached: float | None
    weights: tuple[float, ...] = ()
    cost: float = 0.0

    @property
    def never_finishes(self) -> bool:
        """Whether no run that enters the step can finish from it (its uses are infinite)."""
        return self.uses is not None and math.isinf(self.uses)

    @property
    def step_cost(self) -> float | None:
        """What the step costs in a run on average, uses times cost per use; None when it has no action, its uses are not solved, or it never finishes.

        The one place this is computed: the route page and the text report both read it, so the buy plus the step costs add up to the mean the same way in both.
        """
        return None if self.uses is None or self.never_finishes else self.uses * self.cost


@dataclass(frozen=True)
class Flow[S]:
    """The steps (numbered from 1, the start's step first) and the step of every reachable non-goal state.

    `measured`: whether the expected visits were computed (False when the chain cannot be solved).
    `entered`: whether `Step.reached` was computed for every step it can be (False when a solve of the chance of entering a step did not reach its residual, see the module text).
    """

    steps: tuple[Step[S], ...]
    step_of: Mapping[S, int]
    measured: bool = True
    entered: bool = True


@dataclass(frozen=True, eq=False)
class Kernels:
    """The kernels of a chain, each held once: kernel `k` is the edges `k_ptr[k]:k_ptr[k + 1]` of `k_succ` (a state of the chain, or
    `m + j` for its goal `j`), `k_prob` (the chance, correctly rounded) and `k_wt` (the exact integer weight; a kernel whose weights add up
    to `BIG_TOTAL` or more keeps them in `k_big[k]` and has zeros in `k_wt`). The arrays `solver/_packed_lump.lump_states` reads. `k_wt` is
    None on a chain of blocks (`_quotient`), which is never lumped again.
    """

    k_ptr: np.ndarray
    k_succ: np.ndarray
    k_wt: np.ndarray | None
    k_prob: np.ndarray
    k_big: dict[int, tuple[int, ...]] = field(default_factory=dict)

    def kernel_sizes(self) -> np.ndarray:
        return np.diff(self.k_ptr)


@dataclass(frozen=True, eq=False)
class Chain[S]:
    """The policy on item states as arrays.

    `states`: the reachable non-goal states, the start first (row `i` of every array); `goals`: the goal states they
    lead to. `key[i]` is the index into `keys` of the step the state belongs to: `("action", label)` or
    `("none", reason)` for a state with no action. `cost[i]` is the price of its action. State `i` moves by the
    kernel `kernel[i]` of `kernels` (-1: it has no action); the kernel's edges are in outcome order and sum to 1.
    `action_of(i)` is the solver action of state `i` (called for the first state of a step only).

    `ptr`, `dst`, `prob` are the edges of every state in CSR form, made when asked and then kept: a copy of its kernel's
    edges per state, which nothing of the page or the benchmark asks for (measuring scripts and tests do): a kernel that 66,907 states take is
    4.3 billion edges once copied (R06, #1478), so `reach_of` reads the kernels themselves (`_kernel_rows`).
    """

    states: Sequence[S]
    goals: Sequence[S]
    key: np.ndarray
    keys: tuple[Hashable, ...]
    cost: np.ndarray
    kernel: np.ndarray
    kernels: Kernels
    action_of: Callable[[int], Action[S]]

    @property
    def m(self) -> int:
        return len(self.states)

    def __getstate__(self) -> dict:
        """The fields only, and only they are read back (`__setstate__`): what was solved on the chain (`_solved`, `_entries`, `_edges`, the page's own, each a name with a leading `_`) is made
        again by the code that reads a saved plan, never read back from the file (#2004: R17's hinted plan kept a visits solve that had failed,
        and every redraw of it said its counts could not be computed though the code of the redraw could solve them)."""
        return {name: value for name, value in self.__dict__.items() if not name.startswith("_")}

    def __setstate__(self, state: dict) -> None:
        """The fields of a saved chain; a solve a file of older code kept on it is left out (`__getstate__`, #2004)."""
        for name, value in state.items():
            if not name.startswith("_"):
                object.__setattr__(self, name, value)

    @property
    def ptr(self) -> np.ndarray:
        return self._rows()[0]

    @property
    def dst(self) -> np.ndarray:
        return self._rows()[1]

    @property
    def prob(self) -> np.ndarray:
        return self._rows()[2]

    def _rows(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        cached = self.__dict__.get("_edges")
        if cached is None:
            table = self.kernels
            has = self.kernel >= 0
            which = np.where(has, self.kernel, 0)
            sizes = np.where(has, table.kernel_sizes()[which], 0) if len(table.k_ptr) > 1 else np.zeros(self.m, dtype=np.int64)
            ptr = np.concatenate(([0], np.cumsum(sizes))).astype(np.int64)
            if np.array_equal(self.kernel[has], np.arange(len(table.k_ptr) - 1)):  # every kernel once, in the states' order (a chain of blocks): no copy
                cached = (ptr, table.k_succ, table.k_prob)
            else:
                edge = expand_ranges(table.k_ptr[which], sizes) if len(table.k_ptr) > 1 else np.zeros(0, dtype=np.int64)
                cached = (ptr, table.k_succ[edge].astype(np.int64), table.k_prob[edge])
            object.__setattr__(self, "_edges", cached)
        return cached


@dataclass(frozen=True)
class LossReader:
    """What the uses of a step lose of the wanted mods.

    `lost(chain, src, dst)` gives `(items, matrix)`: for the edges `src[e] -> dst[e]` (states, or `m + j` for goal `j`) which of `items` they
    lose. `share(chain)` gives per state the share of its visits on which that loss counts (the rest of the uses of a losing edge lose
    nothing and are grouped with those that do not lose); None counts every visit. `own(chain, src, dst)` says per edge whether every mod it
    loses is one the step's own uses can give; the share applies only to those edges (an Annulment never gives a mod, so what it takes the
    item held before the step, whatever use of the step made the item's state). `classes(chain)` gives a number per state such that what an edge loses depends on its source only through that number (the wanted
    mods it holds); the edges are then read once per (kernel, step, class) with one state standing for the class. None: every state its own class.
    """

    lost: Callable[[Chain, np.ndarray, np.ndarray], tuple[Sequence, np.ndarray]]
    classes: Callable[[Chain], np.ndarray] | None = None
    share: Callable[[Chain], np.ndarray] | None = None  # per state, the share of its visits on which what a use loses counts as lost (`arrived`); None: all of them
    own: Callable[[Chain, np.ndarray, np.ndarray], np.ndarray] | None = None  # per edge, whether all it loses is what its step's own uses can give: only then does `share` apply


def empty_kernels() -> Kernels:
    return Kernels(np.zeros(1, dtype=np.int64), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64), np.zeros(0))


def empty_chain() -> Chain:
    """The chain of a start that already is a goal: no step."""
    zero = np.zeros(0, dtype=np.int64)
    return Chain([], [], zero, (), np.zeros(0), zero, empty_kernels(), lambda i: None)  # type: ignore[arg-type,return-value]


def chain_of_policy[S: Hashable](
    start: S, policy: Mapping[S, Action[S]], is_goal: Callable[[S], bool], reasons: Mapping[S, str] | None = None
) -> Chain[S]:
    """The chain of `policy` from `start`; `reasons` says why a reachable non-goal state has no entry in `policy`.

    States whose action has the very same outcomes (successors and integer weights, in order) share one kernel.
    """
    if is_goal(start):
        return empty_chain()
    reasons = reasons or {}
    states = [s for s in policy_states(start, policy, is_goal) if not is_goal(s)]
    index = {s: i for i, s in enumerate(states)}
    m = len(states)
    goals: list[S] = []
    goal_index: dict[S, int] = {}
    keys: dict[Hashable, int] = {}
    key = np.zeros(m, dtype=np.int64)
    cost = np.zeros(m)
    kernel = np.full(m, -1, dtype=np.int64)
    found: dict[tuple, int] = {}
    k_ptr, k_succ, k_wt, k_prob = [0], [], [], []
    k_big: dict[int, tuple[int, ...]] = {}
    for i, state in enumerate(states):
        if state not in policy:
            key[i] = keys.setdefault(("none", reasons.get(state)), len(keys))
            continue
        action = policy[state]
        key[i] = keys.setdefault(("action", action.label), len(keys))
        cost[i] = action.cost
        merged: dict[S, int] = {}
        for successor, weight in action.outcomes:
            if weight > 0:
                merged[successor] = merged.get(successor, 0) + int(weight)
        row = []
        for successor, weight in merged.items():
            if is_goal(successor):
                row.append((m + goal_index.setdefault(successor, len(goal_index)), weight))
                if len(goals) < len(goal_index):
                    goals.append(successor)
            else:
                row.append((index[successor], weight))
        signature = tuple(row)
        k = found.get(signature)
        if k is None:
            k = found[signature] = len(found)
            total = sum(weight for _, weight in row)
            k_succ += [d for d, _ in row]
            k_prob += [weight / total for _, weight in row]  # int / int is correctly rounded
            if total >= BIG_TOTAL:
                k_big[k] = tuple(weight for _, weight in row)
                k_wt += [0] * len(row)
            else:
                k_wt += [weight for _, weight in row]
            k_ptr.append(len(k_succ))
        kernel[i] = k
    table = Kernels(np.array(k_ptr, dtype=np.int64), np.array(k_succ, dtype=np.int64), np.array(k_wt, dtype=np.int64), np.array(k_prob, dtype=float), k_big)
    return Chain(states, goals, key, tuple(keys), cost, kernel, table, lambda i: policy[states[i]])


def failure_by(failed: Callable[[S, S], tuple] | None) -> Callable | None:  # type: ignore[type-var]
    """A loss reader from `failed(state, landing)`, which says what a use that takes `state` to `landing` loses (a tuple of sortable items, empty for nothing)."""
    if failed is None:
        return None

    def loss(chain: Chain, src: np.ndarray, dst: np.ndarray) -> tuple[Sequence, np.ndarray]:
        everything = [*chain.states, *chain.goals]
        found = [tuple(failed(chain.states[s], everything[d])) for s, d in zip(src.tolist(), dst.tolist())]
        items = sorted({item for each in found for item in each})
        column = {item: u for u, item in enumerate(items)}
        matrix = np.zeros((len(found), len(items)), dtype=bool)
        for e, each in enumerate(found):
            for item in each:
                matrix[e, column[item]] = True
        return items, matrix

    return loss


def build_flow[S: Hashable](
    start: S,
    policy: Mapping[S, Action[S]],
    is_goal: Callable[[S], bool],
    reasons: Mapping[S, str] | None = None,
    is_restart: Callable[[Action[S]], bool] | None = None,
    failed: Callable[[S, S], tuple] | None = None,
) -> Flow[S]:
    """The steps of `policy` from `start`; `reasons` says why a reachable non-goal state has no entry in `policy`.

    A start that is a goal gives an empty flow. `is_restart` says which actions go back to the start: all their
    edges are failures. `failed(state, landing)` says what a use that takes `state` to `landing` loses of the
    wanted mods: a tuple of sortable items (the leaves of the target it stops meeting), empty for nothing. Outcomes that
    lead to the same step are one edge, except that those which lose a wanted mod are apart from those which do not.
    """
    return flow_of(chain_of_policy(start, policy, is_goal, reasons), is_restart, failure_by(failed))


def flow_of[S: Hashable](
    chain: Chain[S],
    is_restart: Callable[[Action[S]], bool] | None = None,
    loss: LossReader | Callable[[Chain, np.ndarray, np.ndarray], tuple[Sequence, np.ndarray]] | None = None,
) -> Flow[S]:
    """The steps of `chain`. `loss` says what the uses lose (`LossReader`; a plain `lost(chain, src, dst)` is a reader whose every state is its own class)."""
    m = chain.m
    if m == 0:
        return Flow((), {})
    reader = loss if loss is None or isinstance(loss, LossReader) else LossReader(loss)

    step, used, first_of_key = _numbering(chain)  # step number from 0 of every state
    nsteps = len(used)
    step_key = [chain.keys[k] for k in used.tolist()]
    step_first = first_of_key[used]
    step_acts = np.array([k[0] == "action" for k in step_key], dtype=bool)
    step_action = [chain.action_of(int(i)) if acts else None for i, acts in zip(step_first.tolist(), step_acts.tolist())]
    restarting = np.array(
        [action is not None and is_restart is not None and bool(is_restart(action)) for action in step_action], dtype=bool
    )
    has_action = step_acts[step]

    done = _solved(chain)  # made once for a chain: the plan's limits and the page both read them
    finishing, visits, solved = done.finishing, done.visits, done.solved
    reached, unsettled, _ = _entries(chain)
    weights = np.where(finishing, visits, 0.0) if solved else np.zeros(m)
    raw = np.bincount(step, weights=weights, minlength=nsteps)
    mix = np.where(raw[step] > 0.0, weights, 1.0)  # nobody can finish here, or unmeasured: the plain mean
    total = np.bincount(step, weights=mix, minlength=nsteps)

    # the edges, grouped by (step, target step, whether a wanted mod is lost): read once per (kernel, step, loss class), one state standing for
    # the states of each, whose mixture weights add up; a chunk of kernels at a time, the groups' sums and landing states gathered across chunks
    width = m + len(chain.goals)
    code_parts: list[np.ndarray] = []
    mass_parts: list[np.ndarray] = []
    pair_parts: list[np.ndarray] = []
    pair_mass: list[np.ndarray] = []
    lost_parts: dict = {}
    for src, dst, whole, counted in _edges_by_class(chain, step, mix, reader):
        into_goal = dst >= m
        target = np.where(into_goal, _GOAL, step[np.minimum(dst, m - 1)])
        items, lost_matrix = ((), np.zeros((len(dst), 0), dtype=bool)) if reader is None else reader.lost(chain, src, dst)
        lost_edge = lost_matrix.any(axis=1) if lost_matrix.shape[1] else np.zeros(len(dst), dtype=bool)
        lost_edge &= ~into_goal & ~restarting[step[src]]  # a restart is one failure whatever it throws away
        if reader is not None and reader.own is not None:  # a mod the step can never give (an Annulment's) was on the item before any use of it
            counted = np.where(np.asarray(reader.own(chain, src, dst), dtype=bool), counted, whole)
        # a losing edge is two parts: its uses on which the loss counts (`counted`), and the rest, which lose nothing (#889); a part of no mass is none
        first = ~lost_edge | (counted > 0.0) | (whole <= 0.0)  # an edge of no mass at all (a state that cannot finish) stays as it was
        rest = lost_edge & (whole > counted)
        mass = np.concatenate((np.where(lost_edge, counted, whole)[first], (whole - counted)[rest]))
        src, dst, target = (np.concatenate((each[first], each[rest])) for each in (src, dst, target))
        lost_matrix = np.concatenate((lost_matrix[first], np.zeros((int(rest.sum()), lost_matrix.shape[1]), dtype=bool)))
        lost_edge = np.concatenate((lost_edge[first], np.zeros(int(rest.sum()), dtype=bool)))
        code = ((step[src] * (nsteps + 1) + (target + 1)) * 2 + lost_edge).astype(np.int64)
        found, at = np.unique(code, return_inverse=True)
        code_parts.append(found)
        mass_parts.append(np.bincount(at.reshape(-1), weights=mass, minlength=len(found)))
        pairs, at_pair = np.unique(code * width + dst, return_inverse=True)  # the distinct landing states of each group, with their mass
        pair_parts.append(pairs)
        pair_mass.append(np.bincount(at_pair.reshape(-1), weights=mass, minlength=len(pairs)))
        for u, item in enumerate(items):
            hit = lost_matrix[:, u] & lost_edge
            if hit.any():
                lost_parts.setdefault(item, []).append(np.unique(code[hit]))
    every = np.concatenate(code_parts) if code_parts else np.zeros(0, dtype=np.int64)
    group_codes = np.unique(every)
    ngroups = len(group_codes)
    group_lost = (group_codes % 2) == 1
    group_target = (group_codes // 2) % (nsteps + 1) - 1
    group_step = (group_codes // 2) // (nsteps + 1)
    chance = np.bincount(np.searchsorted(group_codes, every), weights=np.concatenate(mass_parts) if mass_parts else None, minlength=ngroups) / total[group_step]
    items = sorted(lost_parts)
    gone = [np.isin(group_codes, np.concatenate(lost_parts[item])) for item in items]
    every_pair = np.concatenate(pair_parts) if pair_parts else np.zeros(0, dtype=np.int64)
    pair, at_pair = np.unique(every_pair, return_inverse=True)
    pair_share = np.bincount(at_pair.reshape(-1), weights=np.concatenate(pair_mass) if pair_mass else None, minlength=len(pair)) / total[(pair // width) // 2 // (nsteps + 1)] if len(pair) else np.zeros(0)
    pair_group = np.searchsorted(group_codes, pair // width)
    bounds = np.searchsorted(pair_group, np.arange(ngroups + 1))
    everything = (lambda d: chain.states[d] if d < m else chain.goals[d - m])
    edges_of: list[list[Edge]] = [[] for _ in range(nsteps)]
    for g in range(ngroups):
        s, t = int(group_step[g]), int(group_target[g])
        if t == _GOAL:
            kind = "goal"
        elif restarting[s] or group_lost[g] or not step_acts[t] or restarting[t]:
            kind = "failure"
        elif t == s:
            kind = "again"
        else:
            kind = "forward"
        landing = tuple(everything(int(d)) for d in (pair[bounds[g] : bounds[g + 1]] % width).tolist())
        lost = tuple(sorted(items[u] for u in range(len(items)) if gone[u][g]))
        shares = tuple(float(x) for x in pair_share[bounds[g] : bounds[g + 1]])
        edges_of[s].append(Edge(kind, None if t == _GOAL else t + 1, float(chance[g]), landing, lost, shares))  # type: ignore[arg-type]

    # the steps
    order = np.argsort(step, kind="stable")
    bounds = np.searchsorted(step[order], np.arange(nsteps + 1))
    uses_sum = np.bincount(step, weights=np.where(finishing, visits, 0.0), minlength=nsteps)
    finishers = np.bincount(step, weights=finishing, minlength=nsteps)
    mean_cost = np.bincount(step, weights=mix * chain.cost, minlength=nsteps) / total
    steps = []
    for s in range(nsteps):
        members = order[bounds[s] : bounds[s + 1]]
        if step_acts[s]:
            uses = math.inf if finishers[s] == 0 else (float(uses_sum[s]) if solved else None)
        else:
            uses = None
        key = step_key[s]
        steps.append(
            Step(
                number=s + 1,
                states=tuple(chain.states[i] for i in members.tolist()),
                action=step_action[s],
                reason=None if step_acts[s] else key[1],
                edges=tuple(edges_of[s]) if step_acts[s] else (),
                uses=uses,
                reached=reached[s],
                weights=tuple(mix[members].tolist()),
                cost=float(mean_cost[s]) if step_acts[s] else 0.0,
            )
        )
    return Flow(tuple(steps), {chain.states[i]: int(step[i]) + 1 for i in range(m)}, solved, solved and unsettled == 0)


def flow_limits(chain: Chain) -> tuple[Limit, ...]:
    """The limits of the steps made from `chain` (OR-12, OR-13): what the page then cannot promise. Empty when the visits were solved, the entry chances computed and the digits printed are supported by the residual.

    Found by the solve itself, so they are written wherever a plan is finished (`Plan.limits`) and for a given route's own chain.
    """
    if chain.m == 0:
        return ()
    done = _solved(chain)
    if not done.solved:
        return (
            Limit(
                STEPS,
                "How often a step is used is not shown",
                "how often a run is in each state could not be computed reliably: some chances are too small for the arithmetic used, "
                "or the calculation did not settle",
                **claim(
                    "the methods offered",
                    "The page leaves out how often each step is used and what it costs, and the chances of a step that joins several states are the "
                    "plain mean of those states, not the mean weighted by how often a run is in each.",
                ),
            ),
        )
    reached, unsettled, entry_error = _entries(chain)
    limits: list[Limit] = []
    if unsettled:
        limits.append(
            Limit(
                STEPS,
                "How often a run enters a step is not shown",
                f"the calculation of the share of runs that enter a step did not settle for {unsettled} of the {len(reached)} steps",
                **claim(
                    "the methods offered",
                    "The uses and cost of each step and the chances of each step are as shown; only the share of runs that ever enter a step is missing where it did not settle.",
                ),
            )
        )
    error = max(precision_of(done), entry_error)
    if error > STIFF_ERROR:  # on a chain whose cycles are stiff the digits are fewer than printed, or not known (OR-13)
        limits.append(
            Limit(
                STEPS,
                "The numbers of the steps are good to fewer digits than printed",
                f"a run of this plan takes about {float(done.visits.sum()):,.0f} steps through cycles that amplify the rounding of the arithmetic, and the "
                f"calculation of the steps is estimated {estimate_text(error)}",
                **claim(
                    "the methods offered",
                    "How often each step is used, what it costs, its chances and the share of runs that enter it are solutions of the plan's equations, each measured: "
                    f"its error is estimated as its backward error times how much this plan's chain amplifies it, which {supports_text(error)}, not the digits printed.",
                ),
            )
        )
    return tuple(limits)


CHUNK_EDGES = 4_000_000  # the edges read at a time (kernels, or the rows of a chain): it bounds temporary arrays and decides no number (tickets #595, #689)


def _blocks(ptr: np.ndarray) -> list[tuple[int, int]]:
    """The rows `a:b` of a CSR with row pointers `ptr`, in blocks of at most `CHUNK_EDGES` edges (a row with more edges is a block of its own)."""
    rows = len(ptr) - 1
    blocks: list[tuple[int, int]] = []
    a = 0
    while a < rows:
        b = min(max(int(np.searchsorted(ptr, ptr[a] + CHUNK_EDGES, side="right")) - 1, a + 1), rows)
        blocks.append((a, b))
        a = b
    return blocks


def arrived(chain: Chain) -> np.ndarray:
    """Per state of `chain`: the share of its expected visits on which the item has just come to its step, from the start or from a use in
    another step, rather than from a use of its own step (#889).

    What a use takes from an item that has just come is a mod the item came with; what it takes from an item its own step made (an essence
    used again on the essence's last roll) is a miss of the step. The visits are those of the flow (`_solved`); a state with no solved
    visits counts 1 when an item can come to it from outside its step, else 0. Read once per (kernel, step) pair, kept on the chain.
    """
    cached = chain.__dict__.get("_arrived")
    if cached is None:
        m = chain.m
        outside = np.zeros(m, dtype=bool)
        within = np.zeros(m)
        if m:
            outside[0] = True
            done = _solved(chain)
            visits = done.visits if done.solved else np.zeros(m)
            acting = np.flatnonzero(chain.kernel >= 0)
            if acting.size:
                pairs, which = np.unique(np.stack([chain.kernel[acting], chain.key[acting]], axis=1), axis=0, return_inverse=True)
                weight = np.bincount(which.reshape(-1), weights=visits[acting], minlength=len(pairs))
                table = chain.kernels
                moves, keys = pairs[:, 0], pairs[:, 1]
                sizes = table.kernel_sizes()[moves]
                for a, b in _blocks(np.concatenate(([0], np.cumsum(sizes)))):
                    ask()  # the report's memory net (#1381)
                    edge = expand_ranges(table.k_ptr[moves[a:b]], sizes[a:b])
                    dst = table.k_succ[edge].astype(np.int64)
                    into = dst < m
                    same = into & (chain.key[np.minimum(dst, m - 1)] == np.repeat(keys[a:b], sizes[a:b]))
                    outside[dst[into & ~same]] = True
                    np.add.at(within, dst[same], (np.repeat(weight[a:b], sizes[a:b]) * table.k_prob[edge])[same])
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(within > 0.0, np.clip(1.0 - within / visits, 0.0, 1.0), 1.0) if m else np.zeros(0)
        cached = np.where(visits > 0.0, share, outside.astype(np.float64)) if m else share
        if m:
            cached = np.where(outside, cached, 0.0)  # an item never comes to it from outside: every visit is the step's own
        object.__setattr__(chain, "_arrived", cached)
    return cached


def _can_finish(chain: Chain) -> np.ndarray:
    """The states with an action from which some run reaches a goal through states that have an action, found a block of edges at a time."""
    m, ptr, dst = chain.m, chain.ptr, chain.dst
    blocks = _blocks(ptr)
    finishing = np.zeros(m, dtype=bool)
    while True:
        changed = False
        for a, b in blocks:
            ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
            if finishing[a:b].all():
                continue
            lo, hi = int(ptr[a]), int(ptr[b])
            row = np.repeat(np.arange(b - a), np.diff(ptr[a : b + 1]))
            d = dst[lo:hi]
            hit = (d >= m) | finishing[np.minimum(d, m - 1)]
            fresh = np.zeros(b - a, dtype=bool)
            fresh[row[hit]] = True
            fresh &= ~finishing[a:b]
            if fresh.any():
                finishing[a:b] |= fresh
                changed = True
        if not changed:
            return finishing


def _numbering(chain: Chain) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(step, used, first_of_key)`: the steps are the keys in use, numbered by the first state that has the key; `step[i]` is the number from 0 of state `i`."""
    m = chain.m
    nkeys = len(chain.keys)
    first_of_key = np.full(nkeys, m, dtype=np.int64)
    np.minimum.at(first_of_key, chain.key, np.arange(m))
    used = np.flatnonzero(first_of_key < m)
    used = used[np.argsort(first_of_key[used], kind="stable")]
    rank = np.full(nkeys, -1, dtype=np.int64)
    rank[used] = np.arange(len(used))
    return rank[chain.key], used, first_of_key


@dataclass(frozen=True)
class _Solved:
    """What the visits solve of a chain gives, made once (`_solved`): the states that can finish and their expected visits.

    `solved`: the visits were solved (`_linear`). `inverse`: N over the states that can finish, when there are at most `DENSE_LIMIT` of them. `error`: the
    estimate of the relative error of the visits (`_packed_linear.forward_estimate`; 0 when there is nothing to solve).
    """

    finishing: np.ndarray
    visits: np.ndarray
    solved: bool
    inverse: np.ndarray | None
    error: float = 0.0


def _direct(chain: Chain) -> _Solved:
    """The visits of `chain` solved on its own states: what `_solved` and `_entries` run on the lumped chains, whose states are blocks."""
    finishing = _can_finish(chain)
    visits, solved, inverse, error = _visits(chain, _system(chain, finishing), finishing)
    return _Solved(finishing, visits, solved, inverse, error)


def _quotient(chain: Chain, block: np.ndarray) -> tuple[Chain, np.ndarray]:
    """`(chain of the blocks, the row of each state's block in it)` for a lumpable partition `block` of the states (a number per state, from 0).

    Lumpable: the states of a block move alike into every block, so a block moves by the kernel of its first state read as blocks, every
    goal being the one goal. The blocks are in the order of their first states, so the start's is row 0. Its kernels are one per block and
    have no integer weights: it is solved, never lumped again.
    """
    m = chain.m
    count = int(block.max()) + 1
    rep = np.full(count, m, dtype=np.int64)
    np.minimum.at(rep, block, np.arange(m))
    order = np.argsort(rep, kind="stable")
    row = np.empty(count, dtype=np.int64)
    row[order] = np.arange(count)
    rep = rep[order]
    to = np.concatenate((row[block], np.full(len(chain.goals), count, dtype=np.int64)))  # a state's block, or the one goal
    table = chain.kernels
    moves = chain.kernel[rep]
    acting = np.flatnonzero(moves >= 0)
    sizes = table.kernel_sizes()[moves[acting]]
    lengths = np.zeros(len(acting), dtype=np.int64)
    succ_parts, prob_parts = [], []
    for a, b in _blocks(np.concatenate(([0], np.cumsum(sizes)))):  # a chunk of kernels at a time: no temporary array the size of all edges
        ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
        edge = expand_ranges(table.k_ptr[moves[acting[a:b]]], sizes[a:b])
        code = np.repeat(np.arange(b - a, dtype=np.int64), sizes[a:b]) * (count + 1) + to[table.k_succ[edge]]
        order = np.argsort(code, kind="stable")
        code = code[order]
        starts = np.flatnonzero(np.concatenate(([True], code[1:] != code[:-1])))
        prob_parts.append(np.add.reduceat(table.k_prob[edge][order], starts))
        succ_parts.append((code[starts] % (count + 1)).astype(np.int32))
        lengths[a:b] = np.bincount(code[starts] // (count + 1), minlength=b - a)
    k_ptr = np.concatenate(([0], np.cumsum(lengths))).astype(np.int64)
    k_succ = np.concatenate(succ_parts) if succ_parts else np.zeros(0, dtype=np.int32)
    k_prob = np.concatenate(prob_parts) if prob_parts else np.zeros(0)
    kernel = np.full(count, -1, dtype=np.int64)
    kernel[acting] = np.arange(len(acting))
    goals = [None] if len(chain.goals) else []
    quotient = Chain(rep.tolist(), goals, chain.key[rep], chain.keys, chain.cost[rep], kernel, Kernels(k_ptr, k_succ, None, k_prob), lambda i: chain.action_of(int(rep[i])))
    return quotient, row[block]


def _page_blocks(chain: Chain) -> np.ndarray:
    """The block of every state in the coarsest lumping of `chain` that keeps the steps apart (`solver/_packed_lump.lump_states`; the goals one label of their own).

    Strong lumpability keeps the chance of hitting a union of blocks, so the chance of entering a step is solved on the blocks (#689).
    """
    m, goals = chain.m, len(chain.goals)
    slot = np.concatenate((chain.kernel, np.full(goals, -1, dtype=np.int64)))
    label = np.concatenate((chain.key, np.full(goals, len(chain.keys), dtype=np.int64)))
    return lump_states(chain.kernels, slot, label)[:m]  # a goal's block is numbered after every state's: its first member comes after them


def _edges_by_class(chain: Chain, step: np.ndarray, mix: np.ndarray, reader: LossReader | None):
    """The edges of the steps read once per (kernel, step, loss class) of the states that act, as `(src, dst, mass)` a chunk of at most
    `CHUNK_EDGES` edges at a time (a kernel with more is a chunk of its own).

    `src` is the first state of the class (it stands for all: they share the outcomes and what each loses), `dst` where an edge leads and
    `mass` the sum over the class's states of their mixture weight `mix` times the edge's chance, `counted` the same with each weight times the
    state's `LossReader.share` (the part of the mass on which a loss counts; `mass` when the reader has no share).
    """
    acting = np.flatnonzero(chain.kernel >= 0)
    if reader is None:
        classes = np.zeros(chain.m, dtype=np.int64)
    elif reader.classes is None:
        classes = np.arange(chain.m, dtype=np.int64)
    else:
        classes = np.unique(np.asarray(reader.classes(chain)), return_inverse=True)[1].reshape(-1).astype(np.int64)
    if not acting.size:
        return
    _, first, which = np.unique(np.stack([chain.kernel[acting], step[acting], classes[acting]], axis=1), axis=0, return_index=True, return_inverse=True)
    which = which.reshape(-1)
    weight = np.bincount(which, weights=mix[acting], minlength=len(first))
    shares = None if reader is None or reader.share is None else np.asarray(reader.share(chain), dtype=np.float64)
    counted = weight if shares is None else np.bincount(which, weights=(mix * shares)[acting], minlength=len(first))
    rep = acting[first]
    table = chain.kernels
    moves = chain.kernel[rep]
    sizes = table.kernel_sizes()[moves]
    for a, b in _blocks(np.concatenate(([0], np.cumsum(sizes)))):
        ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
        edge = expand_ranges(table.k_ptr[moves[a:b]], sizes[a:b])
        prob = table.k_prob[edge]
        yield (
            np.repeat(rep[a:b], sizes[a:b]), table.k_succ[edge].astype(np.int64), np.repeat(weight[a:b], sizes[a:b]) * prob,
            np.repeat(counted[a:b], sizes[a:b]) * prob,
        )  # fmt: skip


def _solved(chain: Chain) -> _Solved:
    """The visits of every state of `chain`, kept on it: the plan's limits, the page and the benchmark all read them.

    Solved on the kernel classes (the states that move by one kernel, a lumpable partition): with `w[k]` the visits of the states of kernel
    `k` that can finish, the visits of a state that can finish are v[s] = [s = start] + sum over k of w[k] x (k's chance into s), one pass over
    the kernels, each once (#689). `inverse` is None: the entry chances are solved on the chain lumped with the steps' labels (`_entries`).
    """
    key = (DENSE_LIMIT, ACCEPT_RESIDUAL, VISITS_TOLERANCE)  # a test that changes a limit gets its own
    cached = chain.__dict__.get("_solved")
    if cached is None or cached[0] != key:
        m = chain.m
        acting = chain.kernel >= 0
        classes, row = _quotient(chain, np.unique(np.where(acting, chain.kernel, -1), return_inverse=True)[1].reshape(-1))
        done = _direct(classes)
        finishing = acting & done.finishing[row]
        visits = np.zeros(m)
        if done.solved and finishing[0]:
            table = chain.kernels
            w = np.zeros(len(table.k_ptr) - 1)
            live = np.flatnonzero(done.finishing & (classes.kernel >= 0))
            np.add.at(w, chain.kernel[np.asarray(classes.states, dtype=np.int64)[live]], done.visits[live])
            used = np.flatnonzero(w > 0)
            sizes = table.kernel_sizes()[used]
            inflow = np.zeros(m + len(chain.goals))
            for a, b in _blocks(np.concatenate(([0], np.cumsum(sizes)))):  # a chunk of kernels at a time
                ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
                edge = expand_ranges(table.k_ptr[used[a:b]], sizes[a:b])
                inflow += np.bincount(table.k_succ[edge], weights=np.repeat(w[used[a:b]], sizes[a:b]) * table.k_prob[edge], minlength=len(inflow))
            inflow = inflow[:m]
            inflow[0] += 1.0
            visits = np.where(finishing, inflow, 0.0)
        cached = (key, _Solved(finishing, visits, done.solved, None, done.error))  # the classes' inverse is not the states': nothing reads it
        object.__setattr__(chain, "_solved", cached)
    return cached[1]


def _entries(chain: Chain) -> tuple[list[float | None], int, float]:
    """`(reached, unsettled, error)` of `chain`, kept on it: the chance of entering each step (None where it is not defined or not solved), how many steps had a
    solve that did not settle, and the largest estimate of the relative error of the solves made (`_packed_linear.forward_estimate`).

    Solved on the chain lumped with the steps' labels (`_page_blocks`): a step is a union of its blocks (#689).
    """
    key = (DENSE_LIMIT, ACCEPT_RESIDUAL, VISITS_TOLERANCE)
    cached = chain.__dict__.get("_entries")
    if cached is None or cached[0] != key:
        done = _solved(chain)
        step, used, _ = _numbering(chain)
        reached: list[float | None] = [None] * len(used)
        reached[0] = 1.0
        unsettled = 0
        error = 0.0
        if done.solved and done.finishing[0]:
            blocks, row = _quotient(chain, _page_blocks(chain))
            lumped = _direct(blocks)
            block_step = np.empty(blocks.m, dtype=np.int64)
            block_step[row] = step
            system = _system(blocks, lumped.finishing) if lumped.solved else None
            if system is not None:
                reached, unsettled, error = _entered(blocks, block_step, len(used), lumped.finishing, lumped.visits, system, lumped.inverse)
                error = max(error, lumped.error)
            else:  # the blocks' visits did not settle though the states' did: no step but the first is said to be entered
                unsettled = len(used) - 1
        cached = (key, (reached, unsettled, error))
        object.__setattr__(chain, "_entries", cached)
    return cached[1]


@dataclass(frozen=True)
class _System:
    """The chain on the states that can finish, as a CSR over their positions (`position[i]` numbers them), made once from the chain's arrays in blocks of edges.

    `ptr`, `column` (int32), `p`: the edges of each state to another such state, in the order of the chain, self-loops left out; `own[s]`: the chance to stay (the
    self-loops summed); `leave[s]`: the chance to leave `s` for any other state, a goal or not, a sum of positive terms (no `1 - p` is formed); `leak[s]`: the
    chance to go to a goal or to a state that cannot finish. `blocks`: the rows in blocks of at most `CHUNK_EDGES` edges.
    """

    position: np.ndarray
    nt: int
    ptr: np.ndarray
    column: np.ndarray
    p: np.ndarray
    own: np.ndarray
    leave: np.ndarray
    leak: np.ndarray
    blocks: list[tuple[int, int]]

    @property
    def row(self) -> np.ndarray:
        """The state of each edge (made when asked: the dense solves and the cycles of the chain, not the iteration)."""
        return np.repeat(np.arange(self.nt), np.diff(self.ptr))


def _read(chain: Chain, finishing: np.ndarray, a: int, b: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The edges of the states `a:b`: `(row, dst, prob, live, inside, other)`, `row` counted from `a`; `live`: the edge starts at a state that can finish; `inside`: and ends at one (or at itself); `other`: it is not a self-loop."""
    lo, hi = int(chain.ptr[a]), int(chain.ptr[b])
    row = np.repeat(np.arange(b - a), np.diff(chain.ptr[a : b + 1]))
    d = chain.dst[lo:hi]
    live = finishing[a:b][row]
    inside = live & (d < chain.m)
    inside[inside] = finishing[d[inside]]
    return row, d, chain.prob[lo:hi], live, inside, d != row + a


def _system(chain: Chain, finishing: np.ndarray) -> _System | None:
    """The system of the states that can finish, None when the start cannot (then nothing else is a run's business)."""
    if not finishing[0]:
        return None
    m = chain.m
    position = np.cumsum(finishing) - 1
    count, own, leave, leak = np.zeros(m, dtype=np.int64), np.zeros(m), np.zeros(m), np.zeros(m)
    blocks = _blocks(chain.ptr)
    for a, b in blocks:
        ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
        if not finishing[a:b].any():
            continue
        row, _, p, live, inside, other = _read(chain, finishing, a, b)
        n = b - a
        count[a:b] = np.bincount(row[inside & other], minlength=n)
        own[a:b] = np.bincount(row[live & ~other], weights=p[live & ~other], minlength=n)
        leave[a:b] = np.bincount(row[live & other], weights=p[live & other], minlength=n)  # a sum of positive terms: no `1 - p`
        leak[a:b] = np.bincount(row[live & ~inside], weights=p[live & ~inside], minlength=n)
    nt = int(finishing.sum())
    ptr = np.concatenate(([0], np.cumsum(count[finishing])))
    column, weight = np.empty(int(ptr[-1]), dtype=np.int32), np.empty(int(ptr[-1]))
    at = 0
    for a, b in blocks:
        ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
        if not finishing[a:b].any():
            continue
        row, d, p, _, inside, other = _read(chain, finishing, a, b)
        keep = inside & other
        taken = int(keep.sum())
        column[at : at + taken] = position[d[keep]]
        weight[at : at + taken] = p[keep]
        at += taken
    return _System(position, nt, ptr, column, weight, own[finishing], leave[finishing], leak[finishing], _blocks(ptr))


def _explicit(system: _System) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(row, column, p)` of the chain on the states that can finish with the self-loops put back, as arrays in no order (the dense solves)."""
    selfs = np.flatnonzero(system.own > 0)
    return (
        np.concatenate((system.row, selfs)),
        np.concatenate((system.column.astype(np.int64), selfs)),
        np.concatenate((system.p, system.own[selfs])),
    )


def _csr_with_self_loops(system: _System) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(ptr, column, p)` of the chain on the states that can finish as a CSR with the self-loop of a state last among its edges (the cycles of the chain)."""
    has = system.own > 0
    ptr = np.concatenate(([0], np.cumsum(np.diff(system.ptr) + has)))
    column, p = np.empty(int(ptr[-1]), dtype=np.int64), np.empty(int(ptr[-1]))
    where = np.arange(len(system.column)) + np.repeat(ptr[:-1] - system.ptr[:-1], np.diff(system.ptr))
    column[where], p[where] = system.column, system.p
    last = ptr[1:][has] - 1
    column[last], p[last] = np.flatnonzero(has), system.own[has]
    return ptr, column, p


def _push(system: _System, v: np.ndarray) -> np.ndarray:
    """For each state c: the sum over the edges r -> c of p v[r], divided by `leave[c]` (the self-loops divided out). Read a block of edges at a time."""
    out = np.zeros(system.nt)
    for a, b in system.blocks:
        lo, hi = int(system.ptr[a]), int(system.ptr[b])
        if hi > lo:
            out += np.bincount(system.column[lo:hi], weights=system.p[lo:hi] * np.repeat(v[a:b], np.diff(system.ptr[a : b + 1])), minlength=system.nt)
    return out / system.leave


def _pull(system: _System, v: np.ndarray) -> np.ndarray:
    """For each state s: the sum over the edges s -> t of p v[t], divided by `leave[s]` (the self-loops divided out). Read a block of edges at a time."""
    out = np.zeros(system.nt)
    for a, b in system.blocks:
        lo, hi = int(system.ptr[a]), int(system.ptr[b])
        if hi > lo:
            counts = np.diff(system.ptr[a : b + 1])
            filled = counts > 0
            out[a:b][filled] = np.add.reduceat(system.p[lo:hi] * v[system.column[lo:hi]], system.ptr[a:b][filled] - lo)
    return out / system.leave


def _sparse(system: _System, transposed: bool, free: np.ndarray | None = None) -> _packed_linear.Sparse:
    """The system of `_PushTerms` (`transposed`) or `_PullTerms` in the sparse form of the preconditioned solve (`_packed_linear.Sparse`, #1484, #2004):
    the row of a state `s` is the row `s` of `I - T` times `leave[s]`, so no `1 - p` is formed: `leave[s] x[s] - sum over its terms of p x`. For the visits
    (`transposed`) the terms of `c` are the edges `r -> c`; for a chance of hitting they are the edges `s -> t` between free states, and a state not
    free keeps the row `x[s] = b[s]` (scale 1). The preconditioned solve is what is left when the plain iteration stalls and the cycles are too
    tangled to solve exactly: R17's hinted plan, 306,896 kernel classes and 17,757 cut rows (1.0e9 cells, past `WOODBURY_CELLS`)."""
    n = system.nt
    src = system.row
    dst = system.column.astype(np.int64)
    p = system.p
    scale = system.leave.copy()
    if free is not None:
        keep = free[src] & free[dst]
        src, dst, p = src[keep], dst[keep], p[keep]
        scale = np.where(free, scale, 1.0)
    row, col = (dst, src) if transposed else (src, dst)
    diagonal = np.arange(n, dtype=np.int64)
    return _packed_linear.Sparse(n, np.concatenate((diagonal, row)), np.concatenate((diagonal, col)), np.concatenate((scale, -p)), scale)


class _EdgeTerms(Terms):
    """The terms of a linear system `x[s] = b[s] + sum over the edges e with own[e] = s of weight[e] x[dep[e]]` (weights not negative), the edges as arrays."""

    def __init__(self, n: int, own: np.ndarray, dep: np.ndarray, weight: np.ndarray) -> None:
        self.n, self.own, self.dep, self.weight = n, own, dep, weight

    def apply(self, x: np.ndarray) -> np.ndarray:
        return np.bincount(self.own, weights=self.weight * x[self.dep], minlength=self.n)

    def dense(self) -> np.ndarray:
        return np.bincount(self.own * self.n + self.dep, weights=self.weight, minlength=self.n * self.n).reshape(self.n, self.n)


class _PushTerms(Terms):
    """The terms of the visits, `v[c] = e[c] / leave[c] + sum over the edges r -> c of p / leave[c] v[r]`, read from the system in blocks.

    Its exact solve is the transposed solve by the cycles of the chain: with `u = leave v`, `(I - P)^T u = e` (`_chain_solver`).
    """

    def __init__(self, system: _System) -> None:
        self.system = system
        self.n = system.nt

    def exact(self):
        solver, leave = _chain_solver(self.system), self.system.leave

        class Transposed:
            q = solver.q

            def solve(self, b: np.ndarray) -> np.ndarray:
                return solver.solve_transposed(b * leave) / leave

        return Transposed()

    def apply(self, x: np.ndarray) -> np.ndarray:
        return _push(self.system, x)

    def sparse(self) -> _packed_linear.Sparse:
        return _sparse(self.system, transposed=True)

    def dense(self) -> np.ndarray:
        system, n = self.system, self.system.nt
        matrix = np.zeros((n, n))
        for a, b in system.blocks:
            lo, hi = int(system.ptr[a]), int(system.ptr[b])
            if hi > lo:
                rows = np.repeat(np.arange(a, b), np.diff(system.ptr[a : b + 1]))
                matrix += np.bincount(system.column[lo:hi].astype(np.int64) * n + rows, weights=system.p[lo:hi], minlength=n * n).reshape(n, n)
        return matrix / system.leave[:, None]


class _PullTerms(Terms):
    """The terms of a chance of hitting, `h(s) = b(s) + sum over the free states t of p(s, t) / leave(s) h(t)` on the states `free` (a mask over the positions); the other states hold 0.

    Its exact solve is the solve by the cycles of the chain of the free states, the edges into the others leaking out of it (`_chain_solver`).
    """

    def __init__(self, system: _System, free: np.ndarray) -> None:
        self.system, self.free = system, free
        self.n = system.nt

    def exact(self):
        free = self.free
        solver = _chain_solver(self.system, free)
        n = self.n

        class Free:
            q = solver.q

            def solve(self, b: np.ndarray) -> np.ndarray:
                out = np.zeros(n)
                out[free] = solver.solve(b[free])
                return out

        return Free()

    def apply(self, x: np.ndarray) -> np.ndarray:
        return self.free * _pull(self.system, self.free * x)

    def sparse(self) -> _packed_linear.Sparse:
        return _sparse(self.system, transposed=False, free=self.free)

    def dense(self) -> np.ndarray:
        system, n = self.system, self.system.nt
        matrix = np.zeros((n, n))
        for a, b in system.blocks:
            lo, hi = int(system.ptr[a]), int(system.ptr[b])
            if hi > lo:
                rows = np.repeat(np.arange(a, b), np.diff(system.ptr[a : b + 1]))
                matrix += np.bincount(rows * n + system.column[lo:hi], weights=system.p[lo:hi], minlength=n * n).reshape(n, n)
        return matrix / system.leave[:, None] * self.free[:, None] * self.free[None, :]


def _chain_solver(system: _System, free: np.ndarray | None = None) -> ChainSolver:
    """The solve by the cycles of the chain (`solver/_packed_chain.ChainSolver`) of the states that can finish, or of the states `free` among them (a mask
    over the positions): their rows with the self-loops (`_csr_with_self_loops`), each state's chance to leave, and its leak out of them (to a goal, a state
    that cannot finish, or a state not free), a sum of positive terms."""
    ptr, column, p = _csr_with_self_loops(system)
    if free is None:
        return ChainSolver(system.nt, ptr, column, p, system.leave, system.leak)
    row = np.repeat(np.arange(system.nt), np.diff(ptr))
    index = np.cumsum(free) - 1
    count = int(free.sum())
    kept = free[row]
    keep = kept & free[column]
    away = kept & ~free[column]
    leak = system.leak[free] + np.bincount(index[row[away]], weights=p[away], minlength=count)
    new_ptr = np.concatenate(([0], np.cumsum(np.bincount(index[row[keep]], minlength=count))))
    return ChainSolver(count, new_ptr, index[column[keep]], p[keep], system.leave[free], leak)


def _visits(chain: Chain, system: _System | None, finishing: np.ndarray) -> tuple[np.ndarray, bool, np.ndarray | None, float]:
    """`(visits, solved, inverse, error)`: the expected visits from the start of each state (zero where a run cannot finish), and the estimate of their relative error.

    Row `start` of N = (I - Q)^-1. With at most `DENSE_LIMIT` states that can finish, N is inverted whole without a subtraction (`inverse`, over the
    positions) and the row is read off it; its row is accepted only when it solves (I - Q)^T v = e_start to a backward error of `ACCEPT_RESIDUAL`, else the
    system is solved by the one linear solve (`_linear`): (I - Q)^T v = e_start with each self-loop divided out, v[c] = e[c] / leave[c] + sum over the
    edges r -> c of p / leave[c] v[r], read from the system a block of edges at a time, its exact solve the transposed one by the cycles of the chain.
    When the start cannot finish nothing else is a run's business: all zero and solved. `solved` is False when no solve could be taken.
    """
    visits = np.zeros(chain.m)
    if system is None:
        return visits, True, None, 0.0
    nt, start = system.nt, int(system.position[0])
    found = inverse = None
    error = math.inf
    b = np.zeros(nt)
    b[start] = 1.0 / system.leave[start]
    if nt <= DENSE_LIMIT:
        inverse = _inverse(system)
        if inverse is not None:
            e = np.zeros(nt)
            e[start] = 1.0
            found = inverse[start]
            row, column, p = _explicit(system)
            if not (np.all(np.isfinite(found)) and backward_error(_EdgeTerms(nt, column, row, p).apply, e, found) <= ACCEPT_RESIDUAL):
                found = inverse = None
            else:
                push, leave, use = _PushTerms(system), system.leave, inverse
                error = forward_estimate(push.apply, b, found, backward_error(push.apply, b, found), lambda s: use.T @ (leave * s), _packed_linear.ACCEPT_ERROR)
    if found is None:
        solved = _linear(nt, _PushTerms(system), b)
        if solved is not None:
            found, error = solved
    if found is None or not np.all(np.isfinite(found)) or np.any(found < -1e-9):
        return visits, False, None, math.inf
    visits[finishing] = np.maximum(found, 0.0)
    return visits, True, inverse, error


def _inverse(system: _System) -> np.ndarray | None:
    """N = (I - Q)^-1 over the states that can finish, dense, or None when it does not pass its check.

    Not formed as I - Q: a state that stays with chance 1 - 1e-13 has 1 - p = 1e-13 +- 1e-16 there, and an inverse of that is good to three digits (an entry
    chance off by 3e-4 in a test). Each row is divided by the chance to leave its state, which takes the self-loops out, and the inverse of
    I - P (P = Q / leave without the diagonal) is made by `gth_inverse`, whose diagonal is each state's leak plus the rest of its row (a ring of states
    with a small leak costs no digits either), and scaled back by columns: N = (I - P)^-1 diag(1 / leave). The whole inverse is checked, not
    only the row of the start that the visits are read from: every entry of (I - P) (I - P)^-1 - I must be within `ACCEPT_RESIDUAL` of the size of the terms it is made of.
    """
    nt = system.nt
    row, column = system.row, system.column.astype(np.int64)
    with np.errstate(all="ignore"):
        off = np.bincount(row * nt + column, weights=system.p / system.leave[row], minlength=nt * nt).reshape(nt, nt)
        matrix = np.eye(nt) - off
        inverse = gth_inverse(off, system.leak / system.leave)  # without a subtraction: the diagonal of I - P is each state's leak plus its row (#700)
        scale = np.abs(matrix) @ np.abs(inverse) + np.eye(nt)
        if not (np.all(np.isfinite(inverse)) and np.max(np.abs(matrix @ inverse - np.eye(nt)) / scale) <= ACCEPT_RESIDUAL):
            return None
        return inverse / system.leave[None, :]


def _linear(n: int, terms: Terms, b: np.ndarray) -> tuple[np.ndarray, float] | None:
    """`(x, error)` with `x[s] = b[s] + terms.apply(x)[s]`, that is `(I - P) x = b`, and the estimate of its relative error; None when no answer could be taken.

    The one linear solve (`solver/_packed_linear.solve`): dense up to `DENSE_LIMIT` states, else BiCGSTAB to its first stagnation, then, when the forward
    estimate of that answer is above `_packed_linear.ACCEPT_ERROR`, the exact solve by the cycles of the chain where `terms` has one (`_PushTerms`,
    `_PullTerms`). An answer is taken when it is good there, or, when nothing better could be made, when its backward error is within `ACCEPT_RESIDUAL`;
    its error estimate goes with it, and the limits of the page say it when it is larger than the digits printed.
    """
    found = _packed_linear.solve(terms, b, dense_limit=DENSE_LIMIT, iterate_tol=VISITS_TOLERANCE)
    if found.x is None or not np.all(np.isfinite(found.x)):
        return None
    if found.good or found.backward <= ACCEPT_RESIDUAL:
        return found.x, found.forward
    return None


@dataclass(frozen=True)
class Reach:
    """The chance a run ever visits one state of a chain (ticket #554).

    `chance` is None when it is not measured, and `why` says in a line why: the visits could not be solved, the start cannot finish, the state
    is one from which no run can finish (a route that stops there), or the cycles of the chain could not be put back or did not agree with the
    visits. A chance that is given is a solution of its equations to a backward error of at most `ACCEPT_RESIDUAL`, checked against the visits
    by another method (ticket #572); no upper bound is shown for it. `error` is the relative error that guarantee supports, and no more: the
    residual is what is checked, and a stiff chain (a state a run is in for millions of steps) loses digits between a residual and an answer.
    """

    chance: float | None
    why: str | None = None
    error: float = 0.0


STIFF_ERROR = 1e-4  # a chance is printed to 4 significant digits (`percent`): an error the guarantee supports above this is said, not hidden


def precision_of(done: "_Solved") -> float:
    """The estimate of the relative error of the visits (`_Solved.error`): their backward error times how much the chain amplifies it, measured by the one
    linear solve (`_packed_linear.forward_estimate`), not a residual times the expected steps of a run (#841, #853). A self-loop costs nothing, as it is
    divided out; a ring of states with a small leak costs its rounds."""
    return done.error


def digits_text(error: float) -> str:
    """How many significant digits an `error` supports, for a reader (0 for an error of 1 or more, or one not known)."""
    return f"{max(0, int(-math.log10(error)) if 0 < error < math.inf else 0)}"


def estimate_text(error: float) -> str:
    """`good to about N significant digits`, or, when the amplification could not be shown (an infinite estimate: a chain so stiff that the rounding of
    the residual is as large as the terms), that the digits are not known."""
    if math.isfinite(error):
        return f"good to about {digits_text(error)} significant digits"
    return "to an error that could not be estimated: the chain is too stiff for the rounding of the arithmetic to be bounded"


def supports_text(error: float) -> str:
    """`supports about N digits`, or that no number of digits is shown to be supported."""
    return f"supports about {digits_text(error)} digits" if math.isfinite(error) else "could not be estimated, so no digit is guaranteed"


def reach_of(chain: Chain, wanted: Sequence[int]) -> list[Reach]:
    """The chance a run ever visits each of the states `wanted` (indexes into `chain.states`), from the start: N[start, s] / N[s, s].

    The expected visits N[start, s] are the same solve the steps of the page use (`_solved`). The diagonal N[s, s] of every state comes from the cycles
    of the chain, whatever its size (`solver/_packed_chain.py`: components of the chain inverted whole, the rows that many states share cut and put
    back by the Woodbury identity), and is checked: the same pieces give the row of the start, which must agree with the visits to `AGREE`, else
    no chance is shown (`Reach.why`). The start is visited with chance 1.
    """
    m = chain.m
    if m == 0:
        return [Reach(None, "the chain has no state") for _ in wanted]
    from crafting_system.planner import progress  # a measuring script sets the planner's progress sink; the library never does

    began = time.perf_counter()
    say = progress() or (lambda _text: None)
    done = _solved(chain)
    say(f"visit chances: the visits of {int(done.finishing.sum()):,} states that can finish solved ({time.perf_counter() - began:.1f} s)")
    found: dict[int, Reach] = {}
    asked = [i for i in dict.fromkeys(wanted) if i != 0 and done.solved and done.finishing[0] and done.finishing[i]]
    diagonal, why = _diagonal(chain, done, say) if asked else (None, None)
    position = np.cumsum(done.finishing) - 1
    error = precision_of(done) if asked else 0.0
    for i in dict.fromkeys(wanted):
        if i == 0:
            found[i] = Reach(1.0)
        elif not done.solved:
            found[i] = Reach(None, f"the visits of the chain were not solved to a residual of {ACCEPT_RESIDUAL:g}")
        elif not done.finishing[0]:
            found[i] = Reach(None, "no run can finish from the start of the chain")
        elif not done.finishing[i]:
            found[i] = Reach(None, "no run can finish from this state (the route stops there)")
        elif diagonal is None:
            found[i] = Reach(None, why)
        else:
            found[i] = Reach(min(1.0, max(0.0, float(done.visits[i] / diagonal[position[i]]))), None, error)
    say(f"visit chances: {len(found):,} states done ({time.perf_counter() - began:.1f} s)")
    return [found[i] for i in wanted]


def _diagonal(chain: Chain, done: _Solved, say) -> tuple[np.ndarray | None, str | None]:
    """`(N[s, s] of every state that can finish (by position), None)`, or `(None, the reason)` when the cycles cannot be put back or the pieces do not agree with the visits.

    The chain is Q on the states that can finish, self-loops included, with `leave` the chance to leave each state (`_system`); the cycles of the
    chain give the diagonal of N = (I - Q)^-1 (`solver/_packed_chain.py`) and, from the same pieces, the row of the start, which must be the visits.
    """
    pieces = _kernel_rows(chain, done.finishing)
    start = int(np.cumsum(done.finishing)[0] - 1)
    visits = done.visits[done.finishing]
    with np.errstate(all="ignore"):
        try:
            diagonal, deviation = inverse_diagonal(
                pieces.nt, pieces.ptr, pieces.column, pieces.p, pieces.leave, start=start, start_row=visits, progress=say, leak=pieces.leak,
                shared_of=pieces.shared_of, shared=pieces.shared,
            )
        except CyclesTooTangled as error:  # not measured, never a guess: the benchmark line shows `?` and says why
            why = f"the cycles of the chain are too tangled to put back within the memory of a run ({error})"
        except MemoryError:
            why = "the memory of the run ran out putting back the cycles of the chain"
        except np.linalg.LinAlgError:
            why = "a block of cycles of the chain is singular in floats"
        else:
            if deviation <= AGREE and np.all(np.isfinite(diagonal)) and np.all(diagonal >= 1.0 - 1e-9):
                return diagonal, None
            why = f"the cycles of the chain and the visits disagree by {deviation:.3g} (more than {AGREE:g})"
    say(f"visit chances: not measured ({why})")
    return None, why


@dataclass(frozen=True)
class _KernelRows:
    """The chain on the states that can finish, over their positions, as `inverse_diagonal` takes it (#1478): `ptr`, `column`, `p` the own rows of the
    states whose kernel no other such state takes (self-loops included, edges to the states that can finish only); a state whose kernel several take has
    an empty row and `shared_of[s]` names the row `shared[g] = (columns, entries, leak)`, held once. `leave[s]` is the chance to leave `s` for any
    other state and `leak[s]` the chance to go to a goal or to a state that cannot finish, each a sum of positive terms."""

    nt: int
    ptr: np.ndarray
    column: np.ndarray
    p: np.ndarray
    leave: np.ndarray
    leak: np.ndarray
    shared_of: np.ndarray
    shared: tuple[tuple[np.ndarray, np.ndarray, float], ...]


def _kernel_rows(chain: Chain, finishing: np.ndarray) -> _KernelRows:
    """The rows of the states that can finish, read from the kernels of `chain` a block at a time: a kernel of at least `SHARE_MIN` edges that two or
    more states that can finish take is one shared row (`_KernelRows`), and every other kernel is copied for its states (fewer than `SHARE_MIN` edges each,
    or one state). The memory is the kernels', never the states times their outcomes:
    R06's plan of 2026-11-23 had one reroll of 64,969 outcomes taken by 66,907 states, 4.3 billion edges once copied per state (`Chain._rows`), and
    the kernel killed the benchmark at 16 GB while its visit chances were built (#1478)."""
    ask(fresh=True)  # the report's memory net, read now: the start of a build (#1381)
    m = chain.m
    table = chain.kernels
    position = np.cumsum(finishing) - 1
    states = np.flatnonzero(finishing)
    nt = len(states)
    kernel = chain.kernel[states]  # a state that can finish has an action
    count = len(table.k_ptr) - 1
    takers = np.bincount(kernel, minlength=count)
    group = np.full(count, -1, dtype=np.int64)
    pooled_kernels = np.flatnonzero((takers > 1) & (table.kernel_sizes() >= SHARE_MIN))  # as the policy's own solve shares a kernel (`_packed_solve.policy_solver`)
    group[pooled_kernels] = np.arange(len(pooled_kernels))
    shared_of = group[kernel]
    leave, leak = np.zeros(nt), np.zeros(nt)
    sizes = table.kernel_sizes()

    def inside_of(d: np.ndarray) -> np.ndarray:
        inside = d < m
        inside[inside] = finishing[d[inside]]
        return inside

    shared = []
    pooled = np.flatnonzero(shared_of >= 0)
    by_group = pooled[np.argsort(shared_of[pooled], kind="stable")]
    bounds = np.searchsorted(shared_of[by_group], np.arange(len(pooled_kernels) + 1))
    for g, k in enumerate(pooled_kernels.tolist()):
        ask()  # the report's memory net, between two rows (#1381)
        lo, hi = int(table.k_ptr[k]), int(table.k_ptr[k + 1])
        d, p = table.k_succ[lo:hi].astype(np.int64), table.k_prob[lo:hi]
        inside = inside_of(d)
        shared.append((position[d[inside]], p[inside], float(p[~inside].sum())))
        who = by_group[bounds[g] : bounds[g + 1]]
        leak[who] = shared[-1][2]
        # the chance to leave a taker is the row without its own entry: the sums before and after that entry, both of positive terms (no `1 - p`)
        order = np.argsort(d, kind="stable")
        ordered = p[order]
        before = np.concatenate(([0.0], np.cumsum(ordered)))
        after = np.concatenate((np.cumsum(ordered[::-1])[::-1], [0.0]))
        first = np.searchsorted(d[order], states[who], side="left")
        last = np.searchsorted(d[order], states[who], side="right")
        leave[who] = before[first] + after[last]
    own = np.flatnonzero(shared_of < 0)
    own_sizes = sizes[kernel[own]]
    counts = np.zeros(nt, dtype=np.int64)
    columns, weights = [], []
    for a, b in _blocks(np.concatenate(([0], np.cumsum(own_sizes)))):  # a chunk of kernels at a time
        ask()  # the report's memory net, between two blocks of edges (#1381)
        rows = own[a:b]
        edge = expand_ranges(table.k_ptr[kernel[rows]], own_sizes[a:b])
        local = np.repeat(np.arange(b - a), own_sizes[a:b])
        d, p = table.k_succ[edge].astype(np.int64), table.k_prob[edge]
        inside = inside_of(d)
        other = d != states[rows][local]
        leave[rows] = np.bincount(local[other], weights=p[other], minlength=b - a)
        leak[rows] = np.bincount(local[~inside], weights=p[~inside], minlength=b - a)
        counts[rows] = np.bincount(local[inside], minlength=b - a)
        columns.append(position[d[inside]])
        weights.append(p[inside])
    ptr = np.concatenate(([0], np.cumsum(counts)))
    column = np.concatenate(columns) if columns else np.zeros(0, dtype=np.int64)
    p = np.concatenate(weights) if weights else np.zeros(0)
    return _KernelRows(nt, ptr, column, p, leave, leak, shared_of, tuple(shared))


def _entry_chance(system: _System, absorbing: np.ndarray, extra: np.ndarray | None = None, errors: list[float] | None = None) -> float | None:
    """The chance a run from the start ever reaches a state of `absorbing` (a mask over the positions; the start is not in it); None when the solve did not settle.

    h(s) is that chance from s, the states of `absorbing` made to stop the run: h(s) = sum over u in `absorbing` of p(s, u) / leave(s) + extra(s) + sum over the
    other states t of p(s, t) / leave(s) h(t), each self-loop divided out as in `_visits`, read from the system a block of edges at a time. `extra[s]` (over the
    positions, already divided by `leave`) is the chance of getting from `s` into the step by a way that leaves the states that can finish (`_entered`): it makes
    a step that holds dead states a hitting problem too. `errors`, when given, gets the estimate of the relative error of the solve.
    """
    free = ~absorbing
    b = free * _pull(system, absorbing.astype(float))
    if extra is not None:
        b = b + free * extra
    found = _linear(system.nt, _PullTerms(system, free), b)
    if found is None:
        return None
    h, error = found
    if errors is not None:
        errors.append(error)
    return min(1.0, max(0.0, float(h[system.position[0]])))


@dataclass(frozen=True)
class _Dead:
    """What a run does once it has left the states that can finish for good: the edges among the other states (`row -> column`, chance `p`; `leave[s]`: the chance to leave `s` for another state) and the edges into them from the states that can finish (`out -> into`, chance `q`)."""

    row: np.ndarray
    column: np.ndarray
    p: np.ndarray
    leave: np.ndarray
    out: np.ndarray
    into: np.ndarray
    q: np.ndarray


def _dead_region(chain: Chain, finishing: np.ndarray) -> _Dead:
    """The states that cannot finish are closed: a run that steps into one never comes back to a state that can. Their edges are few next to the chain's."""
    m = chain.m
    dead_edges: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    entering: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for a, b in _blocks(chain.ptr):
        ask()  # the report's memory net, between two blocks of edges (#1381; nothing outside `_report_net.report_net`)
        row, d, p, live, _, _ = _read(chain, finishing, a, b)
        state = d < m
        dead = ~live & state
        into_dead = live & state
        into_dead[into_dead] = ~finishing[d[into_dead]]
        dead_edges.append((row[dead] + a, d[dead], p[dead]))
        entering.append((row[into_dead] + a, d[into_dead], p[into_dead]))
    row, column, p = (np.concatenate([part[k] for part in dead_edges]) for k in range(3))
    out, into, q = (np.concatenate([part[k] for part in entering]) for k in range(3))
    nonself = row != column
    return _Dead(row, column, p, np.bincount(row[nonself], weights=p[nonself], minlength=m), out, into, q)


def _dead_chances(m: int, dead: _Dead, target: np.ndarray, errors: list[float] | None = None) -> np.ndarray | None:
    """For every state, the chance a run that is there ever reaches a state of `target` (a mask over states that cannot finish): 1 on `target`, the hitting chance on the dead states that can get there, 0 elsewhere. None when the solve did not settle.

    A step that holds dead states is entered directly from a state that can finish, or by way of a dead state of another step that goes on to one of
    its dead states; the second way is this hitting problem on the dead states alone (those that can reach `target`, found backwards).
    """
    chances = target.astype(float)
    reach = target.copy()
    while True:
        fresh = np.zeros(m, dtype=bool)
        fresh[dead.row[reach[dead.column]]] = True
        fresh &= ~reach
        if not fresh.any():
            break
        reach |= fresh
    free = reach & ~target
    if not free.any():
        return chances
    index = np.cumsum(free) - 1
    edge = (dead.row != dead.column) & free[dead.row]
    to_target = edge & target[dead.column]
    to_free = edge & free[dead.column]
    weight = dead.p / np.where(dead.leave[dead.row] > 0, dead.leave[dead.row], 1.0)
    b = np.bincount(index[dead.row[to_target]], weights=weight[to_target], minlength=int(free.sum()))
    found = _linear(int(free.sum()), _EdgeTerms(int(free.sum()), index[dead.row[to_free]], index[dead.column[to_free]], weight[to_free]), b)
    if found is None:
        return None
    h, error = found
    if errors is not None:
        errors.append(error)
    chances[free] = np.clip(h, 0.0, 1.0)
    return chances


def _entered(chain, step, nsteps, finishing, visits, system, inverse) -> tuple[list[float | None], int, float]:
    """`(chance, unsettled, error)`: the chance a run ever enters each step (1 for the first), how many steps had a solve that did not settle, and the
    largest estimate of the relative error of the solves made.

    For a step A of states that can finish, the first state of A a run meets is a with chance H(a), and the visits of N split by it:
    N[start, b] = sum over a in A of H(a) N[a, b], so H = N[start, A] N[A, A]^-1 and the chance is its sum, when N is at hand (`inverse`, up to
    `DENSE_LIMIT` states). Otherwise `_entry_chance` solves for the chance of reaching A with its states made absorbing, one solve for each
    step. A step that holds states that cannot finish (a dead end, a gap, a loop that never ends) is entered from the states that can, and a run never
    comes back from them: the chance of entering it is the chance of reaching one of its states, live or dead. With the whole step absorbing a step
    that has both kinds is the same solve, with the edges from the states that can finish into its dead states (and into the dead states of other
    steps that go on to them, `_dead_chances`) added to the right-hand side; a step of dead states alone is the sum of those edges weighted by the
    expected visits of their sources (#620).
    """
    result: list[float | None] = [None] * nsteps
    result[0] = 1.0
    unsettled = 0
    errors: list[float] = [0.0]
    m = chain.m
    dead: _Dead | None = None
    for s in range(1, nsteps):
        members = np.flatnonzero(step == s)
        live = finishing[members]
        if 0 in members:
            result[s] = 1.0
        elif live.all():
            inside = system.position[members]
            if inverse is not None:
                with np.errstate(all="ignore"):
                    try:
                        first = np.linalg.solve(inverse[np.ix_(inside, inside)].T, inverse[system.position[0], inside])
                    except np.linalg.LinAlgError:
                        first = np.array([math.nan])
                value = float(first.sum())
                value = min(1.0, max(0.0, value)) if math.isfinite(value) else None
            else:
                absorbing = np.zeros(system.nt, dtype=bool)
                absorbing[inside] = True
                value = _entry_chance(system, absorbing, None, errors)
            if value is None:
                unsettled += 1
            else:
                result[s] = value
        else:
            dead = dead or _dead_region(chain, finishing)
            target = np.zeros(m, dtype=bool)
            target[members[~live]] = True
            chances = _dead_chances(m, dead, target, errors)
            if chances is None:
                unsettled += 1
                continue
            weight = dead.q * chances[dead.into]  # each edge out of the states that can finish: the chance it gets into the step
            if not live.any():
                value: float | None = float(np.sum(visits[dead.out] * weight))
            else:
                absorbing = np.zeros(system.nt, dtype=bool)
                absorbing[system.position[members[live]]] = True
                extra = np.bincount(system.position[dead.out], weights=weight, minlength=system.nt) / system.leave
                value = _entry_chance(system, absorbing, extra, errors)
            if value is None:
                unsettled += 1
            else:
                result[s] = min(1.0, max(0.0, value))
    return result, unsettled, max(errors)
