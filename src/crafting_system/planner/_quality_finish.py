"""The quality finish of a plan (ticket #159): the catalyst quality a target asks for, applied after the mods.

A catalyst only sets the quality (`Adds.only_quality`): it adds no mod, draws none and changes no odds (ADR-0029), and no other method of the
beta changes or reads the quality (the Orb of Scouring, the essences, the fossils, the bench, the Harvest crafts, the Awakener's Orb, the
imprints and the influenced Exalted Orbs all keep it; only the recombinator, a deferred method, reads and sets it). So every state the mods
pass through holds the start item's quality, a restart gives that quality back, and once the mods are made the cheapest way on is the
catalysts alone. The plan of a target with quality is then exactly the plan of the same target without it, plus the mean cost `Q(q0)` of
taking the start item's quality `q0` of the type asked to the percent asked (the chain of `mean_uses`, at most 20 states): the same split as
the socket finish (`_finish.py`, ADR-0045), and the search of the mods holds no quality at all.

**A bought base is any level of its window (#1301).** The bought start is the base without the quality (it holds none; the catalysts are this
finish), so its search and its price key run over the levels of one mod pool (`targets.start_buy.item_level_window`: a belt of 86 is bought as
"item level 86-100"), and a catalyst adds less quality the higher the level (`catalyst.gain_depends_on_item_level`). The uses are therefore
counted at the dearest level of that window (`bought_levels`, `QualityFinish.counted_at`), so the finish holds for any base the search finds at
its price; a given start item (OR-6) is counted at its own level.

The finish is exact only under those conditions, so `applies` and `holds` check them: the target asks for a catalyst quality, the run does
not name Hinekora's Lock (a burn keeps no quality yet: the Lock is not offered on a quality target, `LockStatus.WITH_QUALITY`), and no offered
action other than one that only sets the quality changes or reads it, nor corrupts the item (a corrupted item takes no catalyst, so the quality
would have to come before the corruption). Where they fail, the quality is planned inside the one search, as before (the bound's key holds the
quality and a catalyst is offered last, `Abstraction.quality_offer_pruned`); `FINISH` off sends every target there (the tests of that search).

The page and the text draw the finish as the last step of the route (#1234, `QualityFinish.step`, `_finish_steps`), and the plan's risk is
that of the whole craft, the mods and the catalysts (`_plan.add_risk`); the answer also says it in one line (`quality_finish_limits`): the
catalyst, its mean number of uses and cost, and the total with the mods.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system.abstraction import Goal
from crafting_system.actions import NotApplicableError, catalog_kinds
from crafting_system.data import GameData
from crafting_system.prices import PriceFile
from crafting_system.prices.price_source import DEFAULT_PRICE_SOURCE
from crafting_system.actions.catalyst import gain_law
from crafting_system.items import Item, ItemError
from crafting_system.targets import QualityRequirement, StartBuyError, StartKind, Target
from crafting_system.targets.start_buy import item_level_window

from . import _limits
from ._finish_steps import QUALITY, FinishStep
from ._foresight import lock_wanted
from ._limits import Limit, unpriced_limits
from ._offers import DroppedOffer, PricedOffer, _gives_quality_wanted, offer_of, price_offers

CATALYST_KIND = "catalyst"
FINISH = True  # off: the quality is searched with the mods even where the finish is exact (the tests of that search)


class QualityFinishRefused(ValueError):
    """The quality finish of a target cannot be planned; the text says why in a player's words."""


@dataclass(frozen=True)
class QualityFinish:
    """The quality finish of a plan: the catalyst it takes, its mean number of uses from the start item's quality, the catalysts of another type
    left out, and the catalysts left out for lack of a price."""

    wanted: QualityRequirement
    start_percent: int  # the start item's quality of the type asked (0 when it holds none or another type)
    catalyst: PricedOffer | None  # None when the start item already holds the quality asked
    uses: Fraction
    other_types: tuple[str, ...]
    dropped: tuple[DroppedOffer, ...]
    law: tuple = ()  # the chain of the catalyst's uses from the start item's quality (`quality_law`); empty when nothing is to do
    counted_at: int | None = None  # the item level the uses are counted at when above the start item's own: the dearest of a bought base's window (#1301)

    @property
    def value(self) -> float:
        """The mean cost of the finish in Chaos: the mean number of catalysts times the price of one."""
        return 0.0 if self.catalyst is None else float(self.uses) * self.catalyst.cost

    @property
    def words(self) -> str:
        """The quality asked, as a player reads it: "20% Intrinsic quality"."""
        return f"{self.wanted.min_percent}% {self.wanted.type.value.capitalize()} quality"

    def step(self) -> FinishStep | None:
        """The finish as the last step of the route (#1234); None when the start item already holds the quality."""
        if self.catalyst is None:
            return None
        return FinishStep(QUALITY, self.catalyst, self.words, self.uses, None, self.law, GAIN_APPROXIMATE)


def applies(target: Target, offers: Iterable | None = None, *, judged: bool = False) -> bool:
    """Whether the quality of `target` is planned as a finish (module text); `offers` are a caller's own offers, None for the planner's.

    The guide's own plan of its actions (`judged`, `_entry.guide_plan`) keeps the quality in its model: its route may name a catalyst as one of
    its steps. A solved plan a route is judged against finishes it, and reads the route's catalyst rule as the finish (#1234, `cli._route`)."""
    if not FINISH or judged or not isinstance(target.quality, QualityRequirement) or lock_wanted(target.actions):
        return False
    return offers is None


def holds(data: GameData, actions: Iterable) -> bool:
    """Whether no action of `actions` (the plan's offered actions, the restart apart) changes or reads the quality without only setting it, or
    corrupts the item."""
    for action in actions:
        adds = action.adds(data)
        if adds.only_quality:
            continue
        if adds.quality or adds.corrupts or action.reads(data).quality:
            return False
    return True


def mean_uses(data: GameData, action, item, wanted: QualityRequirement) -> Fraction:
    """The exact mean number of uses of `action` that take `item` to the quality `wanted`, from the action's own outcomes (its contract).

    The quality only rises under a catalyst of the type asked, so the chain is walked down from the states it reaches, at most 20; an
    outcome that keeps the quality as it is is a repeat of the use and enters the mean by the usual `1 / (1 - p)`."""
    memo: dict = {}

    def mean(current, depth: int = 0) -> Fraction:
        if wanted.is_met_by(current):
            return Fraction(0)
        key = current.quality
        if key in memo:
            return memo[key]
        if depth > 100:
            raise QualityFinishRefused(f"{action.label(data)} does not raise the quality towards the percent asked")
        try:
            results = action.outcomes(data, current).results
        except NotApplicableError as error:
            raise QualityFinishRefused(f"{action.label(data)} cannot finish the quality: {error}") from None
        stay, onward = Fraction(0), Fraction(1)
        for chance, made in results:
            if made.quality == key:
                stay += Fraction(chance)
            else:
                onward += Fraction(chance) * mean(made, depth + 1)
        if stay >= 1:
            raise QualityFinishRefused(f"{action.label(data)} never changes the quality of the item")
        memo[key] = onward / (1 - stay)
        return memo[key]

    return mean(item)


GAIN_APPROXIMATE = (
    "the number of catalysts is the mean at the gain law read for them (an approximate input: the wiki's formula for the gain of one "
    "catalyst at the item level; no player sample confirms its random rounding)"
)


NO_QUALITY = "no quality"  # the key of an item that holds no quality in `quality_law`'s chain


def quality_law(data: GameData, action, item, wanted: QualityRequirement) -> tuple:
    """The chain of the uses of `action` that take `item` to the quality `wanted` (`_finish_steps.FinishStep.law`): each quality the uses
    pass through, the start item's first, with the chance of each quality one use leads to (None once the quality asked is reached)."""
    found: dict = {}
    queue = [item]

    def key_of(made):  # None means "done" in the law: an item with no quality is keyed apart from it
        return NO_QUALITY if made.quality is None else made.quality

    while queue:
        current = queue.pop(0)
        key = key_of(current)
        if key in found or wanted.is_met_by(current):
            continue
        try:
            results = action.outcomes(data, current).results
        except NotApplicableError as error:
            raise QualityFinishRefused(f"{action.label(data)} cannot finish the quality: {error}") from None
        onward: dict = {}
        for chance, made in results:
            onto = None if wanted.is_met_by(made) else key_of(made)
            onward[onto] = onward.get(onto, Fraction(0)) + Fraction(chance)
            if onto is not None and onto not in found:
                queue.append(made)
        found[key] = tuple((chance, onto) for onto, chance in onward.items())
    return tuple(found.items())


def plan_quality_finish(
    data: GameData, target: Target, prices: PriceFile, price_source: str = DEFAULT_PRICE_SOURCE, *, names: Collection[str] | None = None
) -> QualityFinish:
    """The quality finish of `target` from its start item's quality, with the catalysts `names` allows (None: every one), at today's prices."""
    wanted = target.quality
    if not isinstance(wanted, QualityRequirement):
        raise ValueError("the quality finish is of a catalyst quality")
    start = target.start_item
    held = start.quality
    percent = held.percent if held is not None and getattr(held, "type", None) is wanted.type else 0
    goal = Goal.from_target(target)
    listed = catalog_kinds(data, start, names=(CATALYST_KIND,))
    giving, other = [], []
    for action, kind in listed.items():
        label = action.label(data)
        if names is not None and kind not in names and label not in names:
            continue
        if _gives_quality_wanted(data, goal, start, action):
            giving.append(offer_of(action, label, data, start, kind, shares=False))
        else:
            other.append(label)
    what = f"{wanted.min_percent}% {wanted.type.value.capitalize()} quality"
    if wanted.is_met_by(start):
        return QualityFinish(wanted, percent, None, Fraction(0), tuple(other), ())
    priced, dropped = price_offers(giving, prices, price_source)
    if not priced:
        missing = sorted({name for drop in dropped for name in drop.missing})
        unpriced = f" (without a price: {', '.join(missing)})" if missing else ""
        raise QualityFinishRefused(f"the target asks for {what}, and no catalyst of that type is among the methods offered{unpriced}")
    levels = bought_levels(data, target)
    worked = [(*_dearest(data, entry.offer.action, levels, wanted), entry) for entry in priced]
    uses, item, best = min(worked, key=lambda found: float(found[0]) * found[2].cost)
    counted_at = item.item_level if item.item_level != start.item_level else None
    return QualityFinish(wanted, percent, best, uses, tuple(other), dropped, quality_law(data, best.offer.action, item, wanted), counted_at)


def bought_levels(data: GameData, target: Target) -> tuple[Item, ...]:
    """The start item at each item level a bought base of the target can have (#1301): the window the buy step searches
    (`targets.start_buy.item_level_window`), one item for each gain law of a catalyst in it, the start item's own level first. A given
    start item (OR-6) is the item it is: its own level alone.

    A catalyst's gain falls with the item level (`catalyst.gain_depends_on_item_level`), and the search of the start finds a base of any level
    of its window at the window's price, so the catalysts a plan counts must be enough for any of them: the dearest level (`_dearest`)."""
    start = target.start_item
    if target.start is not StartKind.BOUGHT:
        return (start,)
    try:  # the window of the start item's own level: a start option bought at another level than the target's (a base row of item level 84
        # for a target of 86, `_starts`) is searched from its level, and a base row of one exact level is a window of that level alone
        low, high = item_level_window(data, replace(target, item_level=start.item_level))
    except (StartBuyError, ValueError):
        return (start,)
    found, laws = [start], {gain_law(start.item_level)}
    for level in range(low, high + 1):
        law = gain_law(level)
        if law in laws:
            continue
        try:
            found.append(start.changed(data, item_level=level))
        except ItemError:
            continue
        laws.add(law)
    return tuple(found)


def _dearest(data: GameData, action, items: tuple[Item, ...], wanted: QualityRequirement) -> tuple[Fraction, Item]:
    """The most uses of `action` any of `items` needs to reach the quality `wanted`, and that item (the first of them on a tie)."""
    best: tuple[Fraction, Item] | None = None
    for item in items:
        uses = mean_uses(data, action, item, wanted)
        if best is None or uses > best[0]:
            best = (uses, item)
    assert best is not None
    return best


def quality_finish_limits(finish: QualityFinish, mods_mean: float, *, mods_at_most: bool = False) -> tuple[Limit, ...]:
    """What the answer says of the quality finish, which the page and the text also draw as the last step (#1234): the last step, its mean beside the mods' and the
    total; the catalysts of another type left out; the catalysts left out for lack of a price. `mods_at_most`: the mods' mean is an upper end."""
    wanted = finish.wanted
    what = f"{wanted.min_percent}% {wanted.type.value.capitalize()} quality"
    if finish.catalyst is None:
        why = f"the start item already has {what}, which no step of the mods changes, so nothing is added to the cost of the mods"
        labels: tuple[str, ...] = ()
    else:
        total = mods_mean + finish.value
        costs = "has a mean cost of at most" if mods_at_most else "costs on average"
        held = f" from the start item's {finish.start_percent}%" if finish.start_percent else ""
        level = (
            f" (counted at item level {finish.counted_at}: the buy step finds a base of any level of its window, and a catalyst adds the least "
            "quality at that one)"
            if finish.counted_at is not None
            else ""
        )
        why = (
            f"a last step, once the mods are made: {finish.catalyst.label} until the item has {what}{held}, {float(finish.uses):,.2f} on "
            f"average{level} at {finish.catalyst.cost:,.2f} Chaos each, {finish.value:,.2f} Chaos on average; so the whole craft {costs} "
            f"{total:,.2f} Chaos after the start item, the mean the result gives"
        )
        labels = (finish.catalyst.label,)
    found = [
        Limit(
            _limits.QUALITY_FINISH,
            "Quality finished after the mods",
            why,
            "No step of the mods changes the quality, so finishing it last changes no step of the mods; the mean number of catalysts is exact at "
            "the gain law read for the catalysts (an approximate input: the wiki's formula for the gain of one catalyst; no player sample confirms its random "
            "rounding).",
            labels,
        )
    ]
    if finish.other_types:
        found.append(
            Limit(
                _limits.QUALITY,
                "Not offered",
                "it only sets the quality, and never to the type the target asks for: a catalyst of another type restarts the quality from 0%",
                "The plan is unaffected: such a catalyst only costs currency and undoes the quality asked.",
                finish.other_types,
            )
        )
    return (*found, *unpriced_limits((drop.label, drop.missing, drop.kind) for drop in finish.dropped))
