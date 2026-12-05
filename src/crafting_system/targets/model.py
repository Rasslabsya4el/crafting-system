"""The resolved target and the goal check (ADR-0008).

Parsing turns every selector into mod ids and every stat count into a tuple, so a `Target` holds no
reference to the game data and `Target.is_met_by` needs none. A requirement is checked against each
explicit mod of the item on its own: a minimum tier and a minimum roll must hold on the same mod.
The judgement is `abstraction.status_of`, the same function the planner's states use (ticket #457). The tier
is the mod's natural tier in the game data (OR-1; tier 1 is the best), resolved by the parser into `tier_ok`: the tier
stored on an `ExplicitMod` is never read, and a mod with no natural tier (a bench craft, an essence-only mod, a veiled
one) meets a tier leaf only when `mod:` names it; an Elevated mod, which has none either, meets a tier leaf that accepts the mod it comes
from (#1225, ADR-0030). How a mod got onto the item matters only when `not_crafted` is set.

Implicits and quality are checked on their own (ADR-0027): an `ImplicitRequirement` is met by one
implicit of the item whose mod, Eldritch grade and rolled values all pass; a `QualityRequirement` by
the item's catalyst quality of the same type and at least the percent, a `PlainQualityRequirement` by the
plain quality of a weapon or armour of at least the percent (ADR-0049). Both compare the base roll
and the percent the item stores, never a value scaled by the quality (ADR-0029). An
`EnchantmentRequirement` is met when the item's one enchantment is among the acceptable ones
(ADR-0050). A `SocketRequirement` (ADR-0046) is met by the item's sockets: a count, a linked group and
colours counted in such a group; it is a requirement of the finish, not of the mod problem.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from crafting_system.abstraction import Status, status_of
from crafting_system.items import CatalystType, ExplicitMod, ImplicitMod, Influence, Item, PlainQuality, SocketColour


class StartKind(StrEnum):
    """How the target's start item is had (OR-6): `given` (the player already holds it) or `bought` (it has a price on the market)."""

    GIVEN = "given"
    BOUGHT = "bought"


@dataclass(frozen=True, slots=True)
class Requirement:
    """One mod wanted on the item.

    Exactly one of `family` (a family id) and `stat` (English stat text) is the selector as the owner
    wrote it; `mod_ids` is every mod that selector counts (with, for a tier leaf, the Elevated versions it accepts, #1225), or the one mod
    a `mod:` key names. `min_tier` is the worst natural tier the owner
    wrote, so 2 accepts tiers 1 and 2; `any_tier` is `min_tier: any`; with neither, a leaf that names no `mod:` and no roll asks the
    top tier of OR-1. `tier_ok` is what that means in the game data: the mods of `mod_ids` whose natural tier on the target's base the
    leaf accepts and the Elevated version of each (any other mod with no natural tier is never in it), or None when the leaf asks no tier (a `mod:` leaf, a leaf that limits a
    roll and states no tier, a stat text that states its value). The parser fills it; a `min_tier` with no `tier_ok` cannot be judged.
    `min_roll` has one entry per stat of the mod, None where any value will do. Rolls are the raw numbers of the game data.
    """

    family: str | None
    stat: str | None
    mod_ids: frozenset[str]
    min_tier: int | None = None
    min_roll: tuple[int | None, ...] | None = None
    not_crafted: bool = False
    tier_ok: frozenset[str] | None = None
    any_tier: bool = False

    def __post_init__(self) -> None:
        if (self.family is None) == (self.stat is None):
            raise ValueError("a requirement names exactly one of a family and a stat text")
        if not self.mod_ids:
            raise ValueError("a requirement needs at least one mod id")

    def is_met_by(self, item: Item) -> bool:
        """Whether one explicit mod of `item` is among `mod_ids` and passes every limit."""
        return any(self._counts(mod) for mod in item.mods)

    def _counts(self, mod: ExplicitMod) -> bool:
        """The one judgement (`abstraction.status_of`); the tier stored on `mod` is not read."""
        return status_of(self, mod.mod_id, mod.values, mod.crafted) is Status.PASSING


@dataclass(frozen=True, slots=True)
class KOfN:
    """A k-of-n requirement: met when at least `at_least` of the members in `of` are met.

    Members are requirements or further k-of-n entries.
    """

    at_least: int
    of: tuple["Node", ...]

    def __post_init__(self) -> None:
        if not self.of:
            raise ValueError("a k-of-n entry needs at least one member")
        if not 1 <= self.at_least <= len(self.of):
            raise ValueError(f"at_least must be from 1 to {len(self.of)}, got {self.at_least}")

    def is_met_by(self, item: Item) -> bool:
        """Whether at least `at_least` members are met by `item`."""
        met = 0
        for member in self.of:
            if member.is_met_by(item):
                met += 1
                if met >= self.at_least:
                    return True
        return False


Node = Requirement | KOfN


@dataclass(frozen=True, slots=True)
class ImplicitRequirement:
    """One implicit mod wanted on the item.

    Exactly one of `family` and `stat` is the selector as the owner wrote it; `mod_ids` is every implicit
    mod that selector counts (the "in your Presence" variants only when a `mod:` key names one).
    `min_grade` is the lowest Eldritch grade accepted (1 Lesser to 6 Perfect), None when any grade does;
    it is set only for Eldritch implicits. `min_roll` has one entry per stat of the mod, None where any
    value will do. Rolls are the raw numbers of the game data, as stored on the item.

    `corrupted` marks a corrupted implicit (ADR-0036): `mod_ids` are then mods of the corrupted pool of the base at the
    target's item level, and only a corrupted item can hold one. A target with such an entry asks for a corrupted item.
    """

    family: str | None
    stat: str | None
    mod_ids: frozenset[str]
    min_grade: int | None = None
    min_roll: tuple[int | None, ...] | None = None
    corrupted: bool = False

    def __post_init__(self) -> None:
        if (self.family is None) == (self.stat is None):
            raise ValueError("an implicit requirement names exactly one of a family and a stat text")
        if not self.mod_ids:
            raise ValueError("an implicit requirement needs at least one mod id")

    def is_met_by(self, item: Item) -> bool:
        """Whether one implicit of `item` is among `mod_ids` and passes the grade and every roll."""
        if self.corrupted and not item.corrupted:
            return False
        return any(self._counts(entry) for entry in item.implicits)

    def _counts(self, entry: ImplicitMod) -> bool:
        if entry.mod_id not in self.mod_ids:
            return False
        if self.min_grade is not None and entry.grade < self.min_grade:
            return False
        if self.min_roll is None:
            return True
        if len(entry.values) != len(self.min_roll):
            return False
        return all(wanted is None or got >= wanted for wanted, got in zip(self.min_roll, entry.values))


@dataclass(frozen=True, slots=True)
class QualityRequirement:
    """The catalyst quality wanted: this `type` at `min_percent` (1 to 20) or more."""

    type: CatalystType
    min_percent: int

    def __post_init__(self) -> None:
        if not isinstance(self.type, CatalystType):
            raise ValueError("a quality requirement needs a CatalystType")
        if type(self.min_percent) is not int or self.min_percent < 1:
            raise ValueError("a quality requirement needs a whole minimum percent of 1 or more")

    def is_met_by(self, item: Item) -> bool:
        """Whether `item` has quality of this type and at least the percent."""
        quality = item.quality
        return quality is not None and quality.type is self.type and quality.percent >= self.min_percent


@dataclass(frozen=True, slots=True)
class EnchantmentRequirement:
    """The enchantment wanted: any one of `mod_ids`, the acceptable set the owner's entries stand for.

    `entries` are the entries as written (a mod id, a stat text or a bare tag), in file order. An item holds
    one enchantment, so there is only "any of"; the planner adds none the target does not name (ADR-0050).
    """

    entries: tuple[str, ...]
    mod_ids: frozenset[str]

    def __post_init__(self) -> None:
        if not self.entries or not self.mod_ids:
            raise ValueError("an enchantment requirement needs at least one entry and one mod id")

    def is_met_by(self, item: Item) -> bool:
        """Whether the enchantment of `item` is one of `mod_ids`."""
        return item.enchantment in self.mod_ids


@dataclass(frozen=True, slots=True)
class PlainQualityRequirement:
    """The plain quality of a weapon or armour wanted: at least `min_percent` (ADR-0049). It has no type."""

    min_percent: int

    def __post_init__(self) -> None:
        if type(self.min_percent) is not int or self.min_percent < 1:
            raise ValueError("a plain quality requirement needs a whole minimum percent of 1 or more")

    @property
    def type(self) -> None:
        """No catalyst type: this requirement is for the plain quality of a weapon or armour."""
        return None

    def is_met_by(self, item: Item) -> bool:
        """Whether `item` has plain quality of at least the percent."""
        quality = item.quality
        return isinstance(quality, PlainQuality) and quality.percent >= self.min_percent


@dataclass(frozen=True, slots=True)
class SocketRequirement:
    """The sockets wanted (ADR-0046); every field is optional but one is set.

    `count` is at least this many sockets, `links` a linked group of at least this many. `red`, `green` and `blue` are at
    least this many sockets of that colour, **counted in one linked group of at least `links` sockets** when `links` is given
    and over the whole item otherwise. With `links` the colours add up to at most `links`, and `links` is at most `count` when
    that is given; the parser says which key is wrong.
    """

    count: int | None = None
    links: int | None = None
    red: int = 0
    green: int = 0
    blue: int = 0

    def __post_init__(self) -> None:
        for name in ("count", "links"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 1):
                raise ValueError(f"a socket requirement needs `{name}` as a whole number of 1 or more, got {value!r}")
        for name in ("red", "green", "blue"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"a socket requirement needs `{name}` as a whole number of 0 or more, got {value!r}")
        if self.count is None and self.links is None and not self.coloured:
            raise ValueError("a socket requirement asks for a count, a link size or a colour")

    @property
    def coloured(self) -> int:
        """How many sockets of a named colour are wanted in all."""
        return self.red + self.green + self.blue

    def is_met_by(self, item: Item) -> bool:
        """Whether the sockets of `item` have the count, a linked group of the size and the colours in such a group."""
        sockets = item.sockets
        if sockets is None:
            return False
        if self.count is not None and sockets.count < self.count:
            return False
        groups = sockets.groups()
        if self.links is not None:
            groups = tuple(group for group in groups if len(group) >= self.links)
            if not groups:
                return False
        if not self.coloured:
            return True
        if self.links is None:
            groups = (sockets.colours,)
        return any(
            group.count(SocketColour.RED) >= self.red
            and group.count(SocketColour.GREEN) >= self.green
            and group.count(SocketColour.BLUE) >= self.blue
            for group in groups
        )


Condition = Node | ImplicitRequirement | QualityRequirement | PlainQualityRequirement | EnchantmentRequirement | SocketRequirement


@dataclass(frozen=True, slots=True)
class Target:
    """The item the owner wants, and where a query starts from.

    `requirements` are all required at once, then `implicits` and `quality` when given. `start_item` is the item the file describes
    (required, with its `rarity`, #545): nothing is made up for it. `price_file` is the path as resolved against the
    target file's folder; it is not read or checked here. `start` says how the start item is had (OR-6, #505): `given` (its cost is not
    counted and the plan never buys another) or `bought` (it must have a price under the key computed from the target, `start_buy.py`,
    #474, and a restart buys it again). The file must say which, and so must a `Target` built in code: the field has no default, because a target built without it would silently be given. `actions` is not the
    target's: it is the run's methods setting (`planner.PlanSettings.methods`, #405), the kinds of actions the planner may use or the labels
    of single actions (ADR-0024, ticket #70), or None for every kind it offers by default. A target file never sets it (the parser refuses
    the key); the planner's entry sets it from the run's setting, and a test of the planner's inner parts may set it in code. The names are
    not checked here.
    `enchantment` is the acceptable set for the item's enchantment, or None when the target asks for none.
    `allow_corrupted` lets the goal be a corrupted item that has no corrupted implicit (ADR-0036); a target that asks for a
    corrupted implicit (`asks_corrupted`) takes a corrupted item too, and any other target is never met by one.
    `quality` is the catalyst quality of a ring, amulet or belt or the plain quality of a weapon or armour (ADR-0049).
    `sockets` is the socket requirement (ADR-0046) or None. A target with sockets states its start item's sockets or says
    `sockets: any` there; no socket is assumed (#545).
    `item_level_floor` is the author's word on how far the planner may plan below `item_level` (ADR-0061, `floor.py`): a stated
    lowest level. (The statement that the tiers written are the top tiers of `item_level`, `tiers_top_at_item_level`, is gone:
    that is OR-1 for every leaf with no `min_tier`, ticket #457.)
    """

    base_id: str
    item_level: int
    influences: frozenset[Influence]
    requirements: tuple[Node, ...]
    start_item: Item
    start: StartKind
    price_file: Path | None = None
    implicits: tuple[ImplicitRequirement, ...] = ()
    quality: QualityRequirement | PlainQualityRequirement | None = None
    actions: tuple[str, ...] | None = None
    enchantment: EnchantmentRequirement | None = None
    allow_corrupted: bool = False
    sockets: SocketRequirement | None = None
    item_level_floor: int | None = None
    start_any_tier: frozenset[str] = frozenset()  # start mods bought at any tier of their family (`any_tier: true`, #522): the buy spec asks no minimum

    @property
    def bought(self) -> bool:
        """Whether the start item is bought, so it has a price and a restart (OR-6)."""
        return self.start is StartKind.BOUGHT

    @property
    def asks_corrupted(self) -> bool:
        """Whether an implicit requirement is for a corrupted implicit: the goal is then a corrupted item."""
        return any(wish.corrupted for wish in self.implicits)

    @property
    def takes_corrupted(self) -> bool:
        """Whether a corrupted item can be the goal: the target asks for a corrupted implicit or allows a corrupted item."""
        return self.allow_corrupted or self.asks_corrupted

    def is_met_by(self, item: Item) -> bool:
        """Whether `item` meets every top-level requirement, every implicit requirement, the quality, the enchantment and the sockets.

        A corrupted item is never a goal unless the target asks for a corrupted implicit or allows a corrupted item
        (`takes_corrupted`), whatever mods it holds (ADR-0036).
        """
        if item.corrupted and not self.takes_corrupted:
            return False
        return not self.unmet(item)

    def unmet(self, item: Item) -> tuple[Condition, ...]:
        """What `item` does not meet, in file order: requirements, then implicit requirements, then quality, enchantment and sockets."""
        wanted: tuple[Condition, ...] = (*self.requirements, *self.implicits)
        if self.quality is not None:
            wanted = (*wanted, self.quality)
        if self.enchantment is not None:
            wanted = (*wanted, self.enchantment)
        if self.sockets is not None:
            wanted = (*wanted, self.sockets)
        return tuple(condition for condition in wanted if not condition.is_met_by(item))
