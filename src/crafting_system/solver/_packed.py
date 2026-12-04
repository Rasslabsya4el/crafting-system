"""The packed graph: a state graph held as flat numpy arrays, kernels shared (ticket #374, ADR-0063 point 1).

The object solver (`_graph.py`) holds a transition per (state, action, outcome): about 32 bytes each, 17 GB for the
536 million transitions of R04. Most of those transitions repeat: many (state, action) pairs have the very same
successor distribution (a KERNEL: the successors and their integer weights). The packed graph stores each kernel once and
each action as a (tag, cost, kernel) triple:

* states `0..n-1`: `goal[s]`, and the actions of `s` are `act_ptr[s]:act_ptr[s+1]`;
* action `a`: `act_tag[a]` (opaque to the solver: the caller's identity of the action, e.g. an offer number),
  `act_cost[a]` (finite, above zero) and `act_kernel[a]`;
* kernel `k`: the edges `k_ptr[k]:k_ptr[k+1]` of `k_succ` (successor states), `k_wt` (integer weights, above zero) and
  `k_prob` (weight / total, correctly rounded). A kernel whose total weight is 2^62 or more keeps its exact weights in
  `k_big[k]` (`k_wt` is zero there) and its probabilities from exact integer division.

The module is generic like the rest of `solver/`: nothing here knows the game. It is the only place of `solver/` that
uses numpy (ADR-0010 amended by ADR-0063).
"""

from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import numpy as np

from ._model import Action, Model, Outcome, Peek, VariantAction

BIG_TOTAL = 1 << 62  # a kernel whose weights add up to this much is kept apart (exact Python integers)
CHUNK_EDGES = 4_000_000  # edges handled at once by the vectorised passes (bounds their temporary arrays)


@dataclass(frozen=True, slots=True, eq=False)
class PackedGraph:
    """The arrays described in the module docstring. Built by `PackedBuilder.build`; never changed afterwards."""

    goal: np.ndarray  # bool (n,)
    act_ptr: np.ndarray  # int64 (n + 1,)
    act_tag: np.ndarray  # int32 (A,)
    act_cost: np.ndarray  # float64 (A,)
    act_kernel: np.ndarray  # int32 (A,)
    k_ptr: np.ndarray  # int64 (K + 1,)
    k_succ: np.ndarray  # int32 (E,)
    k_wt: np.ndarray  # int64 (E,)
    k_prob: np.ndarray  # float64 (E,)
    k_big: dict[int, tuple[int, ...]] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.goal)

    @property
    def num_actions(self) -> int:
        return len(self.act_cost)

    @property
    def num_kernels(self) -> int:
        return len(self.k_ptr) - 1

    @property
    def num_edges(self) -> int:
        """Edges stored (each kernel once)."""
        return len(self.k_succ)

    def kernel_sizes(self) -> np.ndarray:
        return np.diff(self.k_ptr)

    def edges_counted(self) -> int:
        """Transitions the way the object solver would hold them: every action's kernel counted for that action."""
        return int(self.kernel_sizes()[self.act_kernel].sum()) if self.num_actions else 0

    def action_state(self) -> np.ndarray:
        """The state of every action (int32, length A)."""
        return np.repeat(np.arange(self.n, dtype=np.int32), np.diff(self.act_ptr))

    def kernel_weights(self, kernel: int) -> tuple[int, ...]:
        """The exact integer weights of one kernel."""
        big = self.k_big.get(kernel)
        if big is not None:
            return big
        return tuple(int(w) for w in self.k_wt[self.k_ptr[kernel] : self.k_ptr[kernel + 1]])


def kernel_chunks(k_ptr: np.ndarray, limit: int = CHUNK_EDGES):
    """Ranges `(k0, k1)` of consecutive kernels holding at most `limit` edges each (one kernel at least)."""
    count = len(k_ptr) - 1
    k0 = 0
    while k0 < count:
        k1 = int(np.searchsorted(k_ptr, k_ptr[k0] + limit, side="right")) - 1
        k1 = min(max(k1, k0 + 1), count)
        yield k0, k1
        k0 = k1


def expand_ranges(starts: np.ndarray, sizes: np.ndarray) -> np.ndarray:
    """The concatenation of `range(start, start + size)` for each pair (int64)."""
    total = int(sizes.sum())
    if total == 0:
        return np.zeros(0, dtype=np.int64)
    lead = np.concatenate(([0], np.cumsum(sizes)[:-1]))
    return np.repeat(starts.astype(np.int64) - lead, sizes) + np.arange(total, dtype=np.int64)


def probabilities(k_ptr: np.ndarray, k_wt: np.ndarray, k_big: dict[int, tuple[int, ...]]) -> np.ndarray:
    """`weight / total` of every edge, per kernel (exact integer division for the big kernels)."""
    prob = np.empty(len(k_wt), dtype=np.float64)
    for k0, k1 in kernel_chunks(k_ptr):
        lo, hi = int(k_ptr[k0]), int(k_ptr[k1])
        sizes = np.diff(k_ptr[k0 : k1 + 1])
        totals = np.add.reduceat(k_wt[lo:hi], k_ptr[k0:k1] - lo)
        with np.errstate(divide="ignore", invalid="ignore"):
            prob[lo:hi] = k_wt[lo:hi] / np.repeat(totals, sizes)
    for kernel, weights in k_big.items():
        total = sum(weights)
        prob[k_ptr[kernel] : k_ptr[kernel + 1]] = [w / total for w in weights]  # int / int is correctly rounded
    return prob


class PackedBuilder:
    """Collects kernels and then actions state by state, in state order, and builds the `PackedGraph`.

        kernel = builder.kernel(successors, weights)   # once per distinct distribution
        builder.action(tag, cost, kernel)               # the actions of the current state
        builder.close_state(is_goal)                    # next state

    States are numbered by the order of `close_state`; the caller interns them and must close every state it handed out
    as a successor (a state that is never closed has no row, and `build` refuses).
    """

    def __init__(self) -> None:
        self._goal = bytearray()
        self._ptr = array("q", [0])
        self._tag = array("i")
        self._cost = array("d")
        self._kernel = array("i")
        self._succ: list[np.ndarray] = []
        self._wt: list[np.ndarray | None] = []
        self._big: dict[int, tuple[int, ...]] = {}
        self._sizes = array("q")
        self.edges = 0  # transitions counted per action (a kernel counts once for each action that uses it)
        self._max_successor = -1

    @property
    def states_closed(self) -> int:
        return len(self._goal)

    @property
    def kernels(self) -> int:
        return len(self._succ)

    def kernel(self, successors: Sequence[int] | np.ndarray, weights: Sequence[int]) -> int:
        """Add a distribution: distinct successor states and positive integer weights; return its id."""
        succ = np.asarray(successors, dtype=np.int32)
        if len(succ) == 0 or len(succ) != len(weights):
            raise ValueError("a kernel needs as many weights as successors, and at least one")
        total = 0
        for w in weights:
            total += w
        kernel = len(self._succ)
        if total >= BIG_TOTAL:
            self._big[kernel] = tuple(int(w) for w in weights)
            self._wt.append(None)
        else:
            self._wt.append(np.asarray(weights, dtype=np.int64))
        self._succ.append(succ)
        self._sizes.append(len(succ))
        self._max_successor = max(self._max_successor, int(succ.max()))
        return kernel

    def kernel_edges(self, kernel: int) -> tuple[list[int], tuple[int, ...]]:
        """The successors and exact weights of a kernel added earlier (to check a shared kernel against a fresh one)."""
        weights = self._big.get(kernel)
        if weights is None:
            weights = tuple(int(w) for w in self._wt[kernel])
        return self._succ[kernel].tolist(), weights

    def action(self, tag: int, cost: float, kernel: int) -> None:
        self._tag.append(tag)
        self._cost.append(cost)
        self._kernel.append(kernel)
        self.edges += self._sizes[kernel]

    def close_state(self, is_goal: bool) -> None:
        self._goal.append(1 if is_goal else 0)
        self._ptr.append(len(self._tag))

    def build(self) -> PackedGraph:
        n = len(self._goal)
        if self._max_successor >= n:
            raise ValueError(f"a kernel names state {self._max_successor} but only {n} states were closed")
        sizes = np.frombuffer(self._sizes, dtype=np.int64) if len(self._sizes) else np.zeros(0, dtype=np.int64)
        k_ptr = np.concatenate(([0], np.cumsum(sizes))).astype(np.int64)
        k_succ = np.concatenate(self._succ) if self._succ else np.zeros(0, dtype=np.int32)
        parts = [w if w is not None else np.zeros(len(s), dtype=np.int64) for w, s in zip(self._wt, self._succ)]
        k_wt = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)
        self._succ, self._wt = [], []
        graph = PackedGraph(
            goal=np.frombuffer(bytes(self._goal), dtype=np.uint8).astype(bool),
            act_ptr=np.frombuffer(self._ptr, dtype=np.int64).copy(),
            act_tag=np.frombuffer(self._tag, dtype=np.int32).copy() if len(self._tag) else np.zeros(0, dtype=np.int32),
            act_cost=np.frombuffer(self._cost, dtype=np.float64).copy() if len(self._cost) else np.zeros(0),
            act_kernel=np.frombuffer(self._kernel, dtype=np.int32).copy() if len(self._kernel) else np.zeros(0, dtype=np.int32),
            k_ptr=k_ptr,
            k_succ=k_succ,
            k_wt=k_wt,
            k_prob=probabilities(k_ptr, k_wt, self._big),
            k_big=dict(self._big),
        )
        return graph


def assemble(
    goal: np.ndarray,
    act_ptr: np.ndarray,
    act_tag: np.ndarray,
    act_cost: np.ndarray,
    act_kernel: np.ndarray,
    kernel_succ: list[np.ndarray],
    kernel_wt: list,
) -> PackedGraph:
    """A graph from per-kernel arrays; an entry of `kernel_wt` that is a tuple of Python ints is a big kernel."""
    k_big: dict[int, tuple[int, ...]] = {}
    parts = []
    for kernel, (succ, wt) in enumerate(zip(kernel_succ, kernel_wt)):
        if isinstance(wt, tuple):
            k_big[kernel] = wt
            parts.append(np.zeros(len(succ), dtype=np.int64))
        else:
            parts.append(np.asarray(wt, dtype=np.int64))
    sizes = np.array([len(s) for s in kernel_succ], dtype=np.int64)
    k_ptr = np.concatenate(([0], np.cumsum(sizes))).astype(np.int64)
    k_wt = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)
    return PackedGraph(
        goal=goal,
        act_ptr=act_ptr,
        act_tag=act_tag,
        act_cost=act_cost,
        act_kernel=act_kernel,
        k_ptr=k_ptr,
        k_succ=np.concatenate(kernel_succ).astype(np.int32) if kernel_succ else np.zeros(0, dtype=np.int32),
        k_wt=k_wt,
        k_prob=probabilities(k_ptr, k_wt, k_big),
        k_big=k_big,
    )


class PackedActions[S](Sequence[Action[S]]):
    """The model's actions by number, rebuilt from the graph when asked (#1963): `pack_model` keeps no `Action` of the caller.

    Action `a` comes back with the caller's label and cost and its outcomes in the caller's order, equal to the action offered
    except that repeated successors are merged into one outcome (at the first position, with the summed weight) and zero-weight
    outcomes are dropped, as `Graph.original_action` does. Each access builds a new object.
    """

    __slots__ = ("_graph", "_states", "_labels", "_order", "_order_ptr")

    def __init__(self, graph: PackedGraph, states: list[S], labels: list, order: array, order_ptr: array) -> None:
        self._graph = graph
        self._states = states
        self._labels = labels
        self._order = order  # each action's successor states (numbers) in the caller's order, merged, back to back
        self._order_ptr = order_ptr  # action a's are order[order_ptr[a]:order_ptr[a + 1]]

    def __len__(self) -> int:
        return len(self._labels)

    def __getitem__(self, a):  # type: ignore[override]
        if isinstance(a, slice):
            return [self[i] for i in range(*a.indices(len(self)))]
        count = len(self._labels)
        a = a.__index__()
        if a < 0:
            a += count
        if not 0 <= a < count:
            raise IndexError(f"action {a} of {count}")
        graph = self._graph
        kernel = int(graph.act_kernel[a])
        lo = int(graph.k_ptr[kernel])
        weights = graph.kernel_weights(kernel)
        position = {int(t): i for i, t in enumerate(graph.k_succ[lo : lo + len(weights)])}
        states = self._states
        order = self._order[self._order_ptr[a] : self._order_ptr[a + 1]]
        outcomes = tuple(Outcome(states[t], weights[position[t]]) for t in order)
        return Action(self._labels[a], float(graph.act_cost[a]), outcomes)


@dataclass(frozen=True, slots=True, eq=False)
class PackedModel[S]:
    """A generic `Model` walked into a packed graph: `states[i]` is state `i`, `actions[a]` the model's action `a` (rebuilt
    from the graph, `PackedActions`)."""

    graph: PackedGraph
    states: list[S]
    index: dict[S, int]
    actions: PackedActions[S]


def _shared_kernel(builder: PackedBuilder, kernels: dict, successors: list[int], weights: list[int]) -> int:
    """The kernel of these sorted successors and weights: one added earlier with the very same edges, else a new one.

    `kernels` maps a hash of the edges to the kernel (or the list of kernels) with that hash; a hit is compared edge by edge, so
    two distributions share a kernel exactly when their successors and weights are equal. The hash and the arrays it reads take a
    few bytes a kernel where a tuple of `(successor, weight)` tuples took about 3 KB on a PoE2 rare search (#1963)."""
    succ = np.asarray(successors, dtype=np.int32)
    total = 0
    for w in weights:
        total += w
    if total < BIG_TOTAL:
        sign = hash((succ.tobytes(), np.asarray(weights, dtype=np.int64).tobytes()))
    else:
        sign = hash((succ.tobytes(), tuple(weights)))
    found = kernels.get(sign)
    if found is not None:
        for kernel in (found,) if isinstance(found, int) else found:
            if builder.kernel_edges(kernel) == (successors, tuple(weights)):
                return kernel
    kernel = builder.kernel(succ, weights)
    if found is None:
        kernels[sign] = kernel
    elif isinstance(found, int):
        kernels[sign] = [found, kernel]
    else:
        found.append(kernel)
    return kernel


def pack_model[S](model: Model[S], starts: Iterable[S]) -> PackedModel[S]:
    """Explore a `Model` from `starts` (breadth first, `model.actions` once per non-goal state) into a packed graph.

    Kernels are shared between actions with the same successors and weights. Repeated successors of an action are
    merged by summing, zero weights dropped. Actions with `extra_inputs`, `VariantAction`s and `Peek`s are refused
    (`ValueError`): those stay with the object solver. The caller's `Action` objects are not kept: of each one only its label
    and the order of its successors are, and `PackedModel.actions` rebuilds it from the graph (#1963).
    """
    states: list[S] = []
    index: dict[S, int] = {}

    def intern(state: S) -> int:
        found = index.get(state)
        if found is None:
            found = index[state] = len(states)
            states.append(state)
        return found

    for start in starts:
        intern(start)
    builder = PackedBuilder()
    kernels: dict[int, int | list[int]] = {}
    labels: list = []
    order = array("i")
    order_ptr = array("q", [0])
    i = 0
    while i < len(states):
        state = states[i]
        goal = model.is_goal(state)
        if not goal:
            for action in model.actions(state):
                if isinstance(action, (VariantAction, Peek)) or not isinstance(action, Action):
                    raise ValueError(f"the packed solve takes plain actions only, got {action!r}")
                if action.extra_inputs:
                    raise ValueError(f"the packed solve takes no extra inputs, got {action.label!r}")
                merged: dict[int, int] = {}
                for outcome in action.outcomes:
                    if outcome.weight:
                        target = intern(outcome.state)
                        merged[target] = merged.get(target, 0) + outcome.weight
                successors = sorted(merged)
                kernel = _shared_kernel(builder, kernels, successors, [merged[t] for t in successors])
                builder.action(len(labels), action.cost, kernel)
                labels.append(action.label)
                order.extend(merged)
                order_ptr.append(len(order))
        builder.close_state(goal)
        i += 1
    del kernels
    graph = builder.build()
    return PackedModel(graph, states, index, PackedActions(graph, states, labels, order, order_ptr))


def kernel_sums(graph: PackedGraph, f: np.ndarray) -> np.ndarray:
    """For every kernel: the sum of `prob * f[successor]` over its edges (float64, in chunks)."""
    out = np.empty(graph.num_kernels, dtype=np.float64)
    k_ptr = graph.k_ptr
    for k0, k1 in kernel_chunks(k_ptr):
        lo, hi = int(k_ptr[k0]), int(k_ptr[k1])
        out[k0:k1] = np.add.reduceat(graph.k_prob[lo:hi] * f[graph.k_succ[lo:hi]], k_ptr[k0:k1] - lo)
    return out


_SPLIT = 134217729.0  # 2^27 + 1: Dekker's split of a float64 into two halves of 26 bits
_EXACT = 2.0**-960  # a product at or above this has its low part exact (its last bit is above 2^-1074, the least float64); below it the low part is dropped
_CARRIED = 2.0**-900  # a kernel with a product below `_EXACT` is still taken as rounded once when its largest product is at least this: see `kernel_sums_rounded_once`
_HUGE = 1e150  # and a factor above this could overflow in the split


def rounded_once_allowance(terms: np.ndarray | float) -> np.ndarray | float:
    """The share of itself by which a sum of `kernel_sums_rounded_once` over at most `terms` edges, with a cost added, can differ from the exact
    one (the exact chances, the exact sum): `4 eps + 16 terms^3 eps^2`. See that function for the count."""
    eps = np.finfo(np.float64).eps
    return 4.0 * eps + 16.0 * eps * eps * np.asarray(terms, dtype=np.float64) ** 3


def kernel_sums_rounded_once(graph: PackedGraph, f: np.ndarray) -> np.ndarray | None:
    """`kernel_sums` for `f >= 0` with a rounding that does not grow with the length of the sum (ticket #867), or None when a product is out of the
    range in which the steps below are exact.

    `kernel_sums` adds the `m` products of a kernel one after the other, so its result is known only to `m eps` of itself: on a reroll with 35,000
    outcomes that is 8e-12, and a certificate multiplies it by the value over the cost of a step. Here:

    1. Each product `prob * f[successor]` is taken as `hi + lo` exactly (Dekker's product: no bit is lost).
    2. Each `hi` of a kernel is split on one grid of the kernel, `hi = a + b`: `a` its nearest multiple of `U = 2^k`, where `2^k` is the least power
       of two with `m * max(hi) <= 2^52 * U`. The `a` are multiples of `U` whose sum is below `2^53 U`, so adding them is exact in any order; `b`
       is exact too and at most `U / 2`.
    3. The result is `sum(a) + (sum(b) + sum(lo))`: one rounding, plus the rounding of the small sums, at most `2 m u` of `sum|b| + sum|lo| <=
       (4 m^2 u + u) S` (`u = eps / 2`, `S` the sum): `10 m^3 u^2 S`.

    With `prob` the exact chance rounded once (`probabilities`) and a cost added afterwards, the result is within `(1 + u)^3 + 2.5 m^3 eps^2` of the
    exact Bellman sum: `rounded_once_allowance` gives a figure above it.

    *Underflow.* Step 1 is exact while the last bit of the product is a float64, which holds for a product of at least `_EXACT` (2^-960). The guard
    is relative to the kernel, never a fixed size of a value: the planner carries a tip of bound 0 at a cost of 1e-200 (`_envelope.FLOOR`), and no
    figure a caller may use can switch these sums off. A smaller product (a positive chance times a positive value) is taken as `hi` alone, which
    is within `2^-1013` of the exact product; in a kernel whose largest product is at least `_CARRIED` (2^-900) all of them together are within
    `m 2^-113 < m eps^2` of the sum, which the `16 m^3 eps^2` of the allowance holds beside the `2.5 m^3 eps^2` above. Only a kernel whose products
    are all below `_CARRIED` with one below `_EXACT` gives None: no value of the planner is there (1e-271; its least is the floor, 1e-200).
    """
    out = np.zeros(graph.num_kernels, dtype=np.float64)
    k_ptr = graph.k_ptr
    sizes = np.diff(k_ptr)
    for k0, k1 in kernel_chunks(k_ptr):
        lo_edge, hi_edge = int(k_ptr[k0]), int(k_ptr[k1])
        if hi_edge == lo_edge:
            continue
        p, x = graph.k_prob[lo_edge:hi_edge], f[graph.k_succ[lo_edge:hi_edge]]
        hi = p * x
        if not np.all(np.isfinite(x)) or np.any(x < 0.0) or np.any(x > _HUGE):
            return None
        size = sizes[k0:k1]
        full = size > 0
        starts = (k_ptr[k0:k1] - lo_edge)[full]
        largest = np.maximum.reduceat(hi, starts)
        small = (hi < _EXACT) & (x > 0.0) & (p > 0.0)  # (`x > 0`, not `hi > 0`: a product that underflows to 0 is one of them)
        if small.any() and np.any(np.logical_or.reduceat(small, starts) & (largest < _CARRIED)):
            return None
        p1, x1 = _SPLIT * p, _SPLIT * x
        ph, xh = p1 - (p1 - p), x1 - (x1 - x)
        pl, xl = p - ph, x - xh
        low = np.where(small, 0.0, pl * xl - (((hi - ph * xh) - pl * xh) - ph * xl))
        _, exponent = np.frexp(largest * size[full])  # largest * m < 2^exponent
        shift = np.repeat(exponent.astype(np.int64) - 52, size[full])  # U = 2^shift: every hi is at most 2^52 U / m
        a = np.ldexp(np.rint(np.ldexp(hi, -shift)), shift)
        out[k0:k1][full] = np.add.reduceat(a, starts) + (np.add.reduceat(hi - a, starts) + np.add.reduceat(low, starts))
    return out


def kernel_any(graph: PackedGraph, flags: np.ndarray) -> np.ndarray:
    """For every kernel: whether `flags[successor]` holds for some successor."""
    out = np.empty(graph.num_kernels, dtype=bool)
    k_ptr = graph.k_ptr
    for k0, k1 in kernel_chunks(k_ptr):
        lo, hi = int(k_ptr[k0]), int(k_ptr[k1])
        out[k0:k1] = np.logical_or.reduceat(flags[graph.k_succ[lo:hi]], k_ptr[k0:k1] - lo)
    return out


def kernel_min(graph: PackedGraph, f: np.ndarray) -> np.ndarray:
    """For every kernel: the least `f[successor]`."""
    out = np.empty(graph.num_kernels, dtype=np.float64)
    k_ptr = graph.k_ptr
    for k0, k1 in kernel_chunks(k_ptr):
        lo, hi = int(k_ptr[k0]), int(k_ptr[k1])
        out[k0:k1] = np.minimum.reduceat(f[graph.k_succ[lo:hi]], k_ptr[k0:k1] - lo)
    return out


__all__ = [
    "BIG_TOTAL",
    "PackedBuilder",
    "PackedGraph",
    "PackedModel",
    "assemble",
    "expand_ranges",
    "kernel_any",
    "kernel_chunks",
    "kernel_min",
    "kernel_sums",
    "kernel_sums_rounded_once",
    "pack_model",
    "probabilities",
    "rounded_once_allowance",
]
