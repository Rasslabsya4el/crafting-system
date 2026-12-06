"""The envelope search: the branch-and-bound of OR-12 on a lower bound that needs no walk, two-sided since #826 (ticket #377, ADR-0063 point 4).

The full walk expands every state a route can reach (R14: 816,153) and every action of each. The envelope search expands only the states, and
of those only the actions, that the bound cannot rule out, and stops when the root's best action is proved. It is generic: a `Problem` gives
the start, the goal test, a lower bound of a state's value, the offers of a state with a lower bound of each, and the kernel of an offer; the
crafting problem (`_envelope_plan`) fills these from the `Abstraction` and the walk-free bound of #497, and the tests fill them from random graphs.

**The two bounds.** `lb(s) <= V*(s)` for every state and `la(s, a) <= Q*(s, a)` for every offer `a` of `s`, where `V*` is the optimal expected
cost to a goal with restarts (a fixed point of the Bellman operator: restarts make cycles) and `Q*(s, a) = c(a) + sum p(s'|s, a) V*(s')`.
Both come from the optimistic model of #497: a concrete action is no cheaper than the best abstract action of its offer at its key.

**The lower graph.** Every state known is a node. A node whose actions have not been looked at (a *tip*) has one fake action, cost `lb`, to the
goal. An *expanded* node has the actions *realized* so far (their exact kernels) and, if some are not realized yet, one fake action to the goal
whose cost is the least `la` among them. This is a stochastic shortest path problem (SSP) whose value `L` satisfies `L(s) <= V*(s)`: it is
`V*` of a game in which the fake actions are shortcuts that cost no more than the truth. It is solved by policy iteration with a certified
residual (`solver._packed_solve.solve_graph`), cycles and restarts included. Each round replaces fake actions by real ones, so `L` rises (the
bound is consistent: it solves the model's own Bellman equation, and a concrete action is no cheaper than the model's) and never passes `V*`.

**The cut.** An offer is realized at a state only when it is the greedy action of the lower graph (least `Q_L`, that is, the least lower cost)
and no realized action beats it, or while its lower bound `la` is below the best realized `Q_L`. An offer whose `la` exceeds `V*(s)` is therefore
never realized: the optimal action has `Q_L <= Q* = V*(s)`, so it is cheaper than that offer at every round. This is the cut of ADR-0063 point 4
("an action is not expanded when its cost with lower bounds exceeds the best action's cost with upper bounds"), made with the upper bound
`U >= V*` replaced by the stronger `V*` it stands for; the upper bound of an executable policy (the completed route of the guide, or the
restart at every tip) does not move the cut. It is what a stop returns (below). A state is expanded only when the greedy policy of the lower graph
reaches it, or when the first plan does (below: the least-`la` offer of a state has `la <= V*` there, so the cut's statement holds for it too; an
offer the first plan takes for another reason, a given route's or the problem's `first_choice`, may have `la > V*`: building it costs work, never
the proof, since a realized action is a real one and the offers not realized keep their fake action).
Nothing is cut by a number: no tolerance, no lumping by chance. The stop at a proved gap (below) cuts nothing either: it ends the proof early.

**Why the mean is exact.** Each round takes the greedy policy `pi` of the lower graph. If it reaches no fake action, every state it reaches is
expanded and the action it takes there is realized: `pi` is a policy of the real graph. The lower graph restricted to its reach is then exactly the
evaluation equation of `pi`, so `L(root) = V^pi(root)`, the value of an executable policy, and `L(root) <= V*(root) <= V^pi(root)`: `pi` is optimal
and its mean is pinned by `LB = UB`, with no state of the optimal policy unexpanded. (The reach of `pi` is the whole of what the answer needs; the
rest of the expanded graph is waste of earlier rounds, not a part of the proof.) Until then `L(root)` is the lower bound `LB` of the certificate
`[LB, U]` (ticket #499; the seam is `SearchResult.lower` and `SearchResult.upper`).

**A guard for the bound.** A consistent bound solves the model's own equation: the bound of a state is at most the least bound of the actions offered there,
and `L(root)` only rises round after round. A bound that breaks either is not a lower bound of anything a cut may rest on, and a lower graph built on it can
be unsolvable (an improper policy, ticket #539), so the search checks both as it goes and refuses at the first sign (`BoundError`, with `guard=True`):

* when a state is expanded, its bound must not be above the least `la` of its offers by more than `CONSISTENCY_LIMIT` (the certified error that the bound's
  own solve may leave in its values, at most 1e-6; a bound a search with a gap took with a larger certified error, `Problem.bound_error`, is allowed
  `2e / (1 - e)` on top (`slack_of`), since a bound lowered by `e` can stand above its offers by `(1 + e) / (1 - e)`, #867; no limit for `e >= 1`, whose
  values are 0, #830), nor by more than that share of the root's bound in absolute terms (a value near 0 carries rounding, not a
  relative error);
* after each round, `L(root)` must not have fallen by more than `FALL_LIMIT` (the solver's own rounding is far below it; two rounds certified to `e1` and `e2` with one of
  them above 1e-6 may differ by `e1 + e2` more, and a bound taken with an error above 1e-6 may fall by its slack `2e / (1 - e)`, #867, #830); `SearchStats.largest_fall` is the
  largest relative fall that a round caused.

A bound that passes both has shown no fault on the states the search has expanded. The tips it has not expanded are checked only when the solve of a lower graph
fails (`ConvergenceError`): a bound raised at the tips (50 times at every third key, on R13) can make the graph unsolvable before any of them is expanded, so the
search then asks the problem for the offers' bounds at every tip (no kernel is built) and applies the same check. A `ConvergenceError` that no state shows to be
the bound's doing is left as it is (a free action, or a cost ratio of 1e14 between the cheapest action and the values, cannot be certified even on a perfect
bound; an improper policy of a stiff evaluation is a limit of the solver).

**What a round costs, and the warm start (ticket #568).** The rounds are about the depth of the optimal policy (R04: 48), and each solves the whole lower graph.
A round's graph differs from the last round's in the frontier only, so three things are carried over or shared instead of done again:

* the kernels live in flat arrays (`Kernels`), every edge once, and a round's graph is a view of them: no second copy of the edges, no chances worked out again;
* the solver sums each kernel once, however many states share it (`Work.shared_sums`, the products of `evaluate_policy`), with the chance of a node in its own
  kernel (`_self_mass`, found when the kernel is realized) taken off the shared sum;
* the solve starts from the last round's policy and values (`_warm`): a node keeps the action of the same tag, a new node is a tip and starts on its fake action.
  The start is a guess and costs the answer nothing: `solver._packed_solve.warm_policy` proves it proper (every state reaches the goal with positive chance, which for a
  finite chain is properness) or replaces it at the states that cannot finish by the cheapest path's action, and the policy iteration ends at the same fixed point
  from any proper start. `SearchStats.solve_info` sums the solver's counts and seconds over the rounds (`warm_kept`, `warm_repaired`, matvecs, seconds of each stage), and keeps
  a record a solve met (`linear_limit`) as its count and worst figures (`add_solve_info`, #1468).

**Convergence.** Each round expands at least one tip or realizes at least one offer (a greedy fake action at an expanded node always realizes the
first offer it stands for, even on a tie), and both are finite: the search ends, in at most as many rounds as the graph has (state, offer) pairs.
In practice a round expands the whole frontier of the greedy policy, so the rounds are about the depth of the optimal policy. Within a round the
bounds are fixed points computed to the solver's certified relative error (`L` is taken `(1 - error)` lower; the offers' `la` are taken `SLACK`
lower), so a cut never rests on a rounding: a bound moves only up (`L`) and every comparison that decides a cut is against a value that was
lowered by what the solver cannot certify.

**The upper side (ticket #826).** `U` is the value of a policy that can be executed: the best policy of the *upper graph*, which holds the realized
actions plus, at every state but the start, the restart (buy the start item again) when the start item is bought. A tip then restarts (its cost is
the start price plus the start value, a fixed point of the same graph). A start that is given has no restart: a tip has no executable action, and
`U` is infinite until some policy of the realized actions closes (reaches no tip). A given Normal start with no mod has the wipe of the same item
as its restart (one Orb of Scouring, #1691), legal only where the Scouring gives the start back (`Problem.restarts_at`): a tip restarts there,
and is a dead end elsewhere. Every action of the upper graph is a real action with its exact
kernel, so its best policy is a policy of the real game and `U`, solved with a certified residual and taken `(1 + error)` higher, is at least that
policy's exact mean, which is at least `V*(root)`. The upper graph only gains actions, so `U` only falls.

**The first plan.** Before the first round the search realizes one action along a chain from the start (`_seed`): at each state the offer with the
least `la` (the action the bound thinks best; an offer the game refuses passes to the next), or the offers a given route names (`incumbent`, the
"completed route" of `cli/_route.py`, #536). That chain with the restart at whatever it leaves is the first executable plan, and its `U` the first
upper figure (`SearchStats.first_upper`): on R04 it is the optimum itself, on R14 0.0004% above it (research note 2026-11-13-planning-speed,
section 3). From then on a caller can read the best plan so far and its proved gap at any time (`Search.standing`, `Search.plan_now`, `watch`).

*A blind bound (#948).* The least `la` is the action the bound thinks best only where the bound saw the state's future. Where it did not (a bound
whose build a net stopped: a key it never expanded, an offer it holds only by its floor), `la` is about the offer's own price, so the cheapest
offer wins: a reroll that almost never lands, taken at every state, a first plan of 10^9 to 10^13 Chaos against an optimum of thousands (the large
generated targets of #867: on every one of them the bound's build had been stopped; on every target whose build finished, the first plan was within
a few percent of the bound). A problem can then give its own order (`Problem.first_choice`): the crafting problem ranks the offers by the model
solved on what its build finished, every tip and floor a dead end (`_envelope_plan`). Where that order takes no offer, the state is left to the
restart; with no restart, the least `la` follows. The plan is still solved exactly, so this changes which plan is in hand, never a figure's proof.

*A chain that reaches no goal (#1142).* Either order can close on itself: every state the chain meets takes an offer that leads back among them,
and none of them is a goal. The restart then helps nothing (it leads back to the start), no policy of what was realized reaches the goal, and the
plan in hand costs infinity; on a bound built that far from the goal the rounds do not close either, and the search met its net with no plan at
all (the heavy benchmark's records of R04, R14, R20 and R24: chains of 352 to 750,477 states, no goal, 450 s, no plan; OR-33 asks for a plan). A
problem that can say how far a state is from the goal (`Problem.distance`; the crafting problem: how many parts of the goal the item lacks) then
has the search walk toward it (`_reach`): the known state nearest the goal first, every offer it has left realized, until a realized offer meets
a goal and the upper graph's plan has a certified cost (a goal met with a chance the solver cannot carry, a plan of 10^12 steps, does not end the
walk). Where the build was stopped and gave no order at all (`Problem.reach_first`), the walk replaces the least-`la` chain, which on R20 and R24
was the cheapest offer at hundreds of thousands of states. Only with a restart: with a given start, a path to the goal is no executable plan.
The walk realizes real actions: it changes which plan is in hand and how much is built, never a figure's proof.

**The stop at a proved gap (OR-32).** With `gap = eps > 0`, once `gap_after` seconds have passed, the search ends at the first round where
`U <= (1 + eps) L(root)`: the answer is the upper graph's best policy, `exact` is False and `within` is `eps`. The stop is sound because of two
facts and nothing else. (1) *The lower side is admissible*: `L(root) <= V*(root)` ("The lower graph", above), and the figure compared is
`L(root)` less its certified error. (2) *The upper side is an executable policy evaluated exactly*: the plan returned is the policy whose value
`U` is (the same graph, solved in the same round), every action in it is real, and `U` is taken with its certified error added. Then
`mean(plan) <= U <= (1 + eps) L(root) <= (1 + eps) V*(root)`: the plan costs at most `eps` more than the cheapest plan of the offers. A `U` that
is an estimate, a heuristic's value or the value of a policy that reaches a state with no executable action would break (2); a bound that is not
a lower bound would break (1), and the guard above refuses the ones it can see. A round whose upper solve cannot be certified (`ConvergenceError`:
the free-action and stiff cases of #769) does not stop: the stop waits for a certified `U` (`SearchStats.upper_refused` counts the rounds it
waited). *The solver's error under a gap* (#867): every figure the stop compares carries its certified error (`L (1 - e)`, `U (1 + e)`), so the
inequality above is proved whatever `e` is, and a search with a gap refuses a solve only above `GAP_SHARE` of the gap (`figure_error`: 1e-3 at 1%)
instead of the 1e-6 an exact answer needs. A plan worth 10^9 steps or more (the first plan of a hard target: 10^8 Chaos against steps of 0.008)
cannot be certified closer than about 1e-6 in float64, whatever the solver does: each value is stored to `eps V` and the plan takes `V / g` steps.
The exact search (`gap = 0`) is unchanged; a search with a gap whose last tip closes on an error above 1e-6 ends at the gap, not as exact.
Before `gap_after` only the exact stop ends the search (the planner passes what is left of the plan's aim, OR-39 as decided on #925, so a craft
whose proof closes inside the aim is proved the cheapest; `_plan.search_gap`); `gap = 0`, or
`gap_after` None, is the exact search and nothing else. The gap closes monotonically (`U` only falls, `L` only rises), so the search is anytime.

**The stop-and-say-so net.** A time, memory or state net (`Net`) ends the search between rounds, and the time and memory nets also inside a
round and inside the first plan's chain (the state net waits for the first round, so the first plan's reach can pass it, except in a run counted
in states, where it is the only net and is asked at every state of the chain and of a round, #1101, and inside the making of each kernel, #1105:
`Search._counted_kernel`, so such a search never knows more states than its net); the answer is then the
best executable policy and `exact` is False, with `stopped` saying which net. When the plan in hand at the stop cannot be solved to a certified cost
(#769), the answer is the last plan that could, from the first plan or an earlier round (`SearchResult.held`): OR-33 asks for a plan, not a refusal.
The pricing of the plan in hand keeps the time net too (#1516, OR-40): the solve of the upper graph is given the instant the net ends (the first
plan's at its chain's limit, `Net.first`) and stops there with `Late`, read as a solve that cannot be certified; the pricing of the answer after a
stop may take `LAST_PRICING` of the net past it, and a graph whose pricing was late is not priced again until the search has realized more. Without
it a plan whose chain reaches the goal only at its far end cost one sweep of the graph per state of the chain (`solver._packed_solve.proper_states`):
800 s a round on R17's 210,847 states, past a 1 h net by 25 min (until #1527, which starts those sweeps from one shortest-path pass). A given start whose plan has not closed has no answer
(`NoPolicy`). A round whose *lower* solve cannot be certified (a plan of 10^9 steps or more, #867, #948) ends a search that holds such a plan the
same way, as a stop: the plan in hand, and the lower figure of the last round the solver certified (or the start's bound), which is a lower bound
because `L` only rises. A search that holds no plan (no net: it keeps none) refuses as before, and so does every search on a refusal with no
certified figure at all (an infinite error: a singular policy system, values that are not finite, a merge that did not settle), which is a fault and
not the limit of the arithmetic.
The memory net keeps room for what follows a stop (#2243): the pricing of the plan in hand over the graph the search walked to, and the merge
of the answer, take memory of their own (a stop at 12,289 MB of a 12,288 MB net went on to 15,135 MB in them). So the net is reached when what
the process holds and the room those stages take on the graph as it stands (`Search._after_mb`) reach it, and the stop line says which; and the
stop's pricing is asked before it is built (`Search._roomless`): when it would pass the net and an earlier plan was priced, that plan is the
answer (`SearchResult.held`), as after a pricing the solver could not certify.
"""

import bisect
import heapq
import itertools
import math
import numbers
import time
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

import numpy as np

from crafting_system import budget, parallel
from ._ahead import Ahead, Round
from crafting_system.solver import ConvergenceError, Late, PackedGraph, policy_reach
from crafting_system.solver._packed import BIG_TOTAL
from crafting_system.solver._packed_solve import ACCEPT_BOUND, solve_graph

FLOOR = 1e-200  # a fake action of bound 0 is carried at this cost: the certificate divides by the cheapest cost of a state (a rise of 1e-200 moves no cut)
FAKE = -1  # the tag of a fake action (a tip's bound, or the least bound of the offers not realized yet)
NO_ACTION = -2  # the tag of "no action" in the policy handed to the next round
WARM_START = True  # each round's solve starts from the last round's policy and values (False: from the cheapest path, as the first round does; for measuring)
SLACK = 1e-9  # the lower bound of an offer is taken this much lower in relative terms (rounding of the model's sums; only ever costs a tie)
GAP_SHARE = 0.1  # the share of the gap of a run that the solver's certified error may take in each figure the stop compares (`figure_error`, #867): both figures carry their error, so this bounds how early the stop comes, never what it proves
FALL_LIMIT = 1e-6  # a relative fall of `L(root)` above this is no rounding: the bound is not consistent (`SearchStats.largest_fall`)
CONSISTENCY_LIMIT = 1e-5  # a state's bound above the least `la` of its offers by more than this share is no rounding of the bound's solve (certified to 1e-6; a larger certified error is added, `Search._consistent`)
PRIME_AHEAD = 32  # the offers of a state that the problem is asked to prime at once (`Problem.prime`) ...
PRIME_FROM = 16  # ... when at least this many are still to be built: a pool of processes costs more than a route of a dozen offers (R14: twice its time) saves
LAST_PRICING = budget.AFTER_NET  # the share of its time net the pricing of the answer may take past the net, once a net stopped the search (`Search._deadline`, OR-40, #1516): a share of the net, so the same on any machine (OR-39)
POLL_SECONDS = 0.5  # how often a round that expands many states, or the first plan's chain, asks the net inside it
# how often a round's walk of its tips says where it is (#1076: R12's round 4 walked 20,858 tips for 6 minutes, grew the process from 0.7 to
# 12.6 GB and was stopped by the memory net with no line said): the pace of the log, never a limit
SAY_SECONDS = 60.0
# What the stages after a stop take above what the process holds, per state and per action of the graph the search holds (#2243): the pricing
# of the plan in hand (its upper graph built, `_graph`, and solved, `solve_graph`: some fifty arrays of a state's or an action's length at its
# peak), then the merge of the answer over the same graph (`solver.packed_of_core`, a tenth of it). Asked with the memory net
# (`Search._after_mb`), so a walk stops while the stages after it still fit under the net, and not before them only. Measured on a walk stopped
# at its net (the probe of #2243, `.claude/scratch/t2243/logs`): the pricing took 247 MB on 669,816 states and 1,176,858 actions, 515 MB on
# 1,293,790 and 1,804,138 (the merge 17 and 45 MB more); a stop on 4,868,873 states and about 8.9 million actions (the actions realized at its
# last round and one a tip walked since, not logged) took 2,832 MB (15,135 MB against a net of 12,288). These figures give about 463, 833 and
# 3,417 MB (the actions counted as the realized ones and one a state): 1.9 and 1.6 times the measure on the probes' graphs, 1.2 times on the
# largest, so the room is loose on a small graph and close on a large one. A stop the figure misjudges is still asked again before its pricing (`Search._roomless`).
AFTER_STATE_BYTES = 480
AFTER_ACTION_BYTES = 140
# the walk keeps this share more free than the pricing asks for at the stop (`Search._roomless`): what the process grows between two questions of
# the net, so that a walk the memory net stopped is not then refused its own pricing
AFTER_SLACK = 0.1
# the share by which the figure above was over what the stages took on the largest graph measured (1.2; more on smaller ones, `AFTER_*`): the
# stop's pricing gives way (`Search._roomless`) only when what they would take at that share passes the net, not at the figure itself, so a walk
# the memory net stopped late on the figure (its readings are paced, `parallel.held_mb`, and a round's workers grow between them) is still
# priced. Measured: a walk on 2,866,759 states stopped at 10,626 MB, 285 MB past where the figure (1,947 MB with its slack) stops it; refused
# its pricing at the figure itself, its answer was the plan priced before, 471.99 c, where its own was 278.21 c; priced, its pricing and
# merge took 936 MB (the figure says 1,770). On a graph where the figure is only 1.2 times the need, the pricing allowed at the share can end
# at the net plus the merge's tens of MB
AFTER_SPARE = 1.2
# Whether every kernel the search shares by its key is built again and compared (`Search._kernel`). Off in a run: equal keys give equal kernels at
# any two states by construction (`Abstraction.kernel_key`, its three steps, #886), so no check is owed; the tests turn it on over small
# worlds (`tests/test_planner_blocking_crafts.py`: an Exalted Orb with bench crafts; R12 with its essences and Harvest reforges), where it compares
# every shared kernel instead of a sample (it replaced the first 20 and 1 in 4,096 of #374).
CHECK_SHARED = False


class _Cut(Exception):
    """A kernel left unmade at a net: in a search counted in states, one that would take the search past its states net (#1105); on the clock,
    one whose making reached the time or memory net (#1238). `reason` is the net's words."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Refused(Exception):
    """The offer has no action at this state: the game refuses it, or the model has no rule for it there (the problem has noted which)."""


class BoundError(ValueError):
    """The bound the search was given is not a consistent lower bound (see "A guard for the bound"): the search refuses to answer on it."""


class Problem[S](Protocol):
    """What the search asks of a problem. States are hashable; positions are the offers' indexes."""

    start: S
    restart: int | None  # the position of the offer that returns to `start` for its price, None when the start item has no way back
    # A problem whose restart is legal at some states only (the wipe of a given start, #1691) also has `restart_everywhere` False and
    # `restarts_at(state)`, which says where it is; without them the restart is legal at every state but the start.

    def is_goal(self, state: S) -> bool: ...

    def lower(self, state: S) -> float:
        """A lower bound of the state's optimal value (0 is always one)."""
        ...

    def candidates(self, state: S) -> Sequence[tuple[float, int]]:
        """`(la, position)` for each offer that may be an action of `state`; `la` is a lower bound of its `Q*` (at most `Q*` of the state)."""
        ...

    def cost(self, position: int) -> float: ...

    def kernel_key(self, state: S, position: int) -> Hashable | None:
        """Equal keys at two states promise equal kernels (`None`: no sharing). Raises `Refused`."""
        ...

    def kernel(self, state: S, position: int) -> dict[S, int]:
        """The outcomes with positive integer weights. Raises `Refused`."""
        ...

    def release(self) -> None:
        """Called after the work at one state, to let the problem drop what it cached for it."""
        ...

    # optional: `prime(state, positions)` makes, side by side, what the kernels of these offers at the state will cost most (a process pool); it changes no answer
    # optional: `split_candidates(state)` is `candidates` in two lists, the second the offers whose `la` many states share (their price or floor):
    # the search holds one copy of each such list (`Offers`, #1337); it changes no figure
    # optional: `first_choice(state)` is the offers the first plan tries at the state, best first, or None for the least `la` (see "The first plan"); a
    # problem whose bound is blind at some states (a build a net stopped) gives one; it changes what the first plan realizes, never what the search proves
    # optional: `distance(state)` is a whole number, 0 at a goal, that orders the walk toward the goal when the first plan reaches none, and
    # `reach_first` (True) has that walk replace the chain (see "A chain that reaches no goal", #1142); it changes what is realized, never a proof
    # optional: `tighten(state, position, best)` is a higher lower bound of the offer's `Q*` at the state than its `la`, worked out from the offer alone and
    # kept for every state of the same class (an offer's own floor, #829), or None; asked before an offer is realized for its `la` being below `best`
    # (`realize`). The search re-files the offer under the higher bound and realizes it only if that is still below `best`: a cut, never a change of
    # what the search proves, since the bound is a lower bound of `Q*` all the same


@dataclass(frozen=True)
class Net:
    """A stop-and-say-so safety net (OR-12): the search stops between two rounds once one is reached. None of them has a default."""

    seconds: float | None = None
    states: int | None = None  # states known (touched)
    memory_mb: float | None = None
    # the caller's word on where the search stands, asked after each round (a round of the planner's widening, `_rounds.Share`): the reason it
    # gives the rest of its time back, or None to go on. The search stops there as at any net: it keeps its plan in hand, or says it had none
    give_way: "Callable[[Standing], str | None] | None" = None
    # a run counted in states (`Budget.in_states`, #1101): the pieces of work the bound's build of this search may do (`_pattern_bound`), its
    # share of the search's states net; None for a build on the clock (`_envelope_plan.build_stop`)
    pieces: int | None = None
    # a plan in hand when the search began (a round of the planner's widening after the first plan, `_rounds`, #1099; a walked one is `walked`):
    # the answer already holds a plan (OR-33), so the bound's build keeps no room for the search to make one and may take the search's whole net
    # (`_envelope_plan.build_stop`, `_plan.search_net`)
    held: bool = False
    # a plan in hand that a stopped search walked to (#1142): the build keeps the room for its search a round with no plan keeps, unless the
    # pace its model grows at ends within the round's room (`_envelope_plan.BuildStop`, `abstraction._pattern.Pace.verdict`, #1224)
    walked: bool = False
    # the seconds the first plan's chain may take when they are more than `seconds`: a round whose bound's build, nearly done, went past the
    # round's share (`_envelope_plan.BuildStop`, #1135) still makes its first plan, in what is left of twice the share; None: `seconds` holds
    first: float | None = None
    # how many times its seconds (or its pieces) a nearly done bound's build of a search with a plan in hand (held or walked) may go past them
    # (`abstraction._pattern.Growth`, #1135); set by `_plan.search_net`, 0 for none
    late: float = 0.0
    # a round of the planner's widening that began with no plan in hand while other rounds are left (`_rounds`, #1268): the rounds left, this
    # one included. Should its bound's build end before it is complete, its search keeps to its share of the net (the net over `blind`) and
    # gives way with no plan, so the rounds after it are tried (`_envelope_plan._envelope_run`, `YIELDED`); None: the whole net
    blind: int | None = None
    # (seconds, states) set by `_envelope_plan` for such a round once its build ended before it was complete: the search gives way once it has
    # used them with no plan in hand (`YIELDED`); either None when the net has no such figure
    yield_at: tuple[float | None, int | None] | None = None
    # (seconds, states, gap) a search with a plan in hand (held or walked, `_plan.search_net`, #1641) may go on past `seconds` and `states`
    # while it is still lowering its own plan: from each standing on, the search's net is its share plus these when the plan it holds there
    # is below the one of the standing before by more than `gap` (the run's gap, OR-39; the first plan lowers nothing), and its
    # share alone when not, so a search whose last round lowered nothing stops at its share as before. The room is the one a nearly done build
    # has (`late`: one more share at most, and at most half of what the rounds after it have), so the run keeps its net (OR-40). Without it a
    # second of noise decided whether a round finished the search round that made its cheap plan: R09 119.01 c or 214.86 c, R08 174.84 c or
    # 278.26 c at the ten-minute net, the round's search cut in its third round or just after it. None: the share holds (no plan in hand)
    beyond: tuple[float | None, int | None, float] | None = None
    # a search follows the bound's build (#1944): with a plan in hand on the clock it keeps its minimum of the share (`_envelope_plan.keeps`);
    # False for a build asked only for its offers' floors (`_rounds.FloorsPass`), which no search follows
    search_after: bool = True


YIELDED = (
    "its bound's build ended before it was complete and its search held no plan once it had used the round's share of the net (the net left "
    "over the rounds left): it gave way to the rounds after it, and runs again with what is left if none of them makes a plan"
)  # the words of a round with no plan in hand that gave way (`Net.blind`, `Net.yield_at`, `_rounds.widen`, #1268)


@dataclass
class SearchStats:
    rounds: int = 0
    touched: int = 0  # states known, tips included
    expanded: int = 0  # states whose offers were listed
    realized: int = 0  # (state, offer) pairs whose kernel was built
    candidates: int = 0  # (state, offer) pairs that could have been (what a full expansion of the expanded states would build)
    kernels: int = 0
    lower_history: list[float] = field(default_factory=list)  # `L(root)` after each round
    largest_fall: float = 0.0  # the largest relative fall of `L(root)` from one round to the next: 0 for a consistent bound (it only rises)
    first_upper: float | None = None  # the certified upper figure of the first plan (the least-`la` chain, the problem's `first_choice` or the incumbent's, the restart at the rest); None when not finite or not certified
    seeded: int = 0  # (state, offer) pairs realized along the first plan's chain, before the first round
    reached: int = 0  # (state, offer) pairs realized toward the goal because the first plan's chain reached none (`Search._reach`, #1142)
    tightened: int = 0  # (state, offer) pairs whose `la` the problem raised above the best realized lower cost, so they were not realized (`tighten`, #829)
    lower_refused: int = 0  # a round whose lower solve the solver could not certify, which ended a search that held a plan (#948): 0 or 1
    upper_solves: int = 0  # solves of the upper graph
    upper_refused: int = 0  # of those, the ones the solver could not certify (the stop at a gap waited)
    upper_seconds: float = 0.0
    upper_late: int = 0  # of the refused ones, those its time net stopped before they ended (`Late`, #1516)
    solve_seconds: float = 0.0
    build_seconds: float = 0.0
    expand_seconds: float = 0.0
    verified: int = 0  # shared kernels built again and compared (`CHECK_SHARED`): 0 in a run
    cut: int = 0  # a search counted in states: the outcomes the kernel it was making when its net stopped it had made, or its new states (#1105); 0 when none was cut
    peak_mb: float | None = None
    # (MB held, MB kept free) when the memory net stopped the search because what it held left too little of the net for the pricing of the plan
    # and its merge after the stop (`Search._after_mb`, #2243): the process itself held less than the net, so the report names the room kept
    memory_kept: tuple[float, float] | None = None
    # why the plan returned is an earlier one (`SearchResult.held`): "time" (its pricing met the time net), "memory" (it would have passed the
    # memory net, #2243) or "certified" (the solver could not certify it); None when the plan is the one in hand at the stop
    held_why: str | None = None
    solve_info: dict = field(default_factory=dict)  # the solver's counts and seconds, summed over the rounds


@dataclass(frozen=True, eq=False)
class SearchResult[S]:
    """The graph the search ended with, as a packed graph over `states` (the start is 0): tips are dead ends, or restart where `restarts`.

    `exact`: the greedy policy reaches only expanded states and its mean is the optimum, pinned by `lower == upper` to the solver's certified
    error. Otherwise `stopped` says which net ended the search and the graph holds the best executable policy (the restart at every tip).
    `lower` is `L(root)` less its certified error (the `LB` of the certificate `[LB, U]`). `upper` is the certified upper figure of the plan in
    `graph` (its value with the solver's error added; the caller solves the graph for the exact mean), None for an exact answer, where the mean
    is pinned by the lower graph itself. `within` is the gap setting when the search ended at a proved gap (OR-32): then `stopped` is None,
    `exact` is False and `upper <= (1 + within) * lower`. `held` says that the plan is an earlier one, kept because the plan in hand at a net's stop
    could not be solved to a certified cost: `states` and `index` are then the states that plan knew.
    """

    states: list[S]
    index: dict[S, int]
    graph: PackedGraph
    lower: float
    exact: bool
    stopped: str | None
    restarts: bool
    stats: SearchStats
    upper: float | None = None
    within: float | None = None
    held: bool = False


@dataclass(frozen=True)
class Standing:
    """Where the search stands: the best plan so far and its proved gap, for a caller to read at any time (`Search.standing`, `watch`).

    `lower`: no plan costs less (certified). `upper`: a plan the search holds costs at most this (certified; `Search.plan_now` returns that plan
    or a cheaper one), None while no executable plan has closed. Both are the remaining cost from the start state.
    """

    lower: float
    upper: float | None
    rounds: int
    seconds: float
    states: int = 0  # the states the search knew when it stood: what a caller that counts its work in states, not seconds, reads (`_rounds.StatesMeter`)

    @property
    def gap(self) -> float | None:
        """`U / L - 1`: the most the plan can cost above the cheapest; None with no plan yet or a lower figure not above zero."""
        if self.upper is None or not self.lower > 0.0 or not math.isfinite(self.upper):
            return None
        return max(self.upper / self.lower - 1.0, 0.0)


def resident_mb(under: float | None = None) -> float | None:
    """The memory this process and its live pool workers hold, in MB, or None where it cannot be read (`parallel.held_mb`, #626).

    The workers that prime the distributions are processes of their own: a net that read this process alone let them take a runner's memory.
    `under` is the limit a net compares the reading with: below it the answer may be the cheap resident sum, an upper figure (`parallel.held_mb`,
    #1252); a figure that is said (the peak of a round) and the room check before the arrays grow pass none.
    """
    return parallel.held_mb(under=under)


class Kernels:
    """The kernels of the search in flat arrays: every edge is held once, as the packed graph holds it, and a round's graph is a view of them.

    A kernel is the successors of an offer at a state and their chances; a round used to join them all into new arrays (and work the chances out of the weights
    again), at a cost that grew with the graph and with a second copy of every edge in memory. Now `add` writes a kernel after the others, and `graph` hands
    the solver slices (the extra kernel it is given is written past the end and not kept).
    """

    def __init__(self, room: Callable[[float], None] | None = None) -> None:
        self.room = room  # asked with the MB a growth is about to take, before it takes them (the search's memory net, #839): it may raise `MemoryNet`
        self.count = 0
        self.edges = 0
        self.ptr = np.zeros(1025, dtype=np.int64)
        self.succ = np.zeros(4096, dtype=np.int32)
        self.wt = np.zeros(4096, dtype=np.int64)  # zero for a big kernel, whose exact weights are in `big`
        self.prob = np.zeros(4096)
        self.big: dict[int, tuple[int, ...]] = {}

    def _room(self, kernels: int, edges: int) -> None:
        if kernels + 2 > len(self.ptr):
            if self.room is not None:  # the joined array, and the block of zeros it is joined from (the old one is held already)
                self.room((len(self.ptr) + 2 * (len(self.ptr) // 2 + kernels)) * 8 / 2**20)
            self.ptr = np.concatenate((self.ptr, np.zeros(len(self.ptr) // 2 + kernels, dtype=np.int64)))
        if edges + 2 > len(self.succ):
            grow = max(edges + 2 - len(self.succ), len(self.succ) // 2)
            if self.room is not None:  # succ, wt and prob (4 + 8 + 8 bytes an edge): the joined arrays and the blocks of zeros they are joined from
                self.room((len(self.succ) + 2 * grow) * 20 / 2**20)
            self.succ = np.concatenate((self.succ, np.zeros(grow, dtype=np.int32)))
            self.wt = np.concatenate((self.wt, np.zeros(grow, dtype=np.int64)))
            self.prob = np.concatenate((self.prob, np.zeros(grow)))

    def add(self, successors: list[int], weights: list[int]) -> int:
        size = len(weights)
        total = 0
        for w in weights:
            total += w
        self._room(self.count + 1, self.edges + size)
        lo, hi = self.edges, self.edges + size
        self.succ[lo:hi] = successors
        if total >= BIG_TOTAL:
            self.big[self.count] = tuple(int(w) for w in weights)
            self.wt[lo:hi] = 0
            self.prob[lo:hi] = [w / total for w in weights]  # exact big-integer ratios, rounded once
        else:
            self.wt[lo:hi] = weights
            self.prob[lo:hi] = np.asarray(weights, dtype=np.float64) / float(total)
        self.edges = hi
        self.count += 1
        self.ptr[self.count] = hi
        return self.count - 1

    def span(self, kernel: int) -> slice:
        return slice(int(self.ptr[kernel]), int(self.ptr[kernel + 1]))

    def weights(self, kernel: int) -> list[int] | tuple[int, ...]:
        """The exact integer weights of a kernel."""
        big = self.big.get(kernel)
        return big if big is not None else [int(w) for w in self.wt[self.span(kernel)]]

    def graph(self, goal, act_ptr, act_tag, act_cost, act_kernel, tail: tuple[int, int] | None = None) -> PackedGraph:
        """The packed graph of these kernels. `tail` = (successor, weight) adds a last kernel of one edge (the fake action's to the goal node)."""
        count, edges = self.count, self.edges
        if tail is not None:
            room, self.room = self.room, None  # one kernel of one edge for the graph of a round: never a stop (the net is asked between rounds)
            self._room(count + 1, edges + 1)
            self.room = room
            self.succ[edges], self.wt[edges], self.prob[edges] = tail[0], tail[1], 1.0
            self.ptr[count + 1] = edges + 1
            count, edges = count + 1, edges + 1
        return PackedGraph(
            goal=goal, act_ptr=act_ptr, act_tag=act_tag, act_cost=act_cost, act_kernel=act_kernel,
            k_ptr=self.ptr[: count + 1], k_succ=self.succ[:edges], k_wt=self.wt[:edges], k_prob=self.prob[:edges], k_big=self.big,
        )  # fmt: skip


def _sorted_arrays(entries: Iterable[tuple[float, int]]) -> tuple[np.ndarray, np.ndarray]:
    """The entries (la, position) as two arrays sorted by (la, position) from the largest, the least last (as `Search.expand` lists them)."""
    listed = sorted(entries, key=lambda c: (c[0], c[1]), reverse=True)
    return np.array([la for la, _ in listed], dtype=np.float64), np.array([position for _, position in listed], dtype=np.int64)


class Offers:
    """The offers of an expanded node not realized yet, the least `la` first out (#1337): what was a list of (la, position) tuples, held compact.

    The list held every offer of the state: R13's search on its 190-offer bound lists 5,557 offers at each state, a tuple of 64 bytes and its float
    of 24, a position past 256 of 32 and a slot of 8 (127 bytes an entry measured, about 670 KB a state), and grew the run 5 to 9.5 GB over its first plan. Here the offers whose `la` the
    state's own key gives (`own`) are two arrays, and the offers whose `la` is their price or floor (`base`, `Problem.split_candidates`) are one
    pair of arrays shared by every state that lists the same (`Search.intern_offers`); a node keeps how much of each is left and what was taken
    out of it elsewhere than at its end (`gone`). The `la` stored is the problem's own; the slack (`SLACK`) is applied when it is read, so every
    figure read is the one the list held.

    The order out is the list's to the last tie: the least slackened `la` first; among equal ones, an entry put back (`insort`, the list's
    `bisect.insort`, which put it after every entry of an `la` at least its own) first, the later put back first; then the listed entries by
    the least (la, position), the order the list was sorted in. Positions are unique in a node (each offer is listed once and put back only
    after it was taken out)."""

    __slots__ = ("own_la", "own_pos", "own_n", "base_la", "base_pos", "base_n", "gone", "added")

    def __init__(self, own: tuple[np.ndarray, np.ndarray], base: tuple[np.ndarray, np.ndarray] | None = None) -> None:
        self.own_la, self.own_pos = own
        self.own_n = len(self.own_la)
        self.base_la, self.base_pos = base if base is not None else (None, None)
        self.base_n = 0 if base is None else len(self.base_la)
        self.gone: set[int] | None = None  # positions taken out of `own` or `base` before their live end
        self.added: list[tuple[float, int]] | None = None  # entries put back, as the list held them (slackened `la`), the next out last

    def __len__(self) -> int:
        return (0 if self.added is None else len(self.added)) + self.own_n + self.base_n - (0 if self.gone is None else len(self.gone))

    def __bool__(self) -> bool:
        return len(self) > 0

    def _end(self, pos: np.ndarray | None, n: int) -> int:
        """The index of the live end of one part (the next out of it), -1 when it is empty."""
        gone = self.gone
        n -= 1
        while n >= 0 and gone is not None and int(pos[n]) in gone:
            n -= 1
        return n

    def _ends(self, skip: int = 0):
        """Yield the entries in the order out: (slackened la, position, part, index); part 0 is `added`, 1 `own`, 2 `base`."""
        added = self.added or []
        ia = len(added) - 1
        io = self._end(self.own_pos, self.own_n)
        ib = self._end(self.base_pos, self.base_n)
        gone = self.gone
        while ia >= 0 or io >= 0 or ib >= 0:
            best = None
            if ia >= 0:
                best = (added[ia][0], added[ia][1], 0, ia)
            for part, index, la_arr, pos_arr in ((1, io, self.own_la, self.own_pos), (2, ib, self.base_la, self.base_pos)):
                if index < 0:
                    continue
                raw, position = float(la_arr[index]), int(pos_arr[index])
                la = raw * (1.0 - SLACK)
                if best is None or la < best[0]:
                    best = (la, position, part, index)
                elif la == best[0] and best[2] != 0:  # a tie of two listed entries: the least (la, position) of the list's sort first
                    other_raw = float((self.own_la if best[2] == 1 else self.base_la)[best[3]])
                    if (raw, position) < (other_raw, best[1]):
                        best = (la, position, part, index)
            yield best
            part, index = best[2], best[3]
            if part == 0:
                ia -= 1
            else:
                pos_arr = self.own_pos if part == 1 else self.base_pos
                index -= 1
                while index >= 0 and gone is not None and int(pos_arr[index]) in gone:
                    index -= 1
                if part == 1:
                    io = index
                else:
                    ib = index

    def tail(self, count: int) -> list[tuple[float, int]]:
        """The next `count` entries out, the next first (the list's `reversed(cands[-count:])`)."""
        return [(la, position) for la, position, _, _ in itertools.islice(self._ends(), count)]

    def last(self) -> tuple[float, int]:
        """The next entry out (the list's `cands[-1]`)."""
        la, position, _, _ = next(self._ends())
        return la, position

    def least(self) -> float:
        """The least `la` left (the list's `cands[-1][0]`)."""
        return next(self._ends())[0]

    def _drop(self, part: int, index: int, position: int) -> None:
        """Take entry `index` of part 1 or 2 out: at its live end the part shortens (and forgets the gone entries past it), else it is gone."""
        pos_arr = self.own_pos if part == 1 else self.base_pos
        n = self.own_n if part == 1 else self.base_n
        if self._end(pos_arr, n) == index:
            if self.gone is not None:
                for k in range(index + 1, n):
                    self.gone.discard(int(pos_arr[k]))
                if not self.gone:
                    self.gone = None
            if part == 1:
                self.own_n = index
            else:
                self.base_n = index
        else:
            if self.gone is None:
                self.gone = set()
            self.gone.add(position)

    def pop(self) -> tuple[float, int]:
        """Take the next entry out and return it (the list's `cands.pop()`)."""
        la, position, part, index = next(self._ends())
        if part == 0:
            self.added.pop()
            if not self.added:
                self.added = None
        else:
            self._drop(part, index, position)
        return la, position

    def take(self, position: int | None) -> tuple[float, int] | None:
        """Take the entry of `position` out wherever it stands and return it, None when there is none (the list's `remove` of the one found)."""
        if position is None:
            return None
        if self.added is not None:
            for k, entry in enumerate(self.added):
                if entry[1] == position:
                    del self.added[k]
                    if not self.added:
                        self.added = None
                    return entry
        if self.gone is not None and position in self.gone:
            return None
        for part, la_arr, pos_arr, n in ((1, self.own_la, self.own_pos, self.own_n), (2, self.base_la, self.base_pos, self.base_n)):
            if n == 0:
                continue
            hit = np.flatnonzero(pos_arr[:n] == position)
            if hit.size:
                index = int(hit[0])
                self._drop(part, index, position)
                return float(la_arr[index]) * (1.0 - SLACK), int(pos_arr[index])
        return None

    def insort(self, entry: tuple[float, int]) -> None:
        """Put an entry back (the list's `bisect.insort(cands, entry, key=lambda c: -c[0])`)."""
        if self.added is None:
            self.added = []
        bisect.insort(self.added, entry, key=lambda c: -c[0])


class Search[S]:
    """The envelope search of a `Problem`: see the module text."""

    def __init__(
        self,
        problem: Problem[S],
        *,
        net: Net | None = None,
        incumbent: Callable[[S], Sequence[int]] | None = None,
        progress: Callable[[str], None] | None = None,
        tolerance: float = 1e-10,
        guard: bool = True,
        warm: bool | None = None,
        gap: float = 0.0,
        gap_after: float | None = None,
        watch: Callable[[Standing], None] | None = None,
        beaten_at: float | None = None,
        workers: int | None = None,
        ahead_always: bool = False,
    ) -> None:
        if not (gap >= 0.0 and math.isfinite(gap)):
            raise ValueError(f"the gap of the stop is a share, zero or more (0.01 is 1%); got {gap!r}")
        self.p = problem
        self.net = net or Net()
        self.share = self.net  # the net of the search's share; `self.net` is it, or it widened by `Net.beyond` while the plan falls (`_stand`, #1641)
        self.stood: float | None = None  # the plan held at the last standing (`_stand`), None before one holds a plan
        self.began: float | None = None  # when `run` began: the net asked inside the making of a kernel reads its seconds from there (#1238)
        self.gap = gap  # OR-32: stop when the plan is proved to cost at most this share more than the cheapest; 0 is the exact search
        self.gap_after = gap_after  # the seconds of `run` after which the stop at the gap applies (0: from the first round); None: never
        self.refuse_above = figure_error(gap, gap_after)  # the certified error above which a solve is refused (#867)
        self.watch = watch
        # the certified upper figure of a plan the caller already holds (a round of the planner's widening, `_rounds`): the search ends with
        # `Beaten` once no plan of its offers can cost less than that one, to the solver's certified 1e-6 (and within the gap, once the gap
        # applies): it cannot improve on it
        self.beaten_at = beaten_at
        self.upper: float | None = None  # the least certified upper figure so far (the upper graph only gains actions, so a later plan costs no more)
        self._late: tuple[tuple[int, int, int], float, str] | None = None  # the graph (`_grown`) of the last pricing its time net stopped, its limit and why (#1516)
        self.held: tuple[PackedGraph, float] | None = None  # the last upper graph the solver certified with a finite cost, and that cost: what a net's stop falls back on (kept only when a net has a limit)
        # the last pricing that ended, by its graph (`_grown`): the same graph is not priced again (#1566; kept, like `held`, only when a net has a limit)
        self._priced: tuple[tuple[int, int, int], tuple[PackedGraph, float, float], object] | None = None  # ... with `solve_graph`'s solution
        self.standing: Standing | None = None
        self.incumbent = incumbent
        self.say = progress or (lambda _text: None)
        self.tolerance = tolerance
        self.guard = guard  # False for the tests that plant a wrong bound and watch what it does
        self.warm = WARM_START if warm is None else warm
        self.stats = SearchStats()
        self.states: list[S] = []
        self.index: dict[S, int] = {}
        self.goal = bytearray()
        self.expanded = bytearray()
        self.lb = np.zeros(1024)
        self.rows: dict[int, list[tuple[int, float, int, float]]] = {}  # expanded node -> realized (position, cost, kernel, chance of the node itself in it)
        self.cands: dict[int, Offers] = {}  # expanded node -> offers not realized yet, the least `la` first out (#1337)
        self.bases: dict[bytes, tuple[np.ndarray, np.ndarray]] = {}  # the shared part of the nodes' offers, by its content (`intern_offers`)
        self.kernels = Kernels(self._room_check if self.net.memory_mb is not None else None)
        self.shared: dict[Hashable, int] = {}
        self.hits = 0
        self.values: np.ndarray | None = None  # the solved lower graph (node n_solved is the goal node)
        self.tags: np.ndarray | None = None  # the tag (offer position, or FAKE) of the action the last solve chose at each node, NO_ACTION where none
        self.n_solved = 0
        self.restart_kernel: int | None = None
        self._restart_ok: dict[int, bool] = {}  # node -> whether the restart is legal there, where it is not everywhere (`_restarts`)
        # the rounds' tips realized ahead in forked workers (`_ahead`, #1340): the worker count is the machine's (`CRAFTING_WORKERS`, OR-40); none
        # where there is no fork (OR-57); `ahead_always` forks at every round, whatever the measures (the tests)
        count = 1 if self.counted else parallel.worker_count() if workers is None else workers  # a count forks no pool: the setting is not read
        self.ahead = Ahead(count if parallel.can_inherit() else 1, POLL_SECONDS, always=ahead_always)
        self._round: Round | None = None  # the pool of the round being walked
        self._memo_at: dict[int, tuple[dict[S, int], float]] | None = None  # the kernels a worker made at the tip being realized, by offer
        self._made: dict[int, dict[int, tuple[dict[S, int], float]]] | None = None  # in a worker: the kernels it made, by tip and offer
        self._made_listed: dict[S, tuple] = {}  # in a worker: the listings it made, by state (`listing`)
        self._listed: dict[S, tuple] = {}  # the listings workers made, by state, for `expand` to take
        self._keys: dict[bytes, bytes] = {}  # in a worker: one object for each shared part's key it sent
        self.prime_skip = 0  # states to leave before the problem is asked to prime again (see `realize`)
        self.prime_zero = 0
        self.self_mass = np.zeros(0)  # per action of the graph last built: the chance of its node in its kernel (the solver sums shared kernels once)
        self._last_root: float | None = None
        self._last_error = 0.0  # the certified error of the solve that gave `_last_root` (0 for the start's own bound)
        bound_error = float(getattr(problem, "bound_error", 0.0))  # the certified error the bound's values were lowered by, when the problem says it
        self.bound_slack = slack_of(bound_error) if bound_error > ACCEPT_BOUND else 0.0  # how far a bound lowered by `e` can stand above its offers
        self.consistency = CONSISTENCY_LIMIT + self.bound_slack
        self.intern(problem.start)

    # ---- nodes and kernels --------------------------------------------------------------------------------------

    def intern(self, state: S) -> int:
        found = self.index.get(state)
        if found is None:
            found = self.index[state] = len(self.states)
            self.states.append(state)
            goal = self.p.is_goal(state)
            self.goal.append(1 if goal else 0)
            self.expanded.append(0)
            if found >= len(self.lb):
                self.lb = np.concatenate((self.lb, np.zeros(len(self.lb))))
            self.lb[found] = 0.0 if goal else self.p.lower(state)
        return found

    def _store(self, successors: list[int], weights: list[int]) -> int:
        self.stats.kernels += 1
        return self.kernels.add(successors, weights)

    def _fresh_equal(self, state: S, position: int, kid: int) -> bool:
        weights = self.p.kernel(state, position)
        kernels = self.kernels
        got = {self.states[int(t)]: w for t, w in zip(kernels.succ[kernels.span(kid)], kernels.weights(kid))}
        return got == dict(weights)

    def _self_mass(self, i: int, kid: int) -> float:
        """The chance that kernel `kid` gives node `i` itself (0 if `i` is not among its successors): the solver takes it off a shared sum."""
        kernels = self.kernels
        at = kernels.span(kid)
        hit = np.flatnonzero(kernels.succ[at] == i)
        return float(kernels.prob[at][hit[0]]) if hit.size else 0.0

    def _kernel(self, i: int, position: int) -> int:
        """The kernel id of offer `position` at node `i`, built once for each distinct `kernel_key`. Raises `Refused`."""
        state = self.states[i]
        key = self.p.kernel_key(state, position)
        kid = self.shared.get(key) if key is not None else None
        if kid is not None:
            self.hits += 1
            if CHECK_SHARED:
                self.stats.verified += 1
                if not self._fresh_equal(state, position, kid):
                    raise ValueError(f"two states share the kernel key {key!r} but not its kernel (checked at {state!r})")
            return kid
        held = self._memo_at.pop(position, None) if self._memo_at else None
        if held is not None:  # made ahead in a worker at the round's start (`_ahead`): the same kernel this process would make here
            weights, seconds = held
            if self._round is not None:
                self._round.useful += seconds
        else:
            mark = time.perf_counter()
            if self._made is not None:  # a worker of `_ahead`: made plainly, the parent asks its nets (and counts nothing: no pool in a count)
                weights = self.p.kernel(state, position)
            else:
                weights = self._counted_kernel(state, position) if self.counted else self._netted_kernel(state, position)
            seconds = time.perf_counter() - mark
            if self._made is not None:
                self._made.setdefault(i, {})[position] = (weights, seconds)
        self.ahead.making += seconds
        kid = self._store([self.intern(s) for s in weights], list(weights.values()))
        if key is not None:
            self.shared[key] = kid
        return kid

    @property
    def counted(self) -> bool:
        """Whether the search counts its work in states (`Budget.in_states`: a states net and the build's pieces, #1101)."""
        return self.net.pieces is not None and self.net.states is not None

    def _netted_kernel(self, state: S, position: int) -> dict[S, int]:
        """The kernel of offer `position` at `state` in a search on the clock, made under its time and memory net (#1238): the making asks the net
        at most every `budget.ASK_SECONDS`, looking at the clock every `budget.ASK_EVERY` pieces (`budget.asking`), and once it is reached the kernel is left unmade and `_Cut` says so, the search ending
        there as at its net with its plan in hand. One kernel (R20's listing draw under `Reads.influenced`) grew past 12 GB between two of the
        search's own questions. The seconds are those of the first plan's chain where they are more (`Net.first`), so that a chain the net lets
        run is not cut inside one of its kernels; a kernel of a later round may then overrun the round's own seconds by at most `first - seconds`,
        and the round's own question between two kernels stops it there. Raises `Refused` as `kernel` does."""
        ask = self._kernel_ask()
        if ask is None:
            return self.p.kernel(state, position)
        try:
            with budget.asking(ask):
                return self.p.kernel(state, position)
        except budget.NetReached as reached:
            raise _Cut(f"{reached.reason}, inside the making of the next action's outcomes: it was left unmade") from None

    def _kernel_ask(self) -> Callable[[], str | None] | None:
        """The question the making of a kernel asks (`_netted_kernel`), or None in a search with no time or memory net: the reason its net is
        reached, the time limit being the larger of the round's and the first plan's chain's (`Net.first`). The first plan's chain's pool asks
        the same while this process waits on its workers (`_ahead.Round`); a round's pool asks what the round asks between two tips."""
        net = self.net
        if self.began is None or (net.seconds is None and net.memory_mb is None):
            return None
        seconds = None if net.first is None or net.seconds is None else max(net.first, net.seconds)
        began = self.began
        return lambda: self._net(began, states=False, seconds=seconds)

    def _counted_kernel(self, state: S, position: int) -> dict[S, int]:
        """The kernel of offer `position` at `state` in a search counted in states, made on an allowance of the states the search may still know
        (#1105): the making counts its outcomes as it makes them (`budget.Allowance`) and stops past the allowance, and a kernel made whole is
        still refused when its new states would take the search past its net. Either way the kernel is left unmade and `_Cut` says so: the
        search ends there as at its states net, so it never knows more than its net of states. Raises `Refused` as `kernel` does."""
        left = self.net.states - len(self.states)
        known = f"{len(self.states):,} states were known, the limit is {self.net.states:,}"
        try:
            with budget.counting(left):
                weights = self.p.kernel(state, position)
        except budget.OutcomesCut as cut:
            self.stats.cut = cut.made
            raise _Cut(f"{known}, and the next action's outcomes would pass it (its making was stopped at {cut.stage} {cut.made:,}): it was left unmade") from None
        fresh = sum(1 for s in weights if s not in self.index)
        if fresh > left:
            self.stats.cut = fresh
            raise _Cut(f"{known}, and the next action's {fresh:,} new states would pass it: it was left unmade")
        return weights

    # ---- expanding and realizing --------------------------------------------------------------------------------

    def expand(self, i: int) -> None:
        """List the offers of node `i` with their lower bounds; nothing is realized yet.

        A listing a pool worker made of the state (`_ahead`, #1340) is taken when the floors it read are those of this process now
        (`Problem.listing_version`): it is the listing this process would make, and the prunings it would have written are written here."""
        self.expanded[i] = 1
        state = self.states[i]
        listed = self._listed.pop(state, None) if self._listed else None
        if listed is not None and listed[0] != self.p.listing_version():
            listed = None
        if listed is None and self._made is not None and hasattr(self.p, "listing"):  # a worker: listed so that its parent can take it
            listed = self._made_listed[state] = self.listing(state)
        if listed is not None:
            _, own_la, own_pos, key, notes, seconds = listed
            if self._made is None:
                self.p.relisted(notes)
                self.ahead.making += seconds
                if self._round is not None:
                    self._round.useful += seconds
            offers = self.cands[i] = Offers((own_la, own_pos), self._base(key) if key is not None else None)
        else:
            mark = time.perf_counter()
            split = getattr(self.p, "split_candidates", None)
            own, rest = split(state) if split is not None else (self.p.candidates(state), ())
            offers = self.cands[i] = Offers(_sorted_arrays(own), self.intern_offers(rest) if rest else None)
            self.ahead.making += time.perf_counter() - mark
        self.rows[i] = []
        self.stats.expanded += 1
        self.stats.candidates += len(offers)
        if self.guard and offers:
            self._consistent(i, offers.least())

    def intern_offers(self, entries: Sequence[tuple[float, int]]) -> tuple[np.ndarray, np.ndarray]:
        """The sorted arrays of these entries, one pair for every node that lists the same (#1337): the offers whose `la` is their price or floor
        are most of a node's when the bound's model holds few of them (R13: 5,367 of 5,557), and the same at many states."""
        la, pos = _sorted_arrays(entries)
        return self._base(la.tobytes() + pos.tobytes())

    def _base(self, key: bytes) -> tuple[np.ndarray, np.ndarray]:
        found = self.bases.get(key)
        if found is None:  # read-only views of the key itself: the content is held once
            n = len(key) // 16
            found = self.bases[key] = (np.frombuffer(key, dtype=np.float64, count=n), np.frombuffer(key, dtype=np.int64, count=n, offset=8 * n))
        return found

    def listing(self, state: S) -> tuple:
        """The listing of `state` that a pool worker sends (`_ahead`): the floors' version, its own offers as sorted arrays, the key of its
        shared part (`intern_offers`; one object for one content, so that a chunk's result holds it once), the prunings and the seconds."""
        mark = time.perf_counter()
        version, own, rest, notes = self.p.listing(state)
        own_la, own_pos = _sorted_arrays(own)
        key = None
        if rest:
            la, pos = _sorted_arrays(rest)
            key = la.tobytes() + pos.tobytes()
            key = self._keys.setdefault(key, key)
        return version, own_la, own_pos, key, notes, time.perf_counter() - mark

    def _consistent(self, i: int, least: float) -> None:
        """Raise `BoundError` when the bound of node `i` is above `least`, the least lower bound of its offers (a consistent bound is at most that)."""
        bound = float(self.lb[i])
        if math.isfinite(self.consistency) and bound > least * (1.0 + self.consistency) + self.consistency * float(self.lb[0]):  # the last term: values near 0 carry rounding, not a relative error
            raise BoundError(
                f"the lower bound is not consistent: it puts the cost of a state at {bound:,.6g}, yet no action there costs less than {least:,.6g} even "
                "at its best case, which a lower bound never does: it cannot be trusted for a cut"
            )

    def _probe(self) -> None:
        """Look at the tips of the graph that could not be solved: raise `BoundError` if the bound is not consistent at one of them.

        A tip has not been expanded, so the bound has not been checked there; its offers' bounds come from the problem without building any kernel. A failure
        of the solve that none of the states shows to be the bound's doing is left to the caller (it is not the bound's doing as far as the search can tell).
        """
        for i in range(len(self.states)):
            if self.goal[i] or self.expanded[i] or not math.isfinite(self.lb[i]):
                continue
            offered = [la for la, _ in self.p.candidates(self.states[i])]
            self.p.release()
            if offered:
                self._consistent(i, min(offered) * (1.0 - SLACK))

    def _value(self, ids: np.ndarray) -> np.ndarray:
        """The lower value of nodes: the last solve's where there is one, else their bound."""
        out = self.lb[ids].copy()
        if self.values is not None:
            known = ids < self.n_solved
            out[known] = self.values[ids[known]]
        return out

    def _q(self, cost: float, kid: int) -> float:
        at = self.kernels.span(kid)
        return cost + float(self.kernels.prob[at] @ self._value(self.kernels.succ[at]))

    def realize(self, i: int, force: bool) -> None:
        """Realize the offers of node `i` whose lower bound is below the best realized lower cost (the first one regardless, with `force`)."""
        rows, cands = self.rows[i], self.cands[i]
        best = min((self._q(c, kid) for _, c, kid, _ in rows), default=math.inf)
        first = force
        # a count makes every kernel in the process, counted (`_prime`, #1105); a tip a worker realized ahead (`_ahead`), and a worker, need none
        prime = getattr(self.p, "prime", None) if not self.counted and self._memo_at is None and self._made is None else None
        tighten = getattr(self.p, "tighten", None)
        primed = 0  # how many of the offers at the end of `cands` have been primed
        self.prime_skip = max(self.prime_skip - 1, 0)
        while cands and (first or cands.least() < best):
            if prime is not None and primed == 0 and not self.prime_skip:
                # the offers still to be realized are among those whose bound is below the best now (it only falls): ask the problem to make their
                # expensive parts side by side before they are built one by one
                ahead = [position for la, position in cands.tail(PRIME_AHEAD) if first or la < best]
                if len(ahead) >= PRIME_FROM:
                    made = prime(self.states[i], ahead)
                    # a call that found everything made already (the pools of one offer are the same at most states) costs the preparation of every offer
                    # for nothing: the next calls wait 2, 4, ... 64 states while the answer stays 0
                    self.prime_zero = 0 if made else self.prime_zero + 1
                    self.prime_skip = min(2**self.prime_zero, 64) if not made else 0
                primed = len(ahead)
            was_first, first = first, False
            primed -= 1
            la, position = cands.pop()
            if tighten is not None and not was_first:
                raised = tighten(self.states[i], position, best)
                if raised is not None and (raised := raised * (1.0 - SLACK)) > la and raised >= best:
                    cands.insort((raised, position))
                    self.stats.tightened += 1
                    continue
            try:
                kid = self._kernel(i, position)
            except Refused:
                continue
            except _Cut:
                cands.insort((la, position))  # left open: the offer is still to be realized
                raise
            cost = self.p.cost(position)
            rows.append((position, cost, kid, self._self_mass(i, kid)))
            self.stats.realized += 1
            best = min(best, self._q(cost, kid))

    def _seed(self, began: float) -> str | None:
        """Realize one action along a chain from the start, the first plan (see the module text): the incumbent's where one is given, else the
        offer with the least `la`; an offer the game refuses passes to the next. Returns the reason when the time or the memory net ended the
        chain early (the states it had not come to stay tips, which restart)."""
        choose = getattr(self.p, "first_choice", None) if self.incumbent is None else None
        queue = [0]
        seen = {0}
        walked: set[int] = set()  # the kernels whose successors are all in the queue: states that share a kernel (`kernel_key`) share its successors
        polled = -math.inf  # the memory is read at the first state, and then every `POLL_SECONDS`
        self.ahead.making = 0.0
        for place, i in enumerate(queue):
            if self.goal[i]:
                continue
            poll = time.perf_counter() - polled >= POLL_SECONDS
            if poll:
                polled = time.perf_counter()
            if poll or self.ahead.always:
                # the states of the queue ahead listed in forked workers (`_ahead`, #1340), once the pace of the chain so far says it saves time
                pool = self._round
                if pool is None and not self.counted and place and hasattr(self.p, "listing"):
                    count = self.ahead.workers_for(len(queue) - place - 1, self.ahead.making / place)
                    if count:
                        pool = self._round = Round(
                            self, queue, self.ahead, count, chain=True, per_item=self.ahead.making / place, ask=self._kernel_ask(), memory_mb=self.net.memory_mb
                        )
                if pool is not None and self.net.memory_mb is not None:  # the workers are stopped before their memory stops the chain
                    pool.give_room(self.net.memory_mb)
            if self._round is not None:
                self._round.at(place, i)
            # the clock at every state; the state net waits for the first round, so the chain is whole, except in a run counted in states (#1101):
            # there it is the only net, and a chain over a blind bound walks tens of thousands of states, so the count is asked at every state
            stopped = self._net(began, memory=poll, states=self.net.pieces is not None, seconds=self.net.first)
            if stopped is not None:
                return stopped
            if not self.expanded[i]:
                self.expand(i)
            rows, cands = self.rows[i], self.cands[i]
            wanted = self._first_choice(i, choose)
            for position in wanted:
                held = cands.take(position)  # a refused offer is not asked again: it has no action here
                if held is None:
                    continue
                try:
                    kid = self._kernel(i, position)
                except Refused:
                    continue
                except _Cut as cut:  # the count's net, met inside the making of a kernel (#1105): the chain ends here, the offer left open
                    cands.insort(held)
                    return cut.reason
                rows.append((position, self.p.cost(position), kid, self._self_mass(i, kid)))
                self.stats.realized += 1
                self.stats.seeded += 1
                if kid not in walked:  # read once: a kernel of tens of thousands of outcomes shared by as many states was most of the chain's time
                    walked.add(kid)
                    for j in self.kernels.succ[self.kernels.span(kid)].tolist():
                        if j not in seen:
                            seen.add(j)
                            queue.append(j)
                break
            self.p.release()
        return None

    def _reach(self, began: float) -> str | None:
        """Realize offers until the upper graph holds a plan whose cost the solver certifies (the reach of the first plan, see the module text): a
        greedy best-first walk over the states the search knows, the state that the problem's `distance` puts nearest the goal first (the order
        they became known breaks a tie), each state popped with every offer it has left realized but the restart (the upper graph holds it at every
        state). After a state whose offers reached a goal, the upper graph is solved: a policy that reaches the goal with a positive chance and
        restarts everywhere else is executable, and the walk ends once its cost is certified (a goal met with a chance of 1e-12 is a plan of 10^12
        steps that float64 cannot certify, #769: the walk then goes on). Returns the reason when a net ended it (as `_seed`), None when a plan is
        in hand or no state is left (no realized path then reaches the goal)."""
        distance = self.p.distance
        queue: list[tuple[int, int]] = []
        pushed = bytearray(len(self.states))
        for i in range(len(self.states)):
            if not self.goal[i]:
                pushed[i] = 1
                heapq.heappush(queue, (distance(self.states[i]), i))
        self.p.release()
        polled = -math.inf
        popped = tried = 0  # the states popped, and how many had been popped at the last solve of the upper graph (0: none yet)
        while queue:
            _, i = heapq.heappop(queue)
            poll = time.perf_counter() - polled >= POLL_SECONDS
            if poll:
                polled = time.perf_counter()
            stopped = self._net(began, memory=poll, states=self.net.pieces is not None)
            if stopped is not None:
                return stopped
            if not self.expanded[i]:
                self.expand(i)
            rows, cands = self.rows[i], self.cands[i]
            took = cands.take(self.p.restart)  # the upper graph holds the restart at every state already: it is left open
            restart = [] if took is None else [took]
            met = False
            while cands:
                if time.perf_counter() - polled >= POLL_SECONDS:  # a state of many offers, each a heavy kernel: the net is asked between them too
                    polled = time.perf_counter()
                    stopped = self._net(began, states=False)
                    if stopped is not None:
                        self._refile(cands, restart)
                        self.p.release()
                        return stopped
                la, position = cands.pop()
                try:
                    kid = self._kernel(i, position)
                except Refused:
                    continue
                except _Cut as cut:
                    self._refile(cands, [(la, position), *restart])
                    self.p.release()
                    return cut.reason
                rows.append((position, self.p.cost(position), kid, self._self_mass(i, kid)))
                self.stats.realized += 1
                self.stats.reached += 1
                successors = self.kernels.succ[self.kernels.span(kid)].tolist()
                if len(pushed) < len(self.states):
                    pushed.extend(bytes(len(self.states) - len(pushed)))
                for j in successors:
                    if self.goal[j]:
                        met = True
                    elif not pushed[j]:
                        pushed[j] = 1
                        heapq.heappush(queue, (distance(self.states[j]), j))
            self._refile(cands, restart)
            self.p.release()
            popped += 1
            # a goal met by this state's offers, or, once one was met with a cost the solver could not certify, after twice as many states as at the
            # last try: a later offer can make the plan certifiable without meeting a goal itself, and a solve at every state would cost more than the walk
            if met or (tried and popped >= 2 * tried):
                tried = popped
                try:
                    if math.isfinite(self._upper(self._deadline(began))[2]):  # the walk's net is the net's own seconds (its `_net` below)
                        return None
                except ConvergenceError:  # not certified, or not priced within the chain's limit (`Late`, #1516): the walk's own net, asked below, ends it
                    pass
        return None

    @staticmethod
    def _refile(cands: Offers, entries: Iterable[tuple[float, int]]) -> None:
        """Put offers back among a state's offers not realized yet."""
        for entry in entries:
            cands.insort(entry)

    def _first_choice(self, i: int, choose: Callable[[S], Sequence[int] | None] | None) -> Iterable[int]:
        """The offers the first plan tries at node `i`, in order (the first the game allows is realized): the incumbent's; else the problem's
        `first_choice` where it gives one, then, where no restart can stand in for it, the rest by least `la`; else every offer by least `la`."""
        state = self.states[i]
        if self.incumbent is not None:
            return list(self.incumbent(state))
        chosen = choose(state) if choose is not None else None
        if chosen is None:
            return self._by_la(i)
        chosen = list(chosen)
        if self._restarts(i):
            return chosen  # none the problem would take: the state is left to the restart of the upper graph (a tip of the first plan)
        taken = set(chosen)
        return itertools.chain(chosen, (position for position in self._by_la(i) if position not in taken))

    def _restarts(self, i: int) -> bool:
        """Whether the restart is legal at node `i`, so that it can stand in at a tip: never at the start; at every other node where the
        problem's restart is legal everywhere (a re-buy); else where the problem says so (`restarts_at`: the wipe of a given start, #1691)."""
        if self.p.restart is None or i == 0:
            return False
        if getattr(self.p, "restart_everywhere", True):
            return True
        found = self._restart_ok.get(i)
        if found is None:
            found = self._restart_ok[i] = bool(self.p.restarts_at(self.states[i]))
        return found

    def _by_la(self, i: int) -> Iterator[int]:
        """The offers of node `i` by least `la`, each offer's `la` first raised by the problem's `tighten` against the next one's (#829), lazily: the
        first plan takes the first offer the game allows, so in the main only one offer is settled.

        Without that, the least `la` of an offer the bound left out of its model is its loose floor (a reroll: about its price), and the first plan takes
        the cheapest reroll everywhere, a near-absorbing chain (R08: 1,062 Chaos where the optimum is 72.7). The offer at the end of `cands` is raised
        until its floor is above the next one's `la` or is its own exact floor; one raised above the next is re-filed and the next is looked at. The
        raised `la` stays in `cands`: it is a lower bound all the same, so the search proves the same figures. The caller removes from `cands` the
        offer it was given (`_seed`); one it left there is removed here before the next is settled."""
        cands = self.cands[i]
        tighten = getattr(self.p, "tighten", None)
        while cands:
            ahead = cands.tail(2)
            la, position = ahead[0]
            if tighten is not None and len(ahead) > 1:
                raised = tighten(self.states[i], position, ahead[1][0])
                if raised is not None and (raised := raised * (1.0 - SLACK)) > la:
                    cands.pop()
                    cands.insort((raised, position))
                    self.stats.tightened += 1
                    continue  # the same offer again when it is still the least, now settled against the next
            yield position
            if cands and cands.last()[1] == position:  # positions are unique in a node: the caller left it there
                cands.pop()

    # ---- the graphs ---------------------------------------------------------------------------------------------

    def _graph(self, mode: str) -> PackedGraph:
        """The packed graph over the nodes: `lower` (fakes, plus a goal node at the end), `upper` (restart at every node but the start) or
        `exact` (realized actions only, tips are dead ends). `self.self_mass` is left holding the chance of each action's node in its kernel."""
        n = len(self.states)
        lower = mode == "lower"
        upper = mode == "upper" and self.p.restart is not None
        # where the restart is legal at some nodes only (the wipe of a given start, #1691), the nodes it is legal at; None where it is everywhere
        ok = None if not upper or getattr(self.p, "restart_everywhere", True) else np.fromiter((self._restarts(i) for i in range(n)), dtype=bool, count=n)
        goal = np.frombuffer(bytes(self.goal), dtype=np.uint8).astype(bool)
        expanded = np.frombuffer(bytes(self.expanded), dtype=np.uint8).astype(bool)
        nodes = n + 1 if lower else n
        counts = np.zeros(nodes, dtype=np.int64)
        tip = ~goal & ~expanded
        bound = self.lb[:n]
        if lower:
            counts[:n][tip & np.isfinite(bound)] = 1
        if upper:
            counts[:n][tip if ok is None else tip & ok] = 1
            counts[0] = 0
        ids = np.fromiter(self.rows.keys(), dtype=np.int64, count=len(self.rows))
        ids.sort()
        tags: list[int] = []
        costs: list[float] = []
        kernels: list[int] = []
        selves: list[float] = []
        sizes = np.zeros(len(ids), dtype=np.int64)
        fake_kernel = self.kernels.count  # the kernel `Kernels.graph` appends for the fake actions
        restart = self.p.restart
        for slot, i in enumerate(ids.tolist()):
            rows = self.rows[i]
            made = 0
            if not goal[i]:
                for position, cost, kid, mass in rows:
                    tags.append(position)
                    costs.append(cost)
                    kernels.append(kid)
                    selves.append(mass)
                    made += 1
                if lower:
                    held = self.cands[i]
                    least = held.least() if held else math.inf
                    if math.isfinite(least):
                        tags.append(FAKE)
                        costs.append(max(least, FLOOR))
                        kernels.append(fake_kernel)
                        selves.append(0.0)
                        made += 1
                elif upper and i != 0 and (ok is None or ok[i]) and not any(position == restart for position, _, _, _ in rows):
                    tags.append(restart)
                    costs.append(self.p.cost(restart))
                    kernels.append(self.restart_kernel)
                    selves.append(0.0)
                    made += 1
            sizes[slot] = made
        counts[ids] = sizes
        ptr = np.concatenate(([0], np.cumsum(counts)))
        total = int(ptr[-1])
        act_tag = np.zeros(total, dtype=np.int32)
        act_cost = np.zeros(total)
        act_kernel = np.zeros(total, dtype=np.int32)
        act_self = np.zeros(total)
        if len(tags):
            offsets = np.repeat(ptr[ids], sizes) + (np.arange(len(tags)) - np.repeat(np.cumsum(sizes) - sizes, sizes))
            act_tag[offsets] = tags
            act_cost[offsets] = costs
            act_kernel[offsets] = kernels
            act_self[offsets] = selves
        tip_ids = np.flatnonzero(tip)
        if lower:
            tip_ids = tip_ids[np.isfinite(bound[tip_ids])]
            at = ptr[tip_ids]
            act_tag[at], act_cost[at], act_kernel[at] = FAKE, np.maximum(bound[tip_ids], FLOOR), fake_kernel
        elif upper:
            tip_ids = tip_ids[tip_ids != 0]
            if ok is not None:
                tip_ids = tip_ids[ok[tip_ids]]  # a tip the restart cannot leave is a dead end
            at = ptr[tip_ids]
            act_tag[at], act_cost[at], act_kernel[at] = restart, self.p.cost(restart), self.restart_kernel
        self.self_mass = act_self
        goal_flags = np.concatenate((goal, [True])) if lower else goal
        return self.kernels.graph(goal_flags, ptr, act_tag, act_cost, act_kernel, tail=(n, 1) if lower else None)

    def _warm(self, graph: PackedGraph) -> tuple[np.ndarray, np.ndarray] | None:
        """The start of the next solve: the last round's policy and values, carried to the nodes of `graph` (None in the first round).

        A node keeps the action of the same tag it took (the offers realized stay; a fake action is the same tag whatever it costs now). A node the last
        round did not know is a tip, whose one action is the fake. The policy is a guess: the solver proves it proper or replaces it
        (`solver._packed_solve.warm_policy`), so it is no risk to the answer; it only saves the policy iteration from starting over. The values start
        the first evaluation of the linear system: the last round's, the bound at a node it did not know.
        """
        if not self.warm or self.tags is None or self.values is None:
            return None
        nodes = graph.n
        known = min(len(self.tags), nodes)
        tag = np.full(nodes, FAKE, dtype=np.int32)
        tag[:known] = self.tags[:known]
        owner = graph.action_state()
        found = np.flatnonzero(graph.act_tag == tag[owner])
        policy = np.full(nodes, -1, dtype=np.int64)
        policy[owner[found]] = found
        value = np.zeros(nodes)
        value[: len(self.states)] = self.lb[: len(self.states)]
        carried = min(self.n_solved, len(self.states))
        value[:carried] = np.where(np.isfinite(self.values[:carried]), self.values[:carried], value[:carried])
        return policy, value

    def upper_value(self) -> float:
        """The value of the best executable policy of the graph now (the restart at every tip): infinite when the start item is given and no policy
        of the realized actions closes. Raises `ConvergenceError` when the solver cannot certify it."""
        return self._upper()[1]

    def _upper(self, deadline: float | None = None) -> tuple[PackedGraph, float, float]:
        """The upper graph now, the value of its best policy at the start and that value with the solver's certified error added (the upper
        figure a stop may rest on). With no restart the graph is the realized actions alone (a tip is a dead end). Raises `ConvergenceError`,
        and `Late` when `deadline` (a `time.perf_counter()` instant, `_deadline`) passes before the solve ends (#1516); a graph whose pricing
        was late raises `Late` again at once, until the search has realized more or is given a later limit."""
        grown = self._grown()
        if self._priced is not None and self._priced[0] == grown:
            return self._priced[1]  # the plan in hand, priced already: the same graph has the same price (#1566)
        mark = time.perf_counter()
        self.stats.upper_solves += 1
        try:
            if deadline is not None and self._late is not None and self._late[0] == grown and deadline <= self._late[1]:
                raise Late(f"{self._late[2]} (the same graph, not priced again before a later limit)", 0.0, "the pricing")
            graph = self._graph("upper")
            late = None if deadline is None else lambda: time.perf_counter() >= deadline  # the search's clock, the one its net reads
            solved_info: dict = {}  # what the solve says of itself (`linear_limit` above all), which the answer taken from it keeps (#1566)
            core = solve_graph(graph, tolerance=self.tolerance, info=solved_info, self_mass=self.self_mass, refuse_above=self.refuse_above, late=late)
        except Late as late:
            self.stats.upper_refused += 1
            self.stats.upper_late += 1
            if self._late is None or self._late[0] != grown or deadline > self._late[1]:
                self._late = grown, deadline, str(late).removesuffix(" (the same graph, not priced again before a later limit)")
            raise
        except ConvergenceError:
            self.stats.upper_refused += 1
            raise
        finally:
            self.stats.upper_seconds += time.perf_counter() - mark
        value = float(core.value[0])
        certified = value * (1.0 + core.certificate.bound) if math.isfinite(value) else math.inf
        if math.isfinite(certified):
            net = self.net
            if net.seconds is not None or net.states is not None or net.memory_mb is not None:
                self.held = graph, certified  # only a net's stop falls back on it: a search no net can stop does not keep the older arrays alive
                self._priced = grown, (graph, value, certified), (core, solved_info)
            if self.upper is None or certified < self.upper:
                self.upper = certified
        return graph, value, certified

    def priced(self, graph: PackedGraph):
        """`solve_graph`'s solution of `graph` and what that solve said of itself (its `info`), when it is the graph this search priced last (the
        plan it returns after a net's stop), else None: the answer is then taken from it, not solved again (`_packed.solve_walked`, #1566)."""
        return self._priced[2] if self._priced is not None and self._priced[1][0] is graph else None

    def _grown(self) -> tuple[int, int, int]:
        """What the upper graph is made of (`_graph`): the states known, those expanded (a tip restarts) and the actions realized. Each only grows,
        so two equal readings are the same graph."""
        return len(self.states), self.stats.expanded, self.stats.realized

    def _deadline(self, began: float, seconds: float | None = None, final: bool = False, standing: bool = False) -> float | None:
        """The instant the pricing of the plan in hand must end by (OR-40, #1516), or None for a search with no time net: where the net's
        seconds (or `seconds`, the first plan's chain's) end. `final` is the pricing of the answer after a stop: it may take `LAST_PRICING` of
        the longest time the net gave past the stop, at most, since without it a search stopped at its net would have no plan to give."""
        limit = self.net.seconds if seconds is None else seconds
        if limit is None:
            return None
        if standing and seconds is None and self.share.beyond is not None and self.share.seconds is not None and self.share.beyond[0]:
            # the pricing at a round's end is what shows whether the round lowered the plan (`_lowering`, #1641): it may take the room past
            # the share, else a round that ends a second past its share is never priced, its fall never seen, and its plan dropped (R09 on
            # a runner of the proof 45540686117: round 2 ended at 21 s of a 21.6 s search, its pricing was cut after 0.0 s, 214.84 c)
            limit = max(limit, self.share.seconds + self.share.beyond[0])
        if not final:
            return began + limit
        limit = max(limit, self.net.first or 0.0)
        return max(began + limit, time.perf_counter()) + LAST_PRICING * limit

    def plan_now(self) -> SearchResult[S] | None:
        """The best executable plan the search holds now, as a stop would return it, or None while none has closed or the solver cannot certify
        it. For a caller that shows a plan before the proof ends (it costs one solve of the upper graph)."""
        try:
            graph, _, certified = self._upper()
        except ConvergenceError:
            return None
        if not math.isfinite(certified):
            return None
        lower = self.standing.lower if self.standing is not None else float(self.lb[0])
        self.stats.touched = len(self.states)
        return SearchResult(self.states, self.index, graph, lower, False, None, self.p.restart is not None, self.stats, certified, None)

    def _stand(self, lower: float, began: float) -> None:
        """Record where the search stands and tell the watcher."""
        self.standing = Standing(lower, self.upper, self.stats.rounds, time.perf_counter() - began, len(self.states))
        self._lowering()
        if self.watch is not None:
            self.watch(self.standing)

    def _lowering(self) -> None:
        """The net from this standing to the next (`Net.beyond`, #1641): the share widened by `beyond` when a search round lowered the plan
        held at the standing before by more than the run's gap, the share alone when not (and at the first plan's standing). Read
        at each standing, so the search never goes past its share on a round that lowered nothing, nor past the share and `beyond` at all."""
        share, upper = self.share, self.upper
        if share.beyond is None:
            return
        seconds, states, gap = share.beyond
        held = upper if upper is not None and math.isfinite(upper) else None
        # a search round lowered it: the first plan, before any round, has lowered nothing yet (the walk of round 1 keeps to the share)
        fell = held is not None and self.stats.rounds > 0 and self.stood is not None and held < self.stood * (1.0 - gap)
        if held is not None:
            self.stood = held if self.stood is None else min(self.stood, held)
        wide = fell and (seconds or states)
        net = (
            replace(
                share, seconds=None if share.seconds is None else share.seconds + (seconds or 0.0),
                states=None if share.states is None else share.states + (states or 0), beyond=None,
            )
            if wide else share
        )  # fmt: skip
        if wide and self.net is share:
            room = ", ".join(part for part in (f"{seconds:g} seconds" if seconds else "", f"{states:,} states" if states else "") if part)
            self.say(f"  its plan fell by more than the gap of {gap:.2%} this round: the search may go on past its share, by at most {room}")
        self.net = net

    # ---- the rounds ---------------------------------------------------------------------------------------------

    def _net(self, began: float, memory: bool = True, states: bool = True, seconds: float | None = None) -> str | None:
        """The reason a net is reached now, or None; `memory` False leaves the memory unread (reading it costs too much to do at every state),
        `states` False leaves the count of states unasked (the first plan's chain and inside a round: the state net is asked between rounds, except
        in a run counted in states, `Net.pieces` set, where it is asked at every state of the chain and of a round). `seconds`, when given, is
        the time limit in place of the net's (`Net.first`, the first plan's chain)."""
        net = self.net
        if net.yield_at is not None and self.upper is None:  # a round with no plan in hand on a bound not complete (`Net.blind`, #1268)
            after, known = net.yield_at
            if after is not None and time.perf_counter() - began >= after:
                return f"{YIELDED} ({after:g} seconds)"
            if known is not None and states and len(self.states) >= known:
                return f"{YIELDED} ({len(self.states):,} states known)"
        limit = net.seconds if seconds is None else seconds
        if limit is not None and time.perf_counter() - began >= limit:
            if seconds is None and net.first is not None:  # the search after a bound's build that went past the round's share (#1135)
                return f"the time limit of {limit:g} seconds was reached: the bound's build, nearly done at the round's share, had gone on past it to finish"
            return f"the time limit of {limit:g} seconds was reached"
        if states and net.states is not None and len(self.states) >= net.states:
            return f"{len(self.states):,} states were known, the limit is {net.states:,}"
        if memory and net.memory_mb is not None:
            after = self._after_mb() * (1.0 + AFTER_SLACK)
            used = resident_mb(under=net.memory_mb - after)
            if used is not None and used + after >= net.memory_mb:
                if used < net.memory_mb:
                    self.stats.memory_kept = (used, after)
                return self._memory_words(used, after)
        return None

    def _after_mb(self) -> float:
        """The memory, in MB, that the stages after a stop take above what the process holds (`AFTER_STATE_BYTES`, `AFTER_ACTION_BYTES`, #2243):
        the pricing of the plan in hand over the graph as it stands (its states, the actions realized and one restart or fake action a state),
        and the merge of the answer after it. The memory net keeps it free, so a search stopped at its net still has room to price and merge
        the plan it gives."""
        states = len(self.states)
        return (AFTER_STATE_BYTES * states + AFTER_ACTION_BYTES * (self.stats.realized + states)) / 2**20

    def _memory_words(self, used: float, after: float, growth: float = 0.0) -> str:
        """Why the memory net is reached: the process holds the net already, or what it holds and the arrays' next growth leave too little of it
        for the pricing of the plan and its merge after the stop (`_after_mb`)."""
        limit = self.net.memory_mb
        if growth:
            if used + growth >= limit:
                return f"the process held {used:,.0f} MB and the search's arrays were to grow by {growth:,.0f} MB, past the limit of {limit:,.0f} MB"
            return (
                f"the process held {used:,.0f} MB and the search's arrays were to grow by {growth:,.0f} MB, which would leave less than the "
                f"{after:,.0f} MB the pricing of the plan after the stop takes under the limit of {limit:,.0f} MB"
            )
        if used >= limit:
            return f"the process held {used:,.0f} MB, the limit is {limit:,.0f} MB"
        return f"the process held {used:,.0f} MB and the pricing of the plan after the stop takes about {after:,.0f} MB more, the limit is {limit:,.0f} MB"

    def _held_words(self) -> str:
        """What the process holds now, as a round's line says it (`resident_mb`, read in full), and how many label distributions its
        abstraction keeps (`Problem.memos`, when the problem says)."""
        used = resident_mb()
        memos = getattr(self.p, "memos", None)
        kept = memos() if memos is not None else None
        return ("memory not read" if used is None else f"{used:,.0f} MB held") + ("" if kept is None else f", {kept:,} label distributions kept")

    def _give_way(self) -> str | None:
        """The caller's reason to stop where the search stands now (`Net.give_way`), or None."""
        return self.net.give_way(self.standing) if self.net.give_way is not None and self.standing is not None else None

    def _roomless(self) -> None:
        """Raise `Roomless` when the pricing of the plan in hand after a stop would take the process past its memory net and an earlier plan was
        priced (`held`, #2243): that plan is then the answer, as after a pricing the solver could not certify, and the stop says so. The net
        keeps room for the pricing while the search walks (`_after_mb`), and the pricing gives way only past the figure's spare (`AFTER_SPARE`); but a stop that is not the memory net's (the time net, a kernel past it)
        or a graph the figure misjudges can leave less: the pricing is asked before its graph is built, not after it has passed the net. With
        no plan priced before, the pricing runs, since without it the search has no plan to give: the room the walk kept is then its only guard.
        The same graph priced already costs nothing."""
        net = self.net
        if net.memory_mb is None or self.held is None or (self._priced is not None and self._priced[0] == self._grown()):
            return
        after = self._after_mb() / AFTER_SPARE
        used = resident_mb()
        if used is not None and used + after >= net.memory_mb:
            raise Roomless(
                f"the process held {used:,.0f} MB and the pricing of the plan over its {len(self.states):,} states takes about {after:,.0f} MB more, "
                f"past the limit of {net.memory_mb:,.0f} MB"
            )

    def _room_check(self, growth_mb: float) -> None:
        """Raise `MemoryNet` when the kernel arrays' next growth of `growth_mb` would take the process past the memory net (#839): the net is
        asked before the arrays grow, not after, so a search stops under its memory setting and not past it."""
        if self._round is not None:  # a round's workers hold memory of their own: they are stopped first if they take the search past its net
            self._round.give_room(self.net.memory_mb, growth_mb)
        used = resident_mb()  # read in full, never paced: asked only before the arrays grow, and it must not come late (#1252)
        after = self._after_mb() * (1.0 + AFTER_SLACK)  # and the room the pricing of the plan after the stop takes stays free (#2243)
        if used is not None and used + growth_mb + after >= self.net.memory_mb:
            if used + growth_mb < self.net.memory_mb:
                self.stats.memory_kept = (used + growth_mb, after)
            raise MemoryNet(self._memory_words(used, after, growth_mb))

    def _beaten(self, lower: float, began: float) -> None:
        """Raise `Beaten` when `lower` (a certified lower figure of every plan of the offers) reaches the certified upper figure of the plan the
        caller holds (`beaten_at`): to the solver's certified 1e-6, the precision an exact answer is given to (OR-32), or within the gap once the stop at the gap
        applies, since a plan of these offers can then save nothing the run asks for."""
        if self.beaten_at is None or not math.isfinite(lower):
            return
        applies = self.gap > 0.0 and self.gap_after is not None and time.perf_counter() - began >= self.gap_after
        within = self.gap if applies else 0.0
        if reaches(self.beaten_at, lower, within):
            self.say(f"stop: no plan of these offers costs less than {lower!r}, and the plan in hand costs at most {self.beaten_at!r}")
            beaten = Beaten(lower, within if within > 0.0 and self.beaten_at > lower else None)
            beaten.states = len(self.states)  # what the search knew when it ended (`_rounds.StatesMeter`)
            raise beaten

    def run(self) -> SearchResult[S]:
        began = self.began = time.perf_counter()
        if self.p.restart is not None:
            self.restart_kernel = self._store([0], [1])
        stopped = None
        if not self.goal[0] and not math.isfinite(self.lb[0]):
            # the start's own bound proves that no plan of the offers reaches the goal (#1190: the offers' floors when no offer can enter E, or a
            # bound's model whose start reaches no goal): that is the answer, before any net can stop the search and say "no plan found yet"
            raise NoPolicy("no policy of the offers reaches the goal from the start", states=len(self.states))
        if not self.goal[0]:
            self._beaten(float(self.lb[0]), began)  # the start's own bound already reaches the plan in hand: nothing is expanded
            if math.isfinite(self.lb[0]):
                self._last_root = float(self.lb[0])  # the lower graph before the first plan is the start alone, a tip, and its value the start's bound: the first round must not fall below it (the guard)
            mark = time.perf_counter()
            distance = getattr(self.p, "distance", None) if self.p.restart is not None and self.incumbent is None else None
            reach_first = distance is not None and bool(getattr(self.p, "reach_first", False))
            try:
                stopped = self._reach(began) if reach_first else self._seed(began)
            except MemoryNet as stop:
                stopped = str(stop)
                self.kernels.room = None  # the stop's own plan is solved over what the search holds
            finally:
                if self._round is not None:  # the chain's pool (`_seed`)
                    self._round.close(len(self.states))
                    self._round = None
                self.ahead.making = 0.0
            self.stats.expand_seconds += time.perf_counter() - mark
            first = self.net.first  # the first plan's chain's own limit (`_seed`, `_net`), and so its pricing's
            try:
                # a chain its net cut short is priced as the answer after a stop is (`final`): its plan is the one this search gives (R12, #1516)
                upper = self._upper(self._deadline(began, first, final=stopped is not None))[2]
            except ConvergenceError:  # the first plan is beyond what the solver certifies (#769), or its pricing met the time net (#1516): the search goes on without an upper figure
                upper = math.inf
            if stopped is None and distance is not None and not reach_first and not math.isfinite(upper) and not any(self.goal):
                # the chain reaches no goal at all (a blind bound's order, #1142): realize toward the goal until a path to it is realized
                mark = time.perf_counter()
                try:
                    stopped = self._reach(began)
                except MemoryNet as stop:
                    stopped = str(stop)
                    self.kernels.room = None
                self.stats.expand_seconds += time.perf_counter() - mark
                try:
                    upper = self._upper(self._deadline(began, first, final=stopped is not None))[2]
                except ConvergenceError:
                    upper = math.inf
            self.stats.first_upper = upper if math.isfinite(upper) else None
            how = (
                "the given route" if self.incumbent is not None
                else "the offers realized toward the goal" if reach_first
                else "the problem's own choice at each state" if getattr(self.p, "first_choice", None) is not None
                else "the least lower cost at each state"
            )  # fmt: skip
            self.say(
                f"first plan ({how}): {self.stats.seeded:,} actions "
                f"realized along its chain"
                + (f" and {self.stats.reached:,} toward the goal" if self.stats.reached else "")
                + f" over {len(self.states):,} states, costs at most {upper!r} ({time.perf_counter() - began:.0f} s)"
                + (f"; it was not priced within the time limit: {self._late[2]}" if self._late is not None else "")
                + (f"; its chain was cut short: {stopped}" if stopped is not None else "")
            )
            self._stand(float(self.lb[0]), began)  # the bound of the start is a lower figure before any round
            stopped = stopped or self._give_way()  # the caller's rule is asked from the first plan on
        lower = 0.0
        while stopped is None:
            mark = time.perf_counter()
            graph = self._graph("lower")
            self.stats.build_seconds += time.perf_counter() - mark
            mark = time.perf_counter()
            info: dict = {}
            warm = self._warm(graph)
            try:
                if warm is None:
                    core = solve_graph(graph, tolerance=self.tolerance, info=info, self_mass=self.self_mass, refuse_above=self.refuse_above)
                else:
                    core = solve_graph(
                        graph, tolerance=self.tolerance, info=info, start_policy=warm[0], start_value=warm[1], self_mass=self.self_mass,
                        refuse_above=self.refuse_above,
                    )  # fmt: skip
            except ConvergenceError as error:
                if self.guard:
                    self._probe()  # a bound that is not consistent can leave the lower graph unsolvable: say so, with the fault found
                if self.held is None or not (math.isfinite(error.error_bound) and error.error_bound > self.refuse_above):
                    raise
                # the plan in hand stands (OR-33), with the lower figure of the last round the solver certified: a plan of 10^9 steps or more (#867,
                # #948) is beyond what float64 certifies closer than about 1e-3, and a round whose solve is refused ends the search, not the answer.
                # Only that refusal stops it: a finite figure above what the run allows. A fault with no figure at all (a singular system, values
                # that are not finite, a merge that did not settle) is not the arithmetic limit and is raised as before
                self.stats.solve_seconds += time.perf_counter() - mark
                self.stats.lower_refused += 1
                stopped = (
                    f"the search could not go further: the lowest possible cost of its round {self.stats.rounds + 1:,} could be worked out only to within "
                    f"{error.error_bound:.2g} of itself (the crafting takes too many steps for the computer's arithmetic), more than the "
                    f"{self.refuse_above:.2g} this run allows"
                )
                self.say(f"  {stopped} ({error})")
                break
            self.stats.solve_seconds += time.perf_counter() - mark
            add_solve_info(self.stats.solve_info, info)
            self.tags = np.full(graph.n, NO_ACTION, dtype=np.int32)
            chosen = core.action >= 0
            self.tags[chosen] = graph.act_tag[core.action[chosen]]
            self.values = core.value
            self.n_solved = len(self.states)
            self.stats.rounds += 1
            lower = float(core.value[0]) * (1.0 - core.certificate.bound)
            root = float(core.value[0])
            if self._last_root is not None and math.isfinite(root) and self._last_root > 0:
                fall = (self._last_root - root) / self._last_root
                self.stats.largest_fall = max(self.stats.largest_fall, fall)
                error, before = core.certificate.bound, self._last_error
                # two solves certified to 1e-6 on a bound certified to 1e-6 are held by FALL_LIMIT as before; a solve certified to more (a search
                # with a gap, #867) may put its root that much lower without any fall of the exact `L(root)`, and a bound taken with a larger error
                # may fall by its slack where a tip is replaced by its offers
                if self.guard and fall > FALL_LIMIT + self.bound_slack + (error + before if max(error, before) > ACCEPT_BOUND else 0.0):
                    raise BoundError(
                        f"the lower bound fell by {fall:.2%} from one round of the search to the next, which a consistent bound never does: "
                        "it cannot be trusted for a cut (a declared block invariance may be wrong)"
                    )
            self._last_root, self._last_error = root, core.certificate.bound
            self.stats.lower_history.append(lower)
            if not math.isfinite(root):
                raise NoPolicy("no policy of the offers reaches the goal from the start", states=len(self.states))
            self._beaten(lower, began)
            reach = policy_reach(graph, core.action, 0)
            acting = reach[core.action[reach] >= 0]
            fake = acting[graph.act_tag[core.action[acting]] == FAKE]
            used = resident_mb()
            if used is not None:
                self.stats.peak_mb = max(self.stats.peak_mb or 0.0, used)
            self.say(
                f"round {self.stats.rounds}: L(root) {root!r}, {len(fake):,} tips of {len(acting):,} acting states, {len(self.states):,} known, "
                f"{self.stats.expanded:,} expanded, {self.stats.realized:,} realized ({time.perf_counter() - began:.0f} s)"
            )
            self.say(
                f"  totals: build {self.stats.build_seconds:.0f} s, solve {self.stats.solve_seconds:.0f} s, expand {self.stats.expand_seconds:.0f} s; "
                f"this solve {time.perf_counter() - mark:.1f} s on {graph.n:,} nodes, {graph.num_actions:,} actions, {graph.num_edges:,} edges stored: "
                + ", ".join(f"{name} {amount:.4g}" if isinstance(amount, float) else f"{name} {amount}" for name, amount in sorted(info.items()))
            )
            for words in solve_info_records(self.stats.solve_info, names=[name for name, amount in info.items() if isinstance(amount, Mapping)]):
                self.say(f"  {words}")
            if not len(fake):
                self.stats.touched = len(self.states)
                self.upper = min(root * (1.0 + core.certificate.bound), self.upper if self.upper is not None else math.inf)  # the greedy policy is executable and its value is `root`
                self._stand(lower, began)
                if core.certificate.bound > ACCEPT_BOUND:
                    # every tip is closed, but the solver certifies the values only to more than an exact answer may carry (a plan of very many
                    # steps): the plan is proved within the gap its two figures leave, which `refuse_above` keeps inside the gap of the run
                    upper = root * (1.0 + core.certificate.bound)
                    if not upper <= (1.0 + self.gap) * lower:  # (cannot be for a gap below about 8, with GAP_SHARE a tenth: said, not assumed)
                        raise ConvergenceError(
                            f"the search closed every tip, but the plan's cost is certified only to {core.certificate.bound:.3g}, "
                            f"which leaves it outside the gap of {self.gap:.3g} the run allows",
                            core.certificate.bound,
                        )
                    self.say(f"stop: every tip is closed; the plan costs at most {upper!r}, no plan costs less than {lower!r}: proved within {self.gap:.3%}")
                    return SearchResult(self.states, self.index, self._graph("exact"), lower, False, None, False, self.stats, upper, self.gap)
                return SearchResult(self.states, self.index, self._graph("exact"), lower, True, None, False, self.stats)
            if self.gap > 0.0 and self.gap_after is not None and time.perf_counter() - began >= self.gap_after:
                try:
                    plan, _, upper = self._upper(self._deadline(began, standing=True))
                except Late as late:  # the pricing met the time net (#1516): the net, asked just below, ends the search
                    plan, upper = None, math.inf
                    self.say(f"  the plan in hand could not be priced within the time limit this round: {late}")
                except ConvergenceError:  # the stop waits for an upper figure the solver can certify (#769)
                    plan, upper = None, math.inf
                    self.say("  the plan in hand could not be solved to a certified cost this round: the stop at the gap waits")
                if plan is not None and upper <= (1.0 + self.gap) * lower:
                    self.stats.touched = len(self.states)
                    self._stand(lower, began)
                    self.say(f"stop: the plan costs at most {upper!r}, no plan costs less than {lower!r}: proved within {self.gap:.3%}")
                    return SearchResult(self.states, self.index, plan, lower, False, None, self.p.restart is not None, self.stats, upper, self.gap)
            self._stand(lower, began)
            stopped = self._net(began) or self._give_way()
            if stopped is not None:
                break
            mark = time.perf_counter()
            polled = said = mark
            tips = fake.tolist()
            self.ahead.making = 0.0
            count = 0 if self.counted else self.ahead.workers_for(len(tips))
            # the wait on a window asks what this process asks between two tips (the round's own limit, not the first plan's chain's)
            ask = None if self._kernel_ask() is None else lambda: self._net(began, states=False)
            pool = self._round = Round(self, tips, self.ahead, count, ask=ask, memory_mb=self.net.memory_mb) if count else None
            if pool is None:
                self.ahead.processes = 1
            walked = 0
            try:
                for i in tips:
                    if pool is not None:
                        self._memo_at = pool.at(walked, i)
                    walked += 1
                    if not self.expanded[i]:
                        self.expand(i)
                    self.realize(i, force=True)
                    self.p.release()
                    if self.net.pieces is not None and self.net.states is not None and len(self.states) >= self.net.states:  # a count: asked at every state, the same on any machine (#1101)
                        stopped = self._net(began, memory=False)
                        break
                    if time.perf_counter() - polled >= POLL_SECONDS:  # a round can expand tens of thousands of states: the net is asked inside it too (#626)
                        polled = time.perf_counter()
                        if pool is not None and self.net.memory_mb is not None:  # the workers are stopped before their memory stops the search
                            pool.give_room(self.net.memory_mb)
                        # here, where the clock polls, a states net is asked only beside a time or memory net (the run is on the clock anyway): a
                        # count alone (`Budget.in_states`) is asked above, at every state, so that it does not depend on the machine's speed
                        stopped = self._net(began, states=self.net.seconds is not None or self.net.memory_mb is not None)
                        if stopped is None and (inside := getattr(self.net.give_way, "inside", None)) is not None:
                            stopped = inside()  # the caller's share, asked inside the walk too (`_rounds.Share.inside`, #2259)
                        if stopped is not None:
                            break
                        if polled - said >= SAY_SECONDS:
                            said = polled
                            self.say(f"  round {self.stats.rounds + 1}: {walked:,} of {len(tips):,} tips walked, {len(self.states):,} known, {self._held_words()} ({polled - began:.0f} s)")
            except MemoryNet as stop:
                stopped = str(stop)
                self.kernels.room = None  # the stop's own plan is solved over what the search holds
            except _Cut as cut:  # the count's net, met inside the making of a kernel (#1105): the round ends as at the net, its plan in hand
                stopped = cut.reason
                self.p.release()
            finally:
                self._memo_at = self._round = None
                if pool is not None:
                    pool.close(walked)
                self.ahead.end_round(walked)
            self.stats.expand_seconds += time.perf_counter() - mark
            if stopped is not None:
                # said, as every other stop is: the round's walk ends here and the plan of the rounds before it is the search's (#1076)
                self.say(f"  round {self.stats.rounds + 1}: its walk stopped after {walked:,} of {len(tips):,} tips, {len(self.states):,} known, {self._held_words()}: {stopped}")
                break
        self.stats.touched = len(self.states)
        if not self.stats.rounds:
            lower = float(self.lb[0])  # the net ended the first plan's chain before any round: the start's own bound is the lower figure
        try:
            if self.held is not None and self._late is not None and self._late[0] == self._grown():
                # this graph's pricing already ran to the time limit, and a plan was priced before it: that plan is the answer, and the stop does
                # not spend its share past the net on the same graph again (#1566: R17 spent 204 s past its net re-pricing a graph that had taken
                # 507 s to the net, and kept the plan priced before it anyway)
                raise Late(f"{self._late[2]} (the same graph, not priced again at the stop)", 0.0, "the pricing")
            self._roomless()
            plan, _, upper = self._upper(self._deadline(began, final=True))
        except ConvergenceError as error:  # the plan of a stopped search over a big, stiff graph can be beyond what the solver certifies, or its pricing met the time net (`Late`, #1516)
            if self.held is not None:  # an earlier plan was certified: it is the answer (OR-33), over the states it knew
                plan, upper = self.held
                self.stats.held_why = "time" if isinstance(error, Late) else "memory" if isinstance(error, Roomless) else "certified"
                how = (
                    "priced within the time limit" if isinstance(error, Late)
                    else "priced within the memory limit" if isinstance(error, Roomless)
                    else "solved to a certified cost"
                )  # fmt: skip
                self.say(f"  the plan in hand at the stop could not be {how} ({error}): the last plan that could is kept, at most {upper!r}")
                self._stand(lower, began)
                known = plan.n
                index = {state: i for state, i in self.index.items() if i < known}
                return SearchResult(self.states[:known], index, plan, lower, False, stopped, self.p.restart is not None, self.stats, upper, None, True)
            raise NoPolicy(
                f"the search stopped ({stopped}) and the plan it had found over {len(self.states):,} states "
                + ("could not be priced within the time limit" if isinstance(error, Late) else "cannot be solved to a certified cost")
                + f" ({error}); "
                f"it had looked at {self.stats.expanded:,} of them and no plan costs less than {lower:,.6g} (the lower bound of the whole graph)",
                stopped=stopped, lower=lower, states=len(self.states),
            ) from error
        if not math.isfinite(upper):
            if self.p.restart is None:
                raise NoPolicy(
                    f"the search stopped ({stopped}) before any policy closed, and the start item is given, so there is no restart to fall back on; "
                    f"it had looked at {self.stats.expanded:,} of {len(self.states):,} states and no plan costs less than {lower:,.6g}",
                    stopped=stopped, lower=lower, states=len(self.states),
                )
            raise NoPolicy(
                f"the search stopped ({stopped}) before any policy that can be executed was found: it had looked at {self.stats.expanded:,} of {len(self.states):,} states "
                f"and no plan costs less than {lower:,.6g} (the lower bound of the whole graph)",
                stopped=stopped, lower=lower, states=len(self.states),
            )
        self._stand(lower, began)
        return SearchResult(self.states, self.index, plan, lower, False, stopped, self.p.restart is not None, self.stats, upper, None)


def add_solve_info(totals: dict, info: Mapping) -> None:
    """Adds one solve's `info` into `totals` (`SearchStats.solve_info`), by the kind of each value, never by its name (#1468): a number is summed; a
    string names an event, counted as `name_value`; None is a figure the solver did not measure (a graph solved whole in its first evaluation) and is
    skipped; a mapping is a record of what one solve met (`linear_limit`: an evaluation taken at the limit of its method, with its states, residual,
    amplification and why), kept as one record over the rounds: `solves` counts the solves that held it, each number of it is the worst (largest)
    any of them said, each other value the last one said; anything else (a list, a set) is counted, as the solves that held it.
    A dict was summed as a number until #1468, which ended a long run with a TypeError and lost its plan."""
    for name, amount in info.items():
        if amount is None:
            continue
        if isinstance(amount, str):
            name, amount = f"{name}_{amount}", 1
        if isinstance(amount, Mapping):
            record = totals.get(name)
            record = dict(record) if isinstance(record, Mapping) else {}
            record["solves"] = record.get("solves", 0) + 1
            for field_name, value in amount.items():
                if field_name == "solves":
                    continue
                if _summable(value) and _summable(record.get(field_name)):  # a figure that is not a number (nan) is the worst: it stays
                    before = record[field_name]
                    record[field_name] = value if value != value else before if before != before else max(before, value)
                else:
                    record[field_name] = value
            totals[name] = record
        elif _summable(amount):
            before = totals.get(name, 0)
            totals[name] = before + amount if _summable(before) else amount
        else:
            totals[name] = (totals.get(name, 0) if _summable(totals.get(name, 0)) else 0) + 1


def _summable(value) -> bool:
    return isinstance(value, numbers.Number) and not isinstance(value, complex)


def solve_info_records(totals: Mapping, names: Iterable[str] | None = None) -> list[str]:
    """The records of `totals` (`add_solve_info`) in words, one line each, for the run's report: how many solves held it and the worst of each number,
    e.g. "linear_limit in 3 solves: worst states 412, residual 2.1e-09, amplification 4.4e+05; last why: ..." (of `names` only, when given)."""
    lines = []
    for name in sorted(totals if names is None else names):
        record = totals.get(name)
        if not isinstance(record, Mapping):
            continue
        figures = [(field_name, value) for field_name, value in record.items() if field_name != "solves" and _summable(value)]
        others = [(field_name, value) for field_name, value in record.items() if field_name != "solves" and not _summable(value)]
        words = f"{name} in {record.get('solves', 0):,} solves"
        if figures:
            words += ": worst " + ", ".join(f"{field_name} {value:,}" if isinstance(value, numbers.Integral) else f"{field_name} {value:.3g}" for field_name, value in figures)
        if others:
            words += "; last " + ", ".join(f"{field_name}: {value}" for field_name, value in others)
        lines.append(words)
    return lines


def slack_of(error: float) -> float:
    """How far, relative to its offers, a bound whose values were lowered by a certified relative `error` can stand above them: `(1 + e) / (1 - e) - 1
    = 2e / (1 - e)` (the values off by `e` either way), and no limit for an error of 1 or more (the values are then 0, #830). It was `3e`, which holds
    only below `e = 1/3`; divine-roll-limits/large's bound is certified to 0.577."""
    return 2.0 * error / (1.0 - error) if error < 1.0 else math.inf


def figure_error(gap: float, gap_after: float | None) -> float:
    """The certified error above which a solve of a search is refused: the solver's `ACCEPT_BOUND` for the exact search, and `GAP_SHARE` of the gap
    for a search that stops at a gap (never less than `ACCEPT_BOUND`). See the module text, "The solver's error under a gap"."""
    return max(ACCEPT_BOUND, GAP_SHARE * gap) if gap > 0.0 and gap_after is not None else ACCEPT_BOUND


class NoPolicy(ValueError):
    """The search found no policy that reaches the goal (or none before a net stopped it, with no restart to complete it). `stopped` is the
    net's words when a net stopped it (it found none yet, it did not prove there is none), with `lower`, the figure no plan costs less than.
    `states` is the states the search knew when it ended, which a run counted in states counts (`_rounds.StatesMeter`, `Clock.spend`, #1101)."""

    def __init__(self, message: str, *, stopped: str | None = None, lower: float | None = None, states: int = 0) -> None:
        super().__init__(message)
        self.stopped = stopped
        self.lower = lower
        self.states = states


class Roomless(ConvergenceError):
    """The pricing of the plan in hand after a stop would pass the memory net (`Search._roomless`, #2243): read as a pricing that could not be
    made, so the last plan priced is the answer."""

    def __init__(self, message: str) -> None:
        super().__init__(message, math.inf)


class MemoryNet(Exception):
    """The kernel arrays' next growth would pass the memory net (`Search._room_check`, #839): the search stops as at any net, with its words."""


def reaches(beaten_at: float, lower: float, within: float = 0.0) -> bool:
    """The search's rule for "beaten" (`Search._beaten`): a certified lower figure `lower` of every plan of some offers reaches the certified
    upper figure `beaten_at` of a plan in hand, to the solver's certified 1e-6 (OR-32), or within the gap `within` when the stop at the gap applies
    (OR-39): a plan of those offers can then save nothing the run asks for. `_envelope_plan.closes_at` and `_rounds` (a stopped round read
    against the final plan, #1559) ask the same rule."""
    return math.isfinite(lower) and beaten_at <= (1.0 + within) * (1.0 + ACCEPT_BOUND) * lower


class Beaten(Exception):
    """The search ended because no plan of its offers can cost less than the plan its caller holds (`Search(beaten_at=...)`): `lower` is the
    certified figure no plan of them costs less than; `within` is the gap setting when that figure reached the held plan only within it, else None."""

    def __init__(self, lower: float, within: float | None = None) -> None:
        super().__init__(f"no plan costs less than {lower!r}")
        self.lower = lower
        self.within = within
        self.states: int | None = None  # the states the search knew when it ended, set where it is raised


__all__ = [
    "CONSISTENCY_LIMIT", "FAKE", "FALL_LIMIT", "GAP_SHARE", "Beaten", "MemoryNet", "BoundError", "figure_error", "Net", "NoPolicy", "Problem", "Refused", "Search", "SearchResult", "SearchStats", "Standing",
    "add_solve_info", "reaches", "resident_mb", "solve_info_records",
]  # fmt: skip
