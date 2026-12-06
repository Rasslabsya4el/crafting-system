"""The actions the planner may use, what one use of each takes, and what that costs at today's prices.

An `Offer` pairs an action of `actions` with the resources one use consumes, by their price-file
names. `offers_for` lists what the model offers for one target: a Chaos Orb, the Harvest reforge of
Lightning, every essence the item class takes, Remove Crafted Mods and the bench crafts whose mod
counts toward a requirement. Prices come from the price file (hand overrides on top); an offer with a
missing price is dropped and reported (ADR-0007), never guessed.
"""

import random
import weakref
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations, product

from crafting_system.abstraction import Goal, Status, status_of
from crafting_system.actions import Action, Axis, ListingGap, item_tags, Need, NotApplicableError, OutOfScopeError, Reads, StrandUse, UnmodelledBase, base_refusal, catalog, catalog_kinds, crafted_limit_of, default_actions, drawable_mod_ids, holds_placeholder, kinds, open_listing, unveil_pool_families
from crafting_system.actions import without_ranges  # noqa: F401  (the report reads it from here)
from crafting_system.data import GameData
from crafting_system.items import ExplicitMod, Influence, Item, ItemError, Metamod, Rarity, eldritch_grade, eldritch_side, spawn_weight
from crafting_system.prices import CHAOS_ORB, DIVINE_ORB, PriceFile, planned_price, standing_defaults
from crafting_system.prices.price_source import DEFAULT_PRICE_SOURCE
from crafting_system.targets import base_item_line_name

from . import _limits
from ._limits import Limit, claim, kind_title

RESTART = "restart"
UNVEIL_KIND = "unveil"  # the catalog kind whose offer a bench craft can block (ADR-0026)
LOCK_KIND = "hinekora-lock"  # the name the run's methods setting gives Hinekora's Lock; off unless the setting names it (OR-37, #1125; `_foresight`)
FREE_ACTION_SHARE = 1e-6  # what an action that consumes nothing costs, as a share of the cheapest offer that costs something (ADR-0026)
# What the draw of a bought item's mods costs (ADR-0064), as a share of the cheapest offer that costs something. It is not free like an unveil
# because it lies on every cycle of a restart: the certified error of a component is about (m + 2) * epsilon * value / g for its smallest constant
# term g (`solver/_certify.py`), and a draw at 1e-6 of the cheapest orb gave R13 an error of 8.7e-4 and at 1e-2 of 1.3e-6, past the 1e-6 the
# solvers accept. At 0.1 it is about 1.3e-7, and a plan's mean moves by 0.1 of the cheapest orb per draw (R13: 0.0016 Chaos of 6,568, 2.4e-7 of
# it), which is inside the tolerance the solvers accept. The start price is the listing's price and is not changed.
DRAW_COST_SHARE = 0.1
# Whether a bench craft whose mod counts toward no requirement is offered by the rule of `blocking_crafts` (#886, OR-41): on (the default since
# #886), a craft is offered wherever it can change the outcome of another offered action, one craft for each class of crafts no offered action
# tells apart; off, as before #886 (offered only for a requirement, a block of an unveil offer, or by label), which tests may still ask for.
BLOCKING_CRAFTS = True
METAMOD_FAMILIES = frozenset(metamod.value for metamod in Metamod)


@dataclass(frozen=True)
class Offer:
    """One action and what a use of it consumes.

    `resources` maps a price-file name to how many of it one use takes. `tag` is the guaranteed mod
    tag of a Harvest reforge and None for any other action. `inputs` are the other items one use consumes on the
    start item (`Action.inputs`, ADR-0022) and `axes` the rule axes the action reads (`Action.rule_axes`, ADR-0033);
    both are empty for an action that has neither, which is every action of batches B1 and B2. The inputs of other
    states are asked of the action there (`Abstraction.inputs`).
    """

    label: str
    action: object
    resources: Mapping[str, int]
    tag: str | None = None
    shares: bool = True  # whether the report quotes a single-draw weight share (a Chaos Orb, a Harvest reforge)
    inputs: tuple[Need, ...] = ()
    axes: tuple[Axis, ...] = ()
    kind: str = ""  # the name of the catalog kind that lists the action ("" for an offer made by hand); the unpriced limit groups by it (#487)
    blocks: Hashable | None = None  # a craft offered by `blocking_crafts`: its class, of which only the cheapest is kept once priced (`cheapest_per_class`)
    # the price names of the Normal base one use's second item is bought as, in the order they are read (`second_base_names`: an Awakener's
    # Orb's donor, #1002); empty for every other action. Not a resource: a base with no price leaves the offer standing (`SecondBase`)
    second_bases: tuple[str, ...] = ()


@dataclass(frozen=True)
class SecondBase:
    """The price of the Normal base an offer's second item is bought as (#1002): `chaos` None when the price file has none under any of its
    names, `name` then its first name; `mark` the OR-8 mark of a thin market's price."""

    name: str
    chaos: float | None
    source: str = ""
    mark: str | None = None


@dataclass(frozen=True)
class PricedOffer:
    """An offer with the price of one use, in Chaos Orbs, and where each resource price came from."""

    offer: Offer
    cost: float
    parts: tuple[tuple[str, int, float, str], ...]  # (resource, count, chaos for all of them, source)
    marks: tuple[tuple[str, str], ...] = ()  # (resource, mark) of the parts whose price is a thin market's (OR-8); empty when none is marked
    second_base: SecondBase | None = None  # the price of the base its second item is bought as (`Offer.second_bases`), not in `cost`

    @property
    def label(self) -> str:
        return self.offer.label


@dataclass(frozen=True)
class DroppedOffer:
    """An offer left out because some resource has no price."""

    label: str
    missing: tuple[str, ...]
    kind: str = ""


def offer_of(action: Action, label: str, data: GameData | None = None, item: Item | None = None, kind: str = "", *, shares: bool | None = None) -> Offer:
    """The offer of `action` under `label`: its resources, and whether the report quotes a single-draw share (with its tag).

    `data` and `item` only matter to an action whose resources or additions depend on them (an essence, a bench craft).
    """
    adds = action.adds(data, item)
    inputs = action.inputs(data, item) if data is not None else ()
    axes = action.rule_axes(data) if data is not None else ()
    bases = second_base_names(data, action) if data is not None and kind == AWAKENER_KIND else ()
    return Offer(
        label, action, dict(action.resources(data)), tag=adds.tag, shares=adds.single_draw if shares is None else shares, inputs=inputs, axes=axes,
        kind=kind, second_bases=bases,
    )  # fmt: skip


def second_base_names(data: GameData, action: Action) -> tuple[str, ...]:
    """The price names of the Normal base an Awakener's Orb's second item is bought as (#1002), empty for an action that names no one second
    item (`donor_wants`).

    The second item is a Normal base of the receiver's base and item level and of the donor's one influence (the orb's `inputs`), named as
    every bought base is (`targets.base_item_line_name`: "Leather Belt (ilvl 86, Shaper)"). A base row goes no higher than `TOP_ROW_LEVEL`, the
    highest level a drawn mod needs (`_bought_starts`), so above it the row of that level is read next: its pool is the same."""
    found = donor_wants(data, action)
    if found is None:
        return ()
    from ._bought_starts import TOP_ROW_LEVEL  # here: `_bought_starts` reads the planner's start options, which read this module

    bare = found[0].start
    levels = (bare.item_level,) if bare.item_level <= TOP_ROW_LEVEL else (bare.item_level, TOP_ROW_LEVEL)
    try:
        return tuple(base_item_line_name(data, bare.base_id, level, bare.influences) for level in levels)
    except KeyError:  # a base the data does not hold: its orb says so where its donor is searched (`_awakener.solve_donors`)
        return ()


def second_base_price(prices: PriceFile, names: Sequence[str], price_source: str = DEFAULT_PRICE_SOURCE) -> SecondBase:
    """The price of a second item's Normal base under the first of `names` the price file prices, by the rules of a bought base start
    (`_bought_starts`): a poe.ninja row on fewer than `MIN_COUNT` recorded observations is not a row (ADR-0061), and the price is read by
    `planned_price` under the profile's `price_source` (OR-8: a thin market is priced, with its mark). None of them priced: `chaos` None."""
    from ._bought_starts import _without_thin_row  # here: see `second_base_names`

    for name in names:
        view, _, _ = _without_thin_row(prices, name)
        planned = planned_price(view, name, price_source)
        if planned is not None:
            return SecondBase(name, planned.chaos, planned.source, planned.mark)
    return SecondBase(names[0], None)


RECOMBINATOR_KIND = "recombinator"


def takes_inputs(action: Action) -> bool:
    """Whether the action's kind answers `inputs` itself: false for the base class's empty answer, so it is cheap to ask."""
    return type(action).inputs is not Action.inputs


def isolated_feeders(data: GameData, goal: Goal, start_item: Item) -> tuple[Item, ...]:
    """The donors a recombinator is offered with (ADR-0062 decision 4, ticket #225): every item made only of the target's own mods.

    One mod stands for each leaf of the goal: of the mods the leaf accepts (at a tier it accepts), the one the base rolls most often (the cheapest feeder to make;
    ties by id), and a leaf whose mods the base never rolls has none. A donor is any non-empty set of those mods of distinct families that fits
    the base (magic with at most one mod a side, rare otherwise), at the start item's base, item level and influences. These are the feeders
    the guides build (R25's A, B and AB; R28's single-mod feeders and their pairs); a donor that holds any other mod is not offered, and the
    answer says so (`_limits.FEEDER_DONORS`).
    """
    tags = data.base_items[start_item.base_id].tags
    picked: dict[str, None] = {}
    rolled_high: set[str] = set()  # mods whose leaf limits the roll: the feeder holds them at the top of their range, which every limit accepts
    for leaf in goal.leaves:
        accepted = leaf.tier_ok if leaf.tier_ok is not None else leaf.mod_ids  # a tier the leaf accepts (OR-1: the top tier when none is written)
        rolled = [(spawn_weight(data.mods[mod_id], tags), mod_id) for mod_id in accepted if mod_id in data.mods]
        rolled = [(weight, mod_id) for weight, mod_id in rolled if weight > 0]
        if rolled:
            chosen_mod = min(rolled, key=lambda pair: (-pair[0], pair[1]))[1]
            picked.setdefault(chosen_mod, None)
            if leaf.has_roll_limit:
                rolled_high.add(chosen_mod)
    found: list[Item] = []
    seen: set[Item] = set()
    chosen = sorted(picked)
    for size in range(1, len(chosen) + 1):
        for group in combinations(chosen, size):
            families = [family for mod_id in group for family in data.mods[mod_id].families]
            if len(families) != len(set(families)):
                continue
            per_side = Counter(data.mods[mod_id].generation_type for mod_id in group)
            rarity = Rarity.MAGIC if max(per_side.values()) <= 1 else Rarity.RARE
            mods = tuple(
                ExplicitMod(mod_id, tuple((max if mod_id in rolled_high else min)(stat.min, stat.max) for stat in data.mods[mod_id].stats))
                for mod_id in group
            )
            try:
                item = Item.build(
                    data, base_id=start_item.base_id, item_level=start_item.item_level, rarity=rarity, mods=mods, influences=start_item.influences
                )
            except ItemError:  # more mods on a side than the base holds
                continue
            if item not in seen:
                seen.add(item)
                found.append(item)
    return tuple(found)


def _with_feeder_donors(data: GameData, goal: Goal, start_item: Item, kind_of: dict[Action, str]) -> dict[Action, str]:
    """`kind_of` with the recombinators the catalog listed for the start item replaced by one for each of the target's isolated feeders.

    The catalog's own donors (a copy of the item in hand and a donor of other mods) are a contract fixture, not the planner's choice; the
    planner's donors come from the target (ADR-0062 decision 4). The price follows whether the item in hand carries an influence.
    """
    kept = {action: kind for action, kind in kind_of.items() if kind != RECOMBINATOR_KIND}
    feeders = isolated_feeders(data, goal, start_item)
    if not feeders:
        return kept
    # the kind's first action for an item of the target's mods is the plain one (no junk craft), priced for the influences of the item in hand
    # (the feeders carry the start item's); every feeder is that action with its own donor (`with_inputs`)
    listed = catalog_kinds(data, feeders[0], planner_only=True, names=frozenset({RECOMBINATOR_KIND}))
    template = next(iter(listed), None)
    if template is None:
        return kept
    for donor in feeders:
        kept[template.with_inputs((donor,))] = RECOMBINATOR_KIND
    return kept


AWAKENER_KIND = "awakeners-orb"
# The Embers and Ichors, the three Eldritch orbs and the Orb of Conflict (ADR-0025): offered to every target whose item can take them (#886, #919)
ELDRITCH_KINDS = frozenset({"eldritch-implicit-currency", "eldritch-chaos-orb", "eldritch-exalted-orb", "eldritch-annulment-orb", "orb-of-conflict"})
# Whether the Eldritch currencies are offered only to a target that asks for an Eldritch implicit (`asks_eldritch`), as before #886 (#835):
# off since #886 lifted that gate (#919); the tests' classic offers (`tests/cli_support.py`, `CLASSIC_KINDS`) turn it on again.
ELDRITCH_GATE = False


def asks_eldritch(data: GameData, goal: Goal) -> bool:
    """Whether the goal wants an Eldritch implicit: an implicit wish that selects a Searing Exarch or an Eater of Worlds mod (ADR-0025)."""
    return any(eldritch_side(data.mods[mod_id]) is not None for wish in goal.implicits for mod_id in wish.mod_ids if mod_id in data.mods)


EMBER_KIND, CONFLICT_KIND = "eldritch-implicit-currency", "orb-of-conflict"


def _implicits_made(data: GameData, action: Action, item: Item) -> frozenset[str]:
    """The Eldritch implicits an Ember or an Ichor can put on `item`, read from its outcomes (the contract, not its fields)."""
    try:
        results = action.outcomes(data, item).results
    except (NotApplicableError, OutOfScopeError):  # what refuses it is the base, its class, influence or corruption: no later item takes it either
        return frozenset()
    return frozenset(entry.mod_id for _, made in results for entry in made.eldritch_implicits(data).values())
TOP_GRADE = 6  # Perfect: a Conflict raises up to it


def eldritch_unreachable(data: GameData, goal: Goal, start_item: Item, offered: Iterable[tuple[Action, str]]) -> str | None:
    """Why no item the offered actions make can hold the Eldritch implicits the goal wants, or None (#835).

    An item holds one implicit per side; an Ember or an Ichor of grade `g` gives its side grade `g`, and an Orb of Conflict moves a grade up to
    Perfect or down to Lesser where both sides hold one. So one implicit is chosen per side among the mods of a grade the offers
    reach, and every wish must be passed by a chosen one; one implicit may pass several wishes, as the goal reads them. The check is sound, not tight: with a Conflict both sides
    count as reaching every grade, though a Conflict keeps the sum of the two grades below the caps, so a pair such as two Perfect implicits
    is not refused here and runs to the search. A start item that holds an Eldritch implicit already is not judged here (the search reads it).
    `offered` are (action, catalog kind).
    """
    held = {entry.mod_id for entry in start_item.implicits}
    if not goal.implicits or start_item.eldritch_implicits(data) or any(held & wish.mod_ids for wish in goal.implicits):
        return None  # the start item holds an implicit already: the search reads it
    reach: dict[object, set[int]] = defaultdict(set)
    conflict = False
    for action, kind in offered:
        if kind == EMBER_KIND:
            for mod_id in _implicits_made(data, action, start_item):
                reach[eldritch_side(data.mods[mod_id])].add(eldritch_grade(data.mods[mod_id]))
        conflict = conflict or kind == CONFLICT_KIND
    if conflict and len(reach) == 2:
        reach = defaultdict(set, {side: set(range(1, TOP_GRADE + 1)) for side in reach})
    sides = sorted(reach, key=str)

    wishes = goal.implicits

    def passes(wish, mod_id) -> bool:
        return mod_id in wish.mod_ids and eldritch_grade(data.mods[mod_id]) >= (wish.min_grade or 0)

    # the implicits each side can hold that some wish names: one per side is chosen, and every wish must be passed by a chosen one
    holdable = [
        [None] + sorted(
            {m for wish in wishes for m in wish.mod_ids if m in data.mods and eldritch_side(data.mods[m]) is side and eldritch_grade(data.mods[m]) in reach[side]}
        )
        for side in sides
    ]
    if any(all(any(m is not None and passes(wish, m) for m in pick) for wish in wishes) for pick in product(*holdable)):
        return None
    return (
        "no item the offered actions make can hold the Eldritch implicits the target asks for: an item holds one implicit on each of the two"
        " sides, an Ember or an Ichor gives the grade it names, and only an Orb of Conflict, with both sides held, reaches the grades above"
    )


def implicit_partners(data: GameData, goal: Goal, start_item: Item, priced: Sequence) -> tuple[str, ...]:
    """The labels of the fewest Eldritch currencies, cheapest first, with which the offers pass `eldritch_unreachable` (#1713): an implicit
    wish is a goal like a wanted mod, and what makes it is in every round, as a named offer is (`_plan`'s rounds and growth).

    An Ember or an Ichor gives one implicit of its side at the grade it names, and an Orb of Conflict reaches the other grades only with both
    sides held: a currency that pays only with its partner enters with it. So: for each wish, the cheapest currency that can put an implicit
    passing it on the start item; when the check still refuses, the cheapest Orb of Conflict and, for each side no chosen currency holds, the
    cheapest currency of that side whose implicit shares a family with a wish (else the cheapest of that side); when it still refuses, every
    Ember and Ichor offered. Empty when the goal wants no Eldritch implicit, when the check passes with none, or when it refuses even over every
    offer (the run then refuses, `_make_plan`). `priced` are `PricedOffer`s."""
    def refused(chosen) -> bool:
        return eldritch_unreachable(data, goal, start_item, ((p.offer.action, p.offer.kind) for p in chosen)) is not None

    if not goal.implicits or not refused(()) or refused(priced):
        return ()
    cheapest = lambda each: (each.cost, each.label)  # noqa: E731
    currencies = sorted((p for p in priced if p.offer.kind == EMBER_KIND), key=cheapest)
    made = {id(p): _implicits_made(data, p.offer.action, start_item) for p in currencies}
    chosen: list = []
    def passing(p, wish) -> bool:  # it can put on an implicit that passes the wish, its grade included (as `eldritch_unreachable` reads it)
        return any(mod_id in wish.mod_ids and (eldritch_grade(data.mods[mod_id]) or 0) >= (wish.min_grade or 0) for mod_id in made[id(p)])

    for wish in goal.implicits:
        direct = next((p for p in currencies if passing(p, wish)), None)
        if direct is not None and direct not in chosen:
            chosen.append(direct)
    if refused(chosen):
        conflict = min((p for p in priced if p.offer.kind == CONFLICT_KIND), key=cheapest, default=None)
        if conflict is not None:
            chosen.append(conflict)
        wished = {family for wish in goal.implicits for mod_id in wish.mod_ids if mod_id in data.mods for family in data.mods[mod_id].families}
        side_of = lambda p: {eldritch_side(data.mods[mod_id]) for mod_id in made[id(p)]}  # noqa: E731
        held = set().union(*(side_of(p) for p in chosen if id(p) in made)) if chosen else set()
        for side in sorted({side for p in currencies for side in side_of(p)} - held, key=str):
            of_side = [p for p in currencies if side in side_of(p)]
            near = [p for p in of_side if any(set(data.mods[mod_id].families) & wished for mod_id in made[id(p)])]
            chosen.append((near or of_side)[0])
    if refused(chosen):
        chosen += [p for p in currencies if p not in chosen]
    return tuple(p.label for p in chosen)


def donor_wants(data: GameData, action: Action) -> tuple[Need, frozenset[str]] | None:
    """The one second item an Awakener's Orb consumes (its `inputs`, ADR-0022) and the mods its `want` holds (the donor's influence mod), or
    None when the action names no such donor (`OutOfScopeError` is then said where its donor is searched, `_awakener.solve_donors`)."""
    try:
        needs = action.inputs(data)
    except (OutOfScopeError, NotApplicableError):
        return None
    if len(needs) != 1:
        return None
    return needs[0], frozenset(mod.mod_id for mod in needs[0].want.mods)


def _with_wanted_donors(
    data: GameData, start_item: Item, kind_names: frozenset[str] | None, label_names: frozenset[str], named: set[str], kind_of: dict[Action, str]
) -> dict[Action, str]:
    """The Awakener's Orbs whose donor holds a mod the target names (ticket #832, `_limits` via `_awakener.donor_limits`), and the actions that work on
    a donor: it starts as a normal base of its own influence (the orb's `inputs`), so what applies to such a base is offered too (a Transmutation
    Orb on a target whose start item is rare). Every other orb is left out: its donor gives the item a mod nobody asks for. An orb whose donor
    cannot be read is kept, so that its donor's search says why it is not offered."""
    wants = {action: donor_wants(data, action) for action, kind in kind_of.items() if kind == AWAKENER_KIND}
    kept = {action: kind for action, kind in kind_of.items() if kind != AWAKENER_KIND or wants[action] is None or wants[action][1] & named}
    influences = {influence for action, want in wants.items() if action in kept and want is not None for influence in want[0].start.influences}
    for influence in sorted(influences, key=lambda i: i.value):
        bare = Item.build(data, base_id=start_item.base_id, item_level=start_item.item_level, rarity=Rarity.NORMAL, influences=frozenset({influence}))
        for action, kind in _listed(data, bare, kind_names, label_names).items():  # its gaps are the start item's to say, once
            if kind != AWAKENER_KIND:
                kept.setdefault(action, kind)
    return kept


def isolated_feeder(goal: Goal) -> Callable[[Need], bool]:
    """The seed of the lazy offer loop (ADR-0062 decision 4): a `Need` whose donor holds only mods the goal names.

    The loop starts by offering the actions whose donors are made of the target's own mods, "isolated feeders" (for a
    recombinator the single target mods and their pairs). Any seed ends at the same value; this one saves rounds.
    The test is on concrete items: a mod counts when a leaf of the goal lists it (`Wanted.mod_ids`).
    """
    named = frozenset(mod_id for leaf in goal.leaves for mod_id in leaf.mod_ids)
    return lambda need: all(entry.mod_id in named for entry in need.want.mods)


def default_offers() -> tuple[Offer, ...]:
    """The two rerolls that need no game data: a Chaos Orb and the Harvest reforge of Lightning."""
    return tuple(offer_of(action, action.label()) for action in default_actions())


def price_offers(
    offers: Iterable[Offer], prices: PriceFile, price_source: str = DEFAULT_PRICE_SOURCE
) -> tuple[tuple[PricedOffer, ...], tuple[DroppedOffer, ...]]:
    """The offers whose resources all have a price, and those that do not (with the names missing).

    A Chaos Orb is worth 1 Chaos whether or not the file lists it, and a Divine Orb the file's `chaos_per_divine` when
    it lists no price for it (a Divine Orb is the unit of that rate, ticket #71). A resource is read by `planned_price` under the
    profile's `price_source`: a thin trade market is priced by OR-8 and its mark goes in `PricedOffer.marks`, beside the part.

    An action that consumes nothing (an unveil, a pick: `unveil.is_free_and_in_place`), or only resources priced at 0 (a use of the
    Locus of Corruption at its standing default, ADR-0038, which a price file that lacks it prices too: `standing_defaults`), costs `FREE_ACTION_SHARE` of the cheapest
    offer that costs something, because the solver needs a positive cost on every action (ADR-0026, ticket #145). The share is a
    compromise: a use must stay negligible next to the value of a route (a route of a million Chaos is moved by a Chaos at most),
    yet a cycle of free steps and paid steps (veil, unveil, pick, veil again) lies in one component of the solver, whose certified
    error is about `epsilon * value / g` for the smallest constant term `g` of the component, here the free step's cost. With a
    share of 1e-6 a route of a few thousand Chaos is certified to about 1e-9 (`tests/test_cli_free_actions.py`).
    """
    priced: list[PricedOffer] = []
    dropped: list[DroppedOffer] = []
    for offer in offers:
        parts = []
        marks = []
        missing = []
        for name, count in offer.resources.items():
            if name == CHAOS_ORB:
                parts.append((name, count, float(count), "fixed"))
            elif (planned := planned_price(prices, name, price_source)) is not None:
                parts.append((name, count, count * planned.chaos, planned.source))
                if planned.mark is not None:
                    marks.append((name, planned.mark))
            elif name == DIVINE_ORB:
                parts.append((name, count, count * prices.chaos_per_divine, "rate"))
            elif (standing := standing_defaults().get(name)) is not None:  # a use of the Locus: 0 Chaos unless the file or an override names it (ADR-0038)
                parts.append((name, count, count * standing.chaos, standing.source))
            else:
                missing.append(name)
        if missing:
            dropped.append(DroppedOffer(offer.label, tuple(sorted(missing)), offer.kind))
        else:
            base = second_base_price(prices, offer.second_bases, price_source) if offer.second_bases else None
            priced.append(PricedOffer(offer, sum(part[2] for part in parts), tuple(parts), tuple(marks), base))
    if any(_costs_nothing(entry) for entry in priced):
        paid = [entry.cost for entry in priced if entry.cost > 0]
        free_cost = FREE_ACTION_SHARE * min(paid) if paid else FREE_ACTION_SHARE
        priced = [replace(entry, cost=free_cost) if _costs_nothing(entry) else entry for entry in priced]
    return tuple(priced), tuple(dropped)


def _costs_nothing(entry: PricedOffer) -> bool:
    """Whether a use consumes nothing, or only resources priced at 0 (a use of the Locus at its default, ADR-0038): `price_offers` charges it the free share."""
    return not entry.offer.resources or (bool(entry.parts) and all(part[2] == 0 for part in entry.parts))


def listing_draw(
    data: GameData, listing: Item, rarity: Rarity, priced: Iterable[PricedOffer], prices: PriceFile | None = None, price_source: str = DEFAULT_PRICE_SOURCE,
    *, normal_base: bool = False, scoured_from: str | None = None,
) -> PricedOffer:
    """The draw that opens the bought listing `listing` (ADR-0064), priced as every action that consumes nothing is: the listing's price is the start price.

    With `normal_base` (the start's price is a Normal base's search, #1522) the draw is the orb that makes the base `rarity`, priced from `prices`
    as any orb is (OR-16, OR-43); an orb with no price there leaves the free draw, and the plan's limits say the orb is unpriced. With
    `scoured_from` too (the price buys an item of another rarity or of any, in words, #1537) an Orb of Scouring comes before that orb, paid alike.
    A fractured Rare listing (#656) is always the free draw: no orb makes a fractured item, so whatever rarity its price states it is the market's
    fractured Rare (OR-43).
    """
    fractured = bool(listing.mods)  # a fractured Rare listing (#656): the draw carries OR-43's approximate claim
    if normal_base and prices is not None and not fractured:  # no orb makes a fractured item: a fractured listing is the market's Rare, drawn for free
        paid = open_listing(rarity, paid=True, scoured_from=scoured_from, fractured=fractured)
        found, _ = price_offers((offer_of(paid, paid.label(data), data, listing, shares=False),), prices, price_source)
        if found:
            return found[0]
    action = open_listing(rarity, fractured=fractured)
    paid = [entry.cost for entry in priced if entry.offer.resources and entry.cost > 0]  # the actions that cost something, not the free ones
    free_cost = DRAW_COST_SHARE * min(paid) if paid else FREE_ACTION_SHARE
    return PricedOffer(offer_of(action, action.label(data), data, listing, shares=False), free_cost, ())


def free_action_cost(priced: Iterable[PricedOffer]) -> float | None:
    """What `price_offers` charged the actions that consume nothing, or `None` when the offers hold none (ticket #349)."""
    costs = [entry.cost for entry in priced if _costs_nothing(entry)]
    return max(costs) if costs else None


# --- what the model offers for one target ------------------------------------------------------------


@dataclass(frozen=True)
class OfferSet:
    """The offers for one target and the limits of that choice: every kind or action left out on purpose, each with what the plan still guarantees."""

    offers: tuple[Offer, ...]
    limits: tuple[Limit, ...]


@dataclass(frozen=True)
class BuyStartItem(Action):
    """Buy the start item again: the item comes back as the target's start item, whatever it was.

    It is the restart of ADR-0011's buy action. It meets the contract only as far as the simulator and
    the planner need (`outcomes(data, item).sample(rng)`, the label, and that it reads nothing of the
    item, which it replaces); the planner gives it the start state and prices it with the start item.
    """

    item: Item

    def label(self, data: GameData | None = None) -> str:
        return RESTART

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return {}

    def reads(self, data: GameData) -> Reads:
        return Reads.nothing()

    def strand_use(self, data: GameData | None = None) -> StrandUse:
        # ADR-0041: it replaces the item, so it is no craft: nothing is cut or spent, and the strands of the item that comes back are the
        # start item's own (what a stranded buy costs is ADR-0043's). It is declared so that the guard does not refuse a restart from a stranded item.
        return StrandUse.untouched()

    def outcomes(self, data: GameData, item: Item) -> "BuyStartItem":  # type: ignore[override]
        return self

    def sample(self, rng: random.Random) -> Item:
        return self.item


SCOURING_KIND = "scouring-orb"  # the catalog kind whose one action the wipe uses (no module outside `actions` names it, #108)
SCOURING = "Orb of Scouring"  # its price-file name


@dataclass(frozen=True)
class WipeToStart(BuyStartItem):
    """Start over by wiping the item in hand with one Orb of Scouring (OR-42, #1691): the restart of a given start (OR-6) that is a Normal
    item with no mod, which is never bought again. Its label is the restart's, so every reader of a plan takes it as the way back to the start;
    it differs from buying the start again in two things: its price is the Orb of Scouring's, and it is legal only where one Orb of Scouring
    takes the item exactly back to the start (`restarts_at`).

    That law is read at each state by the model's own Scouring (`scour`), never per craft: the wipe is refused on a corrupted item (the orb
    takes none), on an item with a fractured mod or a side a metamod locks (the Scouring keeps them), and where the item's influences, implicits,
    quality, unveil offer, Memory Strands or imprints differ from the start's (the Scouring keeps them, so it does not land on the start). At a
    state holding an imprint the Scouring lands on the start with that imprint, a state the wipe does not go to: the wipe is left out there,
    which can make a plan dearer and never cheaper than the game (the Orb of Scouring offered as a method, where the run names it, still lands
    where it does).
    """

    scour: Action = None  # type: ignore[assignment]  # the Orb of Scouring of the catalog (`SCOURING_KIND`)


_WIPE_BACK: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()  # abstraction -> {(start, state): whether the wipe lands on the start}


def restarts_at(abstraction, action: Action, state, start) -> bool:
    """Whether the restart `action` (a `BuyStartItem`) can be used at `state` to go back to `start`: never at the start itself; a re-buy at
    every other state; a wipe (`WipeToStart`) only where one Orb of Scouring of the model takes the item exactly to `start`. Read once a state."""
    if state == start:
        return False
    if not isinstance(action, WipeToStart):
        return True
    memo = _WIPE_BACK.get(abstraction)
    if memo is None:
        memo = _WIPE_BACK[abstraction] = {}
    found = memo.get((start, state))
    if found is None:
        try:
            kernel = abstraction.kernel(state, action.scour)
        except (NotApplicableError, OutOfScopeError):
            kernel = {}
        found = memo[(start, state)] = len(kernel) == 1 and next(iter(kernel)) == start
    return found


def wipe_offer(data: GameData, start_item: Item, prices: PriceFile, price_source: str) -> "PricedOffer | str | None":
    """The restart of a given start item (OR-6, OR-42, #1691) as a priced offer: one Orb of Scouring wipes the item in hand back to the start
    (`WipeToStart`). None where one Orb of Scouring cannot give the start back: a start that is not Normal, holds a mod, is corrupted or is an
    unopened listing. The name of the missing price, a string, where the Orb of Scouring has none: the plan says so (OR-13)."""
    if start_item.rarity is not Rarity.NORMAL or start_item.mods or start_item.corrupted or start_item.unopened:
        return None
    scour = next(iter(next(entry for entry in kinds() if entry.name == SCOURING_KIND).members(data, start_item)), None)
    if scour is None:
        return None
    paid = planned_price(prices, SCOURING, price_source)
    if paid is None:
        return SCOURING
    action = WipeToStart(start_item, scour=scour)
    marks = ((SCOURING, paid.mark),) if paid.mark is not None else ()  # a thin market's price carries its mark (OR-8)
    return PricedOffer(Offer(RESTART, action, {SCOURING: 1}, shares=False), float(paid.chaos), ((SCOURING, 1, float(paid.chaos), paid.source),), marks)


def _allowing(data: GameData, start_item: Item, action: Action) -> Action:
    """`action` as a target that only allows a corrupted item uses it: `Action.for_allowed_corruption` for a corrupting one, the action itself otherwise."""
    return action.for_allowed_corruption(data) if action.adds(data, start_item).corrupts else action


def offers_for(
    data: GameData, goal: Goal, base_id: str, start_item: Item, kinds_named: Collection[str] | None = None, *, blocking: bool | None = None
) -> OfferSet:
    """The actions the model offers for a target on `base_id`: the planner kinds of the catalog, then the filters below.

    Every action of the `planner` kinds of `actions.catalog` that can apply to the start item is offered
    (a Chaos Orb, the Harvest reforge of Lightning, every essence the item class takes, the bench), under
    its `label`; two with one label are told apart by their `variant`. A new method registered in the
    catalog is offered with no edit here. The filters, each over what an action declares (`Action.adds`,
    `Action.reads`):

    * An action that only adds named crafted mods (a bench craft) is offered ONLY WHEN A MOD IT ADDS
      COUNTS TOWARD ONE OF THE GOAL'S REQUIREMENTS (a leaf names it and does not refuse a crafted mod,
      `not_crafted`). While EVERY OTHER OFFERED ACTION ERASES THE CRAFTED MODS (declares
      `Adds.keeps_crafted` False; the default True keeps every craft in play, so an action that keeps
      them needs no edit here) this is exact: every other action (Chaos Orb, Harvest reforge, an
      essence, Remove Crafted Mods) removes the crafted mods, and without the multimod an item holds one crafted
      mod, so a craft that gives the goal nothing only takes a slot and costs currency; it can never
      lower the mean. Leaving it out keeps the state space small: each craft that
      clashes with a family makes that family its own kind, so all 141 ring crafts would grow R05 from
      76 to 13,172 states (ticket #60, PR #79). When an offered action keeps the crafted mod (Augmentation
      and Regal Orb, #66) a craft that counts for nothing could still pay off: it takes a slot or clears a
      family out of the pool before the next orb. It is left out all the same, because every belt craft in
      the model is 100 offers and the states grow past what a plan can hold; the plan is then the cheapest
      among the offered crafts, not a proof against the rest (the report says so). REVISIT with the
      Exalted Orb and Annulment Orb (#67) and the metamods and the multimod (#68). The crafts left out are reported.
    * With `blocking` (default `BLOCKING_CRAFTS`) the rule of the item above is `blocking_crafts`' instead (#886, OR-41): a craft that counts
      toward no requirement is offered wherever it can change the outcome of another offered action, one for each class of crafts that no
      offered action tells apart (the cheapest, once priced: `cheapest_per_class`), and left out only where it can change nothing. The unveil
      block below is one case of that rule.
    * An UNVEIL BLOCK is the exception (ADR-0026, ticket #146): when the unveil kind is offered, a craft whose mod's family is in the
      unveiled pool of the base (`unveil_pool_families`, either side, weight above 0 on the base) is offered even though it counts toward
      no requirement, because explicit mods, crafts included, take their families out of the next offer. Crafts of one family give one
      kernel, so the solver keeps the cheapest of them at each state (ADR-0031, equal kernels).
    * With `kinds_named` (the run's methods, `PlanSettings.methods`, #405) only the kinds of those names are listed at all and the filters
      below see only them. That is the run's choice, not a proof: the plan is the cheapest among the named kinds,
      and the kinds not named are a `Limit` of the answer (`_limits`). A name may also be the label of ONE action (`Essence of
      Insanity`, `Bench craft Cannot roll Attack Modifiers`): that action is offered whatever the filters below say
      (a metamod craft counts toward no requirement and would be left out), and only the actions named that way are
      listed of a kind that is not named as a whole. A named label that no item this start can be turned into takes (an Orb of
      Transmutation on a start bought with a fractured mod) is left out of this start's offers and said (`unreached_limit`, #2120): the setting
      names actions for the craft, so a start option that cannot take one is planned with the others, never refused whole. An `opt_in` kind (since #886 only the deferred ones: the
      recombinator, the Foulborn Exalted Orb, the Vaal Orb and the Locus of Corruption, #1125) is offered only when named, as a kind or by
      its label (ticket #70). Without `kinds_named`, a target that takes no corrupted item still lists the opt-in corrupting kinds, so that
      the corruption filter below drops them and says so in the words it uses for every such target (they could never be used there).
    * An action that adds named mods only for a target that wants them (`Adds.wanted_only`, an aspect beast, #147) is
      offered only when a mod it adds is named by a requirement of the goal, whatever the other actions do to crafted mods.
      It is left out and reported like a craft that counts for nothing.
    * An action that needs a crafted mod to be used on (`Reads.needs_crafted`, Remove Crafted Mods) is
      offered only when the start item holds one or another offered action adds one. An action that needs a veiled placeholder
      (`Reads.needs_veiled`, an Unveil, a Pick) likewise, when the start item holds one or another offered action may put one there
      (`Adds.veils`, the veiled orbs); otherwise it could never be used (#848). Both are said in the answer (`unusable_limits`).
    * THE KIND-LEVEL RELEVANCE TEST (#848, decided in #637), before the walk and before the bound is built: an action that the model refuses
      on every item of the target's base (`UnmodelledBase`, asked by `base_refusal`: the Harvest crafts and the veiled orbs on a jewel) is
      left out of the offers, and the answer says it as a model gap of the listing (#511), kind by kind when the whole kind goes. Both this
      cut and the one above are exact: such an action could never be used at any state, so no mean changes, while its reads would split the
      states the walk keeps (J01 with the resistance swaps: 236 states for the 8 of the Chaos Orb alone) and every state would ask it.
    * An action that only changes rolled values (`Adds.needs_roll_limit`, a Divine Orb, #71) is offered only when the goal has a
      roll limit (a leaf with a `min_roll` that asks for some value) on a mod that can occur on the item: the start item
      holds it, a draw of its pool can give it, or another candidate adds it by name. Without such a limit no value
      matters to the goal, so the orb would only cost currency. It is left out; the report names it only when the goal has a
      roll limit and every one is on a mod that cannot occur (a target without a roll limit needs no word about it).
    * An action whose results the state cannot follow under a roll limit at some states only (`Adds.rolls_unfollowed`, an Orb of Dominance,
      #1195) is left out for a goal with a roll limit, and the answer says it as a model gap of the listing (#511): the search judges a group
      of states together and cannot drop the action from part of one, so it would refuse the route (#993 is the roll law that lifts it).
    * An Eldritch currency (a kind of `ELDRITCH_KINDS`: an Ember, an Ichor, an Eldritch Chaos, Exalted or Annulment Orb, an Orb of Conflict) is
      offered to every target whose item can take it, whether or not the goal names an Eldritch implicit (#886 lifted the gate of #835, #919):
      a target with no implicit wish gains from them too (an Ember, then an Eldritch Chaos Orb that rerolls the prefixes alone; an Eldritch
      Annulment or Exalted Orb on the dominant side only). Every state of such a target then keeps the pair (`Abstraction.tracks_implicits`).
      A base that takes no Eldritch implicit refuses them by the relevance test below.
    * An action that corrupts the item (`Adds.corrupts`, a Vaal Orb, the Locus) is offered only when the goal asks for a corrupted
      implicit or allows a corrupted item (`Goal.takes_corrupted`): an item never arrives corrupted unasked (ADR-0036). For any
      other target it is absent from the offers and the answer carries a `Limit` that names it. Which states offer it, for a target that
      asks, is `solver_actions`' business (`_prune.py`). One that also declares `Adds.asked_only` (a fossil set with the Bloodstained
      Fossil: its reroll exists without the corruption) is offered only when the goal asks for a corrupted implicit, not when it
      merely allows a corrupted item (ADR-0038). For a target that only allows a corrupted item (and asks for no corrupted implicit) a
      corrupting action is offered as `Action.for_allowed_corruption` gives it: the Vaal Orb whose brick is a full fill (ticket #260).
    """
    goal = goal.resolved(data, start_item.base_id, start_item.item_level)  # a leaf built by hand with a `min_tier` reads it from the data
    counting = {mod_id for leaf in goal.leaves for mod_id in leaf.mod_ids if _counts_as_crafted(data, leaf, mod_id)}
    kind_names, label_names = _split_names(data, start_item, kinds_named)
    named = {mod_id for leaf in goal.leaves for mod_id in leaf.mod_ids}  # a `wanted_only` mod is no crafted one, so `not_crafted` does not hide it
    candidates = []
    left_out_unwanted: list[str] = []
    listing_gaps: list[ListingGap] = []
    kind_of = _listed(data, start_item, kind_names, label_names, listing_gaps)
    if kind_names is None and not goal.takes_corrupted:  # dropped by the corruption filter below with its limit, as for every such target
        corrupting = frozenset(entry.name for entry in kinds(planner_only=True) if entry.corrupting and entry.opt_in)
        for action, kind in _listed(data, start_item, corrupting, frozenset(), listing_gaps).items():
            kind_of.setdefault(action, kind)
    if kind_names is not None and RECOMBINATOR_KIND in kind_names:
        kind_of = _with_feeder_donors(data, goal, start_item, kind_of)
        # a donor is made from a normal item of the base (the recombinator's `inputs`): the actions that apply to one are offered too, but
        # only when a recombinator is offered to take the donor; on a base no recombinator takes (a jewel) they would make nothing (#848)
        if RECOMBINATOR_KIND in kind_of.values():
            bare = Item.build(data, base_id=start_item.base_id, item_level=start_item.item_level, rarity=Rarity.NORMAL, influences=start_item.influences)
            for action, kind in _listed(data, bare, kind_names, label_names).items():  # its gaps are the start item's to say, once
                if kind != RECOMBINATOR_KIND:
                    kind_of.setdefault(action, kind)
    if any(kind == AWAKENER_KIND for kind in kind_of.values()):
        kind_of = _with_wanted_donors(data, start_item, kind_names, label_names, named, kind_of)
    # a label of the catalog that no item this start reaches takes (an essence of a Normal item, on a Rare start no wipe can make Normal; an Orb of
    # Transmutation on a start bought with a fractured mod, which no Scouring makes Normal again): left out of this start's offers and said
    # (#2120). The methods setting names actions for the whole craft, not for each start option: a start that can never take one of them is
    # planned with the others, which is exact (no state from it could use the action), never refused whole (#973 refused it)
    # read after the donor branches above: an action they list for a donor item is offered, so it is not unreached (checker on #2120)
    unreached = tuple(sorted(label_names - {action.label(data) for action in kind_of}))
    if goal.allow_corrupted and not goal.asks_corrupted:  # a target that only allows corruption gets each corrupting action as it uses it (ADR-0037)
        kind_of = {_allowing(data, start_item, action): kind for action, kind in kind_of.items()}
    listed = list(kind_of)
    label_count = Counter(action.label(data) for action in listed)

    def told_apart(action: Action) -> str:
        """The label a limit names a left-out action by: the label alone, and for one that shares it with others the label and its variant (as the offers do)."""
        label = action.label(data)
        return label if label_count[label] == 1 or not action.variant else f"{label} [{action.variant}]"

    left_out_eldritch: list[str] = []  # with the gate (`ELDRITCH_GATE`), a target that asks for no Eldritch implicit: left out before anything asks them of the base
    if ELDRITCH_GATE and not asks_eldritch(data, goal):
        left_out_eldritch = [told_apart(action) for action in listed if kind_of.get(action) in ELDRITCH_KINDS]
        listed = [action for action in listed if kind_of.get(action) not in ELDRITCH_KINDS]
    refused = base_refused(data, start_item, listed)  # the kind-level relevance test (#848): no item of this base can take these
    listing_gaps.extend(refusal_gaps(refused, kind_of, listed, told_apart))
    listed = [action for action in listed if action not in refused]

    roll_matters = _roll_limit_can_matter(data, goal, start_item, listed)
    implicit_roll_matters = _implicit_roll_limit_can_matter(data, goal, start_item)
    left_out_rolls: list[str] = []
    left_out_quality: list[str] = []  # a quality action (a catalyst) that cannot give the quality the goal asks for, or a goal that asks for none (#159)
    left_out_corrupting: list[str] = []  # the target takes no corrupted item
    left_out_asked: list[str] = []  # the target allows a corrupted item but asks for no corrupted implicit, and the set is offered only to one that does (ADR-0038)
    for action in listed:
        adds = action.adds(data, start_item)
        if adds.corrupts and (not goal.takes_corrupted or (adds.asked_only and not goal.asks_corrupted)):
            (left_out_asked if goal.takes_corrupted else left_out_corrupting).append(told_apart(action))  # an item never arrives corrupted unasked
            continue
        if adds.wanted_only and not (adds.named or frozenset()) & named and action.label(data) not in label_names:
            left_out_unwanted.append(told_apart(action))
        elif adds.needs_roll_limit and adds.implicits and not implicit_roll_matters:
            if any(wish.has_roll_limit for wish in goal.implicits):  # else unsaid: no implicit roll matters (`_kinds_unsaid`, #1231)
                left_out_rolls.append(told_apart(action))
        elif adds.needs_roll_limit and not adds.implicits and not roll_matters:
            left_out_rolls.append(told_apart(action))
        elif adds.only_quality and not _gives_quality_wanted(data, goal, start_item, action):
            left_out_quality.append(told_apart(action))
        elif adds.rolls_unfollowed and any(leaf.has_roll_limit for leaf in goal.leaves):  # a model gap the search could not drop (#1195, #993)
            listing_gaps.append(ListingGap(kind_of.get(action, ""), "", ROLLS_UNFOLLOWED))
        else:
            candidates.append(action)
    # a craft that gives the goal nothing is useless while every other action erases the crafted mod
    erased_by_all = not any(
        action.adds(data, start_item).keeps_crafted for action in candidates if not _only_crafts(data, start_item, action)
    )
    blocks = _unveil_blocks(data, base_id, candidates, kind_of)
    ruled = blocking_crafts(data, goal, start_item, candidates) if (BLOCKING_CRAFTS if blocking is None else blocking) else None
    chosen: list[Action] = []
    left_out_crafts: list[str] = []
    for action in candidates:
        if (
            _only_crafts(data, start_item, action)
            and not action.adds(data, start_item).named & counting
            and action.label(data) not in label_names
            and (action not in ruled if ruled is not None else not _families_of(data, action.adds(data, start_item).named) & blocks)
        ):
            left_out_crafts.append(told_apart(action))
            continue
        chosen.append(action)
    classes = {action: ruled[action] for action in chosen if ruled is not None and action in ruled and not action.adds(data, start_item).named & counting and action.label(data) not in label_names}
    chosen, unusable = split_usable(data, start_item, chosen)

    groups: dict[str, list[Action]] = defaultdict(list)
    for action in chosen:
        groups[action.label(data)].append(action)
    offers = []
    for label, actions in groups.items():
        variants = [action.variant for action in actions]
        if len(set(variants)) != len(variants) or "" in variants:
            variants = [str(number) for number in range(1, len(actions) + 1)]
        for action, variant in zip(actions, variants):
            offer = offer_of(action, label if len(actions) == 1 else f"{label} [{variant}]", data, start_item, kind_of.get(action, ""))
            offers.append(replace(offer, blocks=classes[action]) if action in classes else offer)

    # the kinds a label of the run's methods names one action of: offered in part, never "not named" (#1983: R17's guide labels listed
    # Imprint, Restore, Bench crafts... as left out while the plan used them)
    # read off the actions offered, after every filter: a kind whose named action was dropped (unpriced, refused) is offered in no part (checker)
    partly = frozenset(
        kind_of[action] for actions in groups.values() for action in actions
        if action in kind_of and action.label(data) in label_names and kind_of[action] not in (kind_names or ())
    )  # fmt: skip
    limits = _kind_limits(kinds_named, kind_names, goal, start_item, listing_gaps, _kinds_unsaid(data, goal, start_item), partly)
    unlisted = (
        tuple(kind_title(entry.name) for entry in kinds(planner_only=True) if entry.corrupting and entry.name not in kind_names)
        if kind_names is not None and not goal.takes_corrupted
        else ()
    )
    if left_out_corrupting or unlisted:
        corrupting = tuple(dict.fromkeys((*unlisted, *left_out_corrupting)))
        # each of these corrupts the item it is used on; a fossil set is here only when it holds a Bloodstained Fossil, the one fossil that
        # corrupts (#1442: "2,028 Fossils ... would only corrupt it" read as if every fossil corrupts, and as if a set did nothing else)
        fossils = " (a fossil set is listed only when it holds a Bloodstained Fossil)" if any("Fossil" in label for label in corrupting) else ""
        limits += (
            Limit(
                _limits.CORRUPTING,
                "Not offered",
                f"each of these corrupts the item it is used on{fossils}, and the target takes no corrupted item",
                "The plan is unaffected: nothing here could be used for this target.",
                corrupting,
            ),
        )
    if left_out_asked:
        limits += (
            Limit(
                _limits.CORRUPT_ASKED,
                "Not offered",
                "each of these corrupts the item, and it is offered only to a target that asks for a corrupted implicit; this target allows a corrupted item but asks for none",
                labels=tuple(left_out_asked),
                **claim("the kinds offered"),
            ),
        )
    if left_out_eldritch:
        limits += (
            Limit(
                _limits.ELDRITCH_ASKED,
                "Not offered",
                "the Eldritch currencies are not tried as tools on a target that names no Eldritch implicit, and this one names none",
                labels=tuple(left_out_eldritch),
                **claim(
                    "the kinds offered",
                    "The route may cost more because of it: a player can put an Ember or an Ichor on the item and then reroll, remove or add"
                    " on one side alone with an Eldritch orb.",
                ),  # lifted by #886 with every default-off (#919)
            ),
        )
    if left_out_crafts and ruled is not None:  # `blocking_crafts` left them out: no offered action's outcome depends on them
        limits += (
            Limit(
                _limits.CRAFTS,
                "Not offered",
                "its mod counts toward no requirement, and no offered action's outcome depends on a crafted mod that counts for nothing",
                "The plan is unaffected: such a craft only takes a slot and costs currency.",
                tuple(left_out_crafts),
            ),
        )
    elif left_out_crafts:
        why = (
            "its mod counts toward no requirement, so the craft only takes a slot and costs currency"
            if erased_by_all
            else "its mod counts toward no requirement; an offered action keeps crafted mods, so a craft could still "
            "pay off by clearing a family from the pool"
        )
        guarantee = (
            claim("all the offered methods", "Such a craft cannot lower the cost, because every other offered action erases crafted mods.")
            if erased_by_all
            else claim("the offered crafts only", "A craft left out could still pay off, and that is not checked.")
        )
        limits += (Limit(_limits.CRAFTS, "Not offered", why, labels=tuple(left_out_crafts), **guarantee),)
    if left_out_quality and goal.quality is not None:  # a target that asks for no quality needs no word about it, as for the rolls
        limits += (
            Limit(
                _limits.QUALITY,
                "Not offered",
                "it only sets the quality, and never to the type the target asks for: a catalyst of another type restarts the quality from 0%",
                "The plan is unaffected: such a catalyst only costs currency and undoes the quality asked.",
                tuple(left_out_quality),
            ),
        )
    if left_out_rolls and any(item.has_roll_limit for item in (*goal.leaves, *goal.implicits)):  # a target without a roll limit needs no word about it
        limits += (
            Limit(
                _limits.ROLLS,
                "Not offered",
                "it only changes rolled values and the roll limit of the target is on a mod that cannot occur on the item, "
                "so it would only cost currency",
                "The plan is unaffected: no roll can matter for this target.",
                tuple(left_out_rolls),
            ),
        )
    if left_out_unwanted:
        limits += (
            Limit(
                _limits.FIXED_MOD,
                "Not offered",
                "it adds one fixed mod and the target wants none of those, so it only takes a slot and costs currency",
                "The plan is unaffected: such an action cannot help this target.",
                tuple(left_out_unwanted),
            ),
        )
    if unusable:
        limits += unusable_limits(data, ((told_apart(action), action) for action in unusable))
    if unreached:
        # the listing is by rarity, one item of each (`reached_items`): a label only an item of a reached rarity with another influence takes
        # (an influence's Harvest reforge, an Awakener's Orb) is not proved out of reach; it is said as a listing gap, not as "no item takes it"
        # (#2128 point 1; #1219 lists by influence too)
        doubtful = taken_with_influence(data, start_item, kind_names, label_names, unreached)
        if doubtful:
            limits += (by_rarity_limit(doubtful),)
        exact = tuple(label for label in unreached if label not in doubtful)
        if exact:
            limits += (unreached_limit(exact, start_item),)
    return OfferSet(tuple(offers), limits)


UNREACHED_WHY = "the run's methods setting names it, but no item this start item can be turned into with the methods named takes it"
FRACTURED_WHY = " (an item that holds a fractured mod is never Normal again, and an Orb of Scouring leaves it Magic at most)"


BY_RARITY_WHY = (
    "the run's methods setting names it, and no item this start item can be turned into takes it as the listing reads them (one item of each"
    " rarity), but an item of one of those rarities with another influence does: the listing does not follow how an influence is added"
)


def taken_with_influence(
    data: GameData, start_item: Item, kind_names: frozenset[str] | None, label_names: frozenset[str], labels: Iterable[str]
) -> tuple[str, ...]:
    """Of `labels` (named, and taken by no item `reached_items` lists), those an item of a reached rarity with one more influence takes
    (#2128 point 1): the listing by rarity cannot say they are out of reach. Each reached item is asked with each influence it lacks added."""
    wanted = frozenset(labels)
    found: set[str] = set()
    for probe in _influenced(data, reached_items(data, start_item, kind_names, label_names)):
        try:
            found |= {action.label(data) for action in _listed_at(data, probe, frozenset(), wanted)} & wanted
        except (NotApplicableError, OutOfScopeError, ItemError, ValueError):  # a probe the model cannot list: it proves nothing either way
            continue
        if found >= wanted:
            break
    return tuple(sorted(found))


def by_rarity_limit(labels: tuple[str, ...]) -> Limit:
    """The limit of the named actions the listing by rarity leaves out though an influenced item of a reached rarity takes them (#2128)."""
    return Limit(
        _limits.LISTING_GAP,
        "Not offered",
        BY_RARITY_WHY,
        "A plan that gives the item that influence and then uses one of them could be cheaper.",
        labels,
    )


def unreached_limit(labels: tuple[str, ...], start_item: Item) -> Limit:
    """The limit of the named actions no item this start reaches takes (#2120): left out of this start's offers, and the plan is unaffected."""
    return Limit(
        _limits.NAMED_UNREACHED,
        "Not offered",
        UNREACHED_WHY + (FRACTURED_WHY if start_item.fractured_mods else ""),
        "The plan is unaffected: no item made from this start item could take them.",
        labels,
    )


def _probe_items(data: GameData, start_item: Item) -> tuple[Item, ...]:
    """The items `base_refusal` asks: the start item, then an empty item of its base and level at each rarity (one may be refused by the game
    where another reaches the base's verdict: a Harvest swap refuses a normal item before it looks at the base)."""
    found = [start_item]
    for rarity in (Rarity.RARE, Rarity.MAGIC, Rarity.NORMAL):
        try:
            found.append(Item.build(data, base_id=start_item.base_id, item_level=start_item.item_level, rarity=rarity))
        except ItemError:  # a base the item model refuses at that rarity: the start item is asked all the same
            continue
    return tuple(found)


def base_refused(data: GameData, start_item: Item, actions: Iterable[Action]) -> dict[Action, UnmodelledBase]:
    """The actions of `actions` that the model refuses on every item of the start item's base, each with its refusal (#848).

    `base_refusal` proves it from the base alone (`draw.refuse_unmodelled`), so leaving them out changes no mean: no state could use them.
    """
    items = _probe_items(data, start_item)
    found = {}
    for action in actions:
        refusal = base_refusal(data, action, items)
        if refusal is not None:
            found[action] = refusal
    return found


def refusal_gaps(
    refused: Mapping[Action, UnmodelledBase], kind_of: Mapping[Action, str], listed: Iterable[Action], told_apart: Callable[[Action], str]
) -> list[ListingGap]:
    """The base refusals as model gaps of the listing (#511): one per kind when every listed action of the kind is refused, else one per action."""
    listed_of = Counter(kind_of.get(action, "") for action in listed)
    refused_of = Counter(kind_of.get(action, "") for action in refused)
    gaps: list[ListingGap] = []
    for action, refusal in refused.items():
        kind = kind_of.get(action, "")
        whole = refused_of[kind] == listed_of[kind]
        gap = ListingGap(kind, "" if whole else told_apart(action), refusal.player, refusal.detail)
        if gap not in gaps:
            gaps.append(gap)
    return gaps


PARTLY_NAMED = "kinds the run's methods setting names single actions of: only the actions it names are offered"  # (#1983)


def _kind_limits(
    kinds_named: Collection[str] | None,
    kind_names: frozenset[str] | None,
    goal: Goal,
    start_item: Item,
    listing_gaps: Collection[ListingGap] = (),
    unsaid: Collection[str] = (),
    partly: Collection[str] = (),
) -> tuple[Limit, ...]:
    """The kinds of the catalog that no plan for this target offers, each group with its reason: not named, opt-in, not built (K1, K2, K4),
    and what the listed kinds left out because the model has no rule for the start item (`listing_gaps`, #511).

    A kind that only sets the quality is not named in any group when it is in `unsaid` (`_kinds_unsaid`): it could not make the plan
    cheaper, and a target that asks for quality hears about it in the line of its quality (`_quality_finish`, #159).

    A kind that only corrupts is the corrupting limit's when the target takes no corrupted item, and a kind that needs Memory
    Strands, while the start item has none, is the strands limit's (`make_plan`): neither is named here. Hinekora's Lock is no kind of the
    catalog but a method of the run's setting all the same (`LOCK_KIND`, off unless named, OR-37, #1125): it is named with the kinds not named
    or offered only when named, unless the start item is corrupted (it takes no Lock, `hinekora_lock.refused_on`).
    """
    strands = _strand_kinds_absent(start_item)
    lock = () if start_item.corrupted else (kind_title(LOCK_KIND),)
    found: tuple[Limit, ...] = ()
    if kinds_named is not None:
        not_named = tuple(
            kind_title(entry.name)
            for entry in kinds(planner_only=True)
            if entry.name not in (kind_names or ())
            and entry.name not in partly
            and not (entry.corrupting and not goal.takes_corrupted)
            and entry.name not in strands
            and entry.name not in unsaid
        ) + (lock if LOCK_KIND not in kinds_named else ())
        if not_named:
            found += (
                Limit(
                    _limits.NOT_NAMED,
                    "Not offered",
                    "kinds the run's methods setting does not name",
                    labels=not_named,
                    **claim("the kinds offered"),
                ),
            )
        in_part = tuple(kind_title(entry.name) for entry in kinds(planner_only=True) if entry.name in partly)
        if in_part:
            found += (
                Limit(
                    _limits.NAMED_IN_PART,
                    "Offered only as named",
                    PARTLY_NAMED,
                    labels=in_part,
                    **claim("the kinds offered"),
                ),
            )
    else:
        opt_in = tuple(
            kind_title(entry.name)
            for entry in kinds(planner_only=True)
            if entry.opt_in and entry.name not in strands and not (entry.corrupting and not goal.takes_corrupted) and entry.name not in unsaid
        ) + lock
        if opt_in:
            found += (
                Limit(
                    _limits.OPT_IN,
                    "Not offered",
                    "kinds that are offered only when the run's methods setting names them",
                    labels=opt_in,
                    **claim("the kinds offered", "A kind left out could be cheaper."),
                ),
            )
    found += listing_gap_limits(listing_gaps, goal)
    not_built = tuple(kind_title(entry.name) for entry in kinds() if not entry.planner and not entry.player_why and entry.name not in unsaid)
    if not_built:
        found += (
            Limit(
                _limits.NOT_BUILT,
                "Not offered",
                "methods the planner cannot use yet",
                labels=not_built,
                **claim("the methods the planner can use"),
            ),
        )
    stated: dict[str, list[str]] = {}  # a kind with its reason in a player's words is named apart, with that reason (#943, OR-13)
    for entry in kinds():
        if not entry.planner and entry.player_why and entry.name not in unsaid:
            stated.setdefault(entry.player_why, []).append(kind_title(entry.name))
    for why, labels in stated.items():
        found += (
            Limit(
                _limits.NOT_BUILT,
                "Not offered",
                why,
                labels=tuple(labels),
                **claim("the methods the planner can use"),
            ),
        )
    return found


def _kinds_unsaid(data: GameData, goal: Goal, start_item: Item) -> frozenset[str]:
    """The kinds that only set the quality (`Kind.only_quality`: the catalysts, the quality currency) the answer does not name among the methods
    left out (#159): all of them when the target asks for no quality (quality changes no odds of the mods, ADR-0029, so none could make the plan
    of the mods cheaper; a target that names sockets has the quality currency in its socket finish, which says it, `_finish.finish_limits`), and
    else those that list nothing for the start item (a catalyst on boots, a quality currency on a ring). The kinds that only reroll implicit
    values (`Kind.only_implicit_rolls`, the Blessed Orb) likewise when the target asks for no roll of an implicit the start item holds with a
    range (#1231): no roll of it can matter, and a target whose implicit is a finish says the orb in the finish's line."""
    quality_kinds = [entry.name for entry in kinds() if entry.only_quality]
    rerolls = frozenset() if _implicit_roll_limit_can_matter(data, goal, start_item) else frozenset(entry.name for entry in kinds() if entry.only_implicit_rolls)
    if goal.quality is None:
        return frozenset(quality_kinds) | rerolls
    return frozenset(name for name in quality_kinds if not catalog_kinds(data, start_item, names=frozenset({name}))) | rerolls


def listing_gap_limits(gaps: Collection[ListingGap], goal: Goal) -> tuple[Limit, ...]:
    """The limit of the actions the listing of their kind left out because the model has no rule for the start item (#511, OR-13).

    Each label is the kind, or the kind and what it left out ("Fossil sets: Hollow Fossil with Glyphic Fossil"); the causes are named once
    each. A gap of a kind that only corrupts is left out when the target takes no corrupted item: the kind would not be offered anyway (the
    corrupting limit's). A game refusal while listing writes no gap, so it is not here.
    """
    corrupting = {entry.name for entry in kinds() if entry.corrupting}
    shown = [gap for gap in gaps if goal.takes_corrupted or gap.kind not in corrupting]
    if not shown:
        return ()
    labels = tuple(dict.fromkeys(kind_title(gap.kind) + (f": {gap.subject}" if gap.subject else "") for gap in shown))
    detail_of: dict[str, str] = {}
    for gap in shown:
        detail_of.setdefault(gap.cause, gap.detail or gap.cause)
    causes = tuple(detail_of)
    rest = (f"{len(causes) - _limits.SHOWN_CAUSES} more causes",) if len(causes) > _limits.SHOWN_CAUSES else ()  # as the model gaps of the walk
    return (
        Limit(
            _limits.LISTING_GAP,
            "Not offered",
            "the model has no rule for them on this item: {names}",
            labels=labels,
            names=causes[: _limits.SHOWN_CAUSES] + rest,
            detail=tuple(detail_of[cause] for cause in causes[: _limits.SHOWN_CAUSES]) + rest,  # one for one with `names`, the count of the rest last
            **claim("the actions the model can list for this item", "An action the model has no rule for could make it cheaper."),
        ),
    )


def crafted_mods_limit(labels: tuple[str, ...]) -> Limit:
    """The limit of an action that needs a crafted mod to act on, dropped because no crafted mod can exist in the plan."""
    return Limit(
        _limits.CRAFTED_MODS,
        "Not offered",
        "no crafted mod can exist in this plan, so there is nothing to remove",
        "The plan is unaffected: the action would have nothing to act on.",
        labels,
    )


def veiled_mod_limit(labels: tuple[str, ...]) -> Limit:
    """The limit of an action that needs a veiled mod on the item, dropped because neither the start item nor any offered action gives one (#848)."""
    return Limit(
        _limits.NO_VEIL,
        "Not offered",
        "each of these needs a veiled mod on the item, and neither the start item nor any offered action puts one there",
        "The plan is unaffected: these could never be used for this target.",
        labels,
    )


def unusable_limits(data: GameData, removed: Iterable[tuple[str, Action]]) -> tuple[Limit, ...]:
    """The limits of the actions `split_usable` removed, by label: those that need a crafted mod, and those that need a veiled one."""
    crafted, veiled = [], []
    for label, action in removed:
        (veiled if action.reads(data).needs_veiled else crafted).append(label)
    return (
        *((crafted_mods_limit(tuple(crafted)),) if crafted else ()),
        *((veiled_mod_limit(tuple(veiled)),) if veiled else ()),
    )


def _strand_kinds_absent(start_item: Item) -> frozenset[str]:
    """The kinds that exist only in a plan that considers Memory Strands, when `start_item` has none (as `catalog` lists them)."""
    if start_item.memory_strands >= 1:
        return frozenset()
    return frozenset(entry.name for entry in kinds() if entry.needs_strands)


def unmodelled_labels(data: GameData, start_item: Item, labels: Iterable[str], *, influenced: bool = True) -> tuple[str, ...]:
    """The labels of `labels` that no planner action of the catalog bears on the start item or on an empty item of its base at any rarity
    (`_probe_items`), sorted: the actions the model does not hold for this item, such as a deferred method (OR-37) or a misspelt label.
    The kind name of Hinekora's Lock is left out: the plan offers it as a Peek (`_foresight`), not as an action of the catalog. With
    `influenced` (the run's methods, #2128) a label an item of the base with one more influence bears is known too; a guide's route is read
    without it (`_entry.guide_plan`): its steps are evaluated on this item, which never bears that label, so it is 'not modelled' there."""
    asked = {label for label in labels if label != LOCK_KIND}
    if not asked:
        return ()
    usable = {entry.name for entry in kinds(planner_only=True)}
    known = {action.label(data) for probe in _probe_items(data, start_item) for action in catalog(data, probe, planner_only=True, names=usable)}
    if influenced and asked - known:  # an action listed for an item's influences (a Harvest Reforge Influence) is one of the base's too (#2128 point 1)
        for probe in _influenced(data, _probe_items(data, start_item)):
            try:
                known |= {action.label(data) for action in catalog(data, probe, planner_only=True, names=usable)}
            except (NotApplicableError, OutOfScopeError, ItemError, ValueError):  # a probe the model cannot list: it proves nothing either way
                continue
    return tuple(sorted(asked - known))


def _influenced(data: GameData, items: Iterable[Item]) -> Iterator[Item]:
    """Each of `items` with each influence it lacks added, where the item can hold it: the item model takes it and the item's class takes an
    influence (`actions.pool.item_tags`: a flask or a jewel holds none, so it yields nothing)."""
    for each in items:
        for influence in Influence:
            if influence in each.influences:
                continue
            try:
                probe = each.changed(data, influences=each.influences | {influence})
                item_tags(data, probe)  # refuses a class that takes no influence
            except (ItemError, ValueError, OutOfScopeError):  # an item that cannot hold this influence
                continue
            yield probe


def _split_names(data: GameData, start_item: Item, names: Collection[str] | None) -> tuple[frozenset[str] | None, frozenset[str]]:
    """The run's methods (`PlanSettings.methods`, #405) as (kinds, labels): a name is a kind of the catalog, else the label of one action.

    No names (`None`) is every kind offered by default and no label. A name that is neither is an error, as is a
    kind the planner cannot use yet.
    """
    if names is None:
        return None, frozenset()
    names = [name for name in names if name != LOCK_KIND]  # Hinekora's Lock is no action of the catalog: the plan offers it as a Peek (`_foresight`)
    usable = {entry.name for entry in kinds(planner_only=True)}
    exist = {entry.name for entry in kinds()}
    kind_names = {name for name in names if name in exist}
    absent = _strand_kinds_absent(start_item)  # a kind that needs Memory Strands is no kind of this item's catalog until the planner passes `strands` (#277)
    unready = sorted((kind_names - usable) | (kind_names & absent))
    unknown = list(unmodelled_labels(data, start_item, [name for name in names if name not in exist]))
    problems = []
    if unknown:
        problems.append(f"unknown action kind(s) or action label(s) {', '.join(unknown)}")
    if unready:
        problems.append(f"action kind(s) {', '.join(unready)} cannot be used by the planner yet")
    if problems:
        raise ValueError("; ".join(problems) + f"; the kinds the planner can use are {', '.join(sorted((usable - absent) | {LOCK_KIND}))}")
    return frozenset(kind_names), frozenset(name for name in names if name not in exist)


def _listed(
    data: GameData, start_item: Item, kind_names: frozenset[str] | None, label_names: frozenset[str], gaps: list[ListingGap] | None = None
) -> dict[Action, str]:
    """The planner actions of the kinds named, plus those named by label (any planner kind, default or not), each with its kind.

    With `gaps`, the model gaps the kinds named meet while they list are added to it (`catalog_kinds`); a kind searched only for a label
    adds none, as it is not offered as a kind.
    """
    found: dict[Action, str] = {}
    for reached in reached_items(data, start_item, kind_names, label_names):
        found.update({a: k for a, k in _listed_at(data, reached, kind_names, label_names, gaps).items() if a not in found})
    return found


def _listed_at(
    data: GameData, item: Item, kind_names: frozenset[str] | None, label_names: frozenset[str], gaps: list[ListingGap] | None = None
) -> dict[Action, str]:
    """`_listed` for one item: the planner actions of the kinds named that `item` takes, plus those named by label, each with its kind."""
    found = catalog_kinds(data, item, planner_only=True, names=kind_names, gaps=gaps)
    if label_names:
        usable = {entry.name for entry in kinds(planner_only=True)}
        extra = {a: k for a, k in catalog_kinds(data, item, planner_only=True, names=usable).items() if a.label(data) in label_names}
        found.update({a: k for a, k in extra.items() if a not in found})
    return found


def reached_items(data: GameData, start_item: Item, kind_names: frozenset[str] | None, label_names: frozenset[str]) -> tuple[Item, ...]:
    """The start item, then one item of each other rarity that the listed actions can turn it into, in the order found (#973).

    A kind lists only what the item it is asked for takes at that item's rarity (`actions.catalog`: a Transmutation or an Alchemy on a Normal
    item only, the magic orbs on a Normal or Magic one, an essence of level 1 to 4 on a Normal one), so offers listed for the start item alone
    leave a Rare start offered nothing the Normal item an Orb of Scouring leaves takes. The rarities are closed under the actions: each item
    found is asked what every action listed for it leaves (the `retained` item of each part of its outcomes: the item after a Scouring, its
    fractured mods kept; the empty Rare item an Alchemy draws on), and an uncorrupted item of a rarity not yet found is added and asked in
    turn (`Action.rarities` first, which a fossil set answers without building its pools). Nothing names an action here: any action that
    changes the rarity is followed the same way as the Scouring and the Alchemy.

    The listing is exact BY RARITY (what #973 asks), with one item kept per rarity, the first found: a kind whose listing reads more than the
    rarity (an influence: `harvest-reforge-influence`, the Awakener's Orb) is listed for that item's influences, and an edge that this item
    refuses while another item of its rarity takes it is not followed. Neither changes a reference route today; #1219 closes it.
    An action the item refuses (`NotApplicableError`), the model has no rule for (`OutOfScopeError`) or the data cannot build there
    (`ItemError`, or another `ValueError` of the data: a game data without the veiled placeholders, or cut down for a test) leaves nothing: at plan time it is refused at that item too, so it reaches
    no item the plan could use.
    """
    return reached_by(data, start_item, lambda item: _listed_at(data, item, kind_names, label_names))


def reached_by(data: GameData, start_item: Item, actions_at: Callable[[Item], Iterable[Action]]) -> tuple[Item, ...]:
    """`reached_items` over the actions `actions_at(item)` gives for each item found: the start item, then one item of each other rarity they
    turn it into, in the order found. The offers' floors ask it of the priced offers, for the shapes their bound is stated for
    (`_offer_floor.OfferFloors`, #973)."""
    found = {start_item.rarity: start_item}
    queue = [start_item]
    while queue:
        item = queue.pop(0)
        for action in actions_at(item):
            if len(found) == len(Rarity):
                return tuple(found.values())
            try:
                if not action.rarities(data, item) - found.keys():  # cheap for every action (a fossil set answers from its rules)
                    continue
                parts = action.outcomes(data, item).components
            except (ItemError, NotApplicableError, OutOfScopeError, ValueError):  # it leaves nothing here, so it is no way to another rarity
                continue
            for _, part in parts:
                made = part.retained
                if made.rarity not in found and not made.corrupted:
                    found[made.rarity] = made
                    queue.append(made)
    return tuple(found.values())


ROLLS_UNFOLLOWED = "the target has a roll limit, and the model cannot follow the roll of a mod this action upgrades or puts on"


def _roll_limit_can_matter(data: GameData, goal: Goal, start_item: Item, listed: Iterable[Action]) -> bool:
    """Whether a roll limit of the goal is on a mod that can occur: held by the start item, drawable on it, or added by name."""
    limited = {mod_id for leaf in goal.leaves if leaf.has_roll_limit for mod_id in leaf.mod_ids}
    if not limited:
        return False
    if limited & {entry.mod_id for entry in start_item.mods}:
        return True
    if any(limited & (action.adds(data, start_item).named or frozenset()) for action in listed):
        return True
    try:
        return bool(limited & drawable_mod_ids(data, start_item))
    except (NotApplicableError, OutOfScopeError):  # either: a pool that cannot be built is no proof the mod is out of reach, so the orb stays (nothing is left out)
        return True


def _implicit_roll_limit_can_matter(data: GameData, goal: Goal, start_item: Item) -> bool:
    """Whether a roll limit of the goal's implicit wishes is on a ranged implicit the start item holds: the only implicits whose values an action
    that rerolls implicit values alone (`Adds.needs_roll_limit` with `Adds.implicits`, a Blessed Orb, #1231) can change. An implicit another
    action puts on the item (an Ember, an Ichor, an Orb of Conflict) is rolled by that action, whose own outcomes give its values, and an
    Eldritch implicit is no Blessed Orb's to reroll (`actions/blessed.py`: the orb is not offered on an item that holds one)."""
    mods = (data.mods.get(entry.mod_id) for entry in start_item.implicits)
    held = {mod.id for mod in mods if mod is not None and eldritch_side(mod) is None and any(stat.min != stat.max for stat in mod.stats)}
    return any(wish.has_roll_limit and wish.mod_ids & held for wish in goal.implicits)


def _gives_quality_wanted(data: GameData, goal: Goal, start_item: Item, action: Action) -> bool:
    """Whether an action that only sets the quality (`Adds.only_quality`, a catalyst) can give the quality the goal asks for (#159).

    Read from its outcomes (the contract, not its fields) on the start item with no quality, so a start that holds the quality already
    does not hide the type the action gives. A goal that asks for no quality never needs it: the quality changes no odds (ADR-0029). An
    action the model refuses on that item gives nothing, and one it cannot model is kept (nothing is left out on a doubt).
    """
    wanted = goal.quality
    if wanted is None:
        return False
    bare = start_item if start_item.quality is None else start_item.changed(data, quality=None)
    try:
        results = action.outcomes(data, bare).results
    except NotApplicableError:
        return False
    except OutOfScopeError:
        return True
    return any(getattr(made.quality, "type", None) == wanted.type for _, made in results)


def _counts_as_crafted(data: GameData, leaf, mod_id: str) -> bool:
    """Whether the mod `mod_id`, added as a crafted mod at its highest roll, passes the leaf by the one judgement (`status_of`).

    A bench craft has no natural tier (OR-1, OR-2), so a leaf with a tier limit counts it only when `mod:` names it; a leaf with
    `not_crafted` never counts it.
    """
    mod = data.mods.get(mod_id)
    if mod is None:
        return False
    values = tuple(max(stat.min, stat.max) for stat in mod.stats)
    return status_of(leaf, mod_id, values, True) is Status.PASSING


def _unveil_blocks(data: GameData, base_id: str, candidates: Iterable[Action], kind_of: Mapping[Action, str]) -> frozenset[str]:
    """The families a bench craft blocks an unveil offer by, when an unveil is offered: those of the base's unveiled pool, else none (ADR-0026)."""
    if not any(kind_of.get(action) == UNVEIL_KIND for action in candidates):
        return frozenset()
    return unveil_pool_families(data, base_id)


def _families_of(data: GameData, mod_ids: Iterable[str] | None) -> frozenset[str]:
    """The families of the mods `mod_ids` (none for `None`)."""
    return frozenset(family for mod_id in mod_ids or () if mod_id in data.mods for family in data.mods[mod_id].families)


def _only_crafts(data: GameData, item: Item, action: Action) -> bool:
    """Whether the action only adds mods it names, as crafted mods (a bench craft)."""
    adds = action.adds(data, item)
    return adds.crafted and not adds.draws and adds.named is not None


def blocking_crafts(data: GameData, goal: Goal, start_item: Item, candidates: Iterable[Action]) -> dict[Action, Hashable]:
    """The bench crafts of `candidates` that can change the outcome of another offered action, each with its class (#886, OR-41).

    A crafted mod changes what another action does to the item in one of two ways, and the rule reads both from what the actions declare
    (`Action.adds`, `Action.reads`), never from a list of tricks:

    * A *reader*: an action that keeps the crafted mods (`Adds.keeps_crafted`) and whose result depends on the item's other mods (`Reads.junk`)
      or on the unveil offer (`Reads.offer`). The craft takes a slot of its side (an Exalted Orb then adds on the other side only), takes its
      family out of the pool the reader draws from (a Harvest add, an unveil), or is one more mod a removal may hit (an Annulment). So while
      one reader is offered, every craft can change an outcome and is offered; with none, a craft that counts for nothing only takes a slot
      and costs currency (every other action erases it or ignores the mods), and it is left out: that cut is exact.
    * A *metamod* (a craft of a family of `Metamod`): a lock keeps its side through a reroll that erases the rest, an Attack or Caster metamod
      takes its tag out of a draw, the multimod lets a second craft on. It changes the outcome of the actions that erase too, so it is offered
      whatever the readers are; the abstraction models it once an enabled action adds one.

    The class of a craft is what an offered action can tell of it: the sides of its mods, and those of its families that some action tells
    apart (`_told_families`: the families a draw on this base can give, those an action reads by name, the metamods), with the mods themselves
    when a family is one a requirement names (their values are then read). Two crafts of one class give every offered action the same
    outcome on the same item, up to the name of a family nobody tells apart, so the states that follow have the same value, and the cheaper
    craft is never worse: `cheapest_per_class` keeps one of each class once the offers are priced, an exact cut. What is offered is still
    searched lazily: the envelope search builds a craft's kernel at a state only where the floor of the offer (its cost plus what any state
    outside the goal costs, `_offer_floor`) is under that state's bound, so an offered craft that cannot pay off costs a floor, not states.
    """
    candidates = list(candidates)
    crafts = [action for action in candidates if _only_crafts(data, start_item, action)]
    readers = [
        action for action in candidates
        if action not in crafts and action.adds(data, start_item).keeps_crafted and ((reads := action.reads(data)).junk or reads.offer)
    ]  # fmt: skip
    told = _told_families(data, start_item, candidates, crafts)
    asked = _families_of(data, (mod_id for leaf in goal.leaves for mod_id in leaf.mod_ids))
    found: dict[Action, Hashable] = {}
    for action in crafts:
        named = action.adds(data, start_item).named or frozenset()
        families = _families_of(data, named)
        if not (readers or families & METAMOD_FAMILIES):
            continue
        sides = tuple(sorted(str(data.mods[mod_id].generation_type) for mod_id in named if mod_id in data.mods))
        seen = families if told is None else families & told
        found[action] = (sides, seen, frozenset(named) if families & asked else frozenset())
    return found


def _told_families(data: GameData, start_item: Item, candidates: Iterable[Action], crafts: Collection[Action]) -> frozenset[str] | None:
    """The families of a crafted mod that some offered action can tell apart (`blocking_crafts`), or None for every family.

    A draw on this base (`drawable_mod_ids`, for the start item, for it with each influence an action may give it, and at each item level an
    action draws at, `Reads.draw_levels`), an unveil offer of the base, a family an action reads by name (`Reads.families`, `Reads.by_mod`; None
    there is every family), the families of the start item's own mods (a craft of one is refused while it stays) and the metamods. A craft
    reads its own families because a second craft of one is refused; while an item holds one crafted mod at most (`crafted_limit_of`: no
    multimod among the crafts or on the start item, and no enchantment that grants a slot) any second craft is refused whatever its family,
    so those reads tell nothing apart and are not counted.
    """
    held = [entry.mod_id for entry in start_item.mods]
    named = [mod_id for action in crafts for mod_id in action.adds(data, start_item).named or ()]
    multimod = Metamod.MULTIPLE_CRAFTED_MODS.value in _families_of(data, (*held, *named))
    several = crafted_limit_of(data, multimod=multimod, enchantment=start_item.enchantment) > 1
    found: set[str] = set(METAMOD_FAMILIES) | _families_of(data, held)
    levels: set[int] = {start_item.item_level}
    for action in candidates:
        reads = action.reads(data)
        levels |= set(reads.draw_levels or ())
        if action in crafts and not several:
            continue
        if reads.junk and reads.families is None:
            return None
        found |= reads.families or frozenset()
        found |= frozenset(reads.by_mod or ())
    found |= unveil_pool_families(data, start_item.base_id)
    for level, influences in product(sorted(levels), (start_item.influences, *(frozenset({influence}) for influence in Influence))):
        try:
            probe = start_item if (level, influences) == (start_item.item_level, start_item.influences) else Item.build(
                data, base_id=start_item.base_id, item_level=level, rarity=Rarity.RARE, influences=influences
            )
            found |= _families_of(data, drawable_mod_ids(data, probe))
        except (ItemError, NotApplicableError, OutOfScopeError):  # a base that takes no such influence, or whose pool the model cannot build: no draw there to tell apart
            continue
    return frozenset(found)


def cheapest_per_class(priced: Iterable[PricedOffer]) -> tuple[tuple[PricedOffer, ...], tuple[str, ...]]:
    """(`priced` with one craft kept of each class of `blocking_crafts`, the cheapest; the labels of the others). Exact (`blocking_crafts`)."""
    priced = tuple(priced)
    best: dict[Hashable, PricedOffer] = {}
    for entry in priced:
        if entry.offer.blocks is not None and (entry.offer.blocks not in best or entry.cost < best[entry.offer.blocks].cost):
            best[entry.offer.blocks] = entry
    kept = tuple(entry for entry in priced if entry.offer.blocks is None or best[entry.offer.blocks] is entry)
    held = {id(entry) for entry in kept}  # by identity: a test of membership in `kept` compared every pair (9,000 fossil sets: 30 s, #1073)
    return kept, tuple(entry.label for entry in priced if id(entry) not in held)


def same_craft_limit(labels: tuple[str, ...]) -> Limit:
    """The limit of the crafts `cheapest_per_class` left out: a cheaper craft of their class does the same to every offered action."""
    return Limit(
        _limits.CRAFTS,
        "Not offered",
        "a cheaper craft on the same side does the same to every offered action: no offered action tells their mods apart",
        "The plan is unaffected: the cheaper craft is offered in its place.",
        labels,
    )


def split_usable(data: GameData, start_item: Item, actions: Iterable[Action]) -> tuple[list[Action], list[Action]]:
    """(`actions` without those that can never be used, those removed): an action that needs a crafted mod when neither the start item
    nor another of them gives one, and one that needs a veiled placeholder when the start item holds none and no other of them may put
    one there (`Adds.veils`, #848); an imprint of the start item that holds one counts, as a Restore brings it back. Both are exact: no state
    the plan reaches can hold what the action needs."""
    actions = list(actions)
    crafted = bool(start_item.crafted_mods) or any(action.adds(data, start_item).crafted for action in actions)
    veiled = any(holds_placeholder(data, held) for held in (start_item, *start_item.imprints))  # a Restore may bring an imprint's back
    veiled = veiled or any(action.adds(data, start_item).veils for action in actions)

    def never(action: Action) -> bool:
        reads = action.reads(data)
        return (reads.needs_crafted and not crafted) or (reads.needs_veiled and not veiled)

    return [action for action in actions if not never(action)], [action for action in actions if never(action)]


def usable_actions(data: GameData, start_item: Item, actions: Iterable[Action]) -> list[Action]:
    """`actions` without those that need a crafted mod when neither the start item nor another of them gives one."""
    return split_usable(data, start_item, actions)[0]
