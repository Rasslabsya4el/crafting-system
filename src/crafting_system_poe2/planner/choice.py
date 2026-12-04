"""The reveal of a desecrated slot as the player's choice in a plan (#2025): a chance node (the options shown), then a choice node
(the option kept), solved exactly by iterating the player's reaction around the unchanged packed solve.

A reveal (`actions.Reveal`) shows a set of options drawn at random (`Reveal.choices`: each set's options as the items they make, with
its exact probability), and the player keeps one; with Omen of Abyssal Echoes he may instead take a second set, drawn the same way
independently of the first (`desecration.abyssal_echoes_redraw`), and keep one of it. The packed solve (`solver.solve_packed`) takes
plain actions only (a `Peek` is refused, #1931), so the choice is solved as ADR-0054 solves a Peek, on this planner's side:

1. The walk offers the reveal as one plain action whose player keeps a shown option at random (each with equal chance): a proper
   policy whose kernel names every state an option can lead to, so the walk meets them all and the packed graph holds them. The
   search keeps each reveal's `Choice`: its state, its place among the state's actions, the distinct states its options lead to and
   the sets as indices into those, with their probabilities.
2. After a solve, each reveal's reaction is read from the values (`reaction`): in each set the player keeps the option whose state
   has the least value (ties by the order the walk met them, and a choice of the last round kept unless another option is lower by
   more than `TIE` of its value, the solve's own certified error); with Echoes he rerolls when that value is above the mean value of
   the best option of a second set, and keeps the best of the second set. The reveal's kernel is rewritten to the chances this reaction
   gives each state (`rewritten`, a new `PackedGraph` with new kernels for those actions, the rest unchanged) and solved again.
3. Repeat until no reaction changes. Each round can only lower the values (the reaction is greedy for the last values and the solve
   is optimal for the reaction), there are finitely many reactions, and at the fixed point the values meet the Bellman equation of
   the choice to within `TIE`: the plan's mean is exact for its reaction, the best one over the states the walk met. `MAX_ROUNDS` bounds the loop; a plan
   still changing then is the last solve's, a proper plan with an exact mean for its reaction, and its `rounds` says so.

The reveal itself costs nothing (`desecration.reveal_costs_nothing`), but the solver needs a cost above zero: it is given
`FREE_SHARE` of the cheapest offer, as PoE1 gives an unveil and a pick (ADR-0026, `FREE_ACTION_SHARE`); with Echoes it costs the
omen's price. The reveal is acyclic (it consumes the slot), so the token cost does not threaten the proper-policy test.
"""

import math
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from crafting_system.solver import PackedGraph

from crafting_system_poe2.abstraction import State

FREE_SHARE = 1e-6  # what the free reveal costs, as a share of the cheapest offer (ADR-0026's `FREE_ACTION_SHARE`)
MAX_ROUNDS = 30  # solves of the reaction loop at most (module docstring); it ends in two or three on the tests' plans
TIE = 1e-6  # values closer than this share of themselves are one value to the reaction (`reaction`)
BIG_TOTAL = 1 << 62  # a kernel whose weights add up to this much keeps its exact weights apart (`PackedGraph.k_big`)


@dataclass(frozen=True, slots=True)
class Choice:
    """One reveal of the walk: `state` (the item with the unrevealed slot), `position` (the reveal's index among the state's solver
    actions), `echoes`, the distinct `results` its options lead to with the mod id first met for each (`options`), and `sets`: each set
    shown as the indices of its results, with its probability."""

    state: State
    position: int
    echoes: bool
    results: tuple[State, ...]
    options: tuple[str, ...]
    sets: tuple[tuple[tuple[int, ...], Fraction], ...]

    def at_random(self) -> dict[State, Fraction]:
        """The chance of each result when a shown option is kept at random, each with equal chance (the walk's kernel)."""
        found: dict[State, Fraction] = {}
        for shown, probability in self.sets:
            for index in shown:
                found[self.results[index]] = found.get(self.results[index], Fraction(0)) + probability / len(shown)
        return found


@dataclass(frozen=True, slots=True)
class Reaction:
    """What the player does at one reveal under the values: the results ranked best first (`ranked`, indices), and with Echoes the
    value above which the best of the first set is rerolled (`reroll_above`; None without Echoes)."""

    ranked: tuple[int, ...]
    reroll_above: float | None
    chances: tuple[tuple[int, Fraction], ...]  # (result index, chance) of the results kept with a chance above zero
    rerolled: frozenset[int] = frozenset()  # with Echoes: the results whose showing as best of the first set is rerolled
    picks: tuple[int, ...] = ()  # the result kept from each set (`Choice.sets`), before any reroll

    def key(self) -> tuple:
        return self.picks, self.rerolled


def reaction(
    choice: Choice, values: list[float] | np.ndarray, index: dict[State, int], previous: "Reaction | None" = None
) -> Reaction:
    """The greedy reaction to `values` (indexed by `index`, the packed states): see the module docstring, step 2. Against `previous`
    (the last round's), a choice changes only for a value lower by more than `TIE` of itself: values the solve certifies to one part
    in a million (`entry.CERTIFIED`) do not flip a choice back and forth between options of one value."""
    value = [float(values[index[result]]) for result in choice.results]
    ranked = tuple(sorted(range(len(value)), key=lambda i: (value[i], i)))

    def better(a: int, b: int) -> bool:  # whether a is worth taking over b
        return value[a] < value[b] - TIE * max(abs(value[a]), abs(value[b]))

    first: dict[int, Fraction] = {}
    picks = []
    for number, (shown, probability) in enumerate(choice.sets):
        best = min(shown, key=lambda i: (value[i], i))
        kept = best if previous is None else previous.picks[number]  # the last round's choice in this set
        if better(best, kept):
            kept = best
        picks.append(kept)
        first[kept] = first.get(kept, Fraction(0)) + probability
    if not choice.echoes:
        return Reaction(ranked, None, tuple(sorted(first.items())), frozenset(), tuple(picks))
    second = sum(float(chance) * value[i] for i, chance in first.items())
    margin = TIE * max(abs(second), 1.0)
    before = previous.rerolled if previous is not None else frozenset()
    rerolls = frozenset(
        i for i in first if value[i] > second + margin or (value[i] >= second - margin and i in before)
    )
    rerolled = sum((first[i] for i in rerolls), Fraction(0))
    kept_chances: dict[int, Fraction] = {}
    for i, chance in first.items():
        part = (Fraction(0) if i in rerolls else chance) + rerolled * chance
        if part:
            kept_chances[i] = part
    return Reaction(ranked, second, tuple(sorted(kept_chances.items())), rerolls, tuple(picks))


def weights(chances: tuple[tuple[int, Fraction], ...]) -> tuple[list[int], list[int]]:
    """(result indices, integer weights) of exact chances over their common denominator."""
    denominator = math.lcm(*(chance.denominator for _, chance in chances))
    return [i for i, _ in chances], [chance.numerator * (denominator // chance.denominator) for _, chance in chances]


def rewritten(graph: PackedGraph, kernels: dict[int, tuple[list[int], list[int]]]) -> PackedGraph:
    """`graph` with each action `a` of `kernels` given a new kernel of (successor states, integer weights), the rest unchanged."""
    k_ptr, k_succ, k_wt, k_prob, k_big = [graph.k_ptr], [graph.k_succ], [graph.k_wt], [graph.k_prob], dict(graph.k_big)
    act_kernel = graph.act_kernel.copy()
    end = int(graph.k_ptr[-1])
    kernel = graph.num_kernels
    for action, (successors, found) in kernels.items():
        order = sorted(range(len(successors)), key=successors.__getitem__)
        succ = [successors[i] for i in order]
        wt = [found[i] for i in order]
        total = sum(wt)
        if total >= BIG_TOTAL:
            k_big[kernel] = tuple(wt)
            k_wt.append(np.zeros(len(wt), dtype=np.int64))
        else:
            k_wt.append(np.asarray(wt, dtype=np.int64))
        k_prob.append(np.asarray([float(Fraction(w, total)) for w in wt], dtype=np.float64))
        k_succ.append(np.asarray(succ, dtype=np.int32))
        end += len(succ)
        k_ptr.append(np.asarray([end], dtype=np.int64))
        act_kernel[action] = kernel
        kernel += 1
    return PackedGraph(
        goal=graph.goal,
        act_ptr=graph.act_ptr,
        act_tag=graph.act_tag,
        act_cost=graph.act_cost,
        act_kernel=act_kernel,
        k_ptr=np.concatenate(k_ptr).astype(np.int64),
        k_succ=np.concatenate(k_succ).astype(np.int32),
        k_wt=np.concatenate(k_wt).astype(np.int64),
        k_prob=np.concatenate(k_prob),
        k_big=k_big,
    )


@dataclass(frozen=True, slots=True)
class Preference:
    """The player's order at one reveal of the plan, in words for the plan: `tiers`, the options (mod ids) best first, options of
    equal value together; with Echoes, `reroll_unless`, the options he keeps from the first set (any other: reroll)."""

    tiers: tuple[tuple[str, ...], ...]
    reroll_unless: tuple[str, ...] | None

    def words(self) -> str:
        order = "; then ".join(" or ".join(tier) for tier in self.tiers)
        said = f"keep the first shown of, in this order: {order}"
        if self.reroll_unless is None:
            return said
        if not self.reroll_unless:
            return f"reroll the options once whatever is shown, then {said}"
        return f"{said}; reroll the options once when none of {', '.join(self.reroll_unless)} is shown"


def preference(choice: Choice, react: Reaction, values: list[float] | np.ndarray, index: dict[State, int]) -> Preference:
    """`react` in words: results of one value (within `TIE`) form one tier, named by their options."""
    value = [float(values[index[result]]) for result in choice.results]
    tiers: list[list[str]] = []
    last = None
    for i in react.ranked:
        name = choice.options[i]
        if last is not None and math.isclose(value[i], last, rel_tol=TIE, abs_tol=1e-12):
            if name not in tiers[-1]:
                tiers[-1].append(name)
        else:
            tiers.append([name])
        last = value[i]
    keep = None
    if react.reroll_above is not None:
        keep = tuple(dict.fromkeys(choice.options[i] for i in react.ranked if value[i] <= react.reroll_above and i not in react.rerolled))
    return Preference(tuple(tuple(tier) for tier in tiers), keep)
