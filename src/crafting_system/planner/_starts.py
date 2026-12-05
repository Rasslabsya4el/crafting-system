"""The choice of a start: plan each start option with the existing planner and keep the cheapest total (ADR-0059, ticket #330).

`plan_with_starts` is `make_plan` for a target whose start item may also be made by a vendor recipe. The start options are a list of
priced candidates with a source (`_start_options`): the target's own start item (`plain`), then the recipe-made items that can
help. The choice is made here, **outside the solver**: one plan per candidate, each by `make_plan` on the target with that
candidate as its start item and its price as the start price, and the answer is the candidate with the smallest **total**, the start
price plus the plan's expected cost still to pay. Nothing in `solver` learns what a candidate is, so the choice works with today's
solver and with the one of #312.

* **Order and ties.** The plain start item is planned first, then the recipe starts from the cheapest to the dearest. A tie goes to
  the earlier one, so a recipe start must be strictly cheaper to win.
* **A sound shortcut.** A candidate whose start price alone is not below the best total found so far cannot win (the cost still
  to pay is never negative), so it is not planned; the report says so. This changes no answer.
* **The rule axis.** A recipe may read a rule axis (the elemental cap: `wiki` T3 is the plan, `coe` T2). The cheapest start is found
  at every reading; the plan is the one at the plan reading (the first value of every axis) and the answer carries the cheapest
  total at each reading and their range (ADR-0022, ADR-0059). A candidate planned for one reading is not planned again for another.
* **Off means untouched.** With `recipe_starts` false, or when no recipe takes the target's base kind, the result is exactly what
  `make_plan` returns, with no `starts`: the report and the JSON then read as they did before this ticket.
"""

import dataclasses
import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from crafting_system.budget import MEMORY, NO_PLAN, Binding, Budget, Clock, active, apart, running
from crafting_system.actions import sharing
from crafting_system.data import GameData
from crafting_system.items import effective_weight, tier_table
from crafting_system.items.tiers import accepted_by_tier, natural_tiers
from crafting_system.prices import PriceFile
from crafting_system.prices.price_source import DEFAULT_GAP_PERCENT, DEFAULT_PRICE_SOURCE
from crafting_system.targets import StartBuyError, StartKind, Target, start_price_key

from ._offers import Offer
from ._rounds import _bare
from ._envelope import Beaten, Net
from ._envelope_plan import certificate_gap, certificate_gap_text
from ._limits import approximate_limits
from ._plan import NoPricedAction, Plan, PlanError, StartPrice, add_risk, as_budget, make_plan, resolve_start_price, with_bindings, with_methods
from ._fractured_starts import fractured_mod_starts
from ._start_options import StartContext, StartList, StartSource, combine, vendor_recipe_starts
from ._start_types import (
    NOT_PRICED,
    SOURCE_PLAIN,
    ConsideredStart,
    Reading,
    ReadingChoice,
    StartCandidate,
    StartChoice,
)

PLAIN_KEY = "plain"
PLAIN_LABEL = "the target's own start item"
SOURCES: tuple[StartSource, ...] = (vendor_recipe_starts, fractured_mod_starts)  # a bought-item source (research #337) is one more entry
LOWEST_PRICE = 0.01  # Chaos: the least an item is sold for, at which a break-even plan's restarts cost least (#354)
NO_TIME_LEFT = "its break-even was not worked out: the run's limit had ended when its turn came"
NOT_FOR_A_PLAN = ("watch", "route_actions", "judges_route")  # what a break-even's plan does not take: it is no plan of the answer, and judges no route


def plain_candidate(
    data: GameData, target: Target, prices: PriceFile, override: float | None, price_source: str = DEFAULT_PRICE_SOURCE
) -> StartCandidate:
    """The target's own start item with its price (`resolve_start_price`); an unpriced bought one has no price (None) and fails when planned.

    A given start item (OR-6) costs 0 and is marked given; a bought one with no price is reported as unpriced, never as an infinite price.
    """
    try:
        price = resolve_start_price(data, target, prices, override, price_source)
        chaos, name, source, mark = price.chaos, price.name, price.source, price.mark
    except PlanError as error:
        chaos, name, source, mark = None, _key_of(data, target), str(error), None
    return StartCandidate(
        PLAIN_KEY, SOURCE_PLAIN, PLAIN_LABEL, target.start_item, chaos, name, source, given=target.start is not StartKind.BOUGHT, price_mark=mark
    )


def _key_of(data: GameData, target: Target) -> str | None:
    """The price key of a bought start item, or None when the target buys nothing or its item cannot be searched."""
    if target.start is not StartKind.BOUGHT:
        return None
    try:
        return start_price_key(data, target)
    except StartBuyError:
        return None


def _by_price(candidate: StartCandidate) -> tuple[float, str]:
    """The order of the candidates after the plain one: from the cheapest. A candidate a source offers is priced (its goods are)."""
    if candidate.price is None:
        raise PlanError(f"the start option {candidate.label!r} has no price, so it cannot be compared")
    return (candidate.price, candidate.key)


def readings_of(axes: tuple[tuple[str, tuple[str, ...]], ...]) -> list[Reading]:
    """Every reading of the rule axes, the plan reading (the first value of each axis) first; `[()]` when there is no axis."""
    if not axes:
        return [()]
    names = [name for name, _ in axes]
    return [tuple(zip(names, values, strict=True)) for values in itertools.product(*(values for _, values in axes))]


@dataclass
class _Outcome:
    """What planning one candidate gave: a plan, or an error; `plan` is dropped once it is not the plan of the answer."""

    plan: Plan | None
    mean_remaining: float
    total: float
    error: str | None
    approximate: bool
    proved: str = ""  # for a plan the envelope search did not prove the cheapest (it stopped at a proved gap or at a net, #826): what was proved
    refusal: PlanError | None = None  # the refusal itself, so the answer of a run with no plan reads what the search kept with it (#1760)


def _plan_candidate(
    data: GameData, target: Target, prices: PriceFile, candidate: StartCandidate, override: float | None, **kwargs: Any
) -> _Outcome:
    """Plan `target` from `candidate` with the existing planner; a `PlanError` is an outcome, not a crash."""
    try:
        if candidate.key == PLAIN_KEY:
            plan = make_plan(data, target, prices, start_price=override, with_risk=False, **kwargs)
        else:
            # the recipe-made item is bought (its goods have a price) and is priced by the candidate, never by the target's own key
            moved = dataclasses.replace(target, start_item=candidate.item, start=StartKind.BOUGHT)
            if candidate.price is None or not candidate.price > 0:
                raise PlanError(f"the start option {candidate.label!r} has no price above 0, so it cannot be bought")
            price = StartPrice(candidate.price_name, candidate.price, candidate.price_source)
            plan = make_plan(data, moved, prices, start_price_of=price, with_risk=False, **kwargs)
    except PlanError as error:
        # kept without its tracebacks: their frames hold the search that raised it (`_rounds._bare`, #1325)
        return _Outcome(None, math.inf, math.inf, str(error), False, refusal=_bare(error))
    crafting = plan.mean_remaining + plan.finish_value  # the finishes depend on the start's own sockets and quality (#159), so starts compare with them
    return _Outcome(plan, crafting, plan.start_price.chaos + crafting, None, plan.approximation is not None, _proved(plan))


def _proved(plan: Plan) -> str:
    """What the row of a start option says when its plan was not proved the cheapest from that start (OR-13): the gap the search proved."""
    search = plan.search
    if search is None or search.exact:
        return ""
    gap = certificate_gap(search)
    if gap is None:
        return "the crafting cost is the cost of the plan found from this start, which is not proved the cheapest"
    return f"the crafting cost is the cost of the plan found from this start, proved at most {certificate_gap_text(gap)} above the cheapest plan from it"


def plan_with_starts(
    data: GameData,
    target: Target,
    prices: PriceFile,
    *,
    recipe_starts: bool = True,
    start_price: float | None = None,
    sources: tuple[StartSource, ...] = SOURCES,
    offers: Iterable[Offer] | None = None,
    price_source: str = DEFAULT_PRICE_SOURCE,
    price_gap_percent: float = DEFAULT_GAP_PERCENT,
    today: date | None = None,
    net: Net | None = None,
    break_evens: bool = True,
    **kwargs: Any,
) -> Plan:
    """Plan `target` from every start option and return the plan of the cheapest total, with the comparison in `Plan.starts`.

    `break_evens` false leaves each start option with no price (#354) listed with no break-even, for the caller to work out after its whole
    answer (`with_break_evens`, as `plan_target` does), so that its searches take nothing from the answer's own stages.

    `recipe_starts` is the user setting: false makes this exactly `make_plan`. `start_price` is the plain start item's price for
    this run (it does not apply to a recipe start, whose price is its goods). `kwargs` go to `make_plan` unchanged (`rates`, `strands`);
    `budget` and `net` make the run's one budget (`_plan.as_budget`, #825), and its clock is one for the whole run: each start option gets
    what the ones before it left, the risk of the kept one what they all left, and the limits that bound are listed once, on the answer. `sources` are the start sources after the plain one. `price_source` (`ninja`, `trade`, `both`), `price_gap_percent`
    and `today` are the profile setting of ticket #357; they go to every source in its `StartContext` and change nothing for the plain
    start item or for a recipe start, which are priced from the price file as before. Raises `PlanError` as `make_plan` does when no
    start option reaches the goal (the message is the plain start item's).
    """
    offers = tuple(offers) if offers is not None else None  # several plans read them
    target = with_methods(target, kwargs.pop("methods", None))  # every start option is planned with the run's methods (#405)
    budget = as_budget(kwargs.pop("budget", None), net)
    kwargs = {**kwargs, "price_source": price_source, "budget": budget}  # every plan reads the trade prices under the profile setting
    with running(budget.start() if budget is not None else None) as clock, sharing():  # the start options share their exact draws (#1194)
        plan = _with_starts(data, target, prices, recipe_starts, start_price, sources, offers, price_gap_percent, today, break_evens, **kwargs)
    return with_bindings(plan, clock)


def _with_starts(
    data: GameData,
    target: Target,
    prices: PriceFile,
    recipe_starts: bool,
    start_price: float | None,
    sources: tuple[StartSource, ...],
    offers: tuple[Offer, ...] | None,
    price_gap_percent: float,
    today: date | None,
    break_evens: bool,
    **kwargs: Any,
) -> Plan:
    """`plan_with_starts` inside the run's clock; `kwargs` go to `make_plan` unchanged (`price_source` among them)."""
    price_source = kwargs["price_source"]
    if not recipe_starts:
        return make_plan(data, target, prices, start_price=start_price, offers=offers, **kwargs)
    listing = combine([source(StartContext(data, target, prices, price_source, price_gap_percent, today)) for source in sources])
    if not listing.candidates and not listing.refused:
        return make_plan(data, target, prices, start_price=start_price, offers=offers, **kwargs)

    plain = plain_candidate(data, target, prices, start_price, price_source)
    unpriced = [candidate for candidate in listing.candidates if candidate.price is None]  # #354: planned only for their break-even, after the answer
    order = [plain, *sorted((candidate for candidate in listing.candidates if candidate.price is not None), key=_by_price)]
    outcomes: dict[str, _Outcome] = {}
    skipped: dict[str, str] = {}
    by_reading: list[ReadingChoice] = []
    chosen_key: str | None = None
    for index, reading in enumerate(readings_of(listing.axes)):
        best_key, best_total = None, math.inf
        for candidate in order:
            if not candidate.exists_in(reading):
                continue
            if candidate.key not in outcomes:
                if candidate.key != PLAIN_KEY and candidate.price is not None and candidate.price >= best_total:
                    skipped.setdefault(candidate.key, f"its start price {candidate.price:,.2f} Chaos is not below the best total found, {best_total:,.2f}")
                    continue
                outcomes[candidate.key] = _plan_candidate(data, target, prices, candidate, start_price, offers=offers, **kwargs)
            total = outcomes[candidate.key].total
            if total < best_total:
                best_key, best_total = candidate.key, total
        by_reading.append(ReadingChoice(reading, best_key, best_total))
        if index == 0:
            chosen_key = best_key
        for key, outcome in outcomes.items():
            if key != chosen_key:
                outcome.plan = None  # only the plan of the answer is kept
    if chosen_key is None:
        plain_outcome = outcomes[PLAIN_KEY]
        if plain_outcome.refusal is not None:  # the plain start's own refusal, whole: its kind and what its search kept (#1760)
            raise plain_outcome.refusal
        raise PlanError(plain_outcome.error or "no start option reaches the goal")
    chosen = next(candidate for candidate in order if candidate.key == chosen_key)
    plan = outcomes[chosen_key].plan
    assert plan is not None
    plan = add_risk(plan)  # the risk grid is measured for the start that is kept, not for each one that was compared
    considered = []
    for candidate in order:
        outcome = outcomes.get(candidate.key)
        if outcome is None:
            considered.append(ConsideredStart(candidate, "not planned", None, None, False, skipped.get(candidate.key, "")))
        elif outcome.error is not None:
            considered.append(ConsideredStart(candidate, "failed", None, None, False, outcome.error))
        else:
            state = "chosen" if candidate.key == chosen_key else "planned"
            considered.append(ConsideredStart(candidate, state, outcome.mean_remaining, outcome.total, outcome.approximate, outcome.proved))
    best = by_reading[0].total  # the answer's total at the plan reading: what an unpriced start must beat
    if break_evens:  # after the answer and its risk, on the time left (a library call); `plan_target` works them out after its whole answer
        considered.extend(break_evens_in_shares(data, target, prices, unpriced, best, offers=offers, **kwargs))
    else:
        considered.extend(ConsideredStart(candidate, NOT_PRICED, None, None, False) for candidate in unpriced)
    choice = StartChoice(
        chosen, tuple(considered), listing.refused, listing.axes, tuple(by_reading), _claims(chosen, order, tuple(by_reading))
    )
    # a start whose plan is only proved within a gap can be cheaper than shown by that gap, so the answer is the cheapest only to within it (#826)
    limits = approximate_limits(plan.limits) if any(outcome.proved for outcome in outcomes.values()) else plan.limits
    return dataclasses.replace(plan, starts=choice, limits=limits)


def with_break_evens(data: GameData, target: Target, prices: PriceFile, plan: Plan, budget: Budget | None, **kwargs: Any) -> Plan:
    """`plan` with the break-even of each start option it lists with no price (#354), worked out under `budget`, a clock of its own that
    starts now: the caller gives it what is left of the run's limit once the answer is final, so the answer's search, its risk and its proof
    are those of a run with no such option. A budget with no time left gives each row "not worked out" and its reason. `kwargs` are the
    run's settings for `make_plan` (`methods` among them)."""
    choice = getattr(plan, "starts", None)  # a stand-in plan of a test may carry no start choice
    if choice is None or not any(row.unpriced for row in choice.considered):
        return plan
    target = with_methods(target, kwargs.pop("methods", None))
    unpriced = [row.candidate for row in choice.considered if row.unpriced]
    with running(budget.start() if budget is not None else None), sharing():
        found = dict(zip((each.key for each in unpriced), break_evens_in_shares(data, target, prices, unpriced, choice.total, **kwargs), strict=True))
    rows = tuple(found[row.candidate.key] if row.unpriced else row for row in choice.considered)
    return dataclasses.replace(plan, starts=dataclasses.replace(choice, considered=rows))


def break_evens_in_shares(
    data: GameData, target: Target, prices: PriceFile, unpriced: list[StartCandidate], total: float, **kwargs: Any
) -> list[ConsideredStart]:
    """The rows of the start options with no price, in the order of `unpriced`, each worked out on its own share of what is left (#2152).

    The options are taken in `hope_order` (the one that could be cheapest first). Each runs under a clock of its own (`budget.apart`) whose
    limit is the time left over the options not yet done, so an option that ends early passes what it did not use to the ones after it, and
    none takes the others' time: R17's night run of 5 Dec gave one fractured start all 98 minutes left and the five others none. A run counted
    in states shares its states left the same way. With no clock, or no time net, each runs as the run does."""
    run = active()
    rows: dict[str, ConsideredStart] = {}
    order = hope_order(data, target, unpriced)
    for done, candidate in enumerate(order):
        share = _share(run, len(order) - done)
        if share is None:
            rows[candidate.key] = break_even(data, target, prices, candidate, total, **kwargs)
            continue
        with apart(share.start()):
            rows[candidate.key] = break_even(data, target, prices, candidate, total, **kwargs)
    return [rows[candidate.key] for candidate in unpriced]


def _share(run: Clock | None, starts_left: int) -> Budget | None:
    """The limit of the next of `starts_left` start options: the run's time left over them (its states left, in a run counted in states);
    None with no clock of the run."""
    if run is None:
        return None
    budget = run.budget
    if budget.counted:
        left = run.states_left() or 0
        return dataclasses.replace(budget, states=max(left // starts_left, 1) if left > 0 else 0)
    left = run.left()
    if left is None:
        return budget
    # the aim is the run's, what is left of it (long passed after a heavy answer): a share does not prove exactly for a new minute (OR-39)
    aim = None if budget.aim_seconds is None else max(budget.aim_seconds - run.elapsed(), 0.0)
    return dataclasses.replace(budget, seconds=left / starts_left, aim_seconds=aim)


def hope_order(data: GameData, target: Target, unpriced: list[StartCandidate]) -> list[StartCandidate]:
    """The start options with no price in the order their break-evens are worked out: the one that could be cheapest first (#2152).

    By mechanism, not by measure: a fractured start already holds one wanted mod, and what it saves is the crafting of that mod. The crafting
    of a target is ruled by its rarest mod (the attempts a reroll needs go as one over its chance), so the start that holds the rarest wanted
    mod is the likeliest to leave the cheapest crafting and the highest break-even. The rarity read is the weight with which a roll on the base
    gives that mod or a better tier of its family (the tiers that meet the same requirement), at the target's item level: the lowest weight
    first. A start with no fractured mod of its own (another source) comes after them; ties go by key."""
    base = data.base_items.get(target.base_id)
    own = {mod.mod_id for mod in target.start_item.mods}

    def weight(candidate: StartCandidate) -> float:
        if base is None:
            return math.inf
        tags = base.tags
        held = [mod.mod_id for mod in candidate.item.fractured_mods if mod.mod_id not in own and mod.mod_id in data.mods]
        if not held:
            return math.inf
        mod = data.mods[held[0]]
        table = tier_table(data, target.base_id)
        natural = natural_tiers(data, target.base_id, table)
        if mod.id not in natural:
            return math.inf
        family = frozenset(
            each_id for each_id in table
            if (data.mods[each_id].type, data.mods[each_id].generation_type, data.mods[each_id].domain) == (mod.type, mod.generation_type, mod.domain)
        )  # fmt: skip
        # its tier or better, by the one tier rule (`items.tiers.accepted_by_tier`), that the item level allows
        better = accepted_by_tier(data, target.base_id, target.item_level, family, natural[mod.id], table)
        return float(sum(effective_weight(data.mods[each], tags) for each in better if data.mods[each].required_level <= target.item_level))

    return sorted(unpriced, key=lambda candidate: (weight(candidate), candidate.key))


def unworked_words(error: PlanError, stopped: tuple[Binding, ...] = ()) -> str:
    """Why the plan of a break-even was not made, in a player's words (#354): never the planner's terms, never an empty list. A stop names
    the share of the time this start option had (#2152), so a row says what it was given."""
    if isinstance(error, NoPricedAction):
        if not error.missing:
            return "none of the methods this run may use works on that item, so no plan from it exists here"
        return f"the price list has no price for what could be used on that item ({', '.join(error.missing)})"
    if NO_PLAN in str(error):
        memory = next((binding for binding in stopped if binding.limit == MEMORY), None)
        if memory is not None:  # the memory net stopped it, not its share of the time (OR-13: the cut says what stopped it)
            return f"the memory limit of {memory.given:,.0f} MB ({memory.reached:,.0f} MB held) was reached before a plan from it was found"
        return f"{share_words()} ended before a plan from it was found"
    return f"no plan from it reaches the target with this run's methods and prices ({error})"


def share_words() -> str:
    """The limit this start option's break-even ran under, in words (#2152): its share of the time left, or of the states left."""
    clock = active()
    given = None if clock is None else clock.budget
    if given is not None and given.seconds is not None:
        seconds = f"{given.seconds:,.0f}" if given.seconds >= 10 else f"{given.seconds:.1f}"
        return f"its share of the run's time left ({seconds} s)"
    if given is not None and given.states is not None:
        return f"its share of the run's states left ({given.states:,})"
    return "the run's limit"


def break_even(data: GameData, target: Target, prices: PriceFile, candidate: StartCandidate, total: float, **kwargs: Any) -> ConsideredStart:
    """The row of a start option with no price (#354): the price under which it beats the answer of total `total` (its break-even).

    The plan from it is made as if it cost `total` (a restart buys it again at that price, or wipes it when that is cheaper, OR-42: the fractured mod stays), crafting cost C. At any price P under `total` the
    plan from it costs at most P + C, since a cheaper restart is never a dearer option; so it beats `total` whenever P is under `total` - C,
    and that is the break-even said. Where restarts are never worth their price (each reroll starts over by itself) it is exact; elsewhere the
    option may still win a little above it. A start that does not win under `total` never wins, so no price above it needs a plan. The search
    at `total` ends once its lower figure reaches `total` (`make_plan(beaten_at=)`), so a start that cannot win at that price leaves the time to
    its plan at the lowest price (#2152). Both run on the active clock, after the answer and its risk: this start option's share
    (`break_evens_in_shares`), within what the machine's net leaves (OR-39, OR-40); what stopped them is said on this row, never on the
    answer's own limits, which are the answer's plan's. `kwargs` go to `make_plan` (the run's settings).
    """
    clock = active()
    if clock is not None and (clock.left() == 0.0 or clock.states_left() == 0):
        return ConsideredStart(candidate, NOT_PRICED, None, None, False, NO_TIME_LEFT)
    if not (0.0 < total < math.inf):
        return ConsideredStart(candidate, NOT_PRICED, None, None, False, "its break-even was not worked out: the answer has no total above 0 to beat")
    settings = {key: value for key, value in kwargs.items() if key not in NOT_FOR_A_PLAN}
    moved = dataclasses.replace(target, start_item=candidate.item, start=StartKind.BOUGHT)

    def crafting_at(chaos: float, why: str, beaten_at: float | None = None) -> tuple[float, list[str]] | str | None:
        """The crafting cost of the plan from the candidate bought at `chaos` and what its row says of that plan, or the words of a refusal;
        None when its search showed that no plan from it costs less than `beaten_at` (`_envelope.Beaten`)."""
        held = len(clock.bindings) if clock is not None else 0
        try:
            price = StartPrice(candidate.price_name, chaos, why)
            plan = make_plan(data, moved, prices, start_price_of=price, with_risk=False, beaten_at=beaten_at, **settings)
        except Beaten:
            return None
        except PlanError as error:
            return f"its break-even was not worked out: {unworked_words(error, tuple(clock.bindings[held:]) if clock is not None else ())}"
        finally:
            stopped = [] if clock is None else clock.bindings[held:]
            if clock is not None:
                del clock.bindings[held:]
        notes = [_proved(plan)] if _proved(plan) else []
        notes.extend(f"its search stopped: {binding.words()}" for binding in stopped)
        return plan.mean_remaining + plan.finish_value, notes

    # the search from it bought at `total` ends as soon as its lower figure reaches `total` (no plan from it then saves anything at that price),
    # its bound at the start included: R17's +1 to Level of all Skill Gems start had a bound of 48,961,557 c against an answer of 28,666 c and
    # searched on for 98 minutes (#2152); the time it does not take goes to the plan at the lowest price
    found = crafting_at(total, "the answer's total, for the break-even", beaten_at=total)
    if isinstance(found, str):
        return ConsideredStart(candidate, NOT_PRICED, None, None, False, found)
    if found is not None:
        crafting, notes = found
        if total - crafting > 0:
            return ConsideredStart(candidate, NOT_PRICED, crafting, None, False, "; ".join(notes), total - crafting)
    # its restarts at `total` make it no cheaper; a cheap item restarts cheaply, so the claim "at any price" needs the plan at the lowest price
    low = crafting_at(LOWEST_PRICE, "the lowest price, for the break-even")
    assert low is not None  # (no figure to beat)
    if isinstance(low, str):
        return ConsideredStart(candidate, NOT_PRICED, None, None, False, low)
    crafting, notes = low
    if LOWEST_PRICE + crafting >= total and not notes:  # P + C(P) >= P + C(LOWEST_PRICE) >= total for every price P of LOWEST_PRICE or more; only a proved C says so
        return ConsideredStart(candidate, NOT_PRICED, crafting, None, False, "; ".join(notes), 0.0)
    if LOWEST_PRICE + crafting >= total:  # the plan at the lowest price was not proved: "at any price" is not said on it
        words = "its break-even was not worked out: the plan from it at the lowest price was not proved the cheapest, and it costs more than this plan"
    else:
        words = f"it can be cheaper than this plan only if it costs under {total - crafting:,.2f} Chaos, and the price under which it is was not worked out"
    return ConsideredStart(candidate, NOT_PRICED, crafting, None, False, "; ".join([words, *notes]))


def _claims(chosen: StartCandidate, order: list[StartCandidate], by_reading: tuple[ReadingChoice, ...]) -> tuple[str, ...]:
    """The `approximate` claims the answer rests on: those of the chosen start, and of every start that depends on a rule axis
    when the axis changes the cheapest total (then the range needs its reason)."""
    totals = [entry.total for entry in by_reading]
    found = set(chosen.claims)
    if max(totals) - min(totals) > 1e-9 * max(1.0, abs(max(totals))):
        found |= {claim for candidate in order if candidate.axis is not None for claim in candidate.claims}
    return tuple(sorted(found))
