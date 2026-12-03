"""Quantiles of a chain that starts over: one attempt at a time (ticket #70).

A craft that is bought again when it goes wrong (`restart`, ADR-0011) returns to its first state over and over. The
cost of the whole craft is then a sum of independent attempts: each attempt runs from the start until it reaches a goal (it
ends there) or comes back to the start (it failed and a new one begins). With g(x) the chance an attempt ends in a goal after
paying x bins and f(x) the chance it comes back to the start after x bins, the total T(x) = P(the craft ends at bin x) obeys the
renewal equation

    T(x) = g(x) + sum over y >= 1 of f(y) T(x - y)        (divided by 1 - f(0) when an attempt may fail for free).

The budget DP then runs on ONE attempt, whose cost is a small part of the whole (R14: a few thousand Chaos against a mean of
5,784 and a p90 of about 11,000), and the sum over attempts is a convolution recursion, not a state space. The attempt chain is
the policy's chain with every edge into the start sent to a sink, run twice: once with the goals as the absorbing states (g)
and once with the sink (f).

Bins are as in `_evaluate`: a step D, the lower chain pays floor(cost / D) bins, the upper one ceil(cost / D), the quantiles of the
two bracket the true one. A cost below D is free on the lower chain and is folded away (`_fold`). The attempt DPs run until the
mass still in flight is below `ATTEMPT_TAIL`, and the answer is refused (None) when the attempts that are cut (the missing mass
over the chance of success) could move a quantile by more than the rounding allowance.

A net bounds the time (ticket #535, #745): one deadline for the whole ladder of steps (`ladder_net`: `_evaluate.REGEN_SECONDS`, or less when
the run's budget has less left, #825), shared by every attempt run, side by side or one after another; a run that is still going then stops at
the last bin it finished, like a run at its cap. A worker that does not come back by `ABANDON_MARGIN` past the deadline (stuck outside that
loop) is killed; its jobs are not run again here. Either way the step is refused (`TIMED_OUT`) and the caller says so.
"""

import gc
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from .. import budget, parallel
from . import _budget
from ._budget import BudgetRun, run_budget
from ._chain import Chain
from ._fold import FOLD_GAVE_UP, FOLD_LIMIT, fold_free
from ._gaveup import note

TRACE = None  # a caller that wants to see each step of a long run sets this to a function of one line of text (never set by the library)


def trace(text: str) -> None:
    if TRACE is not None:
        TRACE(text)


ATTEMPT_TAIL = 1e-13  # the mass of an attempt that may stay in flight when its DP stops (below it the float sums of the lost mass no longer settle)
MAX_MISSING = 1e-10  # the cut attempts' mass over the chance of success must not exceed this
ABANDON_MARGIN = 60.0  # seconds past its runs' time a worker has to stop by itself before it is killed
TIMED_OUT = "timed out"  # what `regenerative_runs` returns for a step its time net stopped
OUT_OF_MEMORY = "out of memory"  # ... and for a step the run's memory net stopped (#738)


def time_net_words(seconds: float, coarser: bool) -> str:
    """What the player is told when the time net stops a step (OR-13): whether the figures shown still come from this method. A slower method that
    follows is held to the same net (#738): past it, each of its runs may expand only `_budget.ALLOWANCE` entries more (`figures_words`)."""
    limit = f"{seconds / 60:.0f} minutes" if seconds >= 120 else f"{seconds:.0f} seconds"
    if coarser:
        return f"a finer pass of the quicker method for the cost figures ran past its time limit of {limit} and was stopped; the figures shown come from the coarser pass before it, and their ranges still hold"
    return f"the quicker method for the cost figures ran past its time limit of {limit} and was stopped, so it worked out none of them; the slower method follows"


def figures_words(reason: str, seconds: float, memory_mb: float | None, by_run: bool) -> str:
    """What the player is told when the net stopped the last method of the cost figures short of a figure (#738, OR-13): the figures it had not
    reached are not computed. `reason` is `budget.TIME` or `budget.MEMORY` (`_budget.Watch`)."""
    tail = "; a figure it had not reached is marked as not computed"
    if reason == budget.MEMORY:
        return f"the work on the cost figures reached the memory limit of {memory_mb or 0:,.0f} MB and was stopped" + tail
    reach = f"{_budget.ALLOWANCE:,} steps of the calculation"
    if by_run:
        return f"the run's time limit was reached before the cost figures were worked out, and the work on them was stopped {reach} past it" + tail
    limit = f"{seconds / 60:.0f} minutes" if seconds >= 120 else f"{seconds:.0f} seconds"
    return f"the work on the cost figures ran past its time limit of {limit} and was stopped {reach} past it" + tail


@dataclass(frozen=True)
class LadderNet:
    """The time net of the whole ladder of steps (#745): its deadline on `time.monotonic`, its length, and whether the run's clock set it."""

    deadline: float
    seconds: float
    by_run: bool
    memory_mb: float | None = None  # the run's memory net (`Budget.memory_mb`), watched by every run of the figures and by their pools

def ladder_net(seconds: float) -> LadderNet:
    """The net of the cost figures from now: `seconds`, or less when the run's clock (`crafting_system.budget`) has less time left (#745, #825).

    One net for every method of the figures (`_evaluate.evaluate`: the free-action count, the coarse grid, every step and every attempt run of the
    ladder, the ordinary grid), run side by side or one after another: before #745 each attempt run had `seconds` from its own start, so a ladder of
    five steps of four runs one after another could take twenty nets (about 10 hours at 30 minutes); before #738 the methods after the ladder had no
    net at all, so a run whose net was spent by its plan went on into the ordinary grid and was killed for memory (R17)."""
    clock = budget.active()
    memory = None if clock is None else clock.budget.memory_mb
    if clock is not None and clock.budget.seconds is None and clock.budget.states is not None:
        return LadderNet(math.inf, math.inf, False, memory)  # a run counted in states (`Budget.in_states`): no clock decides its figures
    left = None if clock is None else clock.left()
    if left is not None and left < seconds:
        return LadderNet(time.monotonic() + left, left, True, memory)
    return LadderNet(time.monotonic() + seconds, seconds, False, memory)


def moments_late() -> Callable[[], bool] | None:
    """Whether the cost figures' linear solves (the moments, the grid chains' means) are past their limit, or None when the run has no time net:
    the run's net plus `budget.AFTER_NET` of it (#1553, OR-40). Asked by the solver between two of its steps (`solve_graph`'s `late`), so they
    end at most one step past it. Before #1553 they had no limit: on R17's plan of 94,524 classes they took 850 s past a 1 h net (four solves
    of about 210 s each, two for the mean and the variance and two for the grid chains), for figures of no finite value."""
    clock = budget.active()
    if clock is None or clock.budget.seconds is None:  # (a run counted in states has no time net: nothing here reads the clock)
        return None
    limit = clock.budget.seconds * (1.0 + budget.AFTER_NET)
    return lambda: clock.elapsed() >= limit


def moments_stopped() -> str:
    """Say that the run's time limit stopped the cost figures' moments or grid chains (#1553, OR-13) and record it on the run's clock."""
    clock = budget.active()
    kept = "the cost figures were not worked out; the plan and its mean are kept"
    if clock is not None:
        clock.bind(budget.Binding(clock.stage, budget.TIME, clock.budget.seconds or 0.0, clock.elapsed(), kept))
    share = f"{budget.AFTER_NET:.0%}"
    return (
        f"the run's time limit was reached, and the work on the cost figures was stopped {share} of that limit past it, before it had worked out "
        "the figures: the plan's mean is its own, and a figure it had not reached is marked as not computed"
    )


def deadline(net: LadderNet) -> float | None:
    """The net's deadline as the DPs take it (`time.monotonic`), or None when it has none."""
    return net.deadline if math.isfinite(net.deadline) else None


def run_spent_words(coarser: bool) -> str:
    """What the player is told when the run's own time limit stopped the cost figures (OR-13, OR-33): the plan before them took the time."""
    if coarser:
        return "the run's time limit was reached during a finer pass of the quicker method for the cost figures; the figures shown come from the coarser pass before it, and their ranges still hold"
    return "the run's time limit was reached before the quicker method for the cost figures could work any of them out; the slower method follows"


def figures_stopped(net: LadderNet, reason: str) -> str:
    """Say that the net stopped the cost figures short of a figure, which is not computed (#738, OR-13), and record it on the run's clock when the
    run's own net bound (its time, or its memory: the figures watch the run's memory net)."""
    clock = budget.active()
    kept = "the cost figures it had not reached are not computed"
    if clock is not None and reason == budget.MEMORY and net.memory_mb is not None:
        clock.bind(budget.Binding(clock.stage, budget.MEMORY, net.memory_mb, clock.memory(fresh=True) or net.memory_mb, kept))
    elif clock is not None and reason == budget.TIME and net.by_run:
        clock.bind(budget.Binding(clock.stage, budget.TIME, clock.budget.seconds or 0.0, clock.elapsed(), kept))
    return figures_words(reason, net.seconds, net.memory_mb, net.by_run)


def ladder_stopped(net: LadderNet, coarser: bool, reason: str = budget.TIME) -> str:
    """Say that the net stopped the ladder (OR-13), and record it on the run's clock when the run's net was the one that bound (#378).

    `reason` `budget.MEMORY`: the run's memory net stopped it (#738), said with its figure and recorded as the run's binding."""
    clock = budget.active()
    if reason == budget.MEMORY:
        kept = "the figures of the coarser step already worked out are kept" if coarser else "the slower method works them out instead, held to the same limit"
        if clock is not None and net.memory_mb is not None:
            clock.bind(budget.Binding(clock.stage, budget.MEMORY, net.memory_mb, clock.memory(fresh=True) or net.memory_mb, kept))
        return f"the quicker method for the cost figures reached the memory limit of {net.memory_mb or 0:,.0f} MB and was stopped; {kept}"
    if net.by_run and clock is not None:
        kept = "the figures of the coarser step already worked out are kept" if coarser else "the slower method works them out instead"
        clock.bind(budget.Binding(clock.stage, budget.TIME, clock.budget.seconds or 0.0, clock.elapsed(), kept))
        return run_spent_words(coarser)
    return time_net_words(net.seconds, coarser=coarser)


class TimedOut(Exception):
    """The workers of `run_jobs` did not come back by their time limit and were killed."""


def regeneration_edges(chain: Chain) -> list[int]:
    """The states that can finish and move to the start (state 0) with some chance: where an attempt may end by coming back."""
    return [i for i in chain.finishing_states() if any(j == 0 for j, _ in chain.succ[i])]


def _reaches(succ: tuple[tuple[tuple[int, float], ...], ...], targets: list[int]) -> list[bool]:
    """Which states have a path to one of `targets` (reverse breadth first search)."""
    reverse: list[list[int]] = [[] for _ in succ]
    for i, edges in enumerate(succ):
        for j, _ in edges:
            reverse[j].append(i)
    reached = [False] * len(succ)
    queue = deque(targets)
    for t in targets:
        reached[t] = True
    while queue:
        j = queue.popleft()
        for i in reverse[j]:
            if not reached[i]:
                reached[i] = True
                queue.append(i)
    return reached


def attempt_chain(chain: Chain, *, success: bool) -> Chain:
    """One attempt of `chain`: edges into the start go to a new sink state; its goal states are the chain's (`success`) or the sink alone.

    In the other variant the goals and the states that cannot reach the absorbing state are plain stuck states (their mass is lost).
    """
    n = len(chain.states)
    succ = tuple(tuple((n if j == 0 else j, p) for j, p in edges) for edges in chain.succ) + ((),)
    if success:
        goal = (*chain.goal, False)
        targets = [i for i, flag in enumerate(goal) if flag]
    else:
        goal = (*([False] * n), True)
        targets = [n]
    can_finish = tuple(_reaches(succ, targets))
    # a goal state of the other variant is a state that absorbs nothing here: it keeps no action and cannot finish
    action = (*chain.action, None)
    if not success:
        action = tuple(None if chain.goal[i] else a for i, a in enumerate(chain.action)) + (None,)
        can_finish = tuple(flag and not (i < n and chain.goal[i]) for i, flag in enumerate(can_finish))
    return Chain(
        (*chain.states, None), goal, action, succ, can_finish, (*chain.inputs, ()), chain.packed_moments,
    )  # fmt: skip


def attempt_pmf(
    chain: Chain, bins: list[int], *, success: bool, max_bins: int, deadline: float | None = None
) -> tuple[np.ndarray, float, bool] | None:
    """`(pmf over bins, mass that is neither in it nor lost, the net that stopped it or "")` of one attempt ending in a goal (`success`) or back at the start, or None.

    None when a free component is too large to fold (`_fold`). `deadline` (on `time.monotonic`, which a forked worker shares) is the ladder's net (`ladder_net`).
    """
    attempt = attempt_chain(chain, success=success)
    extended = [*bins, 0]
    if not attempt.can_finish[0]:
        return np.zeros(1), 0.0, ""
    folded = fold_free(attempt, extended)
    if folded is None:
        return None
    run = run_budget(
        folded.chain, extended, target=None, tail_mass=ATTEMPT_TAIL, max_bins=max_bins, initial=folded.initial, goal_mass=folded.goal_mass,
        deadline=deadline,
    )
    cdf = np.asarray(run.cdf)
    stopped = run.stopped if run.unresolved > ATTEMPT_TAIL else ""  # the net that stopped it (`_budget.Watch`), or ""
    trace(f"attempt run ({'goal' if success else 'back to the start'}): {len(cdf):,} bins, in flight at the end {run.unresolved:.3g}" + (f" (stopped by the {stopped} net)" if stopped else ""))
    return np.diff(cdf, prepend=0.0), run.unresolved, stopped


def renewal_cdf(g: np.ndarray, f: np.ndarray, target: float, max_bins: int, allowance) -> list[float]:
    """The cumulative distribution of the total, bin by bin, until it reaches `target` plus the rounding allowance or `max_bins`."""
    gl, fl = len(g), len(f)
    f_reversed = f[::-1].copy()
    stay = 1.0 - float(f[0])
    total = np.zeros(max_bins + 1)
    cdf: list[float] = []
    running = 0.0
    for x in range(max_bins + 1):
        m = min(x, fl - 1)
        value = float(g[x]) if x < gl else 0.0
        if m >= 1:
            value += float(np.dot(f_reversed[fl - 1 - m : fl - 1], total[x - m : x]))
        total[x] = value / stay
        running += total[x]
        cdf.append(running)
        if running >= target + allowance(x):
            break
    return cdf


def regenerative_runs(
    chain: Chain, low_bins: list[int], high_bins: list[int], target: float, max_bins: int, allowance, attempt_bins: int,
    *, deadline: float | None = None, step: float = 0.0,
) -> tuple[BudgetRun, BudgetRun] | str | None:
    """The lower and the upper chain's `BudgetRun` of the whole craft, from its attempts; None when they cannot be made, `TIMED_OUT` when the net stopped them.

    `deadline` is the ladder's net, shared by every attempt run (`step` only names the grid in the trace).

    Each run's `cdf` is the cumulative distribution of the total in bins up to `target` (or `max_bins`). `unresolved` is the mass beyond.
    """
    distinct = [low_bins] if low_bins == high_bins else [low_bins, high_bins]
    options = {"max_bins": attempt_bins, "deadline": deadline}
    jobs = [(attempt_pmf, (chain, bins), {"success": success, **options}) for bins in distinct for success in (True, False)]
    try:
        found = run_jobs(jobs, deadline=deadline)  # the attempt runs share nothing: side by side when workers can be forked
    except TimedOut as stopped:
        trace(f"attempt by attempt on step {step:.4g}: {stopped}")
        return TIMED_OUT
    except parallel.MemoryNetReached as stopped:  # the pool's parent saw the workers pass the run's memory net and stopped them (#738)
        trace(f"attempt by attempt on step {step:.4g}: {stopped}")
        return OUT_OF_MEMORY
    reasons = {each[2] for each in found if each is not None and each[2]}
    if reasons:  # before the folds that gave up: a finer step past the net would only be stopped too (#738, R17)
        trace(f"attempt by attempt on step {step:.4g}: a run was stopped by the {', '.join(sorted(reasons))} net")
        return OUT_OF_MEMORY if budget.MEMORY in reasons else TIMED_OUT
    if any(each is None for each in found):
        note(FOLD_GAVE_UP.format(FOLD_LIMIT))  # an attempt cut short by `fold_free`; said here as well, since a forked worker's note is not seen
        return None
    runs: list[BudgetRun] = []
    for k in range(len(distinct)):
        (g, _, _), (f, _, _) = found[2 * k], found[2 * k + 1]
        chance = float(g.sum())
        missing = max(0.0, 1.0 - chance - float(f.sum()))
        if chance <= 0.0 or float(f[0]) >= 1.0:
            return None
        if missing / chance > MAX_MISSING:
            note(f"the attempts cut short hold {missing / chance:.1e} of the chance of success, more than the {MAX_MISSING:.0e} the quicker method allows")
            return None
        cdf = renewal_cdf(g, f, target, max_bins, allowance)
        runs.append(BudgetRun(cdf, max(0.0, 1.0 - cdf[-1])))
    return runs[0], runs[-1]


def _held(jobs: dict) -> dict:
    return jobs


def _call(name: str):
    function, args, kwargs = parallel.context()[name]
    return function(*args, **kwargs)


def run_jobs(jobs: list[tuple], *, deadline: float | None = None) -> list:
    """The results of `(function, args, kwargs)` jobs, in order: side by side in a pool when `CRAFTING_WORKERS` allows and workers can be forked.

    A job is a function of its arguments alone, so the list is the same either way (as `_evaluate._both`); a worker that fails sends the jobs
    back to a serial run here. With `deadline` (the ladder's net, on `time.monotonic`), the pool waits until it, plus `ABANDON_MARGIN`; workers
    not back by then are killed and `TimedOut` is raised (the jobs are not run again: they would take as long here). Run here, each job stops
    at the same deadline (one net for the ladder, #745).
    """
    if len(jobs) > 1 and parallel.worker_count() >= 2 and parallel.can_inherit():
        names = [str(i) for i in range(len(jobs))]
        gc.collect()
        gc.freeze()  # the forked workers must not touch the parent's objects (a collection writes to every one of them: a plan holds gigabytes)
        try:
            workers = min(len(jobs), parallel.worker_count())
            timeout = None if deadline is None else max(deadline - time.monotonic(), 0.0) + ABANDON_MARGIN
            with parallel.WorkerPool(_held, (dict(zip(names, jobs)),), workers=workers) as pool:
                return pool.map(_call, names, chunk=1, timeout=timeout)
        except TimeoutError as late:
            raise TimedOut(f"a worker was not back {ABANDON_MARGIN:.0f} s after its time net and was stopped: {late}") from late
        except parallel.NoRoomToFork:  # no room for a worker's copy of this process (#1813): nothing was forked, the jobs run here
            pass
        except parallel.MemoryNetReached:
            raise  # past the run's memory net: running the jobs here would take the same memory (#738)
        except Exception:  # a worker failed or was killed: run them here
            pass
        finally:
            gc.unfreeze()
    return [function(*args, **kwargs) for function, args, kwargs in jobs]
