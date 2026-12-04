"""The concrete PoE2 item: a base, an item level, a rarity, explicit mods by side, implicits, a quality with its catalyst type, and the
PoE2 states a craft plan needs (copied from PoE1's `items/model.py`, reworked; ADR-0066: copied, not imported).

An `Item` is a value: frozen, hashable, equal to any other item with the same fields whatever order its mods were given in (mods are
stored sorted by id, unrevealed slots by side). Building one checks the rules that need no game data; `Item.validate` checks the
rest against a `GameData`, and `Item.build` returns an item that passed it.

The PoE2 states:

- a fractured mod (`ExplicitMod.fractured`): one per item, as a Fracturing Orb needs an item not fractured yet
  (`fracturing_orb.locks_mod`), and never a desecrated one (`fracturing_orb.not_desecrated`);
- a crafted mod (`ExplicitMod.crafted`, the mod of an essence): at most `crafted_limit` of them (`mod_limits.crafted_per_item`);
- a desecrated mod, unrevealed (`Item.unrevealed`, a slot of one side with no mod yet) or revealed (`ExplicitMod.desecrated`): at
  most `desecrated_limit` of both together (`mod_limits.desecrated_per_item`); a desecrated mod is not a crafted one
  (`mod_limits.desecrated_not_crafted`), so an item may hold one of each;
- Mark of the Abyssal Lord (Essence of the Abyss, mod group `EssenceAbyss`) never with a desecrated mod, revealed or not
  (`essence.abyss_mark_excludes_desecrated`);
- corrupted, sanctified (rare only: `omen.sanctification`), mirrored: marks the actions read (`item_mark.*`: each ends crafting);
  the model holds them, it forbids nothing by them.

Capacity comes from the claims (`affix_count.*`): magic 1 + 1, rare 3 + 3, rare jewel 2 + 2, normal none; a flask, charm or relic is
never rare. The socket-bound augments that raise a limit (+1 suffix, +1 crafted mod) are the item's `LimitRaise`, an input of its
limits; `limit_raise` reads it from the augments socketed in the item (`augment.raises_suffix`, `augment.raises_crafted`), and the
raise holds on magic and rare items (`augment.raise_on_magic`), never on a normal one. The augment sockets themselves, runes and soul
cores as enchantments are not modelled.

An explicit mod is of the base's domain (`item` for equipment, `misc` for jewels), or of domain `desecrated` (marked desecrated).
The marks are not tied to a domain the other way: an essence's crafted mod is a mod of the base's domain (the data names no essence
mod as such), and a reveal may offer a regular mod as well as an exclusive desecrated one (`desecration.reveal_draw`), so `crafted`
and `desecrated` may mark a mod of the base's domain. The mods of domain `crafted` in the data are PoE1 bench leftovers ("cannot
change prefixes", "can have multiple crafted mods"); PoE2 has no bench of chosen mods (`absent_methods.no_bench_of_chosen_mods`),
so they are refused. Its tier is not stored: `Item.tiers` reads it from the data (`tiers.py`), tier 1 the best.

Not enforced here, as they are rules of the actions: a mod's required level against the item level, whether a mod can roll on the
base's tags (an essence or a reveal may add one the pool never draws), a magic item needing a mod and a rare four, what corruption,
sanctification and mirroring forbid (`item_mark.*`), and the quality's maximum (`quality_limit`, for the actions that add quality:
an item may hold more, `quality.kept_when_maximum_drops`). The item level range 1..100 is the model's bound, not a claim. A normal
item holds no mod, so its pool is empty: an action that makes it magic reads the pool of the magic item it makes. `on_side`,
`groups` and `tiers` assume a validated item. Nothing of PoE1 that PoE2 lacks: no influence, Eldritch implicit, veiled mod,
imprint, memory strand or bench craft.

Checked here (#1861): a mod's rolled values (`ExplicitMod.values`, when given) against the ranges of its stats in the data, or, on
a sanctified item, against what sanctification makes of them (#1923, `values.py`: each mod not fractured scaled by one factor from
0.78 to 1.22, so a value may leave its range; `Item.sanctify` makes such an item); the
quality by the claims `quality.*`: none on a quiver or a belt (`quality.classes_without_quality`), and a catalyst type only on a
ring, an amulet or a jewel, one of the 13 types (`quality.catalyst_types`). Plain quality on a ring, amulet or jewel is not
refused (an Exceptional ring may drop with it).
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from crafting_system_poe2.data import GameData
from crafting_system_poe2.data.model import BaseItem
from crafting_system_poe2.rules import get_rule

from .errors import (
    CapacityError,
    CraftedLimitError,
    DesecratedLimitError,
    GroupConflictError,
    ItemLevelError,
    ModSlotError,
    RarityError,
    StateError,
    UnknownBaseError,
    UnknownModError,
    ValueRangeError,
)
from .tiers import tier_table
from .values import FACTORS, KEEPS_FRACTURED, SANCTIFY, sanctified_factors, sanctified_range, sanctified_value

MAX_PER_SIDE_BY_RARITY = get_rule("affix_count.max_per_side_by_rarity")
RARE_JEWEL = get_rule("affix_count.rare_jewel_max_per_side")
NEVER_RARE = get_rule("affix_count.classes_never_rare")
RELICS_NEVER_RARE = get_rule("affix_count.relics_never_rare")
CRAFTED_PER_ITEM = get_rule("mod_limits.crafted_per_item")
DESECRATED_PER_ITEM = get_rule("mod_limits.desecrated_per_item")
DESECRATED_NOT_CRAFTED = get_rule("mod_limits.desecrated_not_crafted")
NOT_DESECRATED = get_rule("fracturing_orb.not_desecrated")
ONE_FRACTURE = get_rule("fracturing_orb.locks_mod")
NO_BENCH = get_rule("absent_methods.no_bench_of_chosen_mods")
SANCTIFICATION = get_rule("omen.sanctification")
RAISES_SUFFIX = get_rule("augment.raises_suffix")
RAISES_CRAFTED = get_rule("augment.raises_crafted")
RAISE_ON = get_rule("augment.raise_on_magic")
RAISES = (RAISES_SUFFIX, RAISES_CRAFTED)
WARPING = get_rule("augment.warping_adds_tag")
WARPING_TAGS = frozenset(WARPING.value.values())
QUALITY_MAX = get_rule("quality.default_max")
QUALITY_RAISED = get_rule("quality.raised_maximum")
QUALITY_KEPT = get_rule("quality.kept_when_maximum_drops")
NO_QUALITY = get_rule("quality.classes_without_quality")
CATALYST_TYPES = get_rule("quality.catalyst_types")
ABYSS_MARK = get_rule("essence.abyss_mark_excludes_desecrated")
RAISED_RARITIES = frozenset(RAISE_ON.value["rarities"])

MIN_ITEM_LEVEL = 1
MAX_ITEM_LEVEL = 100
CRAFTED_DOMAIN = "crafted"
DESECRATED_DOMAIN = "desecrated"


class Rarity(StrEnum):
    """The rarity of an item; unique items are not modelled."""

    NORMAL = "normal"
    MAGIC = "magic"
    RARE = "rare"


class Side(StrEnum):
    """Prefix or suffix; the values equal the repoe `generation_type` of a mod."""

    PREFIX = "prefix"
    SUFFIX = "suffix"


@dataclass(frozen=True, slots=True)
class ExplicitMod:
    """One explicit mod on an item: its id, its marks and, when known, its rolled values. A mod is never both fractured and
    desecrated.

    `values` holds one rolled integer per stat of the mod, in the order of `Mod.stats`, each within that stat's range, or on a
    sanctified item within what sanctification makes of that range (checked by `Item.validate`, #1923); None (the default) is a mod
    whose values are not tracked, as every action of the planner makes it today.
    """

    mod_id: str
    fractured: bool = False
    crafted: bool = False
    desecrated: bool = False
    values: tuple[int, ...] | None = None

    def __post_init__(self) -> None:
        if self.values is not None:
            object.__setattr__(self, "values", tuple(self.values))
            if not all(isinstance(value, int) and not isinstance(value, bool) for value in self.values):
                raise StateError(f"mod {self.mod_id}: rolled values must be integers, got {self.values}")


@dataclass(frozen=True, slots=True)
class Quality:
    """The item's quality in percent and, for a catalyst's quality, its type (the tag it scales); None is plain quality."""

    percent: int = 0
    catalyst: str | None = None


@dataclass(frozen=True, slots=True)
class LimitRaise:
    """What the augments socketed in the item add to it: more prefixes, more suffixes, more crafted mods, and the spawn tags of its
    warping runes (`augment.warping_adds_tag`), which let mods roll that the base's tags refuse (`mod_weight.can_roll_by_item_tags`).
    Nothing by default."""

    prefix: int = 0
    suffix: int = 0
    crafted: int = 0
    tags: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if min(self.prefix, self.suffix, self.crafted) < 0:
            raise StateError(f"a limit raise cannot be negative: {self}")
        object.__setattr__(self, "tags", frozenset(self.tags))
        unknown = self.tags - WARPING_TAGS
        if unknown:
            raise StateError(f"tags {sorted(unknown)} are added by no warping rune ({WARPING.id}: {sorted(WARPING_TAGS)})")


@dataclass(frozen=True, slots=True)
class Capacity:
    """How many prefixes and how many suffixes an item can hold."""

    prefix: int
    suffix: int

    def of(self, side: Side) -> int:
        return self.prefix if side is Side.PREFIX else self.suffix


def limit_raise(data: GameData, augment_ids: Iterable[str]) -> LimitRaise:
    """What the augments `augment_ids`, socketed in one item, add to it, from the claims `augment.raises_suffix`,
    `augment.raises_crafted` (each names its augment and what it adds) and `augment.warping_adds_tag` (a warping rune's tag); an
    augment no claim names adds nothing. Whether the item's class takes the rune is not checked here (no action sockets one yet).

    `StateError` for an id that is not an augment of the data, and for an augment socketed more times than its limit in the data
    (both raising runes have limit 1).
    """
    ids = tuple(augment_ids)
    raised = {"prefix": 0, "suffix": 0, "crafted": 0}
    for augment_id, count in Counter(ids).items():
        augment = data.augments.get(augment_id)
        if augment is None:
            raise StateError(f"augment {augment_id} is not in the game data")
        if augment.limit is not None and count > int(augment.limit):
            raise StateError(f"augment {augment_id} is socketed {count} times; an item takes at most {augment.limit} of it")
        for rule in RAISES:
            if rule.value["augment"] == augment_id:
                for key in raised:
                    raised[key] += rule.value.get(key, 0) * count
    tags = frozenset(WARPING.value[augment_id] for augment_id in ids if augment_id in WARPING.value)
    return LimitRaise(**raised, tags=tags)


def item_tags(
    data: GameData, base_id: str, raised: LimitRaise = LimitRaise(), mods: Iterable[str] = ()  # noqa: B008
) -> frozenset[str]:
    """The tags a mod's spawn tags are read on (`mod_weight.can_roll_by_item_tags`): the base's tags, the tags its implicit mods
    add (`BaseItem.implicit_tags`), those of the warping runes in `raised`, and those the explicit mods `mods` (mod ids) add
    (`Mod.adds_tags`, `mod_weight.explicit_mods_add_tags`: a cold spell damage prefix adds `no_fire_spell_mods` and three more). An
    item holds its base's implicits (no action of the planner removes one), so the base's implicit tags are the item's;
    `Item.tags` passes the item's explicit mods."""
    base = base_of(data, base_id)
    return frozenset(base.tags).union(base.implicit_tags, raised.tags, added_tags(data, mods))


def added_tags(data: GameData, mods: Iterable[str]) -> frozenset[str]:
    """The tags the explicit mods `mods` (mod ids) add to the item's tags (`mod_weight.explicit_mods_add_tags`)."""
    return frozenset(tag for mod_id in mods for tag in data.mods[mod_id].adds_tags)


def base_of(data: GameData, base_id: str) -> BaseItem:
    """The base `base_id` of the data; `UnknownBaseError` when it is not there."""
    base = data.base_items.get(base_id)
    if base is None:
        raise UnknownBaseError(f"item on {base_id}: the base is not in the game data")
    return base


def holds_rarity(data: GameData, base_id: str, rarity: Rarity) -> bool:
    """Whether an item of `base_id` can be of `rarity`: flasks, charms and relics are never rare (`affix_count.classes_never_rare`,
    `affix_count.relics_never_rare`), read by the base's item class."""
    item_class = base_of(data, base_id).item_class
    never = set(NEVER_RARE.value["item_classes"]) | set(RELICS_NEVER_RARE.value["item_classes"])
    return rarity is not Rarity.RARE or item_class not in never


def capacity(data: GameData, base_id: str, rarity: Rarity, raised: LimitRaise = LimitRaise()) -> Capacity:  # noqa: B008
    """The prefixes and suffixes an item of `rarity` on `base_id` can hold, from the claims, plus the raise of its augments.

    Normal items hold none; magic and rare items hold the same number on each side, except rare items of the jewel item classes
    (`affix_count.rare_jewel_max_per_side`). The raise counts on the rarities `augment.raise_on_magic` names (magic and rare).
    """
    base = base_of(data, base_id)
    if rarity is Rarity.RARE and base.item_class in RARE_JEWEL.value["item_classes"]:
        per_side = RARE_JEWEL.value["rare"]
    else:
        per_side = MAX_PER_SIDE_BY_RARITY.value[rarity.value]
    if per_side == 0:
        return Capacity(0, 0)
    if rarity.value not in RAISED_RARITIES:
        return Capacity(per_side, per_side)
    return Capacity(per_side + raised.prefix, per_side + raised.suffix)


def crafted_limit(raised: LimitRaise = LimitRaise()) -> int:  # noqa: B008
    """How many crafted mods an item may hold (`mod_limits.crafted_per_item`), plus the raise of its augments."""
    return CRAFTED_PER_ITEM.value["max"] + raised.crafted


def desecrated_limit() -> int:
    """How many desecrated mods, revealed or not, an item may hold (`mod_limits.desecrated_per_item`)."""
    return DESECRATED_PER_ITEM.value["max"]


def quality_limit(data: GameData, item: "Item") -> int:
    """The most quality a currency may bring `item` to: the default maximum (`quality.default_max`), or its base's own
    (`quality.raised_maximum`, the Breach Rings), plus the maximum-quality stat of its explicit mods (Essence of the Breach's mod,
    its rolled value when known, else its range's top). The bonus quality of Exceptional bases and Infusers is not held by the item,
    so not counted. The item may hold more than this (`quality.kept_when_maximum_drops`): `Item.validate` does not check it.
    """
    maximum = QUALITY_RAISED.value["bases"].get(item.base_id, QUALITY_MAX.value["max"])
    for mod in item.mods:
        for index, stat in enumerate(data.mods[mod.mod_id].stats):
            if stat.id == QUALITY_RAISED.value["stat"]:
                maximum += mod.values[index] if mod.values is not None else max(stat.min, stat.max)
    return maximum


def _mod_id(mod: ExplicitMod) -> str:
    return mod.mod_id


@dataclass(frozen=True, slots=True)
class Item:
    """A concrete PoE2 item. Construction checks only what needs no game data; see the module docstring.

    `implicits` are mod ids of the base's implicits (the base's own, all of them, by default: `build`). `unrevealed` holds the side
    of each unrevealed desecrated slot. `raised` is what the item's socket-bound augments add to its limits. `unrevealed_floor` is
    the minimum modifier level the reveal of the unrevealed slot is cut by: the floor of the bone that made it (an Ancient bone's 40,
    `desecration.ancient_floor_on_reveal`, #2025), None for any other bone; set only while the item holds an unrevealed slot.
    """

    base_id: str
    item_level: int
    rarity: Rarity
    mods: tuple[ExplicitMod, ...] = ()
    implicits: tuple[str, ...] = ()
    quality: Quality = field(default_factory=Quality)
    unrevealed: tuple[Side, ...] = ()
    corrupted: bool = False
    sanctified: bool = False
    mirrored: bool = False
    raised: LimitRaise = field(default_factory=LimitRaise)
    unrevealed_floor: int | None = None

    def __post_init__(self) -> None:
        if type(self.rarity) is not Rarity:
            try:
                object.__setattr__(self, "rarity", Rarity(self.rarity))
            except ValueError:
                raise StateError(f"rarity {self.rarity!r} is not one of {', '.join(Rarity)}") from None
        mods = tuple(sorted(self.mods, key=_mod_id))
        object.__setattr__(self, "mods", mods)
        if self.unrevealed:
            object.__setattr__(self, "unrevealed", tuple(sorted(Side(side) for side in self.unrevealed)))
        elif type(self.unrevealed) is not tuple:
            object.__setattr__(self, "unrevealed", ())
        object.__setattr__(self, "implicits", tuple(self.implicits))
        if not MIN_ITEM_LEVEL <= self.item_level <= MAX_ITEM_LEVEL:
            raise ItemLevelError(f"item level {self.item_level} is outside {MIN_ITEM_LEVEL}..{MAX_ITEM_LEVEL}")
        repeated = next((mod.mod_id for mod, following in zip(mods, mods[1:]) if mod.mod_id == following.mod_id), None)
        if repeated is not None:  # the mods are sorted by id: a repeated one stands next to itself, the first the least (#2080)
            raise GroupConflictError(f"mod {repeated} is on the item twice")
        for mod in self.mods:
            if mod.fractured and mod.desecrated:
                raise StateError(f"mod {mod.mod_id} is both fractured and desecrated; a desecrated mod is never fractured ({NOT_DESECRATED.id})")
            if mod.crafted and mod.desecrated:
                raise StateError(f"mod {mod.mod_id} is both crafted and desecrated; a desecrated mod is not crafted ({DESECRATED_NOT_CRAFTED.id})")
        fractured = [mod.mod_id for mod in self.mods if mod.fractured]
        if len(fractured) > 1:
            raise StateError(f"{len(fractured)} fractured mods ({', '.join(fractured)}); an item has at most one ({ONE_FRACTURE.id})")
        if self.unrevealed_floor is not None and not self.unrevealed:
            raise StateError(f"a reveal floor of {self.unrevealed_floor} on an item with no unrevealed slot; the floor is the bone's, kept with its slot")
        if self.sanctified and self.rarity is not Rarity.RARE:
            raise StateError(f"a {self.rarity} item cannot be sanctified; only a rare is ({SANCTIFICATION.id})")
        if self.quality.percent < QUALITY_MAX.value["min"]:
            raise StateError(f"quality {self.quality.percent}% is negative ({QUALITY_MAX.id})")

    def with_mods(self, mods: tuple[ExplicitMod, ...]) -> Self:
        """The item with `mods` in place of its explicit mods: `dataclasses.replace(item, mods=mods)` without its keyword round (#2080)."""
        return type(self)(
            self.base_id, self.item_level, self.rarity, mods, self.implicits, self.quality, self.unrevealed, self.corrupted,
            self.sanctified, self.mirrored, self.raised, self.unrevealed_floor,
        )  # fmt: skip

    @classmethod
    def build(cls, data: GameData, base_id: str, item_level: int, rarity: Rarity, mods: Iterable[ExplicitMod] = (), *,
              implicits: Iterable[str] | None = None, **states) -> Self:  # noqa: ANN003
        """An item that passed `validate`; `implicits` default to every implicit of the base. `states` are the other fields."""
        if implicits is None:
            implicits = base_of(data, base_id).implicits
        item = cls(base_id, item_level, rarity, tuple(mods), tuple(implicits), **states)
        item.validate(data)
        return item

    def capacity(self, data: GameData) -> Capacity:
        return capacity(data, self.base_id, self.rarity, self.raised)

    def on_side(self, data: GameData, side: Side) -> int:
        """How many slots of `side` are taken: its explicit mods and its unrevealed desecrated slots."""
        mods = sum(1 for mod in self.mods if data.mods[mod.mod_id].generation_type == side.value)
        return mods + self.unrevealed.count(side)

    def free(self, data: GameData, side: Side) -> int:
        """How many more mods `side` can take."""
        return self.capacity(data).of(side) - self.on_side(data, side)

    def groups(self, data: GameData) -> frozenset[str]:
        """The mod groups of the item's explicit mods: a mod of any of them cannot be added."""
        return frozenset(group for mod in self.mods for group in data.mods[mod.mod_id].groups)

    def added_tags(self, data: GameData) -> frozenset[str]:
        """The tags the item's explicit mods add (`mod_weight.explicit_mods_add_tags`), crafted, fractured and desecrated ones
        included: a mod whose spawn tags one of them refuses cannot be added."""
        return added_tags(data, (mod.mod_id for mod in self.mods))

    def tags(self, data: GameData) -> frozenset[str]:
        """The tags a mod's spawn tags are read on for this item (`item_tags`): its base's, its implicits', its warping runes' and
        those its explicit mods add."""
        return item_tags(data, self.base_id, self.raised, (mod.mod_id for mod in self.mods))

    def tiers(self, data: GameData) -> Mapping[str, int | None]:
        """The tier of each explicit mod on the base, from the data (`tiers.py`); None for a mod the item's tags refuse (an essence's
        or a reveal's mod the pool does not draw), which has no tier ladder there."""
        table = tier_table(data, self.base_id, self.raised.tags)
        return MappingProxyType({mod.mod_id: table.get(mod.mod_id) for mod in self.mods})

    def validate(self, data: GameData) -> None:
        """Check the item against the game data; raise the `ItemError` that says what is wrong."""
        base = base_of(data, self.base_id)
        if not holds_rarity(data, self.base_id, self.rarity):
            raise RarityError(f"an item of class {base.item_class} ({self.base_id}) is never {self.rarity}")
        unknown = [implicit for implicit in self.implicits if implicit not in base.implicits]
        if unknown:
            raise StateError(f"implicit {unknown[0]} is not an implicit of base {self.base_id}")
        for mod in self.mods:
            self._check_slot(data, base.domain, mod)
            self._check_values(data, mod)
        self._check_quality(base)
        cap = self.capacity(data)
        for side in Side:
            taken = self.on_side(data, side)
            if taken > cap.of(side):
                raise CapacityError(
                    f"{taken} {side.value}es on a {self.rarity} {base.item_class} that holds {cap.of(side)} "
                    f"(raise {self.raised.prefix if side is Side.PREFIX else self.raised.suffix})"
                )
        owner: dict[str, str] = {}
        for mod in self.mods:
            for group in data.mods[mod.mod_id].groups:
                if group in owner:
                    raise GroupConflictError(f"mods {owner[group]} and {mod.mod_id} share the mod group {group}; they exclude each other")
                owner[group] = mod.mod_id
        crafted = [mod.mod_id for mod in self.mods if mod.crafted]
        if len(crafted) > crafted_limit(self.raised):
            raise CraftedLimitError(
                f"{len(crafted)} crafted mods ({', '.join(crafted)}); the item holds {crafted_limit(self.raised)} "
                f"({CRAFTED_PER_ITEM.id}, raise {self.raised.crafted})"
            )
        desecrated = len([mod for mod in self.mods if mod.desecrated]) + len(self.unrevealed)
        if desecrated and ABYSS_MARK.value["group"] in owner:
            raise StateError(
                f"{owner[ABYSS_MARK.value['group']]} (Mark of the Abyssal Lord) and a desecrated mod are never on one item ({ABYSS_MARK.id})"
            )
        if desecrated > desecrated_limit():
            raise DesecratedLimitError(
                f"{desecrated} desecrated mods (revealed or not); the item holds {desecrated_limit()} ({DESECRATED_PER_ITEM.id})"
            )

    def _check_slot(self, data: GameData, base_domain: str, mod: ExplicitMod) -> None:
        found = data.mods.get(mod.mod_id)
        if found is None:
            raise UnknownModError(f"mod {mod.mod_id} is not in the game data")
        if found.generation_type not in (Side.PREFIX.value, Side.SUFFIX.value):
            raise ModSlotError(f"mod {mod.mod_id} is a {found.generation_type}, not a prefix or a suffix")
        if found.domain == CRAFTED_DOMAIN:
            raise ModSlotError(f"mod {mod.mod_id} is of domain {CRAFTED_DOMAIN}, a bench craft PoE2 does not have ({NO_BENCH.id})")
        if found.domain == DESECRATED_DOMAIN and not mod.desecrated:
            raise ModSlotError(f"mod {mod.mod_id} is of domain {DESECRATED_DOMAIN} and must be marked desecrated")
        if found.domain not in (base_domain, DESECRATED_DOMAIN):
            raise ModSlotError(f"mod {mod.mod_id} is of domain {found.domain}; a base of domain {base_domain} does not take it")

    def _check_values(self, data: GameData, mod: ExplicitMod) -> None:
        """The rolled values against the stats of the mod: within each range, or, on a sanctified item and a mod not fractured
        (`divine_orb.sanctify_keeps_fractured`), what one sanctification factor makes of some roll of each stat (`values.py`)."""
        if mod.values is None:
            return
        found = data.mods[mod.mod_id]
        if len(mod.values) != len(found.stats):
            raise ValueRangeError(f"mod {mod.mod_id} has {len(found.stats)} stat(s), and {len(mod.values)} rolled value(s) were given")
        scaled = self.sanctified and not mod.fractured
        for stat, value in zip(found.stats, mod.values, strict=True):
            low, high = sorted((stat.min, stat.max))
            if scaled:
                least, most = sanctified_range(low, high)
                if not least <= value <= most:
                    raise ValueRangeError(
                        f"mod {mod.mod_id}: {stat.id} holds {value}, outside {least}..{most}, "
                        f"what sanctifying its range {low}..{high} makes ({SANCTIFY.id})"
                    )
            elif not low <= value <= high:
                kept = f"; a fractured mod keeps its values when sanctified ({KEEPS_FRACTURED.id})" if self.sanctified else ""
                raise ValueRangeError(f"mod {mod.mod_id}: {stat.id} rolled {value}, outside its range {low}..{high}{kept}")
        if scaled and not sanctified_factors(found, mod.values):
            raise ValueRangeError(
                f"mod {mod.mod_id}: no one sanctification factor from {FACTORS[0]}% to {FACTORS[-1]}% makes {mod.values} "
                f"of its rolls; a mod's values share one factor (divine_orb.sanctify_factor_per_mod)"
            )

    def sanctify(self, data: GameData, factors: Mapping[str, int]) -> Self:
        """The item a Divine Orb with an Omen of Sanctification makes of this one, given the factor drawn for each mod, in percent
        (78 is x0.78, `divine_orb.sanctify_factor_per_mod`): each value of a mod not fractured is multiplied by its mod's factor and
        rounded (`values.sanctified_value`), and the item is marked sanctified. A fractured mod keeps its values
        (`divine_orb.sanctify_keeps_fractured`); a mod whose values are not tracked stays untracked.

        `factors` names every mod with tracked values that is not fractured, and no other. An item sanctified already is refused (its
        values would be scaled twice); whether the orb may be used on the item otherwise (a rare, not corrupted or mirrored) is the
        action's rule; the item must be valid before (`validate`), and the
        result is validated: a sanctified item must be rare (`omen.sanctification`).
        """
        self.validate(data)
        if self.sanctified:
            raise StateError(f"the item is sanctified already; sanctifying it again would scale its values twice ({SANCTIFY.id})")
        scaled = {mod.mod_id for mod in self.mods if mod.values is not None and not mod.fractured}
        if set(factors) != scaled:
            raise StateError(
                "sanctify needs a factor for each mod with tracked values that is not fractured "
                f"({', '.join(sorted(scaled)) or 'none'}), got {', '.join(sorted(factors)) or 'none'}"
            )
        wrong = sorted(f"{mod_id}: {factor}" for mod_id, factor in factors.items() if factor not in FACTORS)
        if wrong:
            raise StateError(
                f"a sanctification factor is a whole percent from {FACTORS[0]} to {FACTORS[-1]} ({SANCTIFY.id}), got {wrong[0]}"
            )
        mods = tuple(
            replace(mod, values=tuple(sanctified_value(value, factors[mod.mod_id]) for value in mod.values))
            if mod.mod_id in scaled
            else mod
            for mod in self.mods
        )
        item = replace(self, mods=mods, sanctified=True)
        item.validate(data)
        return item

    def _check_quality(self, base: BaseItem) -> None:
        quality = self.quality
        if quality.percent > 0 and base.item_class in NO_QUALITY.value["item_classes"]:
            raise StateError(f"an item of class {base.item_class} takes no quality, this one has {quality.percent}% ({NO_QUALITY.id})")
        if quality.catalyst is not None:
            if base.item_class not in CATALYST_TYPES.value["item_classes"]:
                raise StateError(
                    f"an item of class {base.item_class} takes no catalyst quality type, this one has {quality.catalyst!r} "
                    f"({CATALYST_TYPES.id})"
                )
            if quality.catalyst not in CATALYST_TYPES.value["types"]:
                raise StateError(
                    f"{quality.catalyst!r} is not a catalyst quality type; the types are {', '.join(CATALYST_TYPES.value['types'])} "
                    f"({CATALYST_TYPES.id})"
                )

