"""The concrete item (ADR-0018): a base, an item level, a rarity, a set of explicit mods and, when given,
implicits, a quality, an unveil offer, an enchantment (ADR-0027, ADR-0050), a Memory Strands count (ADR-0040), sockets (ADR-0046) and the
imprints it holds (ADR-0034, ADR-0060).

An `Item` is a value: frozen, hashable, and equal to any other item with the same fields, whatever
order its mods were given in (mods are stored sorted by id). Building one checks the rules that
need no game data; `Item.validate` checks the rest against a `GameData`, and `Item.build`,
`changed`, `add_mod` and `remove_mod` always return an item that passed it. An item carries every implicit of its base
(ticket #484, #449): `Item.build` without `implicits` gives it each at the low end of its range, and the only way for it to
lack one is a replacer that puts another implicit in its place (a Vaal outcome, an Ember, Bloodstained), which lists the new one.
An item built without quality offer, enchantment, strands or sockets behaves as it did before ADR-0040 and ADR-0046. The strand count is a whole number
from 0 to 100, 0 by default; it is part of the item's equality and hash. The quality is of two kinds (ADR-0049): the catalyst
`Quality` of a ring, amulet or belt and the `PlainQuality` of a weapon or armour; `validate` refuses either on the other's base.
The sockets are `Sockets` (a colour per socket and the link groups) or None, on a base of one of the 20 socket classes and at most
its class maximum (`sockets.py`). The imprints are a tuple of items, each the item as it was when it was imprinted (no imprint of its own), in the order they were
made; a restore returns the item to one of them. An item that is fractured or corrupted can use none (the actions refuse it, the
compressed state forgets them). A veiled placeholder is an explicit mod of domain `veiled`
whose seed changes nothing, so `build` and `changed` make the seed canonical (`Item.canonical`).
Words follow ADR-0021: a "family" is the exclusion set of a mod.

Not enforced here, because they are rules of `actions` or open questions: a mod's required level
against the item level, whether a mod can spawn on the base's tags, the limit of one crafted mod
(and the metamod that lifts it), a magic item needing at least one mod and a rare at least four,
the limit of two influences, fractured mods only on rares, and what corruption forbids. An explicit mod has no tier:
`tiers.py` derives the tier of a mod on a base from the data (OR-3), and a mod with no natural tier has none.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Self

from crafting_system.data import BaseItem, GameData, Mod, conflicts
from crafting_system.rules import get_rule

from .errors import (
    CapacityError,
    EnchantmentError,
    FamilyConflictError,
    ImplicitError,
    ImprintError,
    ItemError,
    MemoryStrandsError,
    ModSlotError,
    QualityError,
    SocketError,
    UnknownBaseError,
    UnknownModError,
    ValueRangeError,
    VeilOfferError,
)
from .enchantments import enchant_class, enchant_info, is_removed_enchant
from .implicits import (
    BASE_GRADE,
    MAX_ELDRITCH_GRADE,
    EldritchSide,
    ImplicitMod,
    base_implicits,
    eldritch_grade,
    eldritch_side,
    fits_corrupted_implicit,
    is_corrupted_implicit,
)
from .quality import CATALYST_ITEM_CLASSES, PLAIN_QUALITY_ITEM_CLASSES, PlainQuality, Quality
from .sockets import SOCKET_ITEM_CLASSES, Sockets, class_maximum
from .spawn import spawn_weight
from .strands import MAX_MEMORY_STRANDS


class Rarity(StrEnum):
    """The rarity of an item; unique items are not modelled."""

    NORMAL = "normal"
    MAGIC = "magic"
    RARE = "rare"


class Side(StrEnum):
    """Prefix or suffix; the values equal the repoe `generation_type` of a mod."""

    PREFIX = "prefix"
    SUFFIX = "suffix"


class Influence(StrEnum):
    """An item influence. Eldritch implicits are not influences."""

    SHAPER = "shaper"
    ELDER = "elder"
    CRUSADER = "crusader"
    HUNTER = "hunter"
    REDEEMER = "redeemer"
    WARLORD = "warlord"


class Metamod(StrEnum):
    """A crafted metamod, valued by the repoe family id of its mod."""

    PREFIXES_CANNOT_CHANGE = "ItemGenerationCannotChangePrefixes"
    SUFFIXES_CANNOT_CHANGE = "ItemGenerationCannotChangeSuffixes"
    NO_ATTACK_MODS = "ItemGenerationCannotRollAttackAffixes"
    NO_CASTER_MODS = "ItemGenerationCannotRollCasterAffixes"
    MULTIPLE_CRAFTED_MODS = "ItemGenerationCanHaveMultipleCraftedMods"


@dataclass(frozen=True, slots=True)
class ExplicitMod:
    """One explicit mod on an item.

    There is no tier here (ticket #484): the tier of a mod is a fact of the game data on a base and an item level
    (`tier_table`), never of the item. `values` holds one rolled integer per stat of
    the mod, in the order of `Mod.stats`. A mod can be both fractured and crafted: a Fracturing Orb
    may pick a crafted mod, a metamod included (D6 of issue #28), and it then stays like any fractured mod.
    """

    mod_id: str
    values: tuple[int, ...]
    fractured: bool = False
    crafted: bool = False


@dataclass(frozen=True, slots=True)
class Capacity:
    """How many prefixes and how many suffixes an item can hold."""

    prefix: int
    suffix: int

    def of(self, side: Side) -> int:
        """The capacity of one side."""
        return self.prefix if side is Side.PREFIX else self.suffix


def capacity(data: GameData, base_id: str, rarity: Rarity) -> Capacity:
    """The capacity of an item of `rarity` on `base_id`, from the rules registry.

    Normal items hold none; magic and rare items hold the same number on each side, except that
    rare items of the jewel item classes hold fewer.
    """
    base = data.base_items.get(base_id)
    if base is None:
        raise UnknownBaseError(f"item on {base_id}: the base is not in the game data")
    if rarity is Rarity.NORMAL:
        per_side = NORMAL_NO_MODS.value["normal"]
    elif rarity is Rarity.RARE and base.item_class in RARE_JEWEL.value["item_classes"]:
        per_side = RARE_JEWEL.value["rare"]
    else:
        per_side = MAX_PER_SIDE_BY_RARITY.value[rarity.value]
    return Capacity(per_side, per_side)


def holds_rarity(data: GameData, base_id: str, rarity: Rarity) -> bool:
    """Whether an item of `base_id` can be of `rarity` in the game: a flask or a tincture is never rare (`affix_count.classes_never_rare`).

    The rule reads the base's item class in the game data, never a list of bases (#1728). Every other modelled class holds each rarity.
    """
    base = data.base_items.get(base_id)
    if base is None:
        raise UnknownBaseError(f"item on {base_id}: the base is not in the game data")
    return rarity is not Rarity.RARE or base.item_class not in NEVER_RARE.value["item_classes"]


MIN_ITEM_LEVEL = 1
MAX_ITEM_LEVEL = 100
MAX_PER_SIDE_BY_RARITY = get_rule("affix_count.max_per_side_by_rarity")
NORMAL_NO_MODS = get_rule("affix_count.normal_has_no_explicit_mods")
RARE_JEWEL = get_rule("affix_count.rare_jewel_max_per_side")
NEVER_RARE = get_rule("affix_count.classes_never_rare")
EXPLICIT_EXTRA_DOMAINS = frozenset({"crafted", "delve", "veiled", "unveiled"})
CRAFTED_DOMAIN = "crafted"
SIDE_VALUES = frozenset(side.value for side in Side)
VEILED_DOMAIN = "veiled"
UNVEILED_DOMAIN = "unveiled"
VEILED_SEED_STAT = "veiled_mod_seed"
MAX_VEIL_OFFER = 3


def veiled_placeholder(data: GameData, mod_id: str) -> ExplicitMod:
    """The veiled placeholder `mod_id` as an explicit mod: every stat at its minimum, which makes the seed canonical."""
    mod = data.mods.get(mod_id)
    if mod is None:
        raise UnknownModError(f"mod {mod_id} is not in the game data")
    if mod.domain != VEILED_DOMAIN:
        raise ModSlotError(f"mod {mod_id} is of domain {mod.domain}, not {VEILED_DOMAIN}")
    return ExplicitMod(mod_id, tuple(min(stat.min, stat.max) for stat in mod.stats))


class _Validated:
    """The slot `_valid_in` of an item: the game data `validate` passed it against (ticket #935). Unset until then.

    It is not a field of the item: no equality, hash, repr, `replace`, copy or pickle holds it, so only the very item that was validated
    has it. `Item.changed` reads it to skip the checks a derived item cannot fail.
    """

    __slots__ = ("_valid_in",)


@dataclass(frozen=True, slots=True)
class Item(_Validated):
    """A concrete item. Construction checks only what needs no game data; see the module docstring."""

    base_id: str
    item_level: int
    rarity: Rarity
    mods: tuple[ExplicitMod, ...] = ()
    influences: frozenset[Influence] = frozenset()
    corrupted: bool = False
    implicits: tuple[ImplicitMod, ...] = ()
    quality: Quality | PlainQuality | None = None
    veil_offer: tuple[str, ...] = ()
    enchantment: str | None = None
    memory_strands: int = 0
    sockets: Sockets | None = None
    imprints: tuple["Item", ...] = ()
    # A listing that is bought but whose mods are not rolled yet (ticket #640): a normal item with no mod that stands for the item the market
    # sells, or a rare item holding only its fractured mods (#656, OR-43: the market's fractured item, its other mods not drawn yet). Only the
    # draw that opens it (`actions.listing`) works on it; the draw gives a new item that is not unopened.
    unopened: bool = False

    def _is_listing(self) -> bool:
        """Whether the item can stand for an unopened listing: a Normal item with no mod, or a Rare one whose every mod is fractured (#656)."""
        if self.corrupted or self.imprints or self.veil_offer:
            return False
        if self.rarity is Rarity.NORMAL:
            return not self.mods
        return self.rarity is Rarity.RARE and bool(self.mods) and all(mod.fractured for mod in self.mods)

    def __post_init__(self) -> None:
        if type(self.unopened) is not bool:
            raise self._error(f"unopened {self.unopened!r} is not True or False")
        if self.unopened and not self._is_listing():
            raise self._error(
                "an unopened listing is a normal item with no mod, or a rare one holding fractured mods only, not corrupted, with no imprint and no offer"
            )
        if type(self.item_level) is not int:
            raise self._error(f"item level {self.item_level!r} is not an integer")
        if not MIN_ITEM_LEVEL <= self.item_level <= MAX_ITEM_LEVEL:
            raise self._error(
                f"item level {self.item_level} is outside {MIN_ITEM_LEVEL} to {MAX_ITEM_LEVEL}"
            )
        if not isinstance(self.rarity, Rarity):
            raise self._error(f"rarity {self.rarity!r} is not a Rarity")
        if not isinstance(self.influences, frozenset) or not all(
            isinstance(entry, Influence) for entry in self.influences
        ):
            raise self._error("influences must be a frozenset of Influence")
        if not all(isinstance(mod, ExplicitMod) and type(mod.mod_id) is str for mod in self.mods):
            raise self._error("mods must all be ExplicitMod with a string mod id")
        ordered = tuple(sorted(self.mods, key=lambda mod: mod.mod_id))
        for mod in ordered:
            if not isinstance(mod.values, tuple):
                raise self._error(f"mod {mod.mod_id} needs a tuple of values")
            if any(type(value) is not int for value in mod.values):
                raise self._error(f"mod {mod.mod_id} has a rolled value that is not an integer")
        for first, second in zip(ordered, ordered[1:]):
            if first.mod_id == second.mod_id:
                raise self._error(f"mod {first.mod_id} is on the item twice")
        object.__setattr__(self, "mods", ordered)
        object.__setattr__(self, "implicits", self._checked_implicits())
        object.__setattr__(self, "quality", self._checked_quality())
        object.__setattr__(self, "veil_offer", self._checked_veil_offer())
        if self.enchantment is not None and (type(self.enchantment) is not str or not self.enchantment):
            raise self._error(f"enchantment {self.enchantment!r} is not a mod id or None", EnchantmentError)
        if type(self.memory_strands) is not int or not 0 <= self.memory_strands <= MAX_MEMORY_STRANDS:
            raise self._error(
                f"memory strands {self.memory_strands!r} is not a whole number from 0 to {MAX_MEMORY_STRANDS}",
                MemoryStrandsError,
            )
        if self.sockets is not None and not isinstance(self.sockets, Sockets):
            raise self._error(f"sockets {self.sockets!r} is not a Sockets or None", SocketError)
        self._check_imprints()

    def _check_imprints(self) -> None:
        kind = ImprintError
        if not isinstance(self.imprints, tuple) or not all(isinstance(entry, Item) for entry in self.imprints):
            raise self._error("imprints must be a tuple of Item", kind)
        for entry in self.imprints:
            if entry.imprints:
                raise self._error("an imprint is the item as it was and holds no imprint of its own", kind)

    def _checked_implicits(self) -> tuple[ImplicitMod, ...]:
        kind = ImplicitError
        if not isinstance(self.implicits, tuple) or not all(
            isinstance(entry, ImplicitMod) for entry in self.implicits
        ):
            raise self._error("implicits must be a tuple of ImplicitMod", kind)
        for entry in self.implicits:  # every entry is checked before the sort, which needs comparable ids
            if type(entry.mod_id) is not str or type(entry.grade) is not int or not isinstance(entry.values, tuple):
                raise self._error(
                    f"implicit {entry.mod_id} needs a string id, an integer grade and a tuple of values", kind
                )
            if any(type(value) is not int for value in entry.values):
                raise self._error(f"implicit {entry.mod_id} has a rolled value that is not an integer", kind)
            if not BASE_GRADE <= entry.grade <= MAX_ELDRITCH_GRADE:
                raise self._error(
                    f"implicit {entry.mod_id} has grade {entry.grade}, outside {BASE_GRADE} to {MAX_ELDRITCH_GRADE}",
                    kind,
                )
        ordered = tuple(sorted(self.implicits, key=lambda entry: entry.mod_id))
        for first, second in zip(ordered, ordered[1:]):
            if first.mod_id == second.mod_id:
                raise self._error(f"implicit {first.mod_id} is on the item twice", kind)
        return ordered

    def _checked_quality(self) -> Quality | PlainQuality | None:
        if self.quality is not None and not isinstance(self.quality, (Quality, PlainQuality)):
            raise self._error(f"quality {self.quality!r} is not a Quality or None", QualityError)
        if self.quality is not None and self.quality.percent == 0:
            return None  # one representation of "no quality"
        return self.quality

    def _checked_veil_offer(self) -> tuple[str, ...]:
        kind = VeilOfferError
        if not isinstance(self.veil_offer, tuple) or not all(type(entry) is str for entry in self.veil_offer):
            raise self._error("veil_offer must be a tuple of mod ids", kind)
        if len(self.veil_offer) > MAX_VEIL_OFFER:
            raise self._error(f"veil offer holds {len(self.veil_offer)} mods, at most {MAX_VEIL_OFFER}", kind)
        ordered = tuple(sorted(self.veil_offer))
        for first, second in zip(ordered, ordered[1:]):
            if first == second:
                raise self._error(f"mod {first} is offered twice", kind)
        return ordered

    def _error(self, reason: str, kind: type[ItemError] = ItemError) -> ItemError:
        return kind(f"item on {self.base_id}: {reason}")

    @property
    def fractured_mods(self) -> tuple[ExplicitMod, ...]:
        """The fractured explicit mods."""
        return tuple(mod for mod in self.mods if mod.fractured)

    @property
    def crafted_mods(self) -> tuple[ExplicitMod, ...]:
        """The explicit mods added from the crafting bench."""
        return tuple(mod for mod in self.mods if mod.crafted)

    @classmethod
    def build(cls, data: GameData, **fields) -> Self:
        """Construct an item from `fields` and validate it against `data`.

        With no `implicits` among the fields the item carries every implicit of its base at the low end of its range
        (`base_implicits`); `implicits=` says what it holds, so an item whose base implicit was replaced lists the replacer.
        """
        if "implicits" not in fields and fields.get("base_id") in data.base_items:
            fields["implicits"] = base_implicits(data, data.base_items[fields["base_id"]])
        built = cls(**fields).canonical(data)
        built.validate(data)
        return built

    def canonical(self, data: GameData) -> Self:
        """The item with the seed of every veiled placeholder set to the minimum of its stat. The seed
        changes nothing in the game, so one value stands for all; mods not in the game data, or with the
        wrong number of values, are left for `validate` to report."""
        mods = tuple(self._canonical_mod(data, entry) for entry in self.mods)
        return self if mods == self.mods else replace(self, mods=mods)

    @staticmethod
    def _canonical_mod(data: GameData, entry: ExplicitMod) -> ExplicitMod:
        mod = data.mods.get(entry.mod_id)
        if mod is None or mod.domain != VEILED_DOMAIN or len(entry.values) != len(mod.stats):
            return entry
        values = tuple(
            min(stat.min, stat.max) if stat.id == VEILED_SEED_STAT else value
            for value, stat in zip(entry.values, mod.stats, strict=True)
        )
        return replace(entry, values=values)

    def validate(self, data: GameData) -> None:
        """Raise an `ItemError` subclass for the first problem found, checking in this order: unknown
        base, unknown mod, wrong slot or domain, wrong values, capacity, family conflict, implicits, quality, sockets, veil
        offer, enchantment.

        An item that passed them against this very `data` passes them again (the item is frozen and the checks read the item and the data
        alone), so it is not checked twice: an action validates the item it is given, and the bound's build gives one item to every offer of a
        member (#1170: R05 at N = 10,000 asked a million times for 41,141 items)."""
        if getattr(self, "_valid_in", None) is data:
            return
        base = data.base_items.get(self.base_id)
        if base is None:
            raise self._error("the base is not in the game data", UnknownBaseError)
        for entry in self.mods:
            if entry.mod_id not in data.mods:
                raise self._error(f"mod {entry.mod_id} is not in the game data", UnknownModError)
        for entry in self.mods:
            self._check_slot(entry, data.mods[entry.mod_id], base.domain)
        for entry in self.mods:
            self._check_values(entry.mod_id, entry.values, data.mods[entry.mod_id])
            self._check_seed(entry, data.mods[entry.mod_id])
        self._check_capacity(data)
        self._check_families(data)
        self._check_implicits(data, base)
        self._check_quality(base)
        self._check_sockets(base)
        self._check_veil_offer(data)
        self._check_enchantment(data, base)
        for entry in self.imprints:
            entry.validate(data)
        object.__setattr__(self, "_valid_in", data)

    def _check_slot(self, entry: ExplicitMod, mod: Mod, base_domain: str) -> None:
        if mod.generation_type not in SIDE_VALUES:
            raise self._error(
                f"mod {entry.mod_id} is of generation type {mod.generation_type}, not prefix or suffix",
                ModSlotError,
            )
        if mod.domain not in {base_domain} | EXPLICIT_EXTRA_DOMAINS:
            raise self._error(
                f"mod {entry.mod_id} is of domain {mod.domain}, which does not fit a base of domain {base_domain}",
                ModSlotError,
            )
        if entry.crafted != (mod.domain == CRAFTED_DOMAIN):
            reason = (
                "is flagged crafted but is of domain " + mod.domain
                if entry.crafted
                else "is of the crafted domain but is not flagged crafted"
            )
            raise self._error(f"mod {entry.mod_id} {reason}", ModSlotError)

    def _check_values(self, mod_id: str, values: tuple[int, ...], mod: Mod) -> None:
        if len(values) != len(mod.stats):
            raise self._error(
                f"mod {mod_id} has {len(values)} rolled value(s) but the mod has {len(mod.stats)} stat(s)",
                ValueRangeError,
            )
        for value, stat in zip(values, mod.stats, strict=True):
            low, high = min(stat.min, stat.max), max(stat.min, stat.max)
            if not low <= value <= high:
                raise self._error(
                    f"mod {mod_id} has value {value} for {stat.id}, outside {low} to {high}",
                    ValueRangeError,
                )

    def _check_seed(self, entry: ExplicitMod, mod: Mod) -> None:
        if mod.domain != VEILED_DOMAIN:
            return
        for value, stat in zip(entry.values, mod.stats, strict=True):
            canonical = min(stat.min, stat.max)
            if stat.id == VEILED_SEED_STAT and value != canonical:
                raise self._error(
                    f"mod {entry.mod_id} has veiled seed {value}, not the canonical {canonical};"
                    " build the item with Item.build, which sets it",
                    ValueRangeError,
                )

    def _check_implicits(self, data: GameData, base: BaseItem) -> None:
        for entry in self.implicits:
            if entry.mod_id not in data.mods:
                raise self._error(f"implicit {entry.mod_id} is not in the game data", UnknownModError)
        held: dict[EldritchSide, str] = {}
        for entry in self.implicits:
            mod = data.mods[entry.mod_id]
            side = eldritch_side(mod)
            if entry.mod_id in base.implicits:
                if entry.grade != BASE_GRADE:
                    raise self._error(
                        f"implicit {entry.mod_id} is an implicit of the base, so its grade is {BASE_GRADE},"
                        f" not {entry.grade}",
                        ImplicitError,
                    )
            elif side is not None:
                grade = eldritch_grade(mod)
                if entry.grade != grade:
                    raise self._error(
                        f"implicit {entry.mod_id} is an Eldritch implicit of grade {grade}, not {entry.grade}",
                        ImplicitError,
                    )
                if side in held:
                    raise self._error(
                        f"implicits {held[side]} and {entry.mod_id} are both of the {side.value} side,"
                        " an item holds one Eldritch implicit per side",
                        ImplicitError,
                    )
                held[side] = entry.mod_id
            elif is_corrupted_implicit(mod):
                self._check_corrupted_implicit(entry, mod, base)
            else:
                raise self._error(
                    f"implicit {entry.mod_id} is neither an implicit of the base nor an Eldritch implicit"
                    " nor a corrupted implicit",
                    ImplicitError,
                )
            self._check_values(entry.mod_id, entry.values, mod)
        own = [entry.mod_id for entry in self.implicits if entry.mod_id in base.implicits]
        if held and own:
            raise self._error(
                f"implicit {own[0]} is an implicit of the base and {next(iter(held.values()))} an Eldritch implicit: an Ember or an Ichor"
                " replaces every implicit but the other side's Eldritch one, so no item holds both (ticket #528)",
                ImplicitError,
            )

    def _check_corrupted_implicit(self, entry: ImplicitMod, mod: Mod, base: BaseItem) -> None:
        """A corrupted implicit sits only on a corrupted item, at grade 0, and only a mod the base's corrupted pool holds (ADR-0036)."""
        if not self.corrupted:
            raise self._error(
                f"implicit {entry.mod_id} is a corrupted implicit, which only a corrupted item holds; the item is not corrupted",
                ImplicitError,
            )
        if entry.grade != BASE_GRADE:
            raise self._error(
                f"implicit {entry.mod_id} is a corrupted implicit, so its grade is {BASE_GRADE}, not {entry.grade}", ImplicitError
            )
        if not fits_corrupted_implicit(mod, base):
            raise self._error(
                f"implicit {entry.mod_id} is a corrupted implicit, but not one a {base.item_class} can get", ImplicitError
            )

    def _check_quality(self, base: BaseItem) -> None:
        if self.quality is None:
            return
        if isinstance(self.quality, PlainQuality):
            if base.item_class not in PLAIN_QUALITY_ITEM_CLASSES:
                raise self._error(
                    f"plain quality {self.quality.percent}% needs a weapon or armour base, one of item class"
                    f" {', '.join(sorted(PLAIN_QUALITY_ITEM_CLASSES))}, this one is {base.item_class}",
                    QualityError,
                )
        elif base.item_class not in CATALYST_ITEM_CLASSES:
            raise self._error(
                f"quality {self.quality.type.value} {self.quality.percent}% needs a base of item class"
                f" {', '.join(sorted(CATALYST_ITEM_CLASSES))}, this one is {base.item_class}",
                QualityError,
            )

    def _check_sockets(self, base: BaseItem) -> None:
        if self.sockets is None:
            return
        most = class_maximum(base)
        if most is None:
            raise self._error(
                f"sockets need a weapon or armour base, one of item class {', '.join(sorted(SOCKET_ITEM_CLASSES))},"
                f" this one is {base.item_class}",
                SocketError,
            )
        if self.sockets.count > most:
            raise self._error(
                f"it has {self.sockets.count} sockets, but {base.name} ({base.item_class}) holds at most {most}", SocketError
            )

    def _check_veil_offer(self, data: GameData) -> None:
        if not self.veil_offer:
            return
        kind = VeilOfferError
        placeholders = [entry for entry in self.mods if data.mods[entry.mod_id].domain == VEILED_DOMAIN]
        if len(placeholders) != 1:
            raise self._error(
                f"a veil offer needs exactly one veiled placeholder on the item, it has {len(placeholders)}", kind
            )
        placeholder = data.mods[placeholders[0].mod_id]
        for mod_id in self.veil_offer:
            if mod_id not in data.mods:
                raise self._error(f"offered mod {mod_id} is not in the game data", UnknownModError)
        offered = [data.mods[mod_id] for mod_id in self.veil_offer]
        tags = data.base_items[self.base_id].tags
        for mod in offered:
            if mod.domain != UNVEILED_DOMAIN:
                raise self._error(f"offered mod {mod.id} is of domain {mod.domain}, not {UNVEILED_DOMAIN}", kind)
            if mod.generation_type != placeholder.generation_type:
                raise self._error(
                    f"offered mod {mod.id} is a {mod.generation_type}, but the placeholder"
                    f" {placeholder.id} is a {placeholder.generation_type}",
                    kind,
                )
            if spawn_weight(mod, tags) <= 0:
                raise self._error(
                    f"offered mod {mod.id} has spawn weight 0 on this base, so it cannot be unveiled here", kind
                )
        for index, first in enumerate(offered):
            for second in offered[index + 1 :]:
                if conflicts(first, second):
                    shared = next(family for family in first.families if family in second.families)
                    raise self._error(f"offered mods {first.id} and {second.id} share the family {shared}", kind)

    def _check_enchantment(self, data: GameData, base: BaseItem) -> None:
        if self.enchantment is None:
            return
        kind = EnchantmentError
        mod = data.mods.get(self.enchantment)
        if mod is None:
            raise self._error(f"enchantment {self.enchantment} is not in the game data", UnknownModError)
        info = enchant_info(mod)
        if info is None:
            if is_removed_enchant(mod):
                raise self._error(f"enchantment {mod.id} was removed from the enchant pool in 3.29.0", kind)
            raise self._error(
                f"enchantment {mod.id} is not an enchantment: it is in no Tempering or Tailoring pool"
                " and is not a Harvest quality enchant",
                kind,
            )
        held = enchant_class(base)
        if held is None:
            raise self._error(
                f"enchantment {mod.id} cannot sit on a base of item class {base.item_class}:"
                " only weapons and body armour hold an enchantment",
                kind,
            )
        if info.item_class is not held:
            raise self._error(
                f"enchantment {mod.id} is a {info.item_class.value} enchantment, but the base is a {held.value}", kind
            )

    def _check_capacity(self, data: GameData) -> None:
        room = self.capacity(data)
        for side in Side:
            used = len(self.mods_on(data, side))
            if used > room.of(side):
                raise self._error(
                    f"it has {_count(used, side)}, but a {self.rarity} item on this base holds at most"
                    f" {_count(room.of(side), side)}",
                    CapacityError,
                )

    def _check_families(self, data: GameData) -> None:
        for index, first in enumerate(self.mods):
            for second in self.mods[index + 1 :]:
                a, b = self._mod(data, first), self._mod(data, second)
                if conflicts(a, b):
                    shared = next(family for family in a.families if family in b.families)
                    raise self._error(
                        f"mods {first.mod_id} and {second.mod_id} share the family {shared}",
                        FamilyConflictError,
                    )

    def capacity(self, data: GameData) -> Capacity:
        """The prefix and suffix capacity of this item."""
        return capacity(data, self.base_id, self.rarity)

    def mods_on(self, data: GameData, side: Side) -> tuple[ExplicitMod, ...]:
        """The explicit mods on one side, in mod id order."""
        return tuple(
            entry for entry in self.mods if self._mod(data, entry).generation_type == side.value
        )

    def prefixes(self, data: GameData) -> tuple[ExplicitMod, ...]:
        """The explicit prefixes."""
        return self.mods_on(data, Side.PREFIX)

    def suffixes(self, data: GameData) -> tuple[ExplicitMod, ...]:
        """The explicit suffixes."""
        return self.mods_on(data, Side.SUFFIX)

    def free_slots(self, data: GameData, side: Side) -> int:
        """How many more mods fit on one side."""
        return self.capacity(data).of(side) - len(self.mods_on(data, side))

    def families(self, data: GameData) -> frozenset[str]:
        """Every family of every explicit mod."""
        return frozenset(
            family for entry in self.mods for family in self._mod(data, entry).families
        )

    def metamods(self, data: GameData) -> frozenset[Metamod]:
        """The metamods among the explicit mods, found by their family."""
        known = {metamod.value: metamod for metamod in Metamod}
        return frozenset(known[family] for family in self.families(data) if family in known)

    def blocks(self, data: GameData, mod: Mod) -> bool:
        """Whether adding `mod` would clash: it is on the item already, or shares a family with a mod there."""
        return any(
            entry.mod_id == mod.id or conflicts(self._mod(data, entry), mod) for entry in self.mods
        )

    def can_add(self, data: GameData, mod: Mod) -> bool:
        """Whether `mod` could be added: it fits this base as a prefix or suffix, a slot is free and nothing blocks it."""
        if mod.generation_type not in SIDE_VALUES:
            return False
        if mod.domain not in {data.base_items[self.base_id].domain} | EXPLICIT_EXTRA_DOMAINS:
            return False
        return self.free_slots(data, Side(mod.generation_type)) > 0 and not self.blocks(data, mod)

    def changed(self, data: GameData, **fields) -> Self:
        """A new validated item with the given fields replaced.

        When `mods` is replaced without `veil_offer` and no veiled placeholder is left, the offer is
        cleared: it exists only for its placeholder.

        An item validated against `data` whose `mods` alone are replaced by some of its own mods, each with its values and its crafted
        flag (a removal, a fracture: only `fractured` may differ), is valid without the checks (ticket #935), so `validate` is not run:
        the base, rarity, implicits, quality, sockets, enchantment and imprints are the same; each mod is known and fits its slot, domain,
        values and seed as before (none of these reads `fractured`); each side holds no more mods than before at the same capacity; no two
        mods share a family, as no two did before; and the offer is the same with its one placeholder, or cleared with it.
        """
        updated = replace(self, **fields)
        if "mods" in fields and "veil_offer" not in fields and updated.veil_offer and not updated._has_placeholder(data):
            updated = replace(updated, veil_offer=())  # the offer goes with its placeholder
        updated = updated.canonical(data)
        if getattr(self, "_valid_in", None) is data and fields.keys() == {"mods"} and _kept_from(self.mods, updated.mods):
            object.__setattr__(updated, "_valid_in", data)
        else:
            updated.validate(data)
        return updated

    def _has_placeholder(self, data: GameData) -> bool:
        """Whether an explicit mod of domain `veiled` is on the item (a mod not in the game data counts as none)."""
        return any(
            entry.mod_id in data.mods and data.mods[entry.mod_id].domain == VEILED_DOMAIN for entry in self.mods
        )

    def add_mod(self, data: GameData, mod: ExplicitMod) -> Self:
        """A new validated item with `mod` added."""
        return self.changed(data, mods=(*self.mods, mod))

    def remove_mod(self, data: GameData, mod_id: str) -> Self:
        """A new validated item without the mod `mod_id`; fractured mods can be removed here, when they
        may be is a rule of `actions`."""
        if all(entry.mod_id != mod_id for entry in self.mods):
            raise self._error(f"mod {mod_id} is not on the item")
        return self.changed(data, mods=tuple(entry for entry in self.mods if entry.mod_id != mod_id))

    def eldritch_implicits(self, data: GameData) -> dict[EldritchSide, ImplicitMod]:
        """The Eldritch implicits by side; an implicit that is not Eldritch is left out."""
        found: dict[EldritchSide, ImplicitMod] = {}
        for entry in self.implicits:
            mod = data.mods.get(entry.mod_id)
            if mod is None:
                raise self._error(f"implicit {entry.mod_id} is not in the game data", UnknownModError)
            side = eldritch_side(mod)
            if side is not None:
                found[side] = entry
        return found

    def _mod(self, data: GameData, entry: ExplicitMod) -> Mod:
        mod = data.mods.get(entry.mod_id)
        if mod is None:
            raise self._error(f"mod {entry.mod_id} is not in the game data", UnknownModError)
        return mod


def _kept_from(before: tuple[ExplicitMod, ...], after: tuple[ExplicitMod, ...]) -> bool:
    """Whether every mod of `after` is a mod of `before` with its values and crafted flag (its `fractured` flag may differ)."""
    held = {entry.mod_id: (entry.values, entry.crafted) for entry in before}
    return all(held.get(entry.mod_id) == (entry.values, entry.crafted) for entry in after)


def _count(number: int, side: Side) -> str:
    return f"{number} {side.value}" + ("" if number == 1 else "es")
