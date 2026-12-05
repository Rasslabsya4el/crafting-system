"""The Harvest add and remove crafts and the Harvest swaps: exact actions on a rare (or magic) item (ticket #148, ADR-0030).

Add and remove (`harvest_augment`): eleven crafts, one per tag of `harvest_augment.add_remove_crafts_exist`. A craft adds
one new mod with its tag first, then removes another one (`harvest_augment.add_first_then_remove`). The new mod is drawn
in proportion to its weight among the mods of the item's pool that carry the tag and fit an open side; the removed mod
is uniform among the mods that are not fractured and not on a locked side, crafted mods and metamods included. An
influenced item refuses the craft; a fractured mod and an Eldritch implicit do not (the implicits stay on the item, and
they are no explicit mod, so the removal never takes them). A magic item takes the craft as a rare one does: the wiki names no
rarity and Craft of Exile checks none.

Swaps (`harvest_swap`): six resistance swaps and six damage swaps change one mod of the item into the mod of another
element and roll its value again. Which mods qualify as sources and what each becomes is the game's Mod Equivalencies table
(`GameData.mod_equivalences`, datamined by poedb, #1872): a mod of an enabled row becomes the row's mod of the target element;
a row with a `damage` mod belongs to the damage swaps, one with a `resistance` mod and no `damage` mod to the resistance swaps.
The sources that can be swapped are equally likely.

An answer is a `RolledFinite`: a `Finite` whose results keep a new mod at its lowest values, like every `Finite`, and
whose `sample` rolls the values of the new mod inside its range.
"""

import random
from collections.abc import Mapping
from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system.data import GameData, Mod
from crafting_system.items import ExplicitMod, Item, Rarity
from crafting_system.rules import Rule, get_rule

from .catalog import kind
from .contract import Action, Adds, Reads
from .draw import refuse_unmodelled
from .errors import NotApplicableError
from .finite import Finite
from .metamods import locked_sides, on_locked_side
from .pool import build_pool, tiers_of

__all__ = [
    "HarvestAddRemove",
    "HarvestDamageSwap",
    "HarvestResistanceSwap",
]

TAGGED_RARE_REFORGE_EXISTS = get_rule("harvest_reforge.tagged_rare_reforge_exists")
ADD_REMOVE_CRAFTS_EXIST = get_rule("harvest_augment.add_remove_crafts_exist")
ADD_REMOVE_REFUSED_ON_INFLUENCED_ITEM = get_rule("harvest_augment.refused_on_influenced_item")
WORKS_ON_FRACTURED_AND_ELDRITCH_IMPLICIT = get_rule("harvest_augment.works_on_fractured_and_eldritch_implicit")
ADD_REMOVE_REFUSED_ON_CORRUPTED = get_rule("harvest_augment.refused_on_corrupted")
REMOVES_ANOTHER_MODIFIER = get_rule("harvest_augment.removes_another_modifier")
ADD_FIRST_THEN_REMOVE = get_rule("harvest_augment.add_first_then_remove")
REFUSED_WHEN_NO_ROOM_TO_ADD = get_rule("harvest_augment.refused_when_no_room_to_add")
REFUSED_WHEN_NOTHING_TO_REMOVE = get_rule("harvest_augment.refused_when_nothing_to_remove")
ADD_OBEYS_SIDE_LOCKS_AND_CANNOT_ROLL = get_rule("harvest_augment.add_obeys_side_locks_and_cannot_roll")
REMOVAL_OBEYS_SIDE_LOCKS_IGNORES_CANNOT_ROLL = get_rule("harvest_augment.removal_obeys_side_locks_ignores_cannot_roll")
REMOVAL_NEVER_TAKES_FRACTURED = get_rule("harvest_augment.removal_never_takes_fractured")
REMOVAL_UNIFORM_AMONG_REMOVABLE = get_rule("harvest_augment.removal_uniform_among_removable")
ADDITION_WEIGHTED_BY_TIER_WEIGHT = get_rule("harvest_augment.addition_weighted_by_tier_weight")

RESISTANCE_SWAPS_EXIST = get_rule("harvest_swap.resistance_swaps_exist")
DAMAGE_SWAPS_EXIST = get_rule("harvest_swap.damage_swaps_exist")
KEEPS_TIER_REROLLS_VALUE = get_rule("harvest_swap.keeps_tier_rerolls_value")
RESISTANCE_SOURCE_STATS = get_rule("harvest_swap.resistance_source_stats")
DAMAGE_SOURCE_STATS = get_rule("harvest_swap.damage_source_stats")
DAMAGE_SWAP_EXCLUDES_CRIT_MULTIPLIER = get_rule("harvest_swap.damage_swap_excludes_crit_multiplier")
TARGET_ABOVE_ITEM_LEVEL_REFUSED = get_rule("harvest_swap.target_above_item_level_refused")
UNIFORM_AMONG_SOURCES = get_rule("harvest_swap.uniform_among_sources")
REFUSED_WITHOUT_SOURCE = get_rule("harvest_swap.refused_without_source")
RESPECTS_SIDE_LOCKS = get_rule("harvest_swap.respects_side_locks")
FRACTURED_AND_CRAFTED_MODS_NOT_SWAPPED = get_rule("harvest_swap.fractured_and_crafted_mods_not_swapped")
SWAP_REFUSED_ON_CORRUPTED = get_rule("harvest_swap.refused_on_corrupted")


@dataclass(frozen=True, eq=False)
class RolledFinite(Finite):
    """A `Finite` whose `sample` rolls the values of the new mods inside their ranges, uniformly over the integers.

    The new mods of a result are those `given` does not hold (by mod id); the exact results keep them at their lowest values.
    """

    def sample(self, rng: random.Random) -> Item:
        result = super().sample(rng)
        held = {entry.mod_id for entry in self.given.mods}
        mods = tuple(
            entry
            if entry.mod_id in held
            else replace(
                entry,
                values=tuple(
                    rng.randint(min(stat.min, stat.max), max(stat.min, stat.max))
                    for stat in self.data.mods[entry.mod_id].stats
                ),
            )
            for entry in result.mods
        )
        return result.changed(self.data, mods=mods)


def _lowest(mod: Mod) -> tuple[int, ...]:
    return tuple(min(stat.min, stat.max) for stat in mod.stats)


@dataclass(frozen=True)
class HarvestAddRemove(Action):
    """One Harvest craft that adds a new mod of a tag and removes another; `craft` is its name in lower case ("fire", "defence")."""

    craft: str = "fire"

    def __post_init__(self) -> None:
        if not isinstance(self.craft, str) or self.craft not in ADD_REMOVE_CRAFTS_EXIST.value:
            known = ", ".join(sorted(ADD_REMOVE_CRAFTS_EXIST.value))
            raise ValueError(f"there is no Harvest add and remove craft for {self.craft!r}; known: {known}")

    def label(self, data: GameData | None = None) -> str:
        return f"Harvest Add Remove {self.craft.title()}"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return dict(ADD_REMOVE_CRAFTS_EXIST.value[self.craft])

    def reads(self, data: GameData) -> Reads:
        # The new mod is drawn from the pool of the item by weight among the mods with the tag, so a family of the junk matters only
        # through the weight (and the tag) of its mods that it takes out of that pool: family types, told apart by the tag (#149).
        # The removal is uniform among the mods, so only their number and sides matter. No implicits, quality or offer (ADR-0027).
        return Reads(
            junk=True, families=frozenset(), pool_weight=True, draw_tags=frozenset({TAGGED_RARE_REFORGE_EXISTS.value[self.craft]})
        )

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds(tag=TAGGED_RARE_REFORGE_EXISTS.value[self.craft])

    def outcomes(self, data: GameData, item: Item) -> RolledFinite:
        """The outcomes of using the craft on `item`: one result per (new mod, removed mod) pair.

        The new mod is one of the pool's mods with the craft's tag on a side with an open slot, with chance its weight
        over the sum of those weights; it is rolled at the tier of the pool. The removed mod is uniform among the mods
        that are not fractured and not on a locked side (a crafted mod and a metamod can go); it is never the new one.
        The rarity stays.

        Raises `NotApplicableError` for a normal or a corrupted item, an influenced item, an item with no
        open slot on the side of any mod with the tag (or whose Attack/Caster metamod keeps them out) and an item with
        no mod to remove, and `OutOfScopeError` for a jewel.
        """
        if item.rarity is Rarity.NORMAL:
            raise NotApplicableError("a Harvest add and remove craft works on a magic or rare item only, and this item is normal")
        if item.corrupted:
            raise NotApplicableError("the item is corrupted, and a corrupted item takes no Harvest add and remove craft")
        if item.influences:
            raise NotApplicableError("the item is influenced, and an influenced item takes no Harvest add and remove craft")
        refuse_unmodelled(
            data, item, "the add and remove crafts are modelled for regular items only, so this craft on a jewel is not modelled yet"
        )
        tag = TAGGED_RARE_REFORGE_EXISTS.value[self.craft]
        candidates = [
            entry
            for family in build_pool(data, item)
            if item.free_slots(data, family.side) > 0
            for entry in family.mods
            if tag in entry.mod.implicit_tags
        ]
        if not candidates:
            raise NotApplicableError(
                f"the {self.craft} craft cannot add a mod: no {tag} mod of the pool fits an open slot of this item "
                "(a side is full, the family is on the item, the mod is above the item level or an Attack/Caster metamod keeps it out)"
            )
        locked = locked_sides(data, item)
        removable = [entry for entry in item.mods if not entry.fractured and not on_locked_side(data, entry, locked)]
        if not removable:
            raise NotApplicableError(
                f"the {self.craft} craft cannot remove a mod: every mod of the item is fractured or on a locked side, or there is none"
            )
        total = sum((entry.weight for entry in candidates), Fraction(0))
        results = []
        for entry in candidates:
            mod = entry.mod
            added = item.add_mod(data, ExplicitMod(mod.id, _lowest(mod)))
            for gone in removable:
                results.append((entry.weight / total / len(removable), added.remove_mod(data, gone.mod_id)))
        return RolledFinite(data, item, tuple(results))


@kind("harvest-add-remove", order=23)
def _harvest_add_remove(data: GameData, item: Item):
    if not item.influences:
        for craft in ADD_REMOVE_CRAFTS_EXIST.value:
            yield HarvestAddRemove(craft)


ELEMENT_COLUMN = {"fire": 0, "cold": 1, "lightning": 2}  # the columns of a row of `GameData.mod_equivalences`


def _check_swap_pair(swaps: Rule, source: str, target: str) -> None:
    if not isinstance(source, str) or not isinstance(target, str) or target not in swaps.value.get(source, {}):
        known = ", ".join(f"{a} to {b}" for a, targets in swaps.value.items() for b in targets)
        raise ValueError(f"there is no Harvest swap from {source!r} to {target!r}; known: {known}")


def _row_swap(data: GameData, row: tuple[str | None, ...]) -> Rule | None:
    """The claim of the swap that takes a row of the Mod Equivalencies table: the damage swap's when a mod of the row has the tag
    `harvest_swap.damage_source_stats` names (`damage`), else the resistance swap's when one has the tag of
    `harvest_swap.resistance_source_stats` (`resistance`), else None (no swap takes the row)."""
    tags = {tag for mod_id in row if mod_id is not None and mod_id in data.mods for tag in data.mods[mod_id].implicit_tags}
    if DAMAGE_SOURCE_STATS.value in tags:
        return DAMAGE_SOURCE_STATS
    if RESISTANCE_SOURCE_STATS.value in tags:
        return RESISTANCE_SOURCE_STATS
    return None


_SWAP_PAIRS: dict[tuple[int, str, str, str], tuple[GameData, Mapping[str, str]]] = {}


def _swap_pairs(data: GameData, swap: Rule, source: str, target: str) -> Mapping[str, str]:
    """source mod id -> target mod id: the enabled rows of the game's Mod Equivalencies table that `swap` takes and that hold a mod of
    both elements (`harvest_swap.sources_are_mod_equivalencies`); cached per game data object."""
    key = (id(data), swap.id, source, target)
    hit = _SWAP_PAIRS.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    pairs = {
        row[ELEMENT_COLUMN[source]]: row[ELEMENT_COLUMN[target]]
        for row in data.mod_equivalences
        if row[ELEMENT_COLUMN[source]] is not None and row[ELEMENT_COLUMN[target]] is not None and _row_swap(data, row) is swap
    }
    found = {old: new for old, new in pairs.items() if old in data.mods and new in data.mods}
    _SWAP_PAIRS[key] = (data, found)
    return found


_SWAP_FAMILIES: dict[tuple[int, str, str, str], tuple[GameData, frozenset[str]]] = {}


def swap_families(data: GameData, swap: Rule, source: str, target: str) -> frozenset[str]:
    """The families of the mods of an item that can be a source or a target of the swap from `source` to `target`.

    A mod counts when it is a mod of the swap's rows of the table (`_swap_pairs`, either way round) and it is a prefix or suffix of the
    item domain that spawns somewhere (what a pool can hold). Such a mod becomes a mod of the same row and the target's family is refused
    by a mod of the item that holds it, so the compressed state must tell these families apart by mod (`Reads.by_mod`): the junk of
    any other family cannot change what a swap does. A mod of several families is never drawable (`pool_candidates`), so it is left
    out; cached per game data object.
    """
    key = (id(data), swap.id, source, target)
    hit = _SWAP_FAMILIES.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    ids = {*_swap_pairs(data, swap, source, target).items()}
    named = {mod_id for pair in ids for mod_id in pair}
    found = frozenset(
        mod.families[0]
        for mod_id in named
        if len((mod := data.mods[mod_id]).families) == 1
        and mod.domain == "item"
        and mod.generation_type in ("prefix", "suffix")
        and any(weight.weight > 0 for weight in mod.spawn_weights)
    )
    _SWAP_FAMILIES[key] = (data, found)
    return found


def _of_kind(data: GameData, mod_id: str, swap: Rule, element: str) -> bool:
    """Whether `mod_id` is a mod of `element` of the kind `swap` takes (its tags, as `_row_swap` reads a row's): a mod a player would
    expect the swap to take, so a refusal for want of its row names it."""
    mod = data.mods.get(mod_id)
    if mod is None or element not in mod.implicit_tags:
        return False
    tags = set(mod.implicit_tags)
    if swap is DAMAGE_SOURCE_STATS:
        return DAMAGE_SOURCE_STATS.value in tags
    return RESISTANCE_SOURCE_STATS.value in tags and DAMAGE_SOURCE_STATS.value not in tags


def _words(data: GameData, mod_id: str) -> str:
    """A mod as a player reads it, with its id: "Adds (1-2) to (3-4) Fire Damage (LocalAddedFireDamage1)"."""
    text = getattr(data.mods.get(mod_id), "text", None) or ""
    words = " / ".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
    return f"{words} ({mod_id})" if words else mod_id


def _swap_outcomes(data: GameData, item: Item, source: str, target: str, swap: Rule, what: str) -> RolledFinite:
    """The shared swap: one result per source mod that can be swapped, each with chance 1/n. See `HarvestResistanceSwap.outcomes`."""
    if item.rarity is Rarity.NORMAL:
        raise NotApplicableError("a Harvest swap works on a magic or rare item only, and this item is normal")
    if item.corrupted:
        raise NotApplicableError("the item is corrupted, and a corrupted item takes no Harvest swap")
    refuse_unmodelled(data, item, "the swap crafts are modelled for regular items only, so this craft on a jewel is not modelled yet")
    pairs = _swap_pairs(data, swap, source, target)
    tiers: Mapping[str, int] = tiers_of(data, item)
    locked = locked_sides(data, item)
    with_target = 0
    swaps: list[tuple[ExplicitMod, ExplicitMod]] = []
    why_not: list[str] = []  # per mod of the swap's kind and element that is no source here, why (#2222): the refusal names it
    for entry in item.mods:
        if entry.fractured or entry.crafted or on_locked_side(data, entry, locked):
            continue
        new_id = pairs.get(entry.mod_id)
        if new_id is None:  # no enabled row of the table pairs it with a mod of the target element: the game swaps it into nothing
            if _of_kind(data, entry.mod_id, swap, source):
                why_not.append(f"{_words(data, entry.mod_id)} has no {target} equivalent in the game's table (Mod Equivalencies)")
            continue
        if entry.mod_id not in tiers or new_id not in tiers:  # a row whose mod cannot spawn on this item (harvest_swap.target_spawns_on_the_item)
            off = entry.mod_id if entry.mod_id not in tiers else new_id
            why_not.append(
                f"{_words(data, entry.mod_id)} has the {target} equivalent {_words(data, new_id)} in the game's table, but "
                f"{'that equivalent' if off == new_id else 'the mod itself'} is not a mod that can spawn on this item"
            )
            continue
        with_target += 1
        new = data.mods[new_id]
        if new.required_level > item.item_level or item.remove_mod(data, entry.mod_id).blocks(data, new):
            continue
        swaps.append((entry, ExplicitMod(new.id, _lowest(new))))
    if not swaps:
        if why_not and with_target == 0:  # each mod of the swap's kind and element on the item, and why the game swaps it into nothing here
            raise NotApplicableError(f"a {what} cannot be used here: {'; '.join(why_not)}")
        if with_target == 0:
            raise NotApplicableError(
                f"a {what} cannot be used here: no mod of the item that is not fractured, not crafted and not on a locked side "
                f"has a {target} equivalent in the game's table that can spawn on this item"
            )
        raise NotApplicableError(
            f"a {what} cannot be used here: the {target} equivalent of every {source} mod of the item is above "
            "the item level or shares a family with another mod of the item"
        )
    share = Fraction(1, len(swaps))
    return RolledFinite(
        data, item, tuple((share, item.remove_mod(data, old.mod_id).add_mod(data, new)) for old, new in swaps)
    )


@dataclass(frozen=True)
class HarvestResistanceSwap(Action):
    """One Harvest craft that changes a `source` resistance mod into the `target` one ("fire", "cold", "lightning")."""

    source: str = "fire"
    target: str = "cold"

    def __post_init__(self) -> None:
        _check_swap_pair(RESISTANCE_SWAPS_EXIST, self.source, self.target)

    def swapped_families(self, data: GameData) -> frozenset[str]:
        return swap_families(data, RESISTANCE_SOURCE_STATS, self.source, self.target)

    def label(self, data: GameData | None = None) -> str:
        return f"Harvest Swap Resistance {self.source.title()} to {self.target.title()}"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return dict(RESISTANCE_SWAPS_EXIST.value[self.source][self.target])

    def reads(self, data: GameData) -> Reads:
        # The result depends on which mod of a source or target family the item holds (its row of the table names the target) and on
        # the families a target would clash with: those families are told apart, by mod (#149). The implicits, the quality and the offer are not read (ADR-0027).
        names = swap_families(data, RESISTANCE_SOURCE_STATS, self.source, self.target)
        return Reads(junk=True, families=names, by_mod=names)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds()  # a swap changes a mod for another and leaves the implicits, the quality and the offer alone (ADR-0027)

    def outcomes(self, data: GameData, item: Item) -> RolledFinite:
        """The outcomes of using the swap on `item`: one result per source mod that can be swapped, each with chance 1/n.

        A source mod is not fractured, not crafted, not on a locked side and is a mod of an enabled resistance row of the game's
        Mod Equivalencies table (`GameData.mod_equivalences`, `harvest_swap.sources_are_mod_equivalencies`); its target is the
        row's mod of the target element, which replaces it at its lowest values. A source whose target cannot spawn on the item
        (`harvest_swap.target_spawns_on_the_item`), is above the item level or shares a family with another mod of the item is
        left out. The rarity and the other mods stay; an influenced item is allowed.

        Raises `NotApplicableError` for a normal or a corrupted item and for an item with no source that can be swapped,
        and `OutOfScopeError` for a jewel and for an influenced item whose class has no influence class key.
        """
        return _swap_outcomes(data, item, self.source, self.target, RESISTANCE_SOURCE_STATS, "Harvest resistance swap")


@dataclass(frozen=True)
class HarvestDamageSwap(Action):
    """One Harvest craft that changes a `source` damage mod into the `target` one ("fire", "cold", "lightning")."""

    source: str = "fire"
    target: str = "cold"

    def __post_init__(self) -> None:
        _check_swap_pair(DAMAGE_SWAPS_EXIST, self.source, self.target)

    def swapped_families(self, data: GameData) -> frozenset[str]:
        return swap_families(data, DAMAGE_SOURCE_STATS, self.source, self.target)

    def label(self, data: GameData | None = None) -> str:
        return f"Harvest Swap Damage {self.source.title()} to {self.target.title()}"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return dict(DAMAGE_SWAPS_EXIST.value[self.source][self.target])

    def reads(self, data: GameData) -> Reads:
        # The result depends on which mod of a source or target family the item holds (its row of the table names the target) and on
        # the families a target would clash with: those families are told apart, by mod (#149). The implicits, the quality and the offer are not read (ADR-0027).
        names = swap_families(data, DAMAGE_SOURCE_STATS, self.source, self.target)
        return Reads(junk=True, families=names, by_mod=names)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds()  # a swap changes a mod for another and leaves the implicits, the quality and the offer alone (ADR-0027)

    def outcomes(self, data: GameData, item: Item) -> RolledFinite:
        """The outcomes of using the swap on `item`, as `HarvestResistanceSwap.outcomes` but for the damage rows of the table.

        Raises `NotApplicableError` for a normal or a corrupted item and for an item with no source that can be swapped,
        and `OutOfScopeError` for a jewel and for an influenced item whose class has no influence class key.
        """
        return _swap_outcomes(data, item, self.source, self.target, DAMAGE_SOURCE_STATS, "Harvest damage swap")


@kind("harvest-resistance-swap", order=24)
def _harvest_resistance_swaps(data: GameData, item: Item):
    for source, targets in RESISTANCE_SWAPS_EXIST.value.items():
        for target in targets:
            yield HarvestResistanceSwap(source, target)


@kind("harvest-damage-swap", order=25)
def _harvest_damage_swaps(data: GameData, item: Item):
    for source, targets in DAMAGE_SWAPS_EXIST.value.items():
        for target in targets:
            yield HarvestDamageSwap(source, target)
