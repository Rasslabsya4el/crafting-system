"""`plan_target(target, prices, data)`: the PoE2 planner's one entry, a target and prices in, a `Plan` out (or `PlanRefused`).

It resolves the target on the data (`targets.resolve_target`), lists the priced actions (`offers.py`), searches the states the
actions reach from a bought normal base with the shared solver (`search.py`, `crafting_system.solver.solve_packed_model`: the mean cost to the
goal of every state and the cheapest action in each), and returns the plan from the start. The plan's mean cost is the base's price
plus the start's value, in Exalted Orbs; every retry on a new base pays the base again.

A plan is labelled "best plan found, not proved" (OR-59): the solve is exact over the actions it was offered, which are not every
method of the game. `considered` names them, `unpriced` the ones the price file left out. An action offered at a price that is not
a market price (a thin, an old or an unjudged line, OR-8) is in `marked` with the price's words, and its line in `lines()` says them
(#1947), as the start's line says where the base's price comes from.

The start base's price is `offers.start_price`'s: the price file's for a normal base of the target's item level (`PriceFile.bases`,
read on the trade site, #1876, #1893), with its source and date in `start_fact`; without one, a price the caller states (`base_price`,
labelled as stated).

Refused, with the reason in words (`PlanRefused`): a start base with no price in the price file and none stated (the reason says how
a base is priced, #1892), a
target the base cannot hold (the `TargetError` of `resolve_target`), and a
target no sequence of the offered actions reaches from the start (the reason says how many states were searched, which actions
were offered and which were left out, and the most requirements one reached item met at once).

The run's limits (`limits.py`, #1881; OR-39, OR-40): `budget`, else the planner settings of the machine (`limits.machine_budget`).
The solve is the packed one (numpy, ADR-0063): the object solver (`solver.solve`) took about 200 s on 27,668 states after a
60 s walk had stopped, the packed one 3.4 s on 14,170 (#1881, `.claude/scratch/t1881/`); the same values within the solver's tolerance.
A search a limit stopped gives the best plan over the states it searched, its mean exact, and says which limit stopped it (`stopped`,
a line of `lines()`); when no plan reaches the goal within them it is refused with "no plan found yet" and the limit (OR-13, OR-33).
A time net is shared between the walk and the solve (`limits.py`, #1905): a solve still running `AFTER_NET` (5%) of the net past it
is stopped and the run refused with that reason, so a run under a time net answers by then. A solve that cannot certify its values
to the solver's bound (its `ConvergenceError`) is refused with the solver's reason (#1906; OR-13, OR-32): no plan is shown with a mean
that is not certified.
"""

import dataclasses
import math
from collections import deque
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.budget import AFTER_NET, NO_PLAN, Binding, Budget, Clock, running
from crafting_system.solver import ConvergenceError, Late, solve_packed_model

from crafting_system_poe2.abstraction import State
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, Rarity
from crafting_system_poe2.prices.price_file import PriceFile
from crafting_system_poe2.targets import Goal, Target, TargetError, resolve_target

from .limits import machine_budget, solve_deadline
from .offers import NOT_BY_DEFAULT_ISSUE, NoStartPrice, StatedPrice, Unpriced, action_name, offers_for, start_price
from .search import NO_RESET, Move, Search, stop_words

NOT_PROVED = "best plan found, not proved"


class PlanRefused(ValueError):
    """No plan can be made for the target; the message is the reason."""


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
    error_bound: float  # the solver's certified relative error of the values
    stopped: Binding | None = None  # the limit that stopped the search, in words by `Binding.words`; None: it searched every state
    label: str = NOT_PROVED
    marked: tuple[tuple[str, str], ...] = ()  # the offered actions whose price is not a market price, with its words (`Offer.marked`)
    not_offered: tuple[Unpriced, ...] = ()  # priced actions left out unless the caller asks (`offers.Offers.not_offered`)

    def step(self, state: State) -> Step | None:
        return next((step for step in self.steps if step.state == state), None)

    def lines(self) -> tuple[str, ...]:
        """The plan in words: the start, then each action the plan uses with the states it is used in."""
        found = [f"{self.label}: mean cost {self.mean_cost:.4g} Exalted Orbs."]
        if self.stopped is not None:
            words = stop_words(self.stopped)
            found.append(f"{words[:1].upper()}{words[1:]}.")
        price = f"{self.start_price:.4g} Exalted Orbs" + (f" ({self.start_fact})" if self.start_fact else "")
        found.append(f"Buy a normal {self.base_name}, item level {self.target.item_level}: {price}.")
        by_move: dict[Move, list[Step]] = {}
        for step in self.steps:
            by_move.setdefault(step.move, []).append(step)
        marks = dict(self.marked)
        for move, steps in by_move.items():
            first = steps[0]
            where = _described(first.item) + (f" and {len(steps) - 1} other states" if len(steps) > 1 else "")
            mark = None if move.restart else marks.get(move.action)
            price = f"{first.price:.4g} Exalted Orbs a use" + (f"; {mark}" if mark else "")
            found.append(f"{move.words(self.base_name)} ({price}): on {where}.")
        found.append(f"Considered: {', '.join(f'{name} ({price:.4g})' for name, price in self.considered)}.")
        if self.unpriced:
            found.append(f"Left out, no price: {', '.join(item.name for item in self.unpriced)}.")
        if self.not_offered:
            names = ", ".join(item.name + (f" ({item.marked})" if item.marked else "") for item in self.not_offered)
            found.append(f"Left out, offered only when asked ({NOT_BY_DEFAULT_ISSUE}): {names}.")
        return tuple(found)


def plan_target(
    target: Target,
    prices: PriceFile,
    data: GameData,
    *,
    base_price: StatedPrice | None = None,
    budget: Budget | None = None,
    replacing_essences: bool = False,
) -> Plan:
    """The cheapest plan for `target` at `prices` over the offered actions, or `PlanRefused` with the reason. `base_price` is the
    start base's price when the price file has none for the target's item level, with its source (`offers.start_price`). `budget` is
    the run's limits, else the machine's planner settings (`limits.py`); a run already holding a clock (`budget.running`) keeps its own.
    `replacing_essences` offers the Perfect and Corrupted essences too (`offers.offers_for`, off by default, #1936)."""
    with running((budget if budget is not None else machine_budget()).start()) as clock:
        return _plan(target, prices, data, base_price, clock, replacing_essences)


def _plan(
    target: Target, prices: PriceFile, data: GameData, base_price: StatedPrice | None, clock: Clock | None, replacing_essences: bool
) -> Plan:
    try:
        goal = resolve_target(target, data)
    except TargetError as error:
        raise PlanRefused(f"the target cannot be held: {error}") from error
    base_name = data.base_items[goal.base_id].name
    offers = offers_for(data, goal.base_id, prices, replacing_essences=replacing_essences)
    try:
        price, fact = start_price(data, goal.base_id, prices, base_price, target.item_level)
    except NoStartPrice as error:
        raise PlanRefused(str(error)) from error
    start_item = Item.build(data, goal.base_id, target.item_level, Rarity.NORMAL, raised=target.raised)
    search = Search(data, goal, offers.offered, start_item, price, clock)
    considered = tuple((action_name(data, offer.action), offer.price) for offer in offers.offered)
    marked = tuple((action_name(data, offer.action), offer.marked) for offer in offers.offered if offer.marked)
    try:
        solution = solve_packed_model(search, [search.start], late=solve_deadline(clock))
    except ConvergenceError as error:  # `Late` too (#1905, #1906; OR-13, OR-33)
        raise PlanRefused(_not_solved(target, base_name, search, considered, offers.unpriced, error, clock)) from error
    value = solution.values[search.start]
    if not math.isfinite(value):
        if search.stopped is not None:
            raise PlanRefused(_stopped_before_a_plan(target, base_name, search, considered, offers.unpriced))
        raise PlanRefused(_unreachable(target, base_name, search, considered, offers.unpriced))
    stopped = None
    if search.stopped is not None:
        stopped = dataclasses.replace(search.stopped, what=(
            f"the plan is the best found over the {search.built:,} states it built, and a state past them starts again on a new base"
        ))  # fmt: skip
    steps = []
    seen = {search.start}
    queue = deque([search.start])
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
    return Plan(
        target, goal, base_name, search.start, price, fact, price + value, tuple(steps), considered, offers.unpriced,
        len(solution.values), solution.error_bound, stopped, marked=marked, not_offered=offers.not_offered,
    )  # fmt: skip


def _stopped_before_a_plan(target: Target, base_name: str, search: Search, considered, unpriced) -> str:
    stop = stop_words(dataclasses.replace(search.stopped, what=NO_PLAN))  # type: ignore[arg-type]
    return (
        f"{stop}; no plan from a normal {base_name} of item level {target.item_level} reached the target over the {search.built:,} "
        f"states it built (of the {len(search.item_of):,} it knew), {_reached(target, search, considered, unpriced)}"
    )


def _not_solved(target: Target, base_name: str, search: Search, considered, unpriced, error: ConvergenceError, clock) -> str:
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
        why = (
            f"the solve over the {len(search.item_of):,} states the search knew could not certify its values (a certified relative "
            f"error of {error.error_bound:.3g}, where a plan's mean is certified to one part in a million, OR-32), so no plan is given "
            f"with a mean that is not certified: {error}"
        )
    return f"{walk}{why}; the search started from a normal {base_name} of item level {target.item_level}, {_reached(target, search, considered, unpriced)}"


def _unreachable(target: Target, base_name: str, search: Search, considered, unpriced) -> str:
    return (
        f"no sequence of the offered actions reaches the target from a normal {base_name} of item level {target.item_level}: "
        f"the search went through {len(search.item_of)} states, {_reached(target, search, considered, unpriced)}"
    )


def _reached(target: Target, search: Search, considered, unpriced) -> str:
    """The most requirements one item met, the restart, and what was offered and left out: the tail of a refusal."""
    wanted = len(search.goal.accepted)
    best = max(wanted - len(search.goal.check(item, search.data).missing) for item in search.item_of.values())
    rarity = "" if any(item.rarity is target.rarity for item in search.item_of.values()) else (
        f"; no reached item is {target.rarity}"
    )
    offered = ", ".join(name for name, _ in considered) or "none"
    left_out = f"; left out for want of a price: {', '.join(item.name for item in unpriced)}" if unpriced else ""
    return (
        f"and the most requirements one item met at once was {best} of {wanted}{rarity}; a failed try restarts on a new base "
        f"({NO_RESET.id}). Offered: {offered}{left_out}"
    )


def _described(item: Item) -> str:
    """The state of `item` in words: its mods stand for any mod of the same groups that meets the same requirements."""
    marked = item.rarity is not Rarity.RARE  # a rare's state holds no crafted mark (`abstraction.Keying`, #1896)
    mods = ", ".join(f"{mod.mod_id}{' (crafted)' if mod.crafted and marked else ''}" for mod in item.mods)
    if not mods:
        return f"a {item.rarity} item with no mod"
    same = "another tier of the same groups that meets the same requirements"
    if item.rarity is Rarity.RARE:  # the search's key on a rare (`abstraction.Keying`, #1896)
        same += (
            "; crafted or not; a mod the target does not use may also be one of another group of the same side and pool weights"
        )
    return f"a {item.rarity} item with {mods} (or {same})"

