"""The envelope search on a plan: the crafting problem of `_envelope.Search`, solved to a `PackedResult` (ticket #377, OR-12, OR-13).

`CraftingProblem` fills the generic search from the `Abstraction`, the priced offers and the walk-free bound of #497 (`_pattern_bound`):

* `lower(state)` is the value of the state's key in the optimistic model (less the solver's certified error): at most the exact cost of every state
  with that key;
* `candidates(state)` are the offers the walk would offer there (the corrupting and quality prunings of `_prune.keyed_offers`, the restart not at the
  start), each with the least backup of its abstract actions at the state's key under the lowered values: at most the exact `Q*` of the offer at the
  state (the per-offer statement `tests/test_abstraction_pattern.py` checks against every member of a key). An offer the model has no abstract action
  for at the key is one no member of the key can take, so the state cannot take it; the restart is the exception the model does not list at the
  start's own key, so it is always a candidate, with the start's bound as its own;
* `kernel_key` and `kernel` are the abstraction's, with a refusal (`NotApplicableError`, or a model gap `OutOfScopeError`, which is noted in
  `abstraction.gaps` as the walk notes it) raised as `Refused`.

`envelope_result` runs the search, solves the graph it ended with exactly (`_packed.solve_walked`: merge, policy iteration, certificate, the lumped chain
the report and the risk read) and returns the `PackedResult` that `make_plan` takes from the packed walk, with the search's numbers in `info["envelope"]`.
`envelope_limits` is the `Limit` the report shows: which cut ran and what it guarantees (OR-13).

The search ends in one of three ways, and `EnvelopeInfo` says which (ticket #826, OR-32, OR-39, OR-33): *exact* (the plan is proved the cheapest); *at a
proved gap* (`within`: the plan is proved to cost at most that share more than the cheapest); *stopped by a net* (`stopped`: the
best plan found, with the gap that was proved). In all three the mean shown is the mean of the plan returned: the graph the search ended with is
solved again here, and that solve, not the search's upper figure, is the mean shown. Of an exact search it is certified to the solver's 1e-6 (the
"exact mean" of OR-32) or the plan is refused. Of the other two it is certified to `EnvelopeInfo.mean_error`, which a plan of very many steps can
leave above 1e-6 (#867), and nothing printed of such a plan calls its mean exact: the gap and the interval are taken from `certified_upper`, the
mean with its certified error added, against `lower`, the bound with its error taken off, so the gap stated holds every error its figures carry
(the reading of OR-32 of 2026-11-14 in `docs/owner-rules.md`).
"""

import dataclasses
import math
import time
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass

import numpy as np

from crafting_system import parallel
from crafting_system.abstraction import PRUNED_CORRUPTING, PRUNED_IMPRINT, PRUNED_QUALITY, Abstraction, CompressedState, integer_weights
from crafting_system.abstraction._pattern import CHOICE, OUTRUN, PACE, QUARTER, SINK, Pace, Pattern, Room
from crafting_system.actions import NotApplicableError, OutOfScopeError
from crafting_system.solver import ConvergenceError, solve_packed

from . import _limits
from ._envelope import ACCEPT_BOUND, BoundError, Net, NoPolicy, Refused, Search, Standing, figure_error, reaches, resident_mb, solve_info_records
from ._limits import Limit, claim
from ._offer_floor import OTHER, OUTSIDE
from ._offers import RESTART, BuyStartItem, PricedOffer, WipeToStart, restarts_at
from ._packed import PackedResult, Walked, solve_walked
from ._pattern_bound import PatternBound, lowering, pack_pattern_model, pattern_lower_bound, pattern_offers
from ._prune import corrupting_offer_pruned

RESTART_KEY = ("restart",)


def _expected(model, values: np.ndarray) -> np.ndarray:
    """The value of each pushed kernel of `model` under `values` (the keys', the sink last: the successor `SINK`, -1, of a float kernel is the
    model's last state, the goal that costs nothing, `_pattern_bound`, `close_state`), in expectation."""
    sink = len(model.keys)
    expected = np.empty(len(model.kernels), dtype=np.float64)
    for j, (successors, weights) in enumerate(model.kernels):
        total = sum(weights)
        chance = np.array([w / total for w in weights])  # int / int is exact to one rounding, whatever the size
        expected[j] = float(chance @ values[[sink if key == SINK else key for key in successors]])
    return expected


class CraftingProblem:
    """The crafting plan as a `_envelope.Problem` (see the module text)."""

    def __init__(
        self,
        abstraction: Abstraction,
        start: CompressedState,
        offers: Sequence[PricedOffer],
        bound: PatternBound,
        *,
        prune_corrupting: bool = True,
        goal: Callable[[CompressedState], bool] | None = None,
    ) -> None:
        self.ab = abstraction
        # `goal`: the states that end the search, when they are fewer than the abstraction's goal states (a donor's want, `_awakener`, #832). The
        # bound stays a lower bound (fewer goal states never cost less), and a key the model calls a goal is a tip: its offers keep their floors
        self.goal = goal
        self.start = start
        self.offers = tuple(offers)
        self.prune_corrupting = prune_corrupting
        self.pattern = Pattern(abstraction, tags=bound.model.keys[0].tags is not None)
        model = bound.model
        self.index = model.index
        self.floors = bound.floors
        table = bound.table  # the missing mods' table (`_missing_mods`, #1496): read per state, only for the very offers it was built from
        self.table = table if table is not None and table.off is None and table.serves(self.offers) else None
        self.in_model = frozenset(bound.positions)  # the offers the model holds; the others have a floor and no abstract action (`_pattern_bound`)
        self.holds = bound.holds  # an offer of the model held at some keys only has no abstract action at the others (#1325)
        self.narrow = bound.narrow  # those offers, by key (`_packed_rows.Held.offers_at`): `candidates` reads a key's once
        self.tip = [not built for built in model.expanded] if model.expanded else [False] * len(model.keys)  # keys the build did not reach
        # the state of the ruined keys, once built with its restart row (`abstraction._pattern`, "The ruined keys", #1367): a state of it is offered the
        # restart alone, exactly (no plan from it reaches the goal without the restart, and the restart at once costs its value)
        ruined = model.ruined
        self.ruined = ruined if ruined is not None and not self.tip[ruined] and model.actions[ruined] else None
        if goal is not None:
            self.tip = [tip or is_goal for tip, is_goal in zip(self.tip, model.goal)]
        raw = np.asarray(bound.value, dtype=np.float64)
        factor = lowering(bound.error_bound)  # lowered by what the solver cannot certify (to 0 where it certifies nothing, #830)
        values = raw * factor if factor > 0.0 else np.where(np.isinf(raw), raw, 0.0)
        self.values = values
        # the model's rows, read a key at a time (`lowest`): the search reads one key's backups at a state, so they are not held for every key
        # (#1366: R04's 176,625 keys held 14.2 million of them in one dict a key, 759 MB, and as many again on a stopped build, `_closed`)
        self.rows = model.actions
        self.position_of = np.asarray(bound.positions, dtype=np.int64)  # the model's offer index -> its position in `offers`
        self.cost_of = np.array([self.offers[position].cost for position in bound.positions], dtype=np.float64)  # and its cost
        self.expected = _expected(model, values)  # the lowered value of each pushed kernel of the model, in expectation
        self._lowest: tuple | None = None  # the last key `lowest` read, with what it read it under, and its answer
        self.restart = next((p for p, priced in enumerate(self.offers) if isinstance(priced.offer.action, BuyStartItem)), None)
        # a re-buy is legal at every state but the start; the wipe of a given start only where one Orb of Scouring gives it back (#1691)
        self.restart_everywhere = self.restart is None or not isinstance(self.offers[self.restart].offer.action, WipeToStart)
        self.start_lower = float(values[0])  # key 0 is the start's
        self.keys_missing = 0
        self.bound_error = float(bound.error_bound)  # what the values below are lowered by: the search's consistency guard allows for it above 1e-6 (#867)
        self._last_key: tuple[CompressedState, int | None] | None = None
        self._own: set[int] = set()  # the positions whose `la` the last `candidates` read from the key (`split_candidates`)
        self.closed_start: float | None = None  # the closed model's value of the start key, when the first plan follows it (#948)
        if goal is None:  # the search's walk toward the goal reads the target's own goal; a donor's want has none of its own (#1142)
            self.distance = abstraction.unmet
        if not bound.complete:
            self._closed(model, bound)
        # a build a net stopped with no closed order (its model reaches the goal from no start): the least-`la` chain is the cheapest offer at every
        # state and reaches no goal (R20: 577,074 states, R24: 750,477 and the whole time net, #1142), so the search walks toward the goal instead
        self.reach_first = not bound.complete and getattr(self, "first_choice", None) is None

    def _closed(self, model, bound: PatternBound) -> None:
        """The first plan's order on a bound whose build a net stopped (#948, `_envelope`, "A blind bound"): the model solved on what the build
        finished, with no floor action (a tip, and an offer held only by its floor, is a dead end), and at each key, for each offer, the least
        backup of its abstract actions under those values. Not a bound of anything: only the order in which the first plan tries the offers.
        Where that model reaches the goal from no start (it has nothing finished there), the first plan keeps the least `la`."""
        graph = pack_pattern_model(model, pattern_offers([self.offers[p] for p in bound.positions]), None)
        try:
            closed = np.asarray(solve_packed(graph, refuse_above=math.inf).value, dtype=np.float64)
        except ConvergenceError:  # an order is all it would give: without it the first plan takes the least `la`, as on a finished build
            return
        if not math.isfinite(float(closed[0])):
            return
        self.closed_expected = _expected(model, closed)  # pack_pattern_model's last state is the goal the sink successor (-1) stands for
        self.closed_start = float(closed[0])
        self.first_choice = self._closed_choice

    def _closed_choice(self, state: CompressedState) -> list[int]:
        """The offers of `state` by the closed model's backup, least first (an offer with none is left out); the restart at its price and the start's
        closed value. An empty list where the closed model sees no way to the goal: the search leaves the state to the restart (`Search._first_choice`)."""
        k = self._key(state)
        found = {} if k is None else self.lowest(k, self.closed_expected, finite=True)
        ranked = sorted((q, position) for position, q in found.items())
        if self.restart is not None and self.restart not in found and self.restarts_at(state):
            ranked.append((self.offers[self.restart].cost + self.closed_start, self.restart))
            ranked.sort()
        return [position for _, position in ranked]

    def restarts_at(self, state: CompressedState) -> bool:
        """Whether the restart can be used at `state` (`_offers.restarts_at`): a re-buy at every state but the start, a wipe where one Orb of
        Scouring gives the start back (#1691). The search puts the restart at a tip only where this holds."""
        return self.restart is not None and restarts_at(self.ab, self.offers[self.restart].offer.action, state, self.start)

    def lowest(self, k: int, expected: np.ndarray, finite: bool = False) -> dict[int, float]:
        """Offer position -> the least backup of key number `k`'s abstract actions for that offer (its cost plus the `expected` value of its
        kernel), read off the model's packed row (`_packed_rows.Rows`); with `finite`, a backup that is not finite is left out. A step of a
        relaxed draw (`CHOICE`) is no offer of a state."""
        last = self._lowest
        if last is not None and last[0] == k and last[1] is expected and last[2] == finite:  # `candidates` and then `first_choice` read the same key
            return last[3]
        rows = self.rows
        a, b = int(rows.ptr[k]), int(rows.ptr[k + 1])
        index, kernel = rows.offer[a:b], rows.kernel[a:b]
        offer = index != CHOICE
        if not offer.all():
            index, kernel = index[offer], kernel[offer]
        q = self.cost_of[index] + expected[kernel]  # each a float sum of the same two floats as `cost + expected[kernel]`
        found: dict[int, float] = {}
        for position, backup in zip(self.position_of[index].tolist(), q.tolist()):
            if finite and not math.isfinite(backup):
                continue
            if position not in found or backup < found[position]:
                found[position] = backup
        self._lowest = (k, expected, finite, found)
        return found

    def is_goal(self, state: CompressedState) -> bool:
        return self.ab.is_goal(state) if self.goal is None else self.goal(state)

    def _key(self, state: CompressedState) -> int | None:
        last = self._last_key
        if last is not None and last[0] is state:  # `candidates` and then `first_choice` ask for the same state's key
            return last[1]
        k = self.index.get(self.pattern.key(state))
        self._last_key = (state, k)
        return k

    def _klass(self, state: CompressedState) -> int:
        return OTHER if self.floors is None else self.floors.klass(state.flags, state.fractured, state.status, state.imprints, state.slots)

    def lower(self, state: CompressedState) -> float:
        k = self._key(state)
        if k is None:
            self.keys_missing += 1  # the model never reached this key: the floor of the offers' class (0 outside it) is a bound that needs no model
            return self._at(state)
        return max(float(self.values[k]), self._at(state))

    def _at(self, state: CompressedState) -> float:
        """The floor of the state's class (`OfferFloors.at`): rho outside E in the start's shape, rho_S in the claim of another known shape, else 0;
        raised to the missing mods' table at this one state (`_missing_mods`: h(phi(state)) <= V*(state), never a figure of a class of states)."""
        floor = 0.0 if self.floors is None else self.floors.at(self._klass(state))
        return floor if self.table is None else max(floor, self.table.lower(state))

    def split_candidates(self, state: CompressedState) -> tuple[list[tuple[float, int]], list[tuple[float, int]]]:
        """`candidates` in two parts (#1337): the offers whose `la` the state's key of the model gives, and the rest, whose `la` is the offer's
        price, its floor of the state's class or the restart's: the same at every state that prunes the same offers, so the search holds one copy
        of them for all those states (`_envelope.Search.intern_offers`). A part only says what is likely shared: the search shares by content."""
        out = self.candidates(state)
        own = self._own
        return [entry for entry in out if entry[1] in own], [entry for entry in out if entry[1] not in own]

    def listing(self, state: CompressedState) -> tuple[Hashable, list[tuple[float, int]], list[tuple[float, int]], list[tuple[str, str]]]:
        """`split_candidates` in a pool worker (`_ahead`, #1340): the floors' version it read, its two parts, and the prunings it would have
        written, kept aside for the parent (`relisted`)."""
        with self.ab.prunings.held() as notes:
            own, rest = self.split_candidates(state)
        return self.listing_version(), own, rest, list(notes)

    def listing_version(self) -> Hashable:
        """What a listing reads that the search changes (the offers' floors `tighten` lifts): a listing of another version is not taken."""
        return None if self.floors is None else self.floors.version()

    def relisted(self, notes: Sequence[tuple[str, str]]) -> None:
        """Write the prunings of a listing a worker made (`listing`), as `split_candidates` here would have written them."""
        for label, why in notes:
            self.ab.prunings.note(label, why)

    def candidates(self, state: CompressedState) -> list[tuple[float, int]]:
        k = self._key(state)
        found = None if k is None or self.tip[k] else self.lowest(k, self.expected)
        narrow = self.narrow
        here = set(narrow.offers_at(k).tolist()) if found is not None and narrow else ()  # the offers held at some keys only that this key holds
        klass = self._klass(state)
        least = 0.0 if self.table is None else self.table.lower(state)  # Q*(state, a) >= V*(state) >= the table's figure at the state (#1496)
        out: list[tuple[float, int]] = []
        own = self._own = set()  # the positions whose `la` the key gave (`split_candidates`)
        for position, priced in enumerate(self.offers):
            action = priced.offer.action
            restart = isinstance(action, BuyStartItem)
            if priced.label == RESTART and state == self.start:
                continue
            if restart and not restarts_at(self.ab, action, state, self.start):
                continue  # a wipe one Orb of Scouring cannot make here (`WipeToStart`, #1691)
            if k is not None and k == self.ruined and not restart:
                continue  # a ruined key: every other offer leads to the restart all the same, at a cost (its value is the restart's backup)
            if self.prune_corrupting and corrupting_offer_pruned(self.ab, priced, state):
                self.ab.prunings.note(priced.label, PRUNED_CORRUPTING)
                continue
            if not restart and self.ab.quality_offer_pruned(state, action):
                self.ab.prunings.note(priced.label, PRUNED_QUALITY)
                continue
            if not restart and self.ab.imprint_offer_pruned(state, action):
                made = getattr(action, "made_label", None)  # the imprint as a player buys it: one beast, no slot number (#2008)
                self.ab.prunings.note(made() if made is not None else priced.label, PRUNED_IMPRINT)
                continue
            if restart:
                low = priced.cost + self.start_lower
            elif found is None or position not in self.in_model or (position in narrow and position not in here):  # `PatternBound.holds`, read once a key
                low = priced.cost  # no abstract action to read (the model did not build it at this key, #1325): the offer's own cost, or its floor below
            elif position in found:
                low = found[position]
                own.add(position)
            else:
                continue  # the model holds the offer and no member of the key can take it
            if self.floors is not None:
                low = max(low, self.floors.lower(position, klass))  # a floor of the same class as the state's: the bound of the state (`lower`) never exceeds the least of these
                if low == math.inf:
                    continue  # refused at this state (an unopened listing takes the draw alone)
            out.append((max(low, least), position))
        return out

    def tighten(self, state: CompressedState, position: int, best: float) -> float | None:
        """The offer's own floor at `state`, its chance worked out until the floor is above `best` (`_offer_floor.OfferFloors.tighten`); None without
        the offers' floors. Only a reroll of the start's shape has a chance to work out: any other offer keeps the floor `candidates` gave it."""
        if self.floors is None or isinstance(self.offers[position].offer.action, BuyStartItem):
            return None
        found = self.floors.tighten(position, self._klass(state), best)
        return found if self.table is None else max(found, self.table.lower(state))

    def cost(self, position: int) -> float:
        return self.offers[position].cost

    def kernel_key(self, state: CompressedState, position: int) -> Hashable | None:
        action = self.offers[position].offer.action
        if isinstance(action, BuyStartItem):
            return RESTART_KEY
        try:
            return self.ab.kernel_key(state, action)
        except NotApplicableError:
            raise Refused from None
        except OutOfScopeError as gap:
            self.ab.gaps.note(self.offers[position].label, state, gap)
            raise Refused from None

    def kernel(self, state: CompressedState, position: int) -> dict[CompressedState, int]:
        action = self.offers[position].offer.action
        if isinstance(action, BuyStartItem):
            return {self.start: 1}
        try:
            return integer_weights(self.ab.kernel(state, action))
        except NotApplicableError:
            raise Refused from None
        except OutOfScopeError as gap:
            self.ab.gaps.note(self.offers[position].label, state, gap)
            raise Refused from None

    def prime(self, state: CompressedState, positions: Sequence[int]) -> int:
        """Make the exact distributions of these offers at `state` in the process pool (ticket #250, #626); returns how many it made (0 with one worker, no `fork`, or all made)."""
        return self.ab.prime(
            [(state, self.offers[position].offer.action) for position in positions if not isinstance(self.offers[position].offer.action, BuyStartItem)]
        )

    def release(self) -> None:
        self.ab.release_prepared(keep_erased=True)  # the pairs many states share stay (#827)

    def memos(self) -> int:
        """How many label distributions the abstraction keeps (`Abstraction.memo_count`): what a round's line says beside the memory (#1076)."""
        return self.ab.memo_count()


# the part of a round's share the search of a round with a plan in hand keeps on the clock, whatever its bound's build takes (#1944, OR-39,
# OR-40): a stop-and-say-so setting under OR-12, not a measure. Before a round neither stage's need is known, and a build that takes the whole
# share leaves the search none (R24's Exalted round on a server at load 15: a build cut at its share of 108 s, a search of 0 s, and the plan
# of the round before kept, 51,531 c for about 14,490 c). Half is the split that loses at most half of what either stage could have had. It is
# a part of the share, and the share a part of the machine's own limit, so a slower machine gives its search the same part of its seconds. The
# minimum comes first from the room the rounds after lend a nearly done build (`Net.late`, `abstraction._pattern.Room.keep`); only where that
# room is short of it (the last round) does it come off the build's own net. A run counted in states is not touched: its build counts pieces,
# not states, and its search keeps its whole states net already
SEARCH_KEEPS = 0.5
SEARCH_PER_BUILD = 3.0  # the search after a build takes at least this many times the build's time: measured 3.7 (R04: build 99 s, search 364-510 s) and 6.2 (R14: 37 s, 231-238 s), research note 2026-11-13-planning-speed, section 1; rounded down


def build_stop(net: Net | None, began: float) -> Callable[[], str | None] | None:
    """The net of the bound's build (OR-12): a quarter of the time net, and the memory net as it is (the state net counts the search's states).

    `began` is the clock reading when `envelope_result` started. The build asks it between two pieces of its work (two offers, or before a solve of
    its model); it returns the reason once one is reached. The plan comes from the search after the build, so the build keeps room for it: it stops
    when the time left is at most `SEARCH_PER_BUILD` times the time it has taken, which is the same as a fixed share of a quarter of the time it was
    given: a hand-set stop-and-say-so net under OR-12, set from the search/build ratio on R04 (3.7) and R14 (6.2) and checked on R08, not a measure
    of this build. A build that ends earlier leaves the search all the rest. This replaced `BUILD_SHARE = 0.5` (#825): on
    R08 at the prices of 2026-11-10 a build that left the search 103 s gave a plan of 33,755 Chaos where a search given 266 s gave 2,236, on the same
    lower figure (heavy runs 43358114571, 43358085172).

    A search that begins with a plan in hand (`Net.held`, a round of `_rounds` after the first plan, #1099; for a plan a stopped search walked to,
    `Net.walked`, see the last paragraph) needs no room kept: the room is for
    the search to make a plan, and the answer holds one already. Its build stops only at the search's net, so a round's short share does not
    cut it at a quarter before it is complete (R11's Exalted round: a share of about 20 s, a build of about 6 s, cut at 5 s). On the clock its
    time still comes off the round's search (`envelope_result`): a build that takes the whole share leaves that search no time, and the
    round ends stopped with the build's lower figure and the plan in hand kept (heavy run 44058430778: R11's and R05's rounds whose build
    did not complete in a whole share, where a search on the quarter's bound had made no cheaper plan either). The round's share is unchanged. A run counted in states gives the build
    the pieces of the whole share (`_plan.search_net`), and pieces are not states: the round's search keeps its whole states net.

    Such a build that is nearly done when the share ends finishes, to at most `1 + Net.late` times the share (`BuildStop`,
    `abstraction._pattern.Growth`, #1135): cut there, R11's Exalted round kept 617.28 c on 3 of 4 runners where its finished bound's first
    plan costs 188.03 c. Its search then makes its first plan in what is left of that (`Net.first`) and stops: the time past the share comes
    off the rounds after it, at most half of theirs (`_plan.search_net`), and the last round has none, so the run keeps its net (OR-40).

    **Whether the build will end decides its room, not only the plan in hand (#1224).** Past a quarter of the share the build of a round with
    a plan in hand goes on only while the pace its model grows at ends within that room (`abstraction._pattern.Pace.verdict`), and a plan a
    stopped search walked to (#1142) is in hand like any other: R11's site plan (no guide's actions) had a walked essence plan of 230,524 c,
    its Exalted round's build was cut at 7 of its 27 s on a pace that ends at about 38 s, and the answer kept 617.28 c where the finished
    bound's first plan is 168.03 c (+ 20 c start). A build whose pace ends past its room stops there and leaves its search the rest of the
    share, where it took the whole share and left the search none (R17, R20: #1167); one that grows its model and has no pace yet (its first
    model not solved, or its growth has added no offer) has nothing that shows it will end, and stops at the quarter, whatever the plan in hand (R13's round
    2, #1142; R17's site plan, whose rounds' first models were unsolved after their whole share).

    **A round with no plan in hand and others after it (`Net.blind`, #1268)** builds as any round with no plan in hand does (its quarter of
    the time left). Should its build end before it is complete, its search has the round's share of the time (the time left over the rounds
    left), counted from the search's own start, to make a plan; with none by then the round gives way (`_envelope.YIELDED`, `Net.yield_at`),
    and the rounds after it are tried; a search that holds a plan by then goes on as any round's does once its search holds one
    (`_rounds.Share`). R04's site plan: its fossil sets' round built for its quarter and was not complete, and its search took the 321 s left
    with no plan, so the rounds that hold the guide's methods (essences, the Exalted and the Fracturing Orb) were never tried (#1135, #1193,
    #1256, #1268). The build itself is not cut shorter: R10's and R13's first plans come from a bound not complete that took its whole
    quarter (149 s and 146 s) and then held the plan in seconds; a build cut to the round's share left R10 and R13 with no plan (#1268's
    measurements).
    """
    if net is None or (net.seconds is None and net.states is None and net.memory_mb is None):
        return None
    return BuildStop(net, began)


def room_of(net: Net | None) -> Room | None:
    """What a build with a plan in hand may take (`abstraction._pattern.Room`, #1224), None for a build with no plan in hand."""
    if net is None or not (net.held or net.walked):
        return None
    return Room(late=net.late, quarter=1.0 / (1.0 + SEARCH_PER_BUILD), keep=keeps(net))


def keeps(net: Net | None) -> float:
    """The part of its share the search keeps whatever the build takes (`SEARCH_KEEPS`, #1944): a search with a plan in hand on the clock;
    0 otherwise (no plan in hand: the build keeps its quarter, `SEARCH_PER_BUILD`; a run counted in states: its search keeps its states)."""
    if net is None or not (net.held or net.walked) or net.seconds is None or net.pieces is not None or not net.search_after:
        return 0.0
    return SEARCH_KEEPS


def build_net(net: Net) -> float:
    """The seconds the build of a search with a plan in hand may take before it goes on only nearly done (`Pace.verdict`): its share, or
    the round's room less the search's minimum when that is less (`keeps`, #1944)."""
    return min(1.0, 1.0 + net.late - keeps(net)) * net.seconds


class BuildStop(Pace):
    """The net of the bound's build on the clock (`build_stop`); called, the reason once one is reached, else None.

    The build tells it how far it is (`Pace.grown`, once a solved model lets more offers join, #1135, #1224), and `Pace.verdict` keeps the
    rule: with no plan in hand it stops at the quarter `SEARCH_PER_BUILD` leaves it; with one (`Net.held`, `Net.walked`) past the quarter
    only at a pace that ends within `1 + Net.late` times its seconds, and past its seconds while nearly done: it finishes, and the search
    after it makes its first plan (`Net.first`, `_envelope_run`). `late` says it went past."""

    def __init__(self, net: Net, began: float) -> None:
        super().__init__()
        self.net, self.began = net, began
        self.room = room_of(net)
        self.late = False

    def used(self) -> float:
        """The seconds the build has taken; 0 in a run counted in states, which reads no clock (its pieces net, `Tally`, keeps the pace)."""
        return 0.0 if self.net.seconds is None else time.perf_counter() - self.began

    def __call__(self) -> str | None:
        net = self.net
        if net.seconds is not None:
            spent = self.used()
            cap = net.seconds if self.room is None else build_net(net)
            may = (1.0 + net.late - keeps(net)) * net.seconds  # what a build with a plan in hand may take, nearly done (`Pace.verdict`)
            if self.room is None:
                if spent >= net.seconds:
                    return f"the time limit of {net.seconds:g} seconds was reached"
                if net.seconds - spent <= SEARCH_PER_BUILD * spent:
                    return (
                        f"stopped after {spent:.0f} of the {net.seconds:g} seconds of the time limit, to leave the rest for the search for the plan, "
                        f"which takes several times as long as this count"
                    )
            elif (stop := self.verdict(spent, net.seconds, self.room)) == PACE:
                return (
                    f"stopped after {spent:.0f} of the {net.seconds:g} seconds of the time limit: at the pace its model grew it would need about "
                    f"{self.need:.0f} s, more than the {may:.0f} s it may take, so the rest is left for the search for the plan"
                )
            elif stop == OUTRUN:
                return (
                    f"stopped after {spent:.0f} of the {net.seconds:g} seconds of the time limit, to leave the rest for the search for the plan: "
                    f"its next model was not solved by the time its pace of growth foretold, and with the time it ran over charged to that pace it would "
                    f"need about {self.need:.0f} s, more than the {may:.0f} s it may take"
                )
            elif stop == QUARTER:
                return (
                    f"stopped after {spent:.0f} of the {net.seconds:g} seconds of the time limit, to leave the rest for the search for the plan: its "
                    f"model had not grown past its first, so nothing showed that it would end within the time it may take"
                )
            elif stop is not None:
                limit = (
                    f"the time limit of {net.seconds:g} seconds was reached" if cap >= net.seconds else
                    f"the build's part of the time limit was reached: {cap:.0f} of its {net.seconds:g} seconds, the rest kept for the search for the plan"
                )  # fmt: skip
                return limit + (f", the build having gone on past it to {spent:.0f} s, nearly done" if self.late else "")
            elif spent >= cap:
                self.late = True
        if net.memory_mb is not None:
            used = resident_mb(under=net.memory_mb)
            if used is not None and used >= net.memory_mb:
                return f"the process held {used:,.0f} MB, the limit is {net.memory_mb:,.0f} MB"
        return None


def route_incumbent(route, data) -> Callable[[CompressedState], list[str]]:
    """A given route as the incumbent of the search: at a state, the labels of the offers its matching rules name, in order.

    The search realizes the first that the game allows, so a route that says `skip_refused` falls through to its next rule as `evaluate_route` does;
    where none matches or none applies the incumbent restarts (the "completed route", `cli/_route.py`). A label the search does not offer (a twin
    left out, say) is passed over.
    """

    def choose(state: CompressedState) -> list[str]:
        found: list[str] = []
        for rule in route.rules:
            if not rule.when.matches(state, data):
                continue
            found.append(rule.do)
            if not route.skip_refused:
                break
        return found

    return choose


@dataclass(frozen=True)
class EnvelopeInfo:
    """What the report says of the search (`info["envelope"]` of the `PackedResult`)."""

    exact: bool
    stopped: str | None
    lower: float  # LB: no plan costs less (the start's remaining cost, without the price of the start item)
    upper: float  # U: the plan returned costs this much on average (the mean shown; certified to `mean_error` of itself)
    rounds: int
    touched: int
    expanded: int
    realized: int
    candidates: int
    keys_missing: int
    incumbent: bool
    first_upper: float | None
    bound_keys: int
    bound_seconds: float
    seconds: float
    peak_mb: float | None
    bound_stopped: str | None = None  # why the bound's build ended before it was complete (a net); None for a complete model
    bound_expanded: int = 0  # keys the build expanded (the others were tips with a floor)
    bound_offers: int = 0  # offers the model was built on (the rest are carried by their floors, `_pattern_bound`)
    tightened: int = 0  # (state, offer) pairs the search did not build because the offer's own floor, worked out then, ruled it out (#829)
    within: float | None = None  # the gap setting, when the search ended because the plan was proved within it of the cheapest (OR-32); then `stopped` is None
    restarts: bool = True  # whether the plan of a search that is not exact buys the start item again wherever the search had not looked (False: a given start, whose plan closed)
    first_plan: int = 0  # actions built along the first plan's chain, before the first round
    upper_refused: int = 0  # rounds in which the plan in hand could not be solved to a certified cost, so the stop at the gap waited (#769)
    upper_seconds: float = 0.0
    held: bool = False  # a net's stop kept an earlier plan, because the plan in hand could not be solved to a certified cost
    mean_error: float = 0.0  # the certified relative error of `upper`, the mean shown (the final solve's bound): above 1e-6 only for a plan of very many steps (#867)
    proved_upper: float | None = None  # the search's own certified upper figure of the plan returned (its solve's value with its error added), when it is not exact: what its stop compared
    bound_rounds: int = 1  # models the bound's build solved (more than one when offers joined the model, `_pattern_bound`, #988)
    widening: tuple = ()  # the rounds the offers were searched in (`_rounds.RoundRecord`, #1069); empty for one search over every offer
    bound_pieces: int = 0  # a run counted in states (#1101): the pieces of work the bound's build did (`_pattern_bound.PatternBound.pieces`)
    bound_share: int | None = None  # and the pieces it was given; None for a build on the clock
    reached: int = 0  # actions built walking toward the goal because the first plan's chain reached none (`Search._reach`, #1142)
    memory_kept: tuple[float, float] | None = None  # `SearchStats.memory_kept` (#2243): the net stopped the search to keep room for the stop's pricing
    held_why: str | None = None  # `SearchStats.held_why`: why the plan shown is an earlier one (`held`)
    offered: int = 0  # the actions offered over every round (#1576: "N of the M actions open to this craft"); 0 for one search, whose plan's offers are all of them


def envelope_result(
    abstraction: Abstraction,
    start: CompressedState,
    offers: Sequence[PricedOffer],
    *,
    prune_corrupting: bool = True,
    incumbent: Callable[[CompressedState], Sequence[str]] | None = None,
    net: Net | None = None,
    bound: PatternBound | None = None,
    tolerance: float = 1e-10,
    progress: Callable[[str], None] | None = None,
    guard: bool = True,
    item=None,
    gap: float = 0.0,
    gap_after: float | None = None,
    watch: Callable[[Standing], None] | None = None,
    goal: Callable[[CompressedState], bool] | None = None,
    beaten_at: float | None = None,
) -> PackedResult:
    """Search the graph of `offers` from `start` by the envelope search and solve what it expanded; `info["envelope"]` is an `EnvelopeInfo`.

    `gap` and `gap_after` are the stop at a proved gap (OR-32, OR-39, `_envelope`): once `gap_after` seconds of this call have passed (the bound's build
    counts; the planner passes what is left of the plan's aim, `_plan.search_gap`, #925), the search ends when its plan is proved to cost at most `gap` more than the
    cheapest; `gap` 0 or `gap_after` None is the exact search.
    `watch` is told where the search stands after the first plan and after each round (`_envelope.Standing`: the best plan's cost so far and the
    figure no plan can cost less than). `goal`, when given, is the set of states that end the search in place of the abstraction's goal, a subset of
    it (a donor's want, `_awakener`, #832). `beaten_at` is the certified upper figure of a plan the caller holds (`_rounds`): the search raises
    `Beaten` once no plan of `offers` can cost less (`Search`).

    Raises `OutOfScopeError` when the bound cannot be built for this abstraction (`pattern_refusal`: none since #833, which
    gave the imprints members; a roll limit and a Divine Orb since #830, an unveil offer since #828), `NoPolicy` when no policy reaches the goal, or the net stopped the search before one closed and the start is given, and
    `BoundError` when the bound is shown not to be a consistent lower bound as the search looks further (a state's bound above its offers', or the bound
    of the root falling from one round to the next: `_envelope`, "A guard for the bound"; `guard=False` turns that refusal off, for the tests that plant a
    wrong bound and check that the comparison with the full walk catches what the guard would have refused).
    """
    from . import _packed

    say = progress or _packed.PROGRESS or (lambda _text: None)
    told = parallel.say_to(say)  # a pool that forks fewer workers than asked says so here (#2074)
    try:
        with parallel.memory_net(net.memory_mb if net is not None else None):  # the pool's workers are watched by the memory net too (#626, OR-12)
            return _envelope_run(
                abstraction, start, offers, prune_corrupting, incumbent, net, bound, tolerance, say, guard, item, gap, gap_after, watch, goal, beaten_at
            )  # fmt: skip
    finally:  # said on a refusal too
        parallel.say_to(told)
        if (reason := getattr(abstraction, "prime_stopped", None)) is not None:
            say(f"the side-by-side work was stopped by the memory net ({reason}); the rest was made one at a time")


def beyond_after_build(net: Net, used: float) -> tuple[float | None, int | None, float] | None:
    """`Net.beyond` of the search once its bound's build took `used` of its `net.seconds` (#1641): the room past the search's own seconds
    while its plan falls is what the build left of `1 + late` shares, less those seconds (a build that went past the share leaves less, one
    that took all of `1 + late` shares none); the states room is unchanged (a build counts in pieces, not in states). The search's own seconds
    are at least its minimum (`search_seconds`, #1944), and the room past them is less by as much."""
    if net.beyond is None or net.beyond[0] is None or net.seconds is None:
        return net.beyond
    room = max((1.0 + net.late) * net.seconds - used, 0.0)
    return (max(room - search_seconds(net, used), 0.0), *net.beyond[1:])


def search_seconds(net: Net, used: float) -> float:
    """The seconds of the search after its bound's build and problem took `used` of its share `net.seconds`: what they left, and at least
    `SEARCH_KEEPS` of the share for a search with a plan in hand on the clock (`keeps`, #1944), so a build that took its whole share no longer
    leaves the search 0 s. The search on a build cut at its net is the one it was before, on the same cut bound (a lower figure of what the
    build finished, `_pattern_bound`): it only has time now. Never past the round's room, `1 + late` shares (OR-40): a build that overshot its
    net between two polls, or the closed solve after a cut one, leaves the search what is left of that room, which is at least the minimum
    for a build that kept to its net (`build_net`)."""
    return max(min(max(net.seconds - used, keeps(net) * net.seconds), (1.0 + net.late) * net.seconds - used), 0.0)


def _envelope_run(
    abstraction, start, offers, prune_corrupting, incumbent, net, bound, tolerance, say, guard, item, gap, gap_after, watch, goal=None, beaten_at=None
) -> PackedResult:
    """The body of `envelope_result`, under the run's memory net."""
    began = time.perf_counter()
    if bound is None:
        bound = pattern_lower_bound(
            abstraction, start, offers, progress=say, item=item, stop=build_stop(net, began), refuse_above=figure_error(gap, gap_after),
            pieces=None if net is None else net.pieces, room=room_of(net), closes=closes_at(beaten_at, gap, gap_after, began),
        )  # fmt: skip
    built = time.perf_counter()
    expanded = sum(bound.model.expanded) if bound.model.expanded else len(bound.model.keys)
    say(
        f"bound built: {bound.model.stats.keys:,} keys ({expanded:,} expanded), {len(bound.positions):,} of {len(offers):,} offers in the model, start value "
        f"{bound.start_value!r} ({built - began:.0f} s)" + ("" if bound.share is None else f", {bound.pieces:,} of {bound.share:,} pieces of work")
        + ("" if bound.complete else f"; STOPPED in the {bound.phase} phase: {bound.stopped}")
    )
    problem = CraftingProblem(abstraction, start, offers, bound, prune_corrupting=prune_corrupting, goal=goal)
    ready = time.perf_counter()
    if problem.closed_start is not None:
        say(f"first plan's order: the count solved on what it finished, the start at {problem.closed_start!r} ({ready - built:.1f} s)")
    # the search has what the build and the problem left of the time (OR-40), and the aim is of the whole plan (OR-33): both count, the closed solve
    # of a stopped build (#948) included, which is one more solve of the model the build already solved and so of the same order as its own
    # a round with no plan in hand and others left whose build ended before it was complete (`Net.blind`, #1268): its search, on a bound that
    # does not show it the way, gives way once it has used the round's share with no plan in hand, counted from its own start (`Net.yield_at`)
    if net is not None and net.blind is not None and net.blind > 1 and not (net.held or net.walked) and not bound.complete:
        net = dataclasses.replace(
            net, yield_at=(
                None if net.seconds is None else net.seconds / net.blind, None if net.states is None else max(net.states // net.blind, 1)
            ),
        )  # fmt: skip
    if net is not None and net.seconds is not None:
        late = (1.0 + net.late) * net.seconds - (ready - began)  # a nearly done build went past the share (`BuildStop`): the first plan has what is left of its room
        net = dataclasses.replace(
            net, seconds=search_seconds(net, ready - began), first=max(late, 0.0) if bound.late and bound.complete else net.first,
            beyond=beyond_after_build(net, ready - began),
        )  # fmt: skip
    if gap_after is not None:
        gap_after = max(gap_after - (ready - began), 0.0)
    where = {priced.label: position for position, priced in enumerate(offers)}
    positions = None if incumbent is None else (lambda state: [where[label] for label in incumbent(state) if label in where])
    search = Search(problem, net=net, incumbent=positions, progress=say, tolerance=tolerance, guard=guard, gap=gap, gap_after=gap_after, watch=watch, beaten_at=beaten_at)
    try:
        result = search.run()
    except NoPolicy as refusal:
        if bound.complete:
            raise
        raise NoPolicy(f"{refusal}. {build_note(bound, expanded, len(offers))}", states=refusal.states) from refusal
    for words in solve_info_records(result.stats.solve_info):  # what the search's solves met (an evaluation taken at its limit, #1468), over all its rounds
        say(f"the search's solves: {words}")
    walked = Walked(result.graph, result.states, result.index, tuple(offers), time.perf_counter() - built)
    # the mean shown: of an exact answer to the solver's 1e-6; of a plan proved within a gap, or one a net stopped, to the error the search took its
    # figures at, and the limit says so when it is above 1e-6 (`mean_error_text`, #867): OR-33 asks for a plan with its gap, not a refusal
    # a plan a net's stop on the clock left is the one the search priced last: it is not solved again, so what the stop spends past the net is
    # the merge alone (#1566, OR-40). A run counted in states spends no seconds, and its plan is solved here as every other plan is
    priced = search.priced(result.graph) if result.stopped is not None and net is not None and net.seconds is not None else None
    packed = solve_walked(
        abstraction, start, walked, tolerance=tolerance, progress=say, refuse_above=None if result.exact else figure_error(gap, gap_after), priced=priced
    )  # fmt: skip
    mean = float(packed.solution.values[start])
    stats = result.stats
    packed.info["envelope"] = EnvelopeInfo(
        result.exact, result.stopped, result.lower, mean, stats.rounds, stats.touched, stats.expanded, stats.realized, stats.candidates,
        problem.keys_missing, incumbent is not None, stats.first_upper, bound.model.stats.keys, bound.build_seconds + bound.solve_seconds,
        time.perf_counter() - began, stats.peak_mb, bound.stopped, expanded, len(bound.positions), stats.tightened,
        result.within, result.restarts, stats.seeded, stats.upper_refused, stats.upper_seconds, result.held, float(packed.solution.error_bound),
        None if result.exact else result.upper, bound.rounds, (), bound.pieces, bound.share, stats.reached, memory_kept=stats.memory_kept, held_why=stats.held_why,
    )  # fmt: skip
    return packed


BUILD_PHASES = {  # the phase of a stopped build, as a player reads it
    "floors": "working out the cheapest possible cost of each action",
    "model": "counting the kinds of item the crafting can reach",
    "growth": "adding the actions that matter to that count",
    "solve": "solving that count",
    "table": "counting the mods still missing, which already showed that no plan of these actions is cheaper than the one in hand",
}


def closes_at(beaten_at: float | None, gap: float, gap_after: float | None, began: float) -> Callable[[float], bool] | None:
    """Whether a lower figure at the start ends the round at once, by the search's own rule (`_envelope.Search._beaten`): it reaches the plan in
    hand to the certified 1e-6, or within the gap once `gap_after` seconds of this call have passed. None without a plan in hand (#1496)."""
    if beaten_at is None:
        return None

    def closes(lower: float) -> bool:
        within = gap if gap > 0.0 and gap_after is not None and time.perf_counter() - began >= gap_after else 0.0
        return reaches(beaten_at, lower, within)

    return closes


def build_note(bound: PatternBound, expanded: int, offers: int) -> str:
    """What a refusal says about the count of the cheapest possible cost when the net stopped it before it was finished (OR-13): the phase and the sizes it reached."""
    phase = BUILD_PHASES.get(bound.phase, bound.phase)
    return (
        f"The count of the cheapest possible cost was stopped ({bound.stopped}) while {phase}: it had worked through {expanded:,} of the "
        f"{bound.model.stats.keys:,} kinds of item it had found and counted {len(bound.positions):,} of the {offers:,} actions offered"
    )


SOLVE_WITHIN = "The search stopped once the plan was proved close to the cheapest of the methods offered"  # its title (#2053: of the methods offered)
SOLVE_WITHIN_HEAD = "The search stopped once the plan was proved close to the cheapest"  # what a saved plan's title begins with, before #2053 and since


def envelope_limits(info: EnvelopeInfo) -> tuple[Limit, ...]:
    """The limit that says which cut ran and what it still guarantees (OR-13)."""
    if info.exact:
        return (
            Limit(
                _limits.SOLVE,
                "The search expanded only what could matter",
                f"it looked at the actions of {info.expanded:,} of the {info.touched:,} states it found and built {info.realized:,} of the "
                f"{info.candidates:,} actions offered at them: an action it did not build costs more, even at its best case, than the one it kept",
                **claim(
                    "the methods offered",
                    "The cut is exact: nothing was left out for being unlikely or by a tolerance, and the mean cost is that of the best plan.",
                    # the answer is approximate although this search is exact when another start option's plan is only proved within a gap (#826)
                    "This search left nothing out for being unlikely or by a tolerance, and the mean cost is that of the best plan from this start item; "
                    "another start item that was compared has a plan proved only to within its gap.",
                ),
            ),
        )
    if info.within is not None:
        waited = (
            f"; in {info.upper_refused:,} of its rounds the plan in hand could not be worked out to a certified cost, and the search went on until one could"
            if info.upper_refused
            else ""
        )
        proved = certificate_gap(info)  # the gap actually proved (#925): often far below the gap the run allows, and never above it
        proved = info.within if proved is None else proved
        return (
            Limit(
                _limits.SOLVE,
                SOLVE_WITHIN,
                # no restart is named (#2053): a tip of the search restarts only in its own figures, and a restart the plan makes is a step of it
                f"by itself, after {info.rounds:,} rounds and {info.expanded:,} states looked at, "
                f"as soon as its plan was proved to cost at most {certificate_gap_text(proved)} more than the cheapest plan of the methods offered "
                f"(the gap this run allows is {certificate_gap_text(info.within)})"
                + waited,
                # the gap proved is said once, by the figures below (crafter on #2053's page: the same claim three times)
                f"The plan is {_limits.WITHIN_GAP} plan of the methods offered: it costs {info.upper:,.2f} Chaos on average after the start "
                "item, the average of the plan shown itself, not an estimate of the cheapest. "
                + mean_error_text(info)
                + certificate_text(info),
            ),
        )
    return (
        *reached_limits(info),
        Limit(
            _limits.SOLVE,
            "The search was stopped",
            f"{info.stopped}, after {info.rounds:,} rounds and {info.expanded:,} states looked at"
            + ("; the plan restarts from the start item wherever the search had not looked and the restart can be used" if info.restarts else "")
            + (f"; {HELD_WHY.get(info.held_why, HELD_WHY['certified'])}, so the plan shown is the one before it" if info.held else ""),
            f"The plan is not shown to be the best: it costs {info.upper:,.2f} Chaos on average after the start item, the average of the plan shown itself. "
            + mean_error_text(info)
            + certificate_text(info),
        ),
    )


HELD_WHY = {  # why the plan shown is an earlier one than the plan the search held at its stop (`EnvelopeInfo.held_why`)
    "certified": "the cost of the last plan it had could not be worked out to a certified figure",
    "time": "the cost of the last plan it had could not be worked out within the time limit",
    "memory": "working out the cost of the last plan it had would have passed the memory limit",
}


def reached_limits(info: EnvelopeInfo) -> tuple[Limit, ...]:
    """What a stopped search says when its plan came from the walk toward the goal (`Search._reach`, #1142, OR-33, OR-40): the plan reaches the
    target and its cost is its own, but it was found by nearness to the target, not by cost, and nothing proves it near the best possible cost.
    Empty when the search did not walk. Its own kind (not `SOLVE`), so the rounds' answer keeps it (`_plan.widened_plan`)."""
    if not info.reached:
        return ()
    lower = max(info.lower, 0.0)
    upper = certified_upper(info)
    low, high = certificate_figures(min(lower, upper), upper)
    times = upper / lower if lower > 0.0 and math.isfinite(upper) else None
    return (
        Limit(
            _limits.REACHED,
            "The plan began as one found by heading for the target, not by its cost",
            (
                "the search's first order of steps led only back among items that do not meet the target"
                if info.first_plan
                else "the count of the best possible cost was stopped before it could order the steps"
            )
            + f", so its first plan took instead, item by item, the steps that bring the item closest to the target ({info.reached:,} steps built this way) until it "
            "reached the target; "
            + (
                f"the search then looked for cheaper steps for {info.rounds:,} rounds until it was stopped ({info.stopped})"
                if info.rounds
                else f"the search was stopped before it looked for cheaper steps ({info.stopped})"
            ),
            f"Proved: the plan reaches the target, and it costs {high} Chaos on average after the start item, the average of the plan shown itself. "
            f"Not proved: that it is anywhere near the best possible cost. The search proved only that no plan made of the methods this search held (when the methods were searched in rounds, those of "
            f"this plan's round) costs less than {low} Chaos"
            + (f", so this plan may cost up to {times:,.0f} times the best one" if times is not None and times >= 2.0 else "")
            + ", and nothing shows where between the two the best one lies.",
        ),
    )


def mean_error_text(info: EnvelopeInfo) -> str:
    """What is said of the mean when the solver certifies it only to more than the 1e-6 of an exact answer (#867, OR-13): empty otherwise."""
    if not info.mean_error > ACCEPT_BOUND:
        return ""
    return (
        f"The plan takes so many steps that its average cost is worked out only to within {info.mean_error:.2g} of itself "
        f"({info.upper * info.mean_error:,.2f} Chaos either way); the gap stated allows for that. "
    )


def certified_upper(info: EnvelopeInfo) -> float:
    """The upper figure of the gap and of the interval: the most the plan returned costs on average, every error of the figure included (#867).

    Of an exact search it is the mean (certified to the solver's 1e-6: OR-32's exact mean). Otherwise it is the mean with its certified error added,
    `upper (1 + mean_error)`, or the search's own certified figure of the same plan (`proved_upper`) when that is lower: each is at least the
    plan's true average cost, so the lower of the two is. With `lower`, which the search already took with its solve's error off, the gap
    `certified_upper / lower - 1` is proved whatever the errors are, and at a stop at a gap it is at most `within` (the search stopped on
    `proved_upper <= (1 + within) lower`).
    """
    if info.exact:
        return info.upper
    own = info.upper * (1.0 + info.mean_error)
    return own if info.proved_upper is None else min(own, info.proved_upper)


def certificate_gap(info: EnvelopeInfo) -> float | None:
    """The most the stop can have cost, `U / LB - 1` with `U` the `certified_upper`: how far the plan can be above the best possible cost. None when
    `LB` is not above zero."""
    upper = certified_upper(info)
    if not info.lower > 0.0 or not math.isfinite(upper):
        return None
    return max(upper / info.lower - 1.0, 0.0)


def certificate_figures(lower: float, upper: float) -> tuple[str, str]:
    """`LB` and `U` as printed: two decimals, and more only when two decimals would print them the same although `LB < U` (a nearly closed search)."""
    for places in range(2, 13):
        low, high = f"{lower:,.{places}f}", f"{upper:,.{places}f}"
        if low != high or not lower < upper:
            return low, high
    return low, high


def certificate_gap_text(gap: float) -> str:
    """The gap as printed, always a percent: two decimals from 0.1% up, below that two significant digits ("0.000014%"), never a rounded 0."""
    if gap == 0.0:
        return "0%"
    percent = gap * 100.0
    if percent >= 0.1:
        return f"{percent:.2f}%"
    return f"{percent:.{1 - math.floor(math.log10(percent))}f}%"


def certificate_text(info: EnvelopeInfo) -> str:
    """What a search that did not end exact still guarantees, next to the point answer (OR-13, OR-32): `[LB, U]`, the gap, the bound used and what it bounds.

    The plan and its mean stay the answer; the interval only says how far the stop could be from the best possible cost, and its upper end is
    `certified_upper` (the mean with its certified error: the same figure to the cent unless the plan takes very many steps, #867). `LB` is a
    lower bound of the whole graph: the optimistic model of the crafted pattern (the walk-free bound), raised by the actions the search looked at,
    and never above the best cost of any plan over every state the item can reach, expanded or not. It holds because the bound is sound by
    construction (#497: the optimistic model costs no more than the real game at every key); the guard of the search (`BoundError`) checks the
    bound only at the states it expanded, and at the tips only when a lower solve fails, so the text never says the guard verified `LB`.
    """
    gap = certificate_gap(info)
    upper = certified_upper(info)
    lower = min(max(info.lower, 0.0), upper)  # a rounding of LB just above U never prints [x, y] with x above y
    low, high = certificate_figures(lower, upper)
    head = (  # a floor of the methods offered, never of every way of crafting the item (#2053, OR-59): a method not offered is not in it
        f"The least a plan of the methods offered can cost lies in [{low}, {high}] Chaos after the start item: no plan made of those methods costs less "
        f"than {low} Chaos on average, even one through items the search never reached. "
    )
    gap_text = (
        f"So the plan costs at most {certificate_gap_text(gap)} more than the least a plan of those methods can cost. "
        if gap is not None
        else "No gap can be stated: the lower figure is not above zero. "
    )
    bound = (  # the bound used and why it holds (OR-13), in a player's words (#2053): the item's rarity and mod counts, no step dearer than it is
        f"{low} Chaos is a floor no plan of these methods can beat: it counts only the item's rarity, its number of mods on each side and its "
        "fractured and crafted mods, and never prices a step above what it costs, so it holds without every item the crafting can reach being tried."
    )
    cut = (
        f" The count itself was stopped before it was finished ({info.bound_stopped}): it was built for {info.bound_expanded:,} of the {info.bound_keys:,} "
        "kinds of item it had found, and it counts the rest at the least their steps can cost, so the lower figure is lower than a finished count would give."
        if info.bound_stopped
        else ""
    )
    return head + gap_text + bound + cut


__all__ = [
    "BoundError", "CraftingProblem", "EnvelopeInfo", "NoPolicy", "Net", "Standing", "certificate_figures", "certificate_gap", "certificate_gap_text",
    "SOLVE_WITHIN", "SOLVE_WITHIN_HEAD", "certificate_text", "certified_upper", "envelope_limits", "reached_limits", "envelope_result", "route_incumbent",
]  # fmt: skip
