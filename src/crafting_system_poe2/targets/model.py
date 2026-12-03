"""A PoE2 target and its goal check (copied in spirit from PoE1's `targets/model.py`, reworked; ADR-0066: nothing imported).

A `Target` is what the user wants on the item: a base (by id or English name), an item level, a rarity, the limit raises of the
item's socket-bound augments (`LimitRaise`, none by default), and its requirements. A `Requirement` names one or more mod groups
(repoe `groups`; with several, any one of them meets it: "a resistance" is fire, cold or lightning) and the worst tier it accepts.
No tier (`worst_tier=None`) is the unstated tier: the top tier of the mod's ladder that the target's item level allows (OR-1, the
owner's route reading). A group with more than one ladder on the base (boots: `ReducedAilmentDuration` is freeze, chill and shock)
names its ladder by the mod `type` (`ladder=`); the planner never picks one for the user.

`resolve_target(target, data)` checks the target against the game data and returns its `Goal`, or refuses it with a `TargetError`
that says why: the base is unknown or cannot be of the rarity; a group is unknown, cannot roll on the base, or has several ladders
there and names none; a requirement mixes prefixes and suffixes; a tier is worse than the ladder's last or needs a level above the
item level; two requirements can only be met by the same group (one mod of a group per item); more prefixes or suffixes are asked
than the rarity holds on that base (`items.capacity`, with the raise).

`Goal.check(item, data)` says whether a concrete item meets the target and, when not, why: the base, rarity or item level that
differ, and each requirement still missing, with the mod of its groups the item holds at a worse tier when it holds one. A mod
meets a requirement when it is a rung of one of the requirement's ladders at the accepted tier or better, whatever its marks
(fractured, crafted by an essence, desecrated): the planner may ask for marks later. One mod meets at most one requirement
(matched over all requirements, so a cold resistance is not spent on "any resistance" when "cold resistance" also asks it).

Ladders and tiers are the item model's (`items.tier_table`, `items.ladder`): a ladder is the mods of one type, side and domain
that the base's tags let roll. A group's ladders of the base's own domain are read; its desecrated ladders only when the group
has none of the base's domain on the base or when `ladder=` names one (a reveal's exclusive mod of Strength and Dexterity is then
not "Strength" unless asked). A mod with no tier on the base (one the
base's tags refuse, such as an essence's mod the pool never draws) meets no requirement here.

Not modelled: a minimum roll (the item model holds rolled values since #1861, but no action makes them and the goal reads none;
no reference target asks one, #1870), implicits, quality, corruption and the other states, k-of-n
requirements other than "any one of these groups", and a mod that holds two groups conflicting with another requirement's group.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, LimitRaise, Rarity, Side, capacity, holds_rarity, tier_table
from crafting_system_poe2.rules import get_rule

from .errors import TargetError

UNSTATED_TIER = get_rule("mod_tier.item_level_gate")
NUMBERING = get_rule("mod_tier.numbering")

MIN_ITEM_LEVEL = 1
MAX_ITEM_LEVEL = 100
DESECRATED_DOMAIN = "desecrated"


@dataclass(frozen=True, slots=True)
class Requirement:
    """One condition of a target: a mod of any of `groups` at `worst_tier` or better (None: the top tier the item level allows),
    on the ladder of mod type `ladder` when a group has several ladders on the base."""

    groups: tuple[str, ...]
    worst_tier: int | None = None
    ladder: str | None = None

    def __post_init__(self) -> None:
        groups = (self.groups,) if isinstance(self.groups, str) else tuple(self.groups)
        object.__setattr__(self, "groups", groups)
        if not groups:
            raise TargetError("a requirement names no mod group")
        if len(set(groups)) != len(groups):
            raise TargetError(f"requirement {self}: a group is named twice")
        best = NUMBERING.value["best"]
        if self.worst_tier is not None and (type(self.worst_tier) is not int or self.worst_tier < best):
            raise TargetError(f"requirement {self}: worst tier {self.worst_tier!r} is not a whole number from {best} up")

    def __str__(self) -> str:
        tier = "top tier at the item level" if self.worst_tier is None else f"tier {self.worst_tier} or better"
        ladder = f", ladder {self.ladder}" if self.ladder else ""
        return f"{' or '.join(self.groups)} ({tier}{ladder})"


@dataclass(frozen=True, slots=True)
class Target:
    """What the user wants: a base (id or English name), an item level, a rarity, the requirements, and the limit raises of the
    item's socket-bound augments."""

    base: str
    item_level: int
    rarity: Rarity
    requirements: tuple[Requirement, ...]
    raised: LimitRaise = field(default_factory=LimitRaise)

    def __post_init__(self) -> None:
        try:
            object.__setattr__(self, "rarity", Rarity(self.rarity))
        except ValueError:
            raise TargetError(f"rarity {self.rarity!r} is not one of {', '.join(Rarity)}") from None
        object.__setattr__(self, "requirements", tuple(self.requirements))
        if type(self.item_level) is not int or not MIN_ITEM_LEVEL <= self.item_level <= MAX_ITEM_LEVEL:
            raise TargetError(f"item level {self.item_level!r} is outside {MIN_ITEM_LEVEL}..{MAX_ITEM_LEVEL}")
        if not self.requirements:
            raise TargetError("a target names no requirement")


@dataclass(frozen=True, slots=True)
class Accepted:
    """A requirement resolved on the base: its side, and the tier of every mod that meets it (mod id to tier)."""

    requirement: Requirement
    side: Side
    tiers: Mapping[str, int]

    @property
    def mods(self) -> frozenset[str]:
        return frozenset(self.tiers)


@dataclass(frozen=True, slots=True)
class Missing:
    """A requirement the item does not meet; `held` is a mod of its groups the item holds instead, with its tier on the base
    (None when that mod has no tier there), or None when the item holds no mod of its groups."""

    requirement: Requirement
    held: str | None = None
    held_tier: int | None = None

    def __str__(self) -> str:
        if self.held is None:
            return f"{self.requirement}: the item has no mod of it"
        tier = "no tier on the base" if self.held_tier is None else f"tier {self.held_tier}"
        return f"{self.requirement}: the item holds {self.held} ({tier}), not good enough"


@dataclass(frozen=True, slots=True)
class Verdict:
    """Whether an item meets a goal: the base, rarity or item level that differ, and the requirements still missing."""

    differences: tuple[str, ...]
    missing: tuple[Missing, ...]

    @property
    def met(self) -> bool:
        return not self.differences and not self.missing

    def __bool__(self) -> bool:
        return self.met


@dataclass(frozen=True, slots=True)
class Goal:
    """A target checked against the game data: its base id and each requirement resolved on that base."""

    target: Target
    base_id: str
    accepted: tuple[Accepted, ...]

    def check(self, item: Item, data: GameData) -> Verdict:
        """Whether `item` meets the target; see the module docstring."""
        target = self.target
        differences = []
        if item.base_id != self.base_id:
            differences.append(f"base {item.base_id}, the target asks {self.base_id}")
        if item.rarity is not target.rarity:
            differences.append(f"a {item.rarity} item, the target asks a {target.rarity} one")
        if item.item_level < target.item_level:
            differences.append(f"item level {item.item_level}, the target asks {target.item_level} or more")
        on_item = [mod.mod_id for mod in item.mods]
        matched = _match([[mod for mod in on_item if mod in accepted.tiers] for accepted in self.accepted])
        table = tier_table(data, item.base_id, item.raised.tags) if item.base_id in data.base_items else {}
        missing = []
        for index, accepted in enumerate(self.accepted):
            if index in matched:
                continue
            wanted = set(accepted.requirement.groups)
            spent = set(matched.values())
            held = next(
                (mod for mod in on_item if mod not in spent and mod in data.mods and wanted & set(data.mods[mod].groups)), None
            )
            missing.append(Missing(accepted.requirement, held, table.get(held) if held else None))
        return Verdict(tuple(differences), tuple(missing))

    def met_by(self, item: Item, data: GameData) -> bool:
        return self.check(item, data).met


def find_base(data: GameData, base: str) -> str:
    """The base id of `base`, a base id or the English name of exactly one base; `TargetError` otherwise."""
    if base in data.base_items:
        return base
    named = sorted(base_id for base_id, record in data.base_items.items() if record.name == base)
    if not named:
        raise TargetError(f"base {base!r} is neither a base id nor the name of a base in the game data")
    if len(named) > 1:
        raise TargetError(f"base name {base!r} names {len(named)} bases ({', '.join(named)}); name one by its id")
    return named[0]


def resolve_target(target: Target, data: GameData) -> Goal:
    """The goal of `target` on `data`, or the `TargetError` that says why the base cannot hold it."""
    base_id = find_base(data, target.base)
    base = data.base_items[base_id]
    if not holds_rarity(data, base_id, target.rarity):
        raise TargetError(f"an item of class {base.item_class} ({base.name}) is never {target.rarity}")
    table = tier_table(data, base_id, target.raised.tags)
    accepted = tuple(_resolve(requirement, target, base_id, base.domain, table, data) for requirement in target.requirements)

    groups = _match([list(item.requirement.groups) for item in accepted])
    if len(groups) < len(accepted):
        unmet = [str(item.requirement) for index, item in enumerate(accepted) if index not in groups]
        raise TargetError(
            f"requirement {unmet[0]} can only be met by a group another requirement takes: an item holds one mod of a group"
        )
    room = capacity(data, base_id, target.rarity, target.raised)
    for side in Side:
        asked = [str(item.requirement) for item in accepted if item.side is side]
        if len(asked) > room.of(side):
            raise TargetError(
                f"{len(asked)} {side.value}{'es' if len(asked) > 1 else ''} asked ({'; '.join(asked)}) on a {target.rarity} {base.item_class} ({base.name}) "
                f"that holds {room.of(side)}"
            )
    return Goal(target, base_id, accepted)


def _resolve(requirement: Requirement, target: Target, base_id: str, domain: str, table: Mapping[str, int], data: GameData) -> Accepted:
    tiers: dict[str, int] = {}
    sides: set[str] = set()
    for group in requirement.groups:
        members = [mod for mod in data.mods.values() if group in mod.groups]
        if not members:
            raise TargetError(f"requirement {requirement}: no mod of group {group} is in the game data")
        ladders: dict[tuple[str, str, str], list[str]] = {}
        for mod in members:
            if mod.id in table and mod.domain in (domain, DESECRATED_DOMAIN):
                ladders.setdefault((mod.type, mod.generation_type, mod.domain), []).append(mod.id)
        if not ladders:
            raise TargetError(f"requirement {requirement}: group {group} cannot roll on {base_id} (the item's tags refuse every mod of it)")
        if requirement.ladder is not None:
            named = {key: rungs for key, rungs in ladders.items() if key[0] == requirement.ladder}
            if not named:
                raise TargetError(
                    f"requirement {requirement}: group {group} has no ladder {requirement.ladder} on {base_id}; "
                    f"its ladders there: {', '.join(sorted(key[0] for key in ladders))}"
                )
            ladders = named
        seen = ladders
        if requirement.ladder is None and any(key[2] == domain for key in ladders):
            # A desecrated ladder of the group is read only when named or when the group has no ladder of the base's domain.
            ladders = {key: rungs for key, rungs in ladders.items() if key[2] == domain}
        if len(ladders) > 1:
            raise TargetError(
                f"requirement {requirement}: group {group} has {len(ladders)} ladders on {base_id} "
                f"({', '.join(sorted(f'{key[0]} ({key[2]})' for key in ladders))}); name one with `ladder` (all its ladders there: "
                f"{', '.join(sorted(f'{key[0]} ({key[2]})' for key in seen))})"
            )
        (key, rungs), = ladders.items()
        sides.add(key[1])
        tiers.update(_accepted_rungs(requirement, target, group, rungs, table, data))
    if len(sides) > 1:
        raise TargetError(f"requirement {requirement}: its groups mix prefixes and suffixes; write one requirement per side")
    return Accepted(requirement, Side(sides.pop()), MappingProxyType(tiers))


def _accepted_rungs(requirement: Requirement, target: Target, group: str, rungs: Iterable[str], table: Mapping[str, int],
                    data: GameData) -> dict[str, int]:
    rungs = sorted(rungs, key=lambda mod_id: (table[mod_id], mod_id))
    reachable = [mod_id for mod_id in rungs if data.mods[mod_id].required_level <= target.item_level]
    if not reachable:
        lowest = min(data.mods[mod_id].required_level for mod_id in rungs)
        raise TargetError(
            f"requirement {requirement}: no tier of group {group} rolls at item level {target.item_level} (the lowest needs "
            f"level {lowest}; {UNSTATED_TIER.id})"
        )
    top = min(table[mod_id] for mod_id in reachable)
    worst = top if requirement.worst_tier is None else requirement.worst_tier
    last = max(table[mod_id] for mod_id in rungs)
    if worst > last:
        raise TargetError(f"requirement {requirement}: tier {worst} is worse than the last tier of group {group} on the base ({last})")
    if worst < top:
        best = min((mod_id for mod_id in rungs if table[mod_id] <= worst), key=lambda mod_id: data.mods[mod_id].required_level)
        raise TargetError(
            f"requirement {requirement}: tier {worst} of group {group} ({best}) needs level {data.mods[best].required_level}; item "
            f"level {target.item_level} rolls tier {top} at best ({UNSTATED_TIER.id})"
        )
    return {mod_id: table[mod_id] for mod_id in rungs if table[mod_id] <= worst}


def _match(candidates: list[list[str]]) -> dict[int, str]:
    """A largest matching of each entry (by index) to one of its candidates, no candidate used twice (augmenting paths)."""
    owner: dict[str, int] = {}

    def place(index: int, seen: set[str]) -> bool:
        for candidate in candidates[index]:
            if candidate in seen:
                continue
            seen.add(candidate)
            if candidate not in owner or place(owner[candidate], seen):
                owner[candidate] = index
                return True
        return False

    for index in range(len(candidates)):
        place(index, set())
    return {index: candidate for candidate, index in owner.items()}
