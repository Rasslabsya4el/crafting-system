"""`evaluate`: risk metrics of a fixed policy on the absorbing chain it induces.

Let C be the total cost paid until a goal is reached (C = infinity when it never is). The chain,
the states that can finish and the proper case are defined in `_chain`; the mean and variance
come from the solver (`_moments`), the quantiles and CVaR from the budget DP (`_budget`).

Success probability. Exactly 1 when the policy is proper (every reachable state can reach a goal).
Otherwise a bracket from the DP, [absorbed mass, absorbed mass + unresolved mass], whose value is
the low end; it is 0 without a DP when the start itself cannot finish. Mean, variance and CVaR are
infinite whenever the success probability is below 1, and the quantile at a level above the top of
the success bracket is infinite.

Inputs (ADR-0022, `_inputs`, `_nested`). An action with `extra_inputs` pays, on every execution, one
independent run per input copy, started at the input state and run by the same policy to a goal
(so the policy lists the input states too; `is_goal` tells their goals). The chain then also
reaches the input states, a state can finish only if an outcome and every input can, and the cost of
an attempt is a random increment. The mean and the second moment come from the linear systems of
`_inputs` (`(I - M) V = c`, certified by its residual; no certificate means a supercritical policy,
whose cost has no finite mean, and it is reported like an improper one), the expected number of
runs started at each input state (`RiskReport.input_runs`) from a row of `(I - M)^-1`, and the
distribution from the budget DP with each input's pmf convolved in (`_nested`). A policy whose
inputs sit in a cycle with their users (an input edge inside a strongly connected component) has no
such order; its mean and variance are still exact but its quantiles and CVaR are reported
unresolved. A policy without inputs takes the old path unchanged.

The grid. Costs are floats, the DP counts whole bins of a step D. A cost c becomes k_hi =
ceil(c / D) bins on the upper chain and k_lo = floor(c / D) on the lower one; a cost within 1e-12
relative of a multiple of D is that multiple on both. The same trajectory then has
C_lo <= C <= C_hi, so F_hi <= F_C <= F_lo, the quantiles of the two grid chains bracket the true
quantile, and CVaR (monotone under this ordering) is bracketed too. The grid is `exact` when
every cost is a multiple of D; then one chain is run and the answer is the true one. D must not
exceed the smallest cost of a state that can finish, so every k_lo is at least 1.

Choosing D (`resolution=None`). If every cost is a multiple of one unit u (found with
`_chain.exact_unit`) and the DP can cover the horizon in at most `max_bins` units, D = u and the
grid is exact. The horizon is H = mean + 6 sd for a proper policy; for a policy that is not proper
it is 64 c_min, so the unit must let the DP span 64 of the smallest costs (a unit of 1e-12 would
leave 200k bins covering nothing). Otherwise D = min(c_min, max(c_min / 64, H / max_bins)) with
c_min the smallest cost (H = 64 c_min if the policy is not proper, so 200k bins then cover about
3000 c_min): the smallest cost is 64 bins unless the horizon needs coarser. That grid is usually inexact; its interval width is data
driven and reported, and a smaller `resolution` tightens it. An explicit `resolution` is used as
given; one so small that cost / resolution overflows is a `ValueError`.

Work budget (`resolution=None` only). The DP expands one entry per (state, bin) the mass reaches, so
its work is about runs * edges * spread / D, with spread the width over which a state's arrival cost
scatters (6 standard deviations of the total cost for a proper policy, the covered horizon
otherwise) and `runs` 2 on an inexact grid. When that exceeds `work_budget` (default 3e8 entries,
about a minute) the step is raised to the finest one that fits, at most the smallest cost; the
intervals widen to match and stay certified, and the report's `grid.step` says what was used. An
exact unit grid is given up in the same case. A small policy is never touched.
With inputs the DP is the nested one, whose work is about (runs * (starts * states + extra input copies))
* (spread / D)^2 convolution cells (`nested_work`), counted at 1/30 of an entry against the same budget.

Coarse grid (`resolution=None`, a proper policy without inputs; ticket #190). When the highest level asked
certainly lies beyond `max_bins` times the smallest cost (`_coarse.beyond_ordinary_grid`), a step at most the
smallest cost cannot reach it (R13: an Orb of Transmutation at 0.0058 Chaos next to a mean of 6,300). `_coarse.choose_step` then looks for a
step above the smallest cost at which the actions that are visited often are whole multiples: the
lower chain gives an action cheaper than the step 0 bins (the free states are replaced by their exit
distributions, `_fold`), the upper chain 1 bin, and the intervals widen by one step per visit of such
an action (the expected gap is in `_coarse`). The DP is then dense (`_dense`) and runs up to
`max_coarse_bins` bins (default `max_bins`). When no step has an expected gap within a tenth of the
mean, or the chain is too large for the dense DP, the ordinary grid is used as before. The trigger looks at the
highest level asked: when only that level is out of reach, the lower levels come as brackets of the coarse grid too.

Free actions (`free_cost`, a proper policy without inputs; ticket #349, `_free`). The planner prices an action that consumes nothing at
an epsilon, 1e-6 of the cheapest offer that costs something, so a step set by the cheapest action would be that epsilon and the grid would
cover a few Chaos of a route that costs hundreds. When the caller names that cost and the policy holds an action of it, the free states pay
0 bins on both chains and are folded away (`_fold`), the step is chosen from the paying costs alone, and what the free states pay is counted
apart: at most `t` (reported in `grid.free_allowance`, except with probability `grid.free_tail`) on every quantile, and at most `E[E] / (1 - L)`
on the CVaR. `_free` has the argument. The grid is then never `exact`. When a component is too large to fold, the count of free visits does
not settle, or a level is not reached, the ordinary and the coarse grid are tried as if no cost had been named (with `free_fallback_bins`
as `max_bins`, so the caller's cut still holds). Without `free_cost`, or when no state is free, nothing differs from before.

The net of the figures (#738, OR-40). One net bounds every method above, made once by `evaluate` (`_regen.ladder_net`: `REGEN_SECONDS`, or
what the run's time net has left, and the run's memory net): past its deadline each DP run may expand `_budget.ALLOWANCE` entries more, so a
cheap run still ends exact and a dear one stops where it is; at the memory net a run stops at once, and a pool's parent stops its workers
(`_budget.Watch`, `parallel.memory_net`). A figure the stopped run did not reach is not computed and `grid.stopped` says which net stopped it;
the odds and the moments stand. Before #738 only the ladder had a net: R17's site plan, its run's net spent by the plan, went on into an ordinary
grid of 200,000 bins over 12,399 states and was killed for memory.

Mean of a grid chain, for CVaR. The exact grid uses the solver mean of the real costs. An inexact
grid solves again with the costs k_lo * D and k_hi * D to get the mean of each grid chain, and CVaR
of each chain uses the matching end of its mean interval.

Supported costs. Every cost of a state that can finish lies in [1e-150, 1e150], so the squares in
the second moment stay representable; anything else is a `ValueError`.

Rounding. All bounds hold up to ties within `grid.rounding` in probability (see `_budget`), and a
cost within 1e-12 relative of a multiple of D counts as that multiple. Levels within `rounding`
of 1 cannot be certified at the high end and are reported unresolved (high = inf, even on an exact
grid); a level within `rounding` of 0 gets low = 0 and a high end, with no point claim.

Complexity. Time O(entries * edges), one entry per (bins paid, state) pair that holds mass, and
memory O(entries in flight) plus O(bins) floats for the cumulative distribution (see `_budget`,
numpy-vectorised); one or two solver runs for the moments, and two more for CVaR on an inexact
grid.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from numbers import Integral, Real

from .. import budget, parallel
from ..solver import Action, Late
from . import _free, _inputs, _moments, _regen
from ._budget import BudgetRun, rounding_allowance, run_budget, tail_mean
from ._chain import UNIT_TOLERANCE, Chain, build_chain, exact_unit
from ._coarse import beyond_ordinary_grid, choose_step, expected_visits_checked, may_exceed_ordinary_grid
from . import _dense
from ._dense import fits_dense, run_dense
from ._fold import fold_free
from ._gaveup import collected, note
from ._moments import interval, real_costs
from ._nested import nested_work, run_nested
from ._report import IMPROPER, SUBCRITICAL, UNDECIDED, UNORDERED, Estimate, GridInfo, RiskReport

INFINITE = Estimate(math.inf, math.inf, math.inf)
ZERO = Estimate(0.0, 0.0, 0.0)
HORIZON_SDS = 6.0
MIN_COST = 1e-150  # the second moment squares a cost: outside this range c * c under- or overflows
MAX_COST = 1e150
COVERED_STEPS = 64  # an unproper policy's unit must let the DP cover this many of the smallest costs
FINE_STEPS = 64  # default grid: the smallest cost is at least this many bins unless the horizon needs coarser
WORK_BUDGET = 3e8  # default cap on the DP's expanded entries (about a minute); a larger policy gets a coarser grid
CELLS_PER_ENTRY = 30.0  # the nested DP's work counts convolution cells, each about this much cheaper than an expanded entry
SPREAD_SDS = 6.0  # the arrival cost of a state spreads over about this many standard deviations of the total cost
FREE_BINS = 0.1  # bins charged to a free state when the solver takes the mean of the lower coarse chain (it needs a positive cost; the charge is taken off again)
FREE_SLACK = 1e-6  # relative allowance on the visits of the free states that give that charge back
REGEN_PARTS = (4, 8, 16, 32)  # the step of the attempt-wise run is the restart's cost over one of these, the coarsest first
REGEN_WIDTH = 0.03  # a step is kept when every quantile is bracketed within this share of its value
REGEN_SECONDS = 1800.0  # the time net of the whole ladder of steps (#745; #535 had it per attempt run, up to about 10 hours one after another), less when the run's budget has less left (#825): a step it stops is refused and said, and no finer one is tried; R14's whole ladder takes about 380 s, its slowest step 524 s for four runs side by side (step 0.3063, run 42964753874)
REGEN_EPSILON = 1e-3  # the cost of a paying state in the solve that counts the visits of the free states


@collected
def evaluate[S](
    policy: Mapping[S, Action[S]],
    start: S,
    is_goal: Callable[[S], bool],
    *,
    resolution: float | None = None,
    quantile_levels: Sequence[float] = (0.5, 0.9),
    cvar_level: float = 0.9,
    tail_mass: float = 1e-9,
    max_bins: int = 200_000,
    work_budget: float = WORK_BUDGET,
    max_coarse_bins: int | None = None,
    resolve_quantiles: bool = True,
    free_cost: float | None = None,
    free_fallback_bins: int | None = None,
    packed_moments: bool = False,
    coarse_first: bool = False,
    regenerative: bool = False,
    known_mean: tuple[float, float, float] | None = None,
) -> RiskReport:
    """Risk metrics of the total cost of `policy` from `start`; see the module docstring.

    `policy` maps each state to its action (e.g. `Solution.policy`); a goal is never expanded and a
    reachable non-goal state without an entry is stuck. `quantile_levels` and `cvar_level` lie
    strictly between 0 and 1. The DP stops once the asked levels are certified (proper policy) or
    the probability still in flight is at most `tail_mass`; it never runs past `max_bins` bins and
    reports what was left as `grid.unresolved_mass`. `work_budget` caps the DP's work when `resolution`
    is not given (see the module docstring), and `max_coarse_bins` the most bins of the coarse grid (default `max_bins`).
    With `resolve_quantiles` False a proper policy without inputs gets its exact odds, mean and variance and no budget DP:
    the quantiles and the CVaR come back unresolved (infinite above, the first cost below), for a chain whose DP does
    not fit in memory (the planner's packed route, ticket #374). With `packed_moments` the linear systems of the mean and the
    variance are solved on packed arrays (the same numbers, certified; the object solver's sweeps are too slow on a stiff long chain).
    With `coarse_first` the coarse grid is tried not only when the ordinary one certainly cannot reach the highest level asked
    but whenever a one-sided Chebyshev bound does not show that it does (`_coarse.may_exceed_ordinary_grid`): the ordinary grid of a chain
    whose cheapest action is far below its typical one would otherwise run all its bins and report the levels unresolved (R04, ticket #70);
    the ordinary grid is still used when no coarse step has a small enough gap.
    With `regenerative` a chain that comes back to its start (a `restart`) and that the coarse grid did not take (too many states) is
    run one attempt at a time and the attempts are summed by the renewal equation (`_regen`), on a step that is a part of the restart's cost.
    `free_cost` names the cost of the actions that are free (the planner's epsilon, `_free`): of a proper policy without inputs that holds
    such an action they are counted apart from the grid (see "Free actions" in the module docstring); `free_fallback_bins`, when given,
    is the `max_bins` of the ordinary and coarse grids if that is not possible. Without `free_cost` nothing changes.
    The linear solves of the moments and of the grid chains' means keep the run's time net plus `budget.AFTER_NET` of it (`_regen.moments_late`,
    #1553): past it the figures are not computed and `grid.stopped` says so, and `known_mean` (the mean of the policy as its caller certified
    it, `(value, low, high)`) is the mean such a report gives (not computed when it is None).
    Raises `ValueError` for a bad argument or a
    `resolution` above the smallest cost, a `max_bins` so large that a (bin, state) pair no longer fits
    62 bits, and the solver's `ConvergenceError` if a moment solve
    cannot converge.
    """
    levels = tuple(_level(x, "quantile level") for x in quantile_levels)
    cvar_level = _level(cvar_level, "cvar_level")
    if isinstance(tail_mass, bool) or not isinstance(tail_mass, Real) or not 0.0 < tail_mass < 1.0:
        raise ValueError(f"tail_mass must be strictly between 0 and 1, got {tail_mass!r}")
    if isinstance(max_bins, bool) or not isinstance(max_bins, Integral) or max_bins < 1:
        raise ValueError(f"max_bins must be an integer of at least 1, got {max_bins!r}")
    if max_coarse_bins is not None and (
        isinstance(max_coarse_bins, bool) or not isinstance(max_coarse_bins, Integral) or max_coarse_bins < 1
    ):
        raise ValueError(f"max_coarse_bins must be an integer of at least 1, or None, got {max_coarse_bins!r}")
    if isinstance(work_budget, bool) or not isinstance(work_budget, Real) or not work_budget > 0.0:
        raise ValueError(f"work_budget must be a number above zero, got {work_budget!r}")
    try:
        work_budget = float(work_budget)
    except OverflowError:
        work_budget = math.inf
    if resolution is not None and (
        isinstance(resolution, bool)
        or not isinstance(resolution, Real)
        or not (math.isfinite(resolution) and resolution > 0.0)
    ):
        raise ValueError(f"resolution must be finite and above zero, or None, got {resolution!r}")
    if free_cost is not None and (
        isinstance(free_cost, bool) or not isinstance(free_cost, Real) or not (math.isfinite(free_cost) and free_cost > 0.0)
    ):
        raise ValueError(f"free_cost must be finite and above zero, or None, got {free_cost!r}")
    if free_fallback_bins is not None and (
        isinstance(free_fallback_bins, bool) or not isinstance(free_fallback_bins, Integral) or free_fallback_bins < 1
    ):
        raise ValueError(f"free_fallback_bins must be an integer of at least 1, or None, got {free_fallback_bins!r}")
    for state, chosen in policy.items():
        if not isinstance(chosen, Action):
            raise ValueError(f"policy value for {state!r} must be an Action, got {chosen!r}")

    no_grid = GridInfo(0.0, True, 0, 0.0, 0.0)
    chain = build_chain(policy, start, is_goal, packed_moments)
    if chain.goal[0]:
        return RiskReport(
            Estimate(1.0, 1.0, 1.0), ZERO, ZERO, {x: ZERO for x in levels}, ZERO, cvar_level, no_grid
        )
    if not chain.can_finish[0]:
        return RiskReport(
            ZERO, INFINITE, INFINITE, {x: INFINITE for x in levels}, INFINITE, cvar_level, no_grid
        )

    costs = [chain.action[i].cost for i in chain.finishing_states()]
    c_min = min(costs)
    if c_min < MIN_COST or max(costs) > MAX_COST:
        raise ValueError(
            f"costs must lie in the supported range {MIN_COST:g} to {MAX_COST:g} so that "
            f"their squares stay representable, got {c_min!r} to {max(costs)!r}"
        )
    free_found = _free.free_states(chain, free_cost) if free_cost is not None else []
    free = free_found if chain.proper and not chain.has_inputs else []
    if resolution is not None and not free:
        _check_resolution(resolution, c_min)
    proper = chain.proper
    cause = ""
    horizon = None
    spread = COVERED_STEPS * c_min
    mean = variance = None  # an improper policy has neither
    if proper:
        try:
            mean, variance, m1 = _mean_and_variance(chain)
        except Late:  # the run's time net and its share past it ended the moments' solves (#1553): the figures are not computed, said
            return _moments_stopped_report(chain, cvar_level, levels, known_mean)
        except _inputs.NotSubcritical as stopped:  # every state can finish, but the runs need more than they make, or the arithmetic could not say how much
            if isinstance(stopped, _inputs.Undecided):  # the arithmetic, not the policy: nothing below can rest on a mean that is not certified
                return _unordered_report(chain, None, cvar_level, levels, UNDECIDED)
            proper = False
            cause = SUBCRITICAL
        else:
            horizon = m1[0] + HORIZON_SDS * math.sqrt(variance[0])
            spread = SPREAD_SDS * math.sqrt(variance[0])
    if chain.has_inputs and _inputs.branching(chain):
        # moments only for a proper policy with a finite mean: `unordered` is true of that case alone
        return _unordered_report(chain, (mean, variance) if proper else None, cvar_level, levels, UNORDERED if proper else cause or IMPROPER)
    if proper and not chain.has_inputs and not resolve_quantiles:
        return _unordered_report(chain, (mean, variance), cvar_level, levels)
    net = _regen.ladder_net(REGEN_SECONDS)  # one net for every method of the figures below (#738)
    with parallel.memory_net(net.memory_mb if net.memory_mb is not None else parallel.active_memory_net()):  # a pool's parent watches its workers too
        try:
            return _figures_within(net, chain, free, free_found, mean, variance, levels, cvar_level, tail_mass, max_bins, max_coarse_bins, resolution,
                                   work_budget, horizon, spread, costs, c_min, proper, cause, coarse_first, regenerative, free_fallback_bins)  # fmt: skip
        except parallel.MemoryNetReached:  # a pool of the figures passed the run's memory net and was stopped (#738): nothing slower follows
            return _stopped_report(chain, mean, variance, proper, cause, cvar_level, levels, net, budget.MEMORY)
        except Late:  # the grid chains' means met the run's time net and its share past it (#1553): the quantiles and the CVaR are not computed
            report = _unordered_report(chain, (mean, variance), cvar_level, levels) if proper else _unordered_report(chain, None, cvar_level, levels, cause or IMPROPER)
            return replace(report, grid=replace(report.grid, stopped=_regen.moments_stopped(), stopped_by=budget.TIME))


def _figures_within(net, chain, free, free_found, mean, variance, levels, cvar_level, tail_mass, max_bins, max_coarse_bins, resolution, work_budget,
                    horizon, spread, costs, c_min, proper, cause, coarse_first, regenerative, free_fallback_bins) -> RiskReport:  # fmt: skip
    """The figures of `evaluate` by its methods in turn, every one held to `net` (#738)."""
    if free:
        apart = _free_report(
            chain, free, mean, variance, levels, cvar_level, tail_mass, max_bins, resolution, work_budget, horizon, spread, net
        )
        if apart is not None:
            return apart
        if resolution is not None:
            _check_resolution(resolution, c_min)
    if free_found and free_fallback_bins is not None:  # the free grid was not built (or not possible): the caller's cut for the ordinary one
        max_bins = min(max_bins, free_fallback_bins)
    level_asked = max([*levels, cvar_level])
    if (
        resolution is None and proper and not chain.has_inputs
        and (
            beyond_ordinary_grid(mean[0], variance[0], level_asked, c_min, max_bins)
            or (coarse_first and may_exceed_ordinary_grid(mean[0], variance[0], level_asked, c_min, max_bins))
        )
    ):
        coarse = _coarse_report(
            chain, mean, variance, levels, cvar_level, tail_mass, max_bins if max_coarse_bins is None else max_coarse_bins, net
        )
        if coarse is not None:
            return coarse
    if (
        regenerative and resolution is None and proper and not chain.has_inputs
        and may_exceed_ordinary_grid(mean[0], variance[0], level_asked, c_min, max_bins)
    ):
        again = _regen_report(
            chain, mean, variance, levels, cvar_level, tail_mass, max_bins if max_coarse_bins is None else max_coarse_bins, net
        )
        if again is not None:
            return again
    step = resolution
    if step is None:
        step = _choose_step(costs, c_min, max_bins, horizon, _affordable(chain, spread, work_budget))
    low_bins, high_bins = _bin_costs(chain, step)
    exact = low_bins == high_bins

    target = max([*levels, cvar_level]) if proper else None
    horizon_bins = None if horizon is None else math.ceil(horizon / step)
    stop = _regen.deadline(net)
    if exact:
        low_run = high_run = _run(chain, low_bins, target, tail_mass, max_bins, horizon_bins, stop)
    else:
        low_run, high_run = _both(
            (_run, (chain, low_bins, target, tail_mass, max_bins, horizon_bins, stop), {}),
            (_run, (chain, high_bins, target, tail_mass, max_bins, horizon_bins, stop), {}),
        )
    runs = (low_run,) if exact else (low_run, high_run)

    if proper:
        success = Estimate(1.0, 1.0, 1.0)
        mean_low, mean_high = _chain_means(chain, step, low_bins, high_bins, mean, exact)
        cvar = _cvar(step, cvar_level, low_run, high_run, mean_low, mean_high, mean[0])
        success_high = None
    else:
        absorbed = max(r.absorbed for r in runs)
        success_high = min(1.0, min(r.absorbed + r.unresolved for r in runs))
        success = Estimate(absorbed, absorbed, max(absorbed, success_high))
        mean = variance = cvar = INFINITE
    quantiles = {x: _quantile(x, step, low_run, high_run, success_high) for x in levels}
    reached = all(math.isfinite(e.high) for e in (*quantiles.values(), Estimate(*cvar)))
    reason = next((r.stopped for r in runs if r.stopped), "")
    stopped = "" if reached or not reason else _regen.figures_stopped(net, reason)  # the net cut the run short of a figure: said (OR-13)
    grid = GridInfo(
        step, exact, max(r.bins for r in runs), max(r.unresolved for r in runs), max(r.delta for r in runs), cause=cause, stopped=stopped,
        stopped_by=reason if stopped else "",
    )
    return RiskReport(
        success,
        Estimate(*mean),
        Estimate(*variance),
        quantiles,
        Estimate(*cvar),
        cvar_level,
        grid,
        _input_runs(chain) if proper and chain.has_inputs else {},
    )


def _check_resolution(resolution: float, c_min: float) -> None:
    if resolution > c_min * (1.0 + UNIT_TOLERANCE):
        raise ValueError(
            f"resolution {resolution!r} exceeds the smallest cost {c_min!r}: a step would "
            "round to zero bins and the budget DP needs every step to cost at least one bin"
        )


def _free_report(
    chain: Chain,
    free: Sequence[int],
    mean: tuple[float, float, float],
    variance: tuple[float, float, float],
    levels: Sequence[float],
    cvar_level: float,
    tail_mass: float,
    max_bins: int,
    resolution: float | None,
    work_budget: float,
    horizon: float,
    spread: float,
    net: _regen.LadderNet,
) -> RiskReport | None:
    """The report with the free actions counted apart from the grid (`_free`), or `None` when the ordinary grid has to do (or the net stopped it)."""
    free_set = set(free)
    paid = [chain.action[i].cost for i in chain.finishing_states() if i not in free_set]
    if not paid:
        return None
    c_min = min(paid)
    step = resolution
    if step is None:
        step = _choose_step(paid, c_min, max_bins, horizon, _affordable(chain, spread, work_budget))
    else:
        _check_resolution(step, c_min)
    low_bins, high_bins = _bin_costs(chain, step)
    for i in free:
        low_bins[i] = high_bins[i] = 0
    folded = fold_free(chain, low_bins)  # the same folded chain for both runs: the free states are 0 bins on each
    if folded is None:
        return None
    counted = _free.free_allowance(chain, free)
    if counted is None:
        return None
    allowance = counted[0] * counted[1]
    target = min(max([*levels, cvar_level]) + _free.FREE_TAIL, 1.0)
    run = dict(initial=folded.initial, goal_mass=folded.goal_mass, target=target, tail_mass=tail_mass, max_bins=max_bins, deadline=_regen.deadline(net))
    if low_bins == high_bins:
        low_run = high_run = run_budget(folded.chain, low_bins, **run)
    else:
        low_run, high_run = _both((run_budget, (folded.chain, low_bins), run), (run_budget, (folded.chain, high_bins), run))
    mean_low, mean_high, owed = _free.free_means(chain, free, step, low_bins, high_bins, _solve_costs)
    cvar = _free.cvar(cvar_level, step, low_run, high_run, mean_low, mean_high, owed)
    cvar_allowance = owed / (1.0 - cvar_level)
    quantiles = {x: Estimate(*_free.quantile(x, step, low_run, high_run, allowance)) for x in levels}
    if not all(math.isfinite(e.high) for e in (*quantiles.values(), Estimate(*cvar))):
        return None  # the grid did not reach a level: the ordinary and the coarse grid may (they were not tried yet)
    runs = (low_run,) if low_run is high_run else (low_run, high_run)
    grid = GridInfo(
        step, False, max(r.bins for r in runs), max(r.unresolved for r in runs), max(r.delta for r in runs), allowance, _free.FREE_TAIL, cvar_allowance
    )
    return RiskReport(
        Estimate(1.0, 1.0, 1.0), Estimate(*mean), Estimate(*variance), quantiles, Estimate(*cvar), cvar_level, grid
    )


def _coarse_report(
    chain: Chain,
    mean: tuple[float, float, float],
    variance: tuple[float, float, float],
    levels: Sequence[float],
    cvar_level: float,
    tail_mass: float,
    max_bins: int,
    net: _regen.LadderNet,
) -> RiskReport | None:
    """The report on the coarse grid of `_coarse`, or `None` when the ordinary grid has to do (see the module docstring) or the net stopped it."""
    target = max([*levels, cvar_level])
    chosen = choose_step(chain, mean[0], variance[0], target, max_bins)
    if chosen is None:
        return None
    step = chosen[0]
    low_bins, high_bins = _bin_costs(chain, step)
    folded = fold_free(chain, low_bins)
    if folded is None:
        return None
    if not fits_dense(folded.chain, low_bins, max_bins) or not fits_dense(chain, high_bins, max_bins):
        note(f"a quicker percentile method would need more than the {_dense.DENSE_LIMIT:,} figures it can hold in memory")
        return None
    stop = _regen.deadline(net)
    low_run, high_run = _both(
        (run_dense, (folded.chain, low_bins), dict(
            initial=folded.initial, goal_mass=folded.goal_mass, target=target, tail_mass=tail_mass, max_bins=max_bins, deadline=stop)),
        (run_dense, (chain, high_bins), dict(initial=((0, 1.0),), target=target, tail_mass=tail_mass, max_bins=max_bins, deadline=stop)),
    )  # fmt: skip
    mean_low, mean_high = _coarse_means(chain, step, low_bins, high_bins)
    cvar = _cvar(step, cvar_level, low_run, high_run, mean_low, mean_high, mean[0])
    quantiles = {x: _quantile(x, step, low_run, high_run, None) for x in levels}
    if (low_run.stopped or high_run.stopped) and not all(math.isfinite(e.high) for e in (*quantiles.values(), Estimate(*cvar))):
        return None  # the net cut it short: the ordinary grid follows, held to the same net
    runs = (low_run, high_run)
    grid = GridInfo(
        step, False, max(r.bins for r in runs), max(r.unresolved for r in runs), max(r.delta for r in runs)
    )
    return RiskReport(
        Estimate(1.0, 1.0, 1.0), Estimate(*mean), Estimate(*variance), quantiles, Estimate(*cvar), cvar_level, grid
    )


def _regen_report(
    chain: Chain,
    mean: tuple[float, float, float],
    variance: tuple[float, float, float],
    levels: Sequence[float],
    cvar_level: float,
    tail_mass: float,
    max_bins: int,
    net: _regen.LadderNet,
) -> RiskReport | None:
    """The report from one attempt at a time (`_regen`), on the coarsest step of `REGEN_PARTS` of the restart's cost that brackets every level
    within `REGEN_WIDTH` (relative), else the finest that brackets them at all; `None` when the chain does not start over or no step works.

    The ladder is not cut by a guess of the next step's time (before #535 a step was skipped when the last one took over 200 s, so a slower
    runner gave R14 a coarser p50); the only time rule is the net of the whole ladder (`_regen.ladder_net`: `REGEN_SECONDS`, or what the run's
    budget has left), said when it stops a step (#745). It is the net of every method of the figures (`evaluate`, #738): the ordinary grid that
    follows a ladder it stopped is held to it too, each of its runs expanding at most `_budget.ALLOWANCE` entries past it (`_budget.Watch`)."""
    into = _regen.regeneration_edges(chain)
    if not into:
        return None
    counts: dict[float, int] = {}
    for i in into:
        counts[chain.action[i].cost] = counts.get(chain.action[i].cost, 0) + 1
    base = max(counts, key=lambda cost: counts[cost])
    target = max([*levels, cvar_level])
    best: RiskReport | None = None
    unit = exact_unit([chain.action[i].cost for i in chain.finishing_states()])
    horizon = mean[0] + math.sqrt(variance[0] * target / (1.0 - target))
    steps = [(unit, 0)] if unit is not None and horizon / unit <= max_bins else []  # every cost a whole multiple of the unit: the exact distribution
    steps += [(base / parts, parts) for parts in REGEN_PARTS]
    for step, parts in steps:  # every step until one is narrow enough: which steps run never depends on the machine's speed (#535)
        low_bins, high_bins = _bin_costs(chain, step)
        _regen.trace(f"attempt by attempt: step {step:.4g} ({'the unit of every cost' if parts == 0 else f'the restart cost over {parts}'})")
        found = _regen.regenerative_runs(
            chain, low_bins, high_bins, target, max_bins, rounding_allowance, max_bins, deadline=_regen.deadline(net), step=step
        )
        if found in (_regen.TIMED_OUT, _regen.OUT_OF_MEMORY):  # a finer step would take longer and more still: none is tried
            note(_regen.ladder_stopped(net, coarser=best is not None, reason=budget.MEMORY if found is _regen.OUT_OF_MEMORY else budget.TIME))
            break
        if found is None:
            continue
        low_run, high_run = found
        mean_low, mean_high = _regen_means(chain, step, low_bins, high_bins)
        cvar = _cvar(step, cvar_level, low_run, high_run, mean_low, mean_high, mean[0])
        quantiles = {x: _quantile(x, step, low_run, high_run, None) for x in levels}
        grid = GridInfo(step, False, max(r.bins for r in found), max(r.unresolved for r in found), max(r.delta for r in found))
        report = RiskReport(Estimate(1.0, 1.0, 1.0), Estimate(*mean), Estimate(*variance), quantiles, Estimate(*cvar), cvar_level, grid)
        _regen.trace(f"attempt by attempt on step {step:.4g}: p50 {quantiles[levels[0]]}, p90 {quantiles[levels[-1]]}, cvar {Estimate(*cvar)}")
        if not all(math.isfinite(e.high) for e in (*quantiles.values(), Estimate(*cvar))):
            continue
        best = report
        if all((e.high - e.low) <= REGEN_WIDTH * max(e.value, 1e-300) for e in (*quantiles.values(), Estimate(*cvar))):
            break
    return best


def _regen_means(chain: Chain, step: float, low_bins: Sequence[int], high_bins: Sequence[int]) -> tuple[float, float]:
    """Mean of the lower and the upper chain, as `_coarse_means`, with the visits of the free states found by two more solves, not a dense one."""
    free = {i for i in chain.finishing_states() if low_bins[i] == 0}
    low_mean, low_error = _solve_costs(chain, [max(float(k), FREE_BINS) * step for k in low_bins])
    high_mean, high_error = _solve_costs(chain, [float(k) * step for k in high_bins])
    owed = 0.0
    if free:
        weigh = [1.0 if i in free else REGEN_EPSILON for i in range(len(chain.states))]
        plain = [REGEN_EPSILON] * len(chain.states)
        with_free, with_error = _solve_costs(chain, weigh)
        without, without_error = _solve_costs(chain, plain)
        visits = interval(with_free[0], with_error)[1] - interval(without[0], without_error)[0]  # each mean taken at the end of its certified error (#1467)
        owed = FREE_BINS * step * visits / (1.0 - REGEN_EPSILON) * (1.0 + FREE_SLACK)
    low = interval(low_mean[0], low_error)[0] - owed
    return max(low, 0.0), interval(high_mean[0], high_error)[1]


def _coarse_means(chain: Chain, step: float, low_bins: Sequence[int], high_bins: Sequence[int]) -> tuple[float, float]:
    """Mean of the lower and the upper coarse chain, as `(low end for the lower, high end for the upper)`.

    The solver wants positive costs, so a free state is charged `FREE_BINS` bins and the charge is given back from
    the expected visits of the free states (the mean is linear in the costs and the visits do not depend on them).
    """
    found = expected_visits_checked(chain)
    if found is None:  # `choose_step` asked for the same visits of the same chain a moment ago and got them: not getting them now is a defect, said with what is missing
        raise RuntimeError("the coarse grid asked for the expected visits of a chain that `choose_step` had just found them for, and the second solve gave none")
    states, visits, error = found
    free = math.fsum(v for s, v in zip(states, visits) if low_bins[s] == 0)
    low_mean, low_error = _solve_costs(chain, [max(float(k), FREE_BINS) * step for k in low_bins])
    high_mean, high_error = _solve_costs(chain, [float(k) * step for k in high_bins])
    low = interval(low_mean[0], low_error)[0] - FREE_BINS * step * free * (1.0 + FREE_SLACK + error)  # the visits are good to `error`: the charge given back is widened by it
    return max(low, 0.0), interval(high_mean[0], high_error)[1]


def _mean_and_variance(chain: Chain):
    """Solver moments for a chain without inputs, the linear systems of `_inputs` for one with. The solves on packed arrays keep the run's
    time net plus its share past it (`_regen.moments_late`) and raise `Late` past it (#1553)."""
    return _inputs.mean_and_variance(chain) if chain.has_inputs else _moments.mean_and_variance(chain, _regen.moments_late())


def _solve_costs(chain: Chain, costs: Sequence[float]) -> tuple[list[float], float]:
    return _inputs.solve_costs(chain, costs) if chain.has_inputs else _moments.solve_costs(chain, costs, _regen.moments_late())


def _affordable(chain: Chain, spread: float, work_budget: float) -> float:
    """The finest step whose DP stays within `work_budget`, by the cost model of the DP that will run."""
    finishing = chain.finishing_states()
    if not chain.has_inputs:
        edges = sum(len(chain.succ[i]) for i in finishing)
        return 2.0 * edges * spread / work_budget
    return spread * math.sqrt(2.0 * nested_work(chain, 1) / (CELLS_PER_ENTRY * work_budget))


def _run(
    chain: Chain,
    bins: Sequence[int],
    target: float | None,
    tail_mass: float,
    max_bins: int,
    horizon_bins: int | None,
    deadline: float | None = None,
) -> BudgetRun:
    if chain.has_inputs:
        return run_nested(
            chain, bins, target=target, tail_mass=tail_mass, max_bins=max_bins, horizon=horizon_bins, deadline=deadline
        )
    return run_budget(chain, bins, target=target, tail_mass=tail_mass, max_bins=max_bins, deadline=deadline)


def _held(jobs: dict) -> dict:
    return jobs


def _call(name: str):
    function, args, kwargs = parallel.context()[name]
    return function(*args, **kwargs)


def _both(low: tuple, high: tuple) -> tuple:
    """The results of the lower and the upper run, each `(function, args, kwargs)`.

    The two runs share nothing and each is a function of its own arguments, so they run side by side in a pool of two
    when `CRAFTING_WORKERS` is above 1 and workers can be forked (ticket #250); the pair is the same either way. A spawned
    worker would be sent the chain by pickle twice, which costs more than a second run saves.
    """
    if parallel.worker_count() >= 2 and parallel.can_inherit():
        try:
            with parallel.WorkerPool(_held, ({"low": low, "high": high},), workers=2) as pool:
                found = pool.map(_call, ["low", "high"], chunk=1)
            return found[0], found[1]
        except parallel.NoRoomToFork:  # no room for a worker's copy of this process (#1813): nothing was forked, the two run here
            pass
        except parallel.MemoryNetReached:
            raise  # past the run's memory net: the two runs here would take the same memory (#738)
        except Exception:  # a worker failed or was killed: run them here, as a serial run does
            pass
    return tuple(function(*args, **kwargs) for function, args, kwargs in (low, high))


def _input_runs(chain: Chain) -> dict:
    values, error = _inputs.solve_costs(chain, real_costs(chain))
    uses = _inputs.expected_uses(chain, values, error)
    return {chain.states[y]: Estimate(*u) for y, u in uses.items()}


def _unordered_report(chain: Chain, moments, cvar_level: float, levels: Sequence[float], cause: str = "") -> RiskReport:
    """The report with exact moments and the quantiles and CVaR unresolved: for inputs in a cycle with their users, or an improper policy (the `cause` the
    grid did not give), or, with no cause, a caller that left the quantile grid out (`resolve_quantiles` False, the packed route)."""
    unresolved = GridInfo(0.0, False, 0, 1.0, 0.0, cause=cause)
    first = chain.action[0].cost  # every run pays the first action at least
    quantiles = {x: Estimate(math.inf, first, math.inf) for x in levels}
    if moments is None:
        return RiskReport(Estimate(0.0, 0.0, 1.0), INFINITE, INFINITE, quantiles, INFINITE, cvar_level, unresolved)
    mean, variance = moments
    cvar = Estimate(math.inf, mean[1], math.inf)
    return RiskReport(
        Estimate(1.0, 1.0, 1.0),
        Estimate(*mean),
        Estimate(*variance),
        quantiles,
        cvar,
        cvar_level,
        unresolved,
        _input_runs(chain) if chain.has_inputs else {},
    )


def _moments_stopped_report(chain: Chain, cvar_level: float, levels: Sequence[float], known_mean) -> RiskReport:
    """The report of a proper policy whose moments the run's time net stopped (#1553, OR-13): the odds (a proper policy finishes), the mean its
    caller certified (`known_mean`, the plan's own; not computed when none is given), the variance, the quantiles and the CVaR not computed,
    and `grid.stopped` says so."""
    mean = known_mean if known_mean is not None else (math.inf, 0.0, math.inf)
    report = _unordered_report(chain, (mean, (math.inf, 0.0, math.inf)), cvar_level, levels)
    return replace(report, grid=replace(report.grid, stopped=_regen.moments_stopped(), stopped_by=budget.TIME))


def _stopped_report(
    chain: Chain, mean, variance, proper: bool, cause: str, cvar_level: float, levels: Sequence[float], net: _regen.LadderNet, reason: str
) -> RiskReport:
    """The report of figures the net stopped before the ordinary grid gave them (#738, OR-40): the exact odds and moments of a proper policy, the
    quantiles and the CVaR not computed, and `grid.stopped` says which net stopped them (OR-13)."""
    words = _regen.figures_stopped(net, reason)
    if proper:
        report = _unordered_report(chain, (mean, variance), cvar_level, levels)
    else:
        report = _unordered_report(chain, None, cvar_level, levels, cause or IMPROPER)
    return replace(report, grid=replace(report.grid, stopped=words, stopped_by=reason))


def _level(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not 0.0 < value < 1.0:
        raise ValueError(f"{name} must be a number strictly between 0 and 1, got {value!r}")
    return float(value)


def _choose_step(
    costs: Sequence[float], c_min: float, max_bins: int, horizon: float | None, affordable: float
) -> float:
    """The grid step; `affordable` is the finest step whose DP stays within the work budget."""
    unit = exact_unit(costs)
    horizon = COVERED_STEPS * c_min if horizon is None else horizon
    if unit is not None and horizon / unit <= max_bins and unit >= affordable:
        return unit
    return min(c_min, max(c_min / FINE_STEPS, horizon / max_bins, affordable))


def _cost_bins(cost: float, step: float) -> tuple[int, int]:
    ratio = cost / step
    if not math.isfinite(ratio):
        raise ValueError(
            f"resolution {step!r} is too small for the cost {cost!r}: cost / resolution must be finite"
        )
    nearest = round(ratio)
    if nearest >= 1 and abs(ratio - nearest) <= UNIT_TOLERANCE * ratio:
        return nearest, nearest
    return math.floor(ratio), math.ceil(ratio)


def _bin_costs(chain: Chain, step: float) -> tuple[list[int], list[int]]:
    low, high = [0] * len(chain.states), [0] * len(chain.states)
    for i in chain.finishing_states():
        low[i], high[i] = _cost_bins(chain.action[i].cost, step)
    return low, high


def _quantile(
    level: float, step: float, low_run: BudgetRun, high_run: BudgetRun, success_high: float | None
) -> Estimate:
    delta = low_run.delta
    if success_high is not None and level > success_high + delta:
        return INFINITE
    k_low = low_run.first_reaching(level - delta)
    low = (low_run.bins if k_low is None else k_low) * step
    if low_run is high_run and 0.0 < level - delta and level + delta < 1.0:
        if k_low is None:
            return Estimate(math.inf, low, math.inf)
        return Estimate(low, low, low)
    # an inexact grid, or a level too close to 0 or 1 for a tie-tolerant point answer
    k_high = high_run.first_reaching(level + high_run.delta) if level + high_run.delta < 1.0 else None
    if k_high is None:
        return Estimate(math.inf, low, math.inf)
    high = k_high * step
    return Estimate((low + high) / 2.0, low, high)


def _chain_means(
    chain: Chain,
    step: float,
    low_bins: Sequence[int],
    high_bins: Sequence[int],
    mean: tuple[float, float, float],
    exact: bool,
) -> tuple[float, float]:
    """Mean of the lower and the upper grid chain, as `(low end for the lower, high end for the upper)`."""
    if exact:
        return mean[1], mean[2]
    low_mean, low_error = _solve_costs(chain, [float(k) * step for k in low_bins])
    high_mean, high_error = _solve_costs(chain, [float(k) * step for k in high_bins])
    return interval(low_mean[0], low_error)[0], interval(high_mean[0], high_error)[1]


def _cvar(
    step: float,
    level: float,
    low_run: BudgetRun,
    high_run: BudgetRun,
    mean_low: float,
    mean_high: float,
    mean_value: float,
) -> tuple[float, float, float]:
    below = tail_mean(low_run, step, level, mean_low)
    if below is None:
        return math.inf, low_run.bins * step, math.inf
    low = max(below[0] - below[2], below[1])
    above = tail_mean(high_run, step, level, mean_high)
    if above is None:
        return math.inf, low, math.inf
    high = above[0] + above[2]
    centre = tail_mean(low_run, step, level, mean_value)[0] if low_run is high_run else (low + high) / 2.0
    return min(max(centre, low), high), low, high
