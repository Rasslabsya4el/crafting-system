"""The prices a plan buys with, their sources and their marks: plain facts and approximate inputs (#616, #598 point 2, OR-7, OR-8, OR-12, OR-23).

`price_uses(plan, policy)` lists, for the policy a report shows, every priced resource its actions consume (and the start item, when
it is bought): the price, where it came from (`prices.provenance`), how many units the plan expects to use of it, and the marks
`prices.price_marks` gives it. The text report and the page print that list under "Prices"; `price_inputs` turns the marked ones into
the "Approximate inputs" the answer already prints (OR-23), so every channel that lists approximate inputs lists these too.

The expected uses are solved only for a price that could be marked for depth: a resource whose depth in units is at least the most
the plan could buy (its whole expected cost over the price) needs no solve, and one with no depth recorded needs none either. They are the
expected visits of the policy's item states summed by the action each takes (`expected_uses`): the visits of the route page's own solve
(`_route_flow._solved`, sparse, a block of edges at a time, made once for a chain and kept on it), so the price list and the uses of the
page's steps are one number. Before #1381 they were solved by `risk.expected_totals`, dense on each cycle of the policy shown: on R20's
lumped view (28,773 blocks in one cycle) that is a matrix of 6.6 GB, copied twice, and the kernel killed the run after its plan was made.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

from crafting_system.prices import CHAOS_ORB, DIVINE_ORB
from crafting_system.prices.price_marks import PriceMark, chaos_text, judged_depth, price_marks, provenance_of, units_text, uses_text
from crafting_system.prices.provenance import HAND_SET, OBSERVATIONS, TRADE, WIDER, Provenance, capped
import numpy as np

from crafting_system.solver import Action
from crafting_system.planner import Plan

from ._reach import policy_states
from ._route_flow import Chain, _solved, chain_of_policy

UNIT_WORDS = "the unit every price is in"
RATE_WORDS = "the price file's Divine rate"


@dataclass(frozen=True)
class PriceUse:
    """One priced resource of the answer: what it costs, where the price is from, what the plan expects to use, and why it is marked (if it is)."""

    name: str
    chaos: float
    source: str  # in a player's words: "poe.ninja exchange, Allflame, 2026-11-07"
    depth: float | None  # the units behind the price; None when not recorded
    uses: float | None  # the units the plan expects to buy; None when not solved
    marks: tuple[PriceMark, ...]
    wider: str | None = None  # what a stand-in price was read for, in words; None for the exact item
    supply: str | None = None  # the supply the reading saw, in words ("399 listings seen that day"); None when none is known (#1597)
    paid_as: str | None = None  # goods no price list holds (`Action.stand_ins`): the resource they are paid as ("Chaos Orb")
    found: int | None = None  # a price set by hand from a search's cheapest listings: the listings that search found (#2117)

    @property
    def approximate(self) -> bool:
        return bool(self.marks)

    def market(self) -> tuple[float, str] | None:
        """The count the plan's purchases are judged against and its words (#2117): the listings a hand-set price's search found, with the
        cheapest it averaged, where it found more than it averaged ("the 164 listings its search found (the price is the mean of the 5
        cheapest)"), never the averaged ones ("against the mean of the 5 cheapest of the 164 ...: more than the market showed" read as
        the market holding 5); else the reading's depth with its supply words. None without a depth."""
        if self.depth is None:
            return None
        if self.found is not None and self.found > self.depth:
            n = int(self.depth)
            averaged = f"the mean of the {n:,} cheapest" if n > 1 else "the cheapest"
            return float(self.found), f"the {self.found:,} listings its search found (the price is {averaged})"
        return self.depth, self.supply or units_text(self.depth) + " units"


STAND_IN_FEE = "stand-in-fee"  # the mark of goods paid at a fixed price, with no market read (#1597)
NO_SUPPLY = "no supply known"


def supply_words(provenance: Provenance | None, found: int | None = None) -> str | None:
    """What the reading saw of the market, in a player's words, by what its depth counts (#1597): the listings poe.ninja saw that day, the
    units the trade site's listings held, or the units traded that day. None when no depth is recorded.

    A price set by hand from a search's cheapest listings says it so, with the listings that search found (`found`, the entry's
    `detail`) when known (#2115: R14's start read "5 units listed" beside "the exact item's own listings (few or none)" and "the exact
    item has 0 listings", three counts of two searches; the 5 were the cheapest of the 164 its wider search found)."""
    if provenance is None or provenance.depth is None:
        return None
    if provenance.kind == HAND_SET and provenance.listings:
        n = provenance.listings
        if found is not None and found > n:
            return f"the mean of the {n:,} cheapest of the {found:,} listings its search found" if n > 1 else f"the cheapest of the {found:,} listings its search found"
        return f"the mean of the {n:,} cheapest listings its search found" if n > 1 else "the cheapest listing its search found"
    if provenance.depth_unit == OBSERVATIONS:
        if capped(provenance):  # the count stops at the cap: the listings were that many or more (#930)
            return f"at least {units_text(provenance.depth)} listings seen that day (poe.ninja counts no further)"
        return f"{units_text(provenance.depth)} listings seen that day"
    if provenance.kind in (TRADE, HAND_SET):
        return f"{units_text(provenance.depth)} units listed"
    return f"{units_text(provenance.depth)} units traded that day"


def _stand_ins(plan: Plan, labels: Mapping[str, Action]) -> dict[tuple, dict[str, int]]:
    """Goods paid as another resource at a fixed price (`Action.stand_ins`): (the stand-in's goods, price and words, the resource paid) ->
    {offer label -> units one use takes}."""
    data = getattr(getattr(plan, "abstraction", None), "data", None)
    found: dict[tuple, dict[str, int]] = {}
    for label, action in labels.items():
        for paid, stand_in in plan.offer_of(action).offer.action.stand_ins(data).items():
            found.setdefault((stand_in.goods, stand_in.each, stand_in.why, paid), {})[label] = stand_in.count
    return found


def _labels(plan: Plan, policy: Mapping) -> dict[str, Action]:
    """One action of the policy for each offer label it takes in a state it reaches from the start."""
    found: dict[str, Action] = {}
    for state in policy_states(plan.start, policy, plan.is_goal):
        action = policy.get(state)
        if action is not None and not plan.is_goal(state):
            found.setdefault(action.label, action)
    return found


def _counts(plan: Plan, labels: Mapping[str, Action]) -> dict[str, dict[str, int]]:
    """Resource -> {offer label -> units one use of the offer consumes}, for the resources of the labels.

    A resource an action pays in place of goods no price list holds (`Action.stand_ins`: a beast recipe's rare beasts, paid as Chaos Orbs) is
    counted as those goods (`_stand_ins`), never also as the resource (it is listed with no uses of its own): the rows of the list then add up to the plan's cost once (#2004: R17's hinted
    plan listed its 679.57 rare beasts again as 679.57 Chaos Orbs), as the page's shopping list counts them (`_route_player._counts`)."""
    data = getattr(getattr(plan, "abstraction", None), "data", None)
    counts: dict[str, dict[str, int]] = {}
    for label, action in labels.items():
        priced = plan.offer_of(action)
        paid = priced.offer.action.stand_ins(data)
        for name, count, _, _ in priced.parts:
            if count:  # the resource stays listed, as the currency the goods are paid in, with none of its own uses
                counts.setdefault(name, {})[label] = 0 if name in paid else count
    return counts


def price_uses(
    plan: Plan, policy: Mapping | None, mean: float | None = None, *, solve_uses: bool = True, all_uses: bool = False, chain: Chain | None = None,
    exact_named: bool = False,
) -> tuple[PriceUse, ...]:
    """The priced resources the policy buys with, in the order its actions are first met (the start item first when it is bought).

    Every currency a step spends is listed, a bench craft's included (#983, OR-7): the Chaos Orb as the unit every price is in, the
    Divine Orb by its row of the file or, with none, as the file's rate, as `planner._offers.price_offers` prices them. Any other resource
    with no entry in the price file (a start price given on the command line) is not listed: it carries no source to show. With `policy` None, or `solve_uses` False, no expected use is solved and a depth is
    compared with one unit, the least a plan that takes the action buys. `mean` is the policy's expected cost without the start item
    (default: the plan's own, `Plan.craft_mean`, the mods and the finish steps); a given route passes its own, which the plan's optimum does not bound. With `all_uses`
    the expected uses of every resource are solved, not only of those whose depth could matter (a report of what a plan buys). `chain` is
    `policy` on item states when the caller holds it (a lumped view's item chain, `_route_chain.chain_of_plan`); else it is made from `policy`.
    `exact_named`: a stand-in's marks name the exact item (#2122), for the route page, which says the line as the wider item; the text
    report's line starts with the exact item's key and keeps "the exact item".
    """
    prices = getattr(plan, "prices", None)
    if prices is None:  # a stand-in plan of a test has no price file
        return ()
    labels = _labels(plan, policy) if policy is not None else {}
    counts = _counts(plan, labels) if labels else {}
    # the finish steps after the mods buy their catalysts and orbs too (#1234), each a known mean number of uses
    finishing: dict[str, float] = {}
    for step in getattr(plan, "finish_steps", ()):
        for name, count, _, _ in step.priced.parts:
            if count:
                finishing[name] = finishing.get(name, 0.0) + count * float(step.uses)
    names = [name for name in dict.fromkeys((*counts, *finishing)) if name in prices.prices or name in (CHAOS_ORB, DIVINE_ORB)]
    start_name = plan.start_price.name if plan.start_price.bought else None
    made = getattr(plan.start_price, "made", None) if plan.start_price.bought else None
    # what the first start item is bought as: the item itself, or the goods of the recipe that makes it (an Awakener's Orb's, #1523)
    first: dict[str, int] = {name: count for name, count, _, _ in made.goods} if made is not None else {start_name: 1} if start_name else {}
    for name in reversed(list(first)):
        if name in prices.prices and name not in names:
            names.insert(0, name)
    # the most a plan can buy of a resource is its whole expected cost over the resource's price: a price deeper than that needs no solve
    try:
        spent = (plan.craft_mean if hasattr(type(plan), "craft_mean") else plan.mean_remaining) if mean is None else mean
    except KeyError:  # a plan that was not solved (a stand-in for a route's own policy)
        spent = math.inf
    ceiling = spent + (plan.start_price.chaos if plan.start_price.bought else 0.0)
    need: list[str] = []
    for name in names:
        if name not in prices.prices:
            continue  # a Chaos or Divine Orb the file has no row for: a unit, with no depth to judge
        entry = prices.prices[name]
        depth = judged_depth(entry, prices)  # a recipe price is as deep as the market price it rests on (#885)
        if depth is not None and depth < ceiling / entry.chaos:
            need.append(name)
    deep = set(names) - set(need)  # a market too deep for the plan's whole cost to reach: its mark is judged on that ceiling (checker, #1983)
    if all_uses:
        need = list(names)
    stand_ins = _stand_ins(plan, labels) if labels else {}
    solved: dict[str, float | None] = {}
    per_label: dict[str, float] = {}
    if (need or stand_ins) and solve_uses and policy is not None and labels:
        per_label = expected_uses(chain if chain is not None else chain_of_policy(plan.start, policy, plan.is_goal), labels)
        for name in need:
            total = math.fsum(per_label[label] * count for label, count in counts.get(name, {}).items() if count)  # (a stand-in's currency: none)
            total += first.get(name, 0)  # the first purchase of the start item (or of its recipe's goods), before any restart
            solved[name] = total + finishing.get(name, 0.0)
    for name in need:
        if name not in solved and name in finishing and not counts.get(name):  # a resource only the finish steps buy: its uses need no solve
            solved[name] = finishing[name]
    found = []
    for name in names:
        uses = solved.get(name)
        if name == CHAOS_ORB:  # the unit every price is in: it has no market of its own, and no mark (price_offers prices it at 1)
            found.append(PriceUse(name, 1.0, UNIT_WORDS, None, uses, ()))
            continue
        if name not in prices.prices:  # a Divine Orb the file lists no row for is priced at the file's rate (price_offers)
            found.append(PriceUse(name, prices.chaos_per_divine, f"{RATE_WORDS}, {prices.league}, {prices.fetched_at:%Y-%m-%d}", None, uses, ()))
            continue
        entry = prices.prices[name]
        provenance = provenance_of(entry, prices)
        # a count asked only for the report (`all_uses`) that could not be solved judges no depth the ceiling already clears
        judged = ceiling / entry.chaos if name in deep and (uses is None or not math.isfinite(uses)) else uses if uses is not None or name in need else ceiling / entry.chaos
        source = "no source recorded" if provenance is None else provenance.words
        depth = None if provenance is None else provenance.depth
        wider = None if provenance is None or provenance.item != WIDER else (provenance.for_item or "")
        marks = price_marks(entry, prices, judged, exact=name if wider and exact_named else None)  # the line is said as the wider item: name the exact one (#2122)
        listed = (entry.detail or {}).get("listings")  # what the search the price was read from found on the site
        listed = listed if isinstance(listed, int) else None
        searched = listed if provenance is not None and provenance.kind == HAND_SET and provenance.listings else None  # #2117
        found.append(PriceUse(name, entry.chaos, source, depth, uses, marks, wider, supply_words(provenance, listed), found=searched))
    for (goods, each, why, paid), counts_of in stand_ins.items():  # goods no price list holds, at a fixed price: approximate, no supply known (#1597)
        uses = math.fsum(per_label[label] * count for label, count in counts_of.items()) if per_label else None
        mark = PriceMark(STAND_IN_FEE, "a stand-in price with no market behind it")
        found.append(PriceUse(goods, each, why, None, uses, (mark,), paid_as=paid))
    return tuple(found)


def expected_uses(chain: Chain, labels) -> dict[str, float]:
    """The expected number of uses of each of `labels` in one run of the policy `chain` is: the expected visits of its states summed by the
    label of the action each takes (`_route_flow._solved`). Infinite for every label when the policy has no finite mean (a reachable state that
    cannot finish, or visits that could not be solved), as `risk.expected_totals` said it; zero for a start that already is a goal."""
    if chain.m == 0:
        return {label: 0.0 for label in labels}
    done = _solved(chain)
    if not (done.solved and bool(done.finishing.all())):
        return {label: math.inf for label in labels}
    per_key = np.bincount(chain.key, weights=done.visits, minlength=len(chain.keys))
    index = {key: k for k, key in enumerate(chain.keys)}
    return {label: float(per_key[index[("action", label)]]) if ("action", label) in index else 0.0 for label in labels}


UNCOUNTED = "how many the plan buys could not be computed"  # a count whose visits were not solved: never "about inf" (#1983)


def bought_words(uses: float | None) -> str:
    """", the plan buys about N" of a price line; "" with no count asked; the words of `UNCOUNTED` where the count is not finite (#1983)."""
    if uses is None:
        return ""
    return f", the plan buys about {uses_text(uses)}" if math.isfinite(uses) else f", {UNCOUNTED}"


def use_line(use: PriceUse) -> str:
    """One price as a person reads it: "Prismatic Fossil: 5.87 Chaos, poe.ninja exchange, Allflame, 2026-11-07; approximate: price on 3.3 units"."""
    if use.paid_as is not None:  # goods no price list holds (#1597): the fixed price, what they are paid as, no supply known
        line = f"{use.name}: {chaos_text(use.chaos)} Chaos each, {use.source}, {NO_SUPPLY}"
        line += bought_words(use.uses)
        return line + "; approximate: " + "; ".join(mark.reason for mark in use.marks)
    line = f"{use.name}: {chaos_text(use.chaos)} Chaos, {use.source}"
    if use.wider is not None:
        line += ", taken for a wider item" + (f" ({use.wider})" if use.wider else "")
    if use.supply is not None or use.depth is not None:
        line += f", {use.supply or units_text(use.depth or 0) + ' units behind it'}"
        line += bought_words(use.uses)
    elif use.source not in (UNIT_WORDS,) and not use.source.startswith(RATE_WORDS):
        line += ", no supply recorded"
    if use.marks:
        line += "; approximate: " + "; ".join(mark.reason for mark in use.marks)
    return line


def price_lines(uses: tuple[PriceUse, ...]) -> list[str]:
    """The text lines of the prices an answer buys with, one to a price, in the report's indent."""
    return [f"  {use_line(use)}" for use in uses]
