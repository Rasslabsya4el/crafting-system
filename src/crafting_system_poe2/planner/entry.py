"""`plan_target(target, prices, data)`: the PoE2 planner's one entry, a target and prices in, a `Plan` out (or `PlanRefused`).

It resolves the target on the data (`targets.resolve_target`), lists the priced actions (`offers.py`), searches the states the
actions reach from a bought normal base with the shared solver (`search.py`, `crafting_system.solver`'s `pack_model` and `solve_packed`: the mean cost to the
goal of every state and the cheapest action in each), and returns the plan from the start. The plan's mean cost is the base's price
plus the start's value, in Exalted Orbs; every retry on a new base pays the base again.

A plan is labelled "best plan found, not proved" (OR-59): the solve is exact over the actions it was offered, which are not every
method of the game. `considered` names them, `unpriced` the ones the price file left out. An action offered at a price that is not
a market price (a thin, an old or an unjudged line, OR-8) is in `marked` with the price's words, and its line in `lines()` says them
(#1947), as the start's line says where the base's price comes from.

The start base's price is `offers.start_price`'s: the price file's for a normal base of the target's item level (`PriceFile.bases`,
read on the trade site, #1876, #1893), with its source and date in `start_fact`; without one, a price the caller states (`base_price`,
labelled as stated).

A bought start (`start`, a `start.BoughtStart`, #2016): the search begins at an item the player buys with mods on it, at the price
the caller states for it (`StatedPrice`, read on a trade listing), and every "start again" buys another such item at that price; the
start's line names the item, its mods and "stated by the caller: <source>". A bought start that already meets the target is a plan
of no step whose mean cost is its price. Without one, the start is the normal base above, the same code.

Refused, with the reason in words (`PlanRefused`): a bought start `start.start_item` refuses (a base, item level or limit raise
other than the target's, a corrupted, mirrored or sanctified item, an item `Item.validate` refuses), a start base with no price in the price file and none stated (the reason says how
a base is priced, #1892), a
target the base cannot hold (the `TargetError` of `resolve_target`), and a
target no sequence of the offered actions reaches from the start (the reason says how many states were searched, which actions
were offered and which were left out, and the most requirements one reached item met at once).

The run's limits (`limits.py`, #1881; OR-39, OR-40): `budget`, else the planner settings of the machine (`limits.machine_budget`).
The solve is the packed one (numpy, ADR-0063): the object solver (`solver.solve`) took about 200 s on 27,668 states after a
60 s walk had stopped, the packed one 3.4 s on 14,170 (#1881, `.claude/scratch/t1881/`); the same values within the solver's tolerance.
A search a limit stopped gives the best plan over the states it searched and says which limit stopped it (`stopped`, a line of
`lines()`); when no plan reaches the goal within them it is refused with "no plan found yet" and the limit (OR-13, OR-33).
A time net is shared between the walk and the solve (`limits.py`, #1905): a solve still running `AFTER_NET` (5%) of the net past it
is stopped and the run refused with that reason, so a run under a time net answers by then.

How closely a plan's figures are certified (OR-32 and its note, #1906, #1930): a plan of the whole search (no limit reached) has its
mean certified to one part in a million of itself (`CERTIFIED`), or it is refused with the solver's reason (its `ConvergenceError`).
A plan of a search a limit stopped is shown even when its solve certifies its values only less closely, up to `STOPPED_ERROR` (the
1% of OR-32, `budget.PROOF_GAP`; the solve's `refuse_above`): OR-32's note asks for such a plan with every error its figures carry
stated, not a refusal (OR-33). Its `error_bound` is then above `CERTIFIED`, and `lines()` gives the mean with the range the error
allows (the mean less and plus its certified error) and says how closely it is certified; no text of a plan says "exact". Past
`STOPPED_ERROR` it is refused, as the whole search's is past `CERTIFIED`.
"""

import dataclasses
import gc
import math
from collections import deque
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.budget import AFTER_NET, MEMORY, NO_PLAN, PROOF_GAP, TIME, Binding, Budget, Clock, running
from crafting_system.solver import Action as SolverAction
from crafting_system.solver import ConvergenceError, Late, Outcome, Solution, pack_model, solve_packed

from crafting_system_poe2.abstraction import State
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, Rarity
from crafting_system_poe2.prices.price_file import PriceFile
from crafting_system_poe2.targets import Goal, Target, TargetError, resolve_target

from .bound import FIRST_SHARE, GROWTH, PROBE_SHARE, LeftOut, applies, upper_figure, within
from .choice import MAX_ROUNDS, Preference, Reaction, preference, reaction, rewritten, weights
from .limits import STAGE, WALK_SHARE, machine_budget, solve_deadline
from .method_bound import ISSUE as METHOD_BOUND_ISSUE
from .method_bound import MethodBound
from .offers import (
    DESECRATION_ISSUE,
    FREE_WORDS,
    NOT_BY_DEFAULT_ISSUE,
    NoStartPrice,
    Offer,
    Offers,
    StatedPrice,
    Unpriced,
    action_name,
    offers_for,
    start_price,
)
from .search import NO_RESET, Move, Search, stop_words
from .start import BoughtStart, StartRefused, start_item

NOT_PROVED = "best plan found, not proved"
CERTIFIED = 1e-6  # OR-32's note: a plan's mean is certified to one part in a million of itself (the solver's own accept bound)
BOUND_ISSUE = "#2047"
STOPPED_ERROR = PROOF_GAP  # the most certified relative error a plan of a stopped search is shown with, stated (OR-32's 1%, #1930)


class PlanRefused(ValueError):
    """No plan can be made for the target; the message is the reason. `limited`: a limit of the run stopped the search before a
    plan (a search with more time or memory might find one)."""

    def __init__(self, reason: str, *, limited: bool = False) -> None:
        super().__init__(reason)
        self.limited = limited


@dataclass(frozen=True, slots=True)
class Step:
    """What the plan does in one state it can reach: the action, its price (the base's on a restart), the mean cost from
    here to the goal, and the states it leads to with their exact probabilities."""

    state: State
    item: Item  # an item of the state: the first the search met
    move: Move
    price: float
    expected: float
    outcomes: tuple[tuple[State, Fraction], ...]


@dataclass(frozen=True, slots=True)
class Plan:
    """The cheapest plan over the offered actions; see the module docstring. Costs in Exalted Orbs."""

    target: Target
    goal: Goal
    base_name: str
    start: State
    start_price: float
    start_fact: str | None  # where the start's price comes from: the price file's base read on the trade site, or the caller's
    mean_cost: float
    steps: tuple[Step, ...]  # the start's first, then each state the plan reaches, in the order it reaches them
    considered: tuple[tuple[str, float], ...]  # the offered actions and their prices
    unpriced: tuple[Unpriced, ...]
    states: int  # how many states the search went through
    error_bound: float  # the solver's certified relative error of the values: at most `CERTIFIED`, or `STOPPED_ERROR` when stopped
    stopped: Binding | None = None  # the limit that stopped the search, in words by `Binding.words`; None: it searched every state
    label: str = NOT_PROVED
    marked: tuple[tuple[str, str], ...] = ()  # the offered actions whose price is not a market price, with its words (`Offer.marked`)
    not_offered: tuple[Unpriced, ...] = ()  # priced actions left out unless the caller asks (`offers.Offers.not_offered`)
    crafted_kept: bool = False  # the search's key keeps the crafted mark on a rare (`Keying.crafted`, #1920): its words mark it (#1935)
    junk_merged: bool = True  # the key holds a junk mod as its side and pool weights (`Keying.reader` None): its words say so
    bought: BoughtStart | None = None  # the item bought with mods on it the plan starts from (#2016); None: a normal base
    preferences: tuple[tuple[State, Preference], ...] = ()  # at each reveal the plan makes, which option the player keeps (#2025)
    not_asked: tuple[Unpriced, ...] = ()  # desecration's priced offers when the caller turned it off (`offers.Offers.not_asked`, #2047)
    rounds: int = 0  # solves of the reveal's reaction loop (`choice.py`); `choice.MAX_ROUNDS` and a reaction still changing: not settled
    settled: bool = True  # whether the reaction loop reached its fixed point (`choice.py`): else the plan is the last round's
    dearer: tuple[LeftOut, ...] = ()  # offers left out as dearer a use than a whole plan (`bound.py`, #2047)
    untried: tuple[LeftOut, ...] = ()  # offers above `searched` and at most `ceiling`, in no search that gave a plan (`bound.py`)
    ceiling: float | None = None  # the upper figure of a whole plan's mean: every offer in `dearer` costs more a use
    searched: float | None = None  # with `untried`: the dearest price a use of the search this plan is from held
    solves: int = 1  # the searches the price bound's ladder made (`bound.py`)
    pruned: int = 0  # the states of the plan's search the lower bound per method left to start again (`method_bound.py`, #2075)
    pruned_above: float | None = None  # with `pruned` or `left_out`: the upper figure the bound judged against
    left_out: int = 0  # the (state, action) pairs the bound left out as costing at least starting again (`method_bound.py`)
    bound_off: str | None = None  # why the lower bound per method was off for the plan's search (it then prunes nothing)

    def mean_range(self) -> tuple[float, float]:
        """The mean cost less and plus its certified error: the base's price is a price, the start's value carries `error_bound`."""
        value = self.mean_cost - self.start_price
        return self.start_price + value * (1 - self.error_bound), self.start_price + value * (1 + self.error_bound)

    def step(self, state: State) -> Step | None:
        return next((step for step in self.steps if step.state == state), None)

    def lines(self) -> tuple[str, ...]:
        """The plan in words: the start, then each action the plan uses with the states it is used in."""
        if self.error_bound > CERTIFIED:  # a stopped search's plan whose solve certifies less closely (OR-32's note, #1930)
            low, high = self.mean_range()
            found = [
                f"{self.label}: mean cost {self.mean_cost:.4g} Exalted Orbs, between {low:.4g} and {high:.4g}.",
                f"Its figures are certified only to within {self.error_bound:.2%} of themselves, not to one part in a million: the "
                f"search stopped at a limit, and its solve over the {self.states:,} states it kept could not certify them more "
                "closely (OR-32).",
            ]
        else:
            found = [f"{self.label}: mean cost {self.mean_cost:.4g} Exalted Orbs."]
        if self.stopped is not None:
            words = stop_words(self.stopped)
            found.append(f"{words[:1].upper()}{words[1:]}.")
        price = f"{self.start_price:.4g} Exalted Orbs" + (f" ({self.start_fact})" if self.start_fact else "")
        if self.bought is None:
            found.append(f"Buy a normal {self.base_name}, item level {self.target.item_level}: {price}.")
        else:
            found.append(f"Buy {self.bought.words(self.base_name)}: {price}.")
            if not self.steps:
                found.append("It meets the target as bought: no step.")
        by_move: dict[Move, list[Step]] = {}
        for step in self.steps:
            by_move.setdefault(step.move, []).append(step)
        marks = dict(self.marked)
        for move, steps in by_move.items():
            first = steps[0]
            where = _described(first.item, self.crafted_kept, self.junk_merged)
            where += f" and {len(steps) - 1} other states" if len(steps) > 1 else ""
            mark = None if move.restart else marks.get(move.action)
            price = FREE_WORDS if mark == FREE_WORDS else f"{first.price:.4g} Exalted Orbs a use" + (f"; {mark}" if mark else "")
            words = move.words(self.base_name) if not (move.restart and self.bought) else "buy another such item and start again"
            found.append(f"{words} ({price}): on {where}.")
            for step in steps:
                chosen = dict(self.preferences).get(step.state) if not move.restart else None
                if chosen is not None:
                    found.append(f"  At that reveal on {_described(step.item, self.crafted_kept, self.junk_merged)}: {chosen.words()}.")
        if not self.settled:
            found.append(
                f"The choice at the reveals was still improving after {self.rounds} solves: the plan is the last one's, its mean exact "
                "for that choice."
            )
        priced = (f"{name} ({FREE_WORDS if marks.get(name) == FREE_WORDS else f'{price:.4g}'})" for name, price in self.considered)
        found.append(f"Considered: {', '.join(priced)}.")
        if self.unpriced:
            found.append(f"Left out, no price: {', '.join(item.name for item in self.unpriced)}.")
        found.extend(self.bound_lines())
        if self.pruned or self.left_out:
            found.append(
                f"Not searched, starting again is as cheap: {self.pruned:,} states from which every action costs, and {self.left_out:,} "
                f"actions on other states that cost, by a lower bound of each method, at least {self.pruned_above:,.4g} Exalted Orbs "
                f"on average with what follows, at least the plan's own mean: the plan and its mean are the ones the whole search "
                f"would give ({METHOD_BOUND_ISSUE})."
            )
        if self.bound_off:
            found.append(f"The lower bound per method pruned nothing: {self.bound_off} ({METHOD_BOUND_ISSUE}).")
        if self.not_asked:  # desecration's line, before the others (#2047)
            names = ", ".join(item.name + (f" ({item.marked})" if item.marked else "") for item in self.not_asked)
            found.append(f"Left out, desecration turned off by the caller ({DESECRATION_ISSUE}): {names}.")
        if self.not_offered:
            names = ", ".join(item.name + (f" ({item.marked})" if item.marked else "") for item in self.not_offered)
            issues = ", ".join(sorted({item.issue or NOT_BY_DEFAULT_ISSUE for item in self.not_offered}))
            found.append(f"Left out, offered only when asked ({issues}): {names}.")
        return tuple(found)

    def bound_lines(self) -> list[str]:
        """What the price bound left out (`bound.py`, #2047), in a player's words: the offers each dearer a use than a whole plan, and
        the offers a limit came before."""
        found = []
        if self.dearer:
            found.append(
                f"Left out, each dearer a use than a whole plan ({self.ceiling:,.4g} Exalted Orbs on average at most, the base "
                f"included): starting again is always cheaper than using one, so none is in the cheapest plan ({BOUND_ISSUE}): "
                f"{_priced_names(self.dearer)}."
            )
        if self.untried:
            found.append(
                f"Not in the search this plan is from, which held the actions up to {self.searched:,.4g} Exalted Orbs a use: the search "
                f"that held them too gave no cheaper plan it could certify within the run's limits, so one of them might make the plan "
                f"cheaper ({BOUND_ISSUE}): {_priced_names(self.untried)}."
            )
        return found


def _priced_names(left: tuple[LeftOut, ...]) -> str:
    """Each offer the bound left out with its price a use, and the price's words when it is not a market price (OR-8)."""
    return ", ".join(item.words() for item in left)


def plan_target(
    target: Target,
    prices: PriceFile,
    data: GameData,
    *,
    base_price: StatedPrice | None = None,
    budget: Budget | None = None,
    replacing_essences: bool = False,
    start: BoughtStart | None = None,
    fracturing: bool = False,
    desecration: bool = True,
    price_bound: bool = True,
) -> Plan:
    """The cheapest plan for `target` at `prices` over the offered actions, or `PlanRefused` with the reason. `base_price` is the
    start base's price when the price file has none for the target's item level, with its source (`offers.start_price`). `budget` is
    the run's limits, else the machine's planner settings (`limits.py`); a run already holding a clock (`budget.running`) keeps its own.
    `replacing_essences` offers the Perfect and Corrupted essences too (`offers.offers_for`, off by default, #1936). `start` is an
    item bought with mods on it to begin at, at its stated price (#2016); `base_price` is then not read. `fracturing` offers the
    Fracturing Orb too (off by default, #2042). `desecration` offers the bones, the reveal and Omen of Light (`offers.offers_for`,
    on by default since the price bound, #2047; False turns it off). `price_bound` leaves out the offers dearer a use than a whole plan already found (`bound.py`, #2047): the
    same mean, a smaller search; False searches every offer at once (for a comparison)."""
    with running((budget if budget is not None else machine_budget()).start()) as clock:
        return _plan(target, prices, data, base_price, clock, replacing_essences, start, fracturing, desecration, price_bound)


def _plan(
    target: Target,
    prices: PriceFile,
    data: GameData,
    base_price: StatedPrice | None,
    clock: Clock | None,
    replacing_essences: bool,
    bought: BoughtStart | None = None,
    fracturing: bool = False,
    desecration: bool = True,
    price_bound: bool = True,
) -> Plan:
    try:
        goal = resolve_target(target, data)
    except TargetError as error:
        raise PlanRefused(f"the target cannot be held: {error}") from error
    base_name = data.base_items[goal.base_id].name
    offers = offers_for(
        data, goal.base_id, prices, replacing_essences=replacing_essences, fracturing=fracturing, desecration=desecration
    )
    if bought is None:
        try:
            price, fact = start_price(data, goal.base_id, prices, base_price, target.item_level)
        except NoStartPrice as error:
            raise PlanRefused(str(error)) from error
        first = Item.build(data, goal.base_id, target.item_level, Rarity.NORMAL, raised=target.raised)
        start_words = f"a normal {base_name} of item level {target.item_level}"
    else:
        try:
            first = start_item(data, target, bought)
        except StartRefused as error:
            raise PlanRefused(str(error)) from error
        price, fact = bought.price.exalted, f"stated by the caller: {bought.price.source}"
        start_words = f"the bought start, {bought.words(base_name)}"

    def solve(kept: tuple[Offer, ...], walk_until: float | None, upper: float | None = None) -> Plan:
        return _solved_plan(
            target, data, goal, base_name, offers, kept, first, price, fact, start_words, clock, bought, walk_until, upper
        )  # fmt: skip

    if not price_bound or not applies(Search.restarts_everywhere, price):
        return solve(offers.offered, None)
    return _bounded(solve, data, offers.offered, price, clock)


def _solved_plan(
    target: Target,
    data: GameData,
    goal: Goal,
    base_name: str,
    offers: Offers,
    kept: tuple[Offer, ...],
    first: Item,
    price: float,
    fact: str | None,
    start_words: str,
    clock: Clock | None,
    bought: BoughtStart | None,
    walk_until: float | None,
    upper: float | None = None,
) -> Plan:
    """The plan of one search over the offers `kept`, or `PlanRefused` (`limited` when a limit stopped it). `upper`: an upper figure
    of the cheapest plan's mean over `kept` (the price bound's, `_bounded`), which the lower bound per method prunes against
    (`method_bound.py`, #2075); None, no state is pruned."""
    bound = None if upper is None else MethodBound(data, goal, first, kept, upper, lambda: _limit_reached(clock))
    search = Search(data, goal, kept, first, price, clock, walk_until, bound if bound is not None and bound.off is None else None)
    considered = tuple((action_name(data, offer.action), offer.price) for offer in kept)
    marked = tuple((action_name(data, offer.action), offer.marked) for offer in kept if offer.marked)
    try:
        solution, reactions, rounds, settled = _solved(search, clock)
    except ConvergenceError as error:  # `Late` too (#1905, #1906; OR-13, OR-33)
        reason = _not_solved(start_words, search, considered, offers.unpriced, error, clock, bought)
        raise PlanRefused(reason, limited=isinstance(error, Late) or search.stopped is not None) from error
    value = solution.values[search.start]
    if not math.isfinite(value):
        if search.stopped is not None:
            raise PlanRefused(_stopped_before_a_plan(start_words, search, considered, offers.unpriced, bought), limited=True)
        raise PlanRefused(_unreachable(start_words, search, considered, offers.unpriced, bought))
    stopped = None
    if search.stopped is not None:
        stopped = dataclasses.replace(search.stopped, what=(
            f"the plan is the best found over the {search.built:,} states it built, and a state past them starts again on "
            + ("a new base" if bought is None else "another such bought item")
        ))  # fmt: skip
    steps = []
    seen = {search.start}
    queue = deque([] if search.is_goal(search.start) else [search.start])  # a bought start may meet the target as bought (#2016)
    while queue:
        state = queue.popleft()
        action = solution.policy[state]
        total = sum(outcome.weight for outcome in action.outcomes)
        outcomes = tuple((outcome.state, Fraction(outcome.weight, total)) for outcome in action.outcomes)
        steps.append(Step(state, search.item_of[state], action.label, action.cost, solution.values[state], outcomes))
        for successor, _ in outcomes:
            if successor not in seen and not search.is_goal(successor):
                seen.add(successor)
                queue.append(successor)
    index = {state: i for i, state in enumerate(solution.values)}
    values = list(solution.values.values())
    preferences = tuple(
        (choice.state, preference(choice, reactions[choice.state, choice.position], values, index))
        for choice in search.choices
        if (choice.state, choice.position) in reactions and choice.state in seen
    )
    return Plan(
        target, goal, base_name, search.start, price, fact, price + value, tuple(steps), considered, offers.unpriced,
        len(solution.values), solution.error_bound, stopped, marked=marked, not_offered=offers.not_offered,
        crafted_kept=search.key.crafted or search.key.reader is not None, junk_merged=search.key.reader is None, bought=bought,
        preferences=preferences, rounds=rounds, settled=settled, not_asked=offers.not_asked, pruned=search.pruned,
        pruned_above=upper if search.pruned or search.left_out else None, left_out=search.left_out, bound_off=None if bound is None else bound.off,
    )  # fmt: skip


def _bounded(solve, data: GameData, offers: tuple[Offer, ...], price: float, clock: Clock | None) -> Plan:
    """The cheapest plan over `offers` by the ladder of the price bound (`bound.py`): `solve(kept, walk_until)` is one search over the
    offers `kept`. The plan with the lowest upper figure of the searches made, with what the bound left out; or the last refusal."""
    dearest = max((offer.price for offer in offers), default=0.0)
    ceiling = price
    best: Plan | None = None
    best_ceiling = math.inf
    upper = math.inf
    refused: PlanRefused | None = None
    solves = 0
    last_chance = False  # the step before stopped: this one walks until the walk time is spent
    limit: Binding | None = None  # the last limit a search of the ladder reached
    exact = False  # the ladder ended on a search that held every offer the bound keeps and reached no limit
    probed = False  # a search at a plan's figure walked `PROBE_SHARE` of the walk time first (#2078)
    while True:
        full = ceiling >= dearest
        kept = offers if full else within(offers, ceiling)[0]
        bound_before = len(clock.bindings) if clock is not None else 0
        try:
            final = last_chance or full or ceiling >= upper  # a search that may end the ladder walks until the walk time is spent
            # a search holding every offer priced at most `upper` has a cheapest plan of mean at most `upper`: the lower bound per
            # method prunes against it (`method_bound.py`, #2075)
            prune = upper if math.isfinite(upper) and (full or ceiling >= upper) else None
            # the first such search under a time net walks `PROBE_SHARE` of the walk time left: a plan it finds stopped is a tighter
            # figure, against which the next search prunes more (#2078)
            probing = final and not last_chance and prune is not None and not probed and _probe_until(clock) is not None
            probed = probed or probing
            until = _probe_until(clock) if probing else None if final else _walk_share(clock)
            plan, refused = solve(kept, until, prune), None
        except PlanRefused as error:
            plan, refused = None, error
        solves += 1
        if plan is not None:
            found = upper_figure(plan.mean_cost, plan.start_price, plan.error_bound)
            if best is None or found <= upper * (1 + CERTIFIED):  # a later search of no dearer plan is kept: it searched more offers
                best, upper, best_ceiling = plan, min(found, upper), (math.inf if full else ceiling)
        stopped = plan.stopped if plan is not None else None
        limited = stopped is not None or (refused is not None and refused.limited)
        if stopped is not None:
            limit = stopped
        elif limited and clock is not None:  # the limit this search's walk bound on the run's clock, or a solve past the time net
            seconds = clock.budget.seconds
            limit = clock.bindings[-1] if len(clock.bindings) > bound_before else Binding(STAGE, TIME, seconds or 0.0, clock.elapsed())
        plan = None
        if refused is not None:
            refused.__traceback__ = None  # it holds the search's frame: let `gc` free that search before the next one
        gc.collect()  # the searches before hold nothing alive: their memory is the next one's (the memory net reads the process)
        if not limited:
            if full or upper <= ceiling:  # every offer the bound keeps was searched: the cheapest plan (`bound.py`)
                exact = True
                break
            ceiling = upper if math.isfinite(upper) else ceiling * GROWTH  # a plan's figure: the search under it ends the ladder
            continue
        if last_chance or (stopped is not None and stopped.limit == MEMORY) or _out_of_time(clock):
            break
        if upper < ceiling * (1 - PROOF_GAP):  # a plan found under the ceiling: search again under a ceiling lower by 1% at least
            ceiling = upper
        elif probing and (refused is None or len(clock.bindings) > bound_before):  # the probe's walk stopped, no tighter figure:
            pass  # the same search again, with all the walk time left (a solve past the net, `Late`, binds nothing: it ends below)
        elif not full and upper > ceiling:  # no plan under the ceiling yet: a higher one (`upper` is not below it from here on)
            ceiling = min(ceiling * GROWTH, upper)
        else:  # a ceiling no lower: a search again would go no further
            break
        last_chance = clock is not None and clock.budget.seconds is not None
    if best is None:
        assert refused is not None
        if not full:  # the ladder ended at a ceiling under the dearest offer: the refusal names what it never searched
            never = ", ".join(action_name(data, offer.action) for offer in within(offers, ceiling)[1])
            words = f"{refused}; not searched, dearer than {ceiling:,.4g} Exalted Orbs a use: {never}"
            raise PlanRefused(words, limited=refused.limited) from refused.__cause__
        raise refused
    left = lambda chosen: tuple(LeftOut(action_name(data, offer.action), offer.price, offer.marked) for offer in chosen)  # noqa: E731
    # not in the plan's search: each dearer a use than a plan's upper figure (in no cheapest plan, `bound.py`), or not
    dearer = tuple(offer for offer in within(offers, best_ceiling)[1] if offer.price > upper)
    untried = tuple(offer for offer in within(offers, best_ceiling)[1] if offer.price <= upper)
    found = dataclasses.replace(
        best, dearer=left(dearer), ceiling=upper if dearer else None, untried=left(untried),
        searched=best_ceiling if untried else None, solves=solves,
    )  # fmt: skip
    if best.stopped is None and limit is not None and not exact:  # a later search a limit stopped: the plan is not the whole search's (OR-13)
        found = dataclasses.replace(found, stopped=dataclasses.replace(limit, what=(
            f"the plan is the best of the searches that ended, over the actions up to {best_ceiling:,.4g} Exalted Orbs a use; a search "
            "with dearer ones did not end"
        )))  # fmt: skip
    return found


def _walk_share(clock: Clock | None) -> float | None:
    """The end of a step's walk under a time net (`bound.FIRST_SHARE` of the walk time left); None without a time net."""
    if clock is None or clock.budget.seconds is None:
        return None
    elapsed = clock.elapsed()
    return elapsed + FIRST_SHARE * max(WALK_SHARE * clock.budget.seconds - elapsed, 0.0)


def _probe_until(clock: Clock | None) -> float | None:
    """The end of a probe's walk (`PROBE_SHARE` of the walk time left, #2078); None without a time net or with no probe."""
    if PROBE_SHARE is None or clock is None or clock.budget.seconds is None:
        return None
    elapsed = clock.elapsed()
    return elapsed + PROBE_SHARE * max(WALK_SHARE * clock.budget.seconds - elapsed, 0.0)


def _limit_reached(clock: Clock | None) -> bool:
    """Whether the walk's share of the time net or the memory net is reached now (the lower bound per method stops its work)."""
    return _out_of_time(clock) or (clock is not None and clock.over(STAGE) is not None)


def _out_of_time(clock: Clock | None) -> bool:
    return clock is not None and clock.budget.seconds is not None and clock.elapsed() >= WALK_SHARE * clock.budget.seconds


def _solved(
    search: Search, clock: Clock | None
) -> tuple[Solution[State], dict[tuple[State, int], Reaction], int, bool]:
    """The walk over the states (`pack_model`, which builds each state's actions once), then the solve on what it kept: the
    certified error the solve may give is `STOPPED_ERROR` when a limit stopped the walk, else the solver's own (`CERTIFIED`), since
    only the walk says whether it stopped (#1930). `solve_packed_model`'s steps, split there; it is stopped `AFTER_NET` past the net.
    With reveals in the walk, the solve is repeated with the player's reaction at each reveal until it settles (`choice.py`; a later
    round that does not end or certify leaves the last round's plan, unsettled): the
    solution, each reveal's last reaction by (state, position), the solves made and whether the loop settled."""
    packed = pack_model(search, [search.start])
    refuse_above = None if search.stopped is None else STOPPED_ERROR
    graph = packed.graph
    solved = solve_packed(graph, refuse_above=refuse_above, late=solve_deadline(clock))
    choices = [choice for choice in search.choices if choice.state in packed.index]
    reactions: dict[tuple[State, int], Reaction] = {}
    rounds, settled = 1, True
    while choices:
        value = solved.value
        found = {
            (choice.state, choice.position): reaction(choice, value, packed.index, reactions.get((choice.state, choice.position)))
            for choice in choices
        }
        if all(reactions.get(key) is not None and reactions[key].key() == react.key() for key, react in found.items()):
            break
        if rounds >= MAX_ROUNDS:
            settled = False
            break
        kept = (graph, solved, reactions)
        reactions = found
        kernels = {}
        for choice in choices:
            indices, wt = weights(reactions[choice.state, choice.position].chances)
            action = int(graph.act_ptr[packed.index[choice.state]]) + choice.position
            kernels[action] = ([packed.index[choice.results[i]] for i in indices], wt)
        graph = rewritten(packed.graph, kernels)
        try:
            solved = solve_packed(graph, refuse_above=refuse_above, late=solve_deadline(clock))
        except ConvergenceError:  # `Late` too: the last round's plan is a proper one, shown with its loop unsettled (OR-39)
            graph, solved, reactions = kept
            settled = False
            break
        rounds += 1
    values, actions = solved.value.tolist(), solved.action.tolist()
    revealed = {
        int(graph.act_ptr[packed.index[choice.state]]) + choice.position: choice for choice in choices
    } if reactions else {}  # fmt: skip
    policy = {}
    for i, a in enumerate(actions):
        if a < 0:
            continue
        choice = revealed.get(a)
        if choice is None:
            policy[packed.states[i]] = packed.actions[a]
        else:
            indices, wt = weights(reactions[choice.state, choice.position].chances)
            label = packed.actions[a].label
            outcomes = tuple(Outcome(choice.results[j], w) for j, w in zip(indices, wt, strict=True))
            policy[packed.states[i]] = SolverAction(label, float(graph.act_cost[a]), outcomes)
    solution = Solution(values={state: values[i] for i, state in enumerate(packed.states)}, policy=policy, error_bound=solved.error_bound)
    used = {
        (choice.state, choice.position): reactions[choice.state, choice.position]
        for action, choice in revealed.items()
        if actions[packed.index[choice.state]] == action
    }
    return solution, used, rounds, settled


def _stopped_before_a_plan(start_words: str, search: Search, considered, unpriced, bought: BoughtStart | None) -> str:
    stop = stop_words(dataclasses.replace(search.stopped, what=NO_PLAN))  # type: ignore[arg-type]
    return (
        f"{stop}; no plan from {start_words} reached the target over the {search.built:,} "
        f"states it built (of the {len(search.item_of):,} it knew), {_reached(search, considered, unpriced, bought)}"
    )


def _not_solved(
    start_words: str, search: Search, considered, unpriced, error: ConvergenceError, clock, bought: BoughtStart | None
) -> str:
    """The refusal of a solve that did not end (`Late`, past `AFTER_NET` of the time net) or could not certify its values."""
    walk = "" if search.stopped is None else f"{stop_words(dataclasses.replace(search.stopped, what=''))}; "  # type: ignore[arg-type]
    if isinstance(error, Late):
        seconds = clock.budget.seconds
        why = (
            f"the solve over the {len(search.item_of):,} states the search knew stopped {AFTER_NET:.0%} of the time limit of "
            f"{seconds:,.0f} s past it ({clock.elapsed():,.0f} s spent, {error.seconds:,.1f} s of it solving; it stopped before "
            f"{error.step}): {NO_PLAN}"
        )
    else:
        allowed = (
            "where a plan's mean is certified to one part in a million, OR-32"
            if search.stopped is None
            else f"where the plan of a search a limit stopped is shown with an error of at most {STOPPED_ERROR:.0%} stated, OR-32"
        )
        why = (
            f"the solve over the {len(search.item_of):,} states the search knew could not certify its values (a certified relative "
            f"error of {error.error_bound:.3g}, {allowed}), so no plan is given with a mean that is not certified: {error}"
        )
    return f"{walk}{why}; the search started from {start_words}, {_reached(search, considered, unpriced, bought)}"


def _unreachable(start_words: str, search: Search, considered, unpriced, bought: BoughtStart | None) -> str:
    return (
        f"no sequence of the offered actions reaches the target from {start_words}: "
        f"the search went through {len(search.item_of)} states, {_reached(search, considered, unpriced, bought)}"
    )


def _reached(search: Search, considered, unpriced, bought: BoughtStart | None) -> str:
    """The most requirements one item met, the restart, and what was offered and left out: the tail of a refusal."""
    target = search.goal.target
    wanted = len(search.goal.accepted)
    best = max(wanted - len(search.goal.check(item, search.data).missing) for item in search.item_of.values())
    rarity = "" if any(item.rarity is target.rarity for item in search.item_of.values()) else (
        f"; no reached item is {target.rarity}"
    )
    offered = ", ".join(name for name, _ in considered) or "none"
    left_out = f"; left out for want of a price: {', '.join(item.name for item in unpriced)}" if unpriced else ""
    return (
        f"and the most requirements one item met at once was {best} of {wanted}{rarity}; a failed try restarts on "
        + ("a new base" if bought is None else "another such bought item")
        + f" ({NO_RESET.id}). Offered: {offered}{left_out}"
    )


def _described(item: Item, crafted_kept: bool, junk_merged: bool = True) -> str:
    """The state of `item` in words: its mods stand for any mod of the same groups that meets the same requirements. On a rare the
    search's key drops the crafted mark (`abstraction.Keying`, #1896) unless it keeps it (`crafted_kept`: `Keying.crafted`, while
    a Perfect or Corrupted essence is offered, #1920, or a key that is `state_of`'s, `Keying.reader` set); a kept mark is printed and
    the state covers no item crafted otherwise (#1935). A junk mod stands for another group only when the key merges junk
    (`junk_merged`: no `Keying.reader`)."""
    marked = item.rarity is not Rarity.RARE or crafted_kept
    mods = ", ".join(
        f"{mod.mod_id}{' (fractured)' if mod.fractured else ''}{' (crafted)' if mod.crafted and marked else ''}" for mod in item.mods
    )  # the fractured mark is always in the state and its key (OR-47, #2034)
    if not mods:
        return f"a {item.rarity} item with no mod"
    same = "another tier of the same groups that meets the same requirements"
    if item.rarity is Rarity.RARE:  # the search's key on a rare (`abstraction.Keying`, #1896)
        same += (
            ("" if crafted_kept else "; crafted or not")
            + ("; a mod the target does not use may also be one of another group of the same side and pool weights" if junk_merged else "")
        )
    return f"a {item.rarity} item with {mods} (or {same})"

