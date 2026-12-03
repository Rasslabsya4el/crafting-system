"""The magic orbs: Orb of Transmutation and Orb of Augmentation, each in three tiers (plain, Greater, Perfect).

- `Transmutation(tier)`: a normal item becomes magic with one mod drawn from the pool of the magic item it becomes
  (`orb_of_transmutation.normal_to_magic`);
- `Augmentation(tier)`: a magic item with a free side gets one more mod drawn from its pool (`orb_of_augmentation.adds_to_magic`).

The draw is by Craft of Exile's weights (`items.pool`, `mod_weight.craft_of_exile_absolute`) among the pool's mods, cut by the
tier's floor (`floor.py`, `currency_tier.floors`; the plain orb has none). The item keeps everything else: base, item level,
implicits, quality, marks. A pool left empty by the cut cannot happen (the cut keeps the best tier of every ladder); an empty pool
(nothing the item's level, tags and sides admit, or nothing weighed) is a refusal.

Not checked here, as no claim says it yet (#1866): what a corrupted, mirrored or sanctified item refuses. An action on such an
item is taken as legal.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side, pool
from crafting_system_poe2.rules import get_rule

from .floor import FLOORS, floored
from .outcomes import ActionRefused, Outcome, distribution

TRANSMUTATION = get_rule("orb_of_transmutation.normal_to_magic")
AUGMENTATION = get_rule("orb_of_augmentation.adds_to_magic")
TRANSMUTATION_FROM = Rarity(TRANSMUTATION.value["from"])
TRANSMUTATION_TO = Rarity(TRANSMUTATION.value["to"])
AUGMENTATION_ON = Rarity(AUGMENTATION.value["applies_to"])
ADDS = 1  # the draw below adds one mod, as both claims say (`value.adds`); a test checks the claims still say it


class OrbTier(StrEnum):
    """The version of an orb; the Greater and Perfect ones carry a floor on the mod's level."""

    PLAIN = "plain"
    GREATER = "greater"
    PERFECT = "perfect"


def floor_of(orb: str, tier: OrbTier) -> int | None:
    """The minimum modifier level of `orb` (its key in `currency_tier.floors`) at `tier`; None for the plain orb."""
    if tier is OrbTier.PLAIN:
        return None
    return FLOORS.value[orb][tier.value]


def _label(tier: OrbTier, name: str) -> str:
    return name if tier is OrbTier.PLAIN else f"{tier.value.capitalize()} {name}"


def _drawn(data: GameData, drawn_on: Item, tier: OrbTier, orb: str) -> str | list[tuple[str, int]]:
    """(mod id, weight) of each mod the orb can add to `drawn_on`, or the reason when there is none. The pool is built once."""
    found = pool(data, drawn_on)
    draws = [(entry.mod_id, entry.weight) for entry in floored(data, found, floor_of(orb, tier)).entries]
    if draws:
        return draws
    reason = f"no mod can roll on this {drawn_on.rarity} item (item level {drawn_on.item_level})"
    return reason + (f"; admitted but not weighed: {', '.join(found.unweighted)}" if found.unweighted else "")


@dataclass(frozen=True, slots=True)
class Transmutation:
    """An Orb of Transmutation of `tier`: normal to magic with one mod."""

    tier: OrbTier = OrbTier.PLAIN

    @property
    def name(self) -> str:
        return _label(self.tier, "Orb of Transmutation")

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item) -> tuple[Outcome, ...]:
        found = self._made(data, item)
        if isinstance(found, str):
            raise ActionRefused(found)
        return distribution(found)

    def _made(self, data: GameData, item: Item) -> str | list[tuple[Item, int]]:
        item.validate(data)
        if item.rarity is not TRANSMUTATION_FROM:
            return f"{self.name} needs a {TRANSMUTATION_FROM} item, this one is {item.rarity} ({TRANSMUTATION.id})"
        drawn_on = replace(item, rarity=TRANSMUTATION_TO)
        draws = _drawn(data, drawn_on, self.tier, "orb_of_transmutation")
        if isinstance(draws, str):
            return draws
        return [(replace(drawn_on, mods=(ExplicitMod(mod_id),)), weight) for mod_id, weight in draws]


@dataclass(frozen=True, slots=True)
class Augmentation:
    """An Orb of Augmentation of `tier`: one more mod on a magic item with a free side."""

    tier: OrbTier = OrbTier.PLAIN

    @property
    def name(self) -> str:
        return _label(self.tier, "Orb of Augmentation")

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item) -> tuple[Outcome, ...]:
        found = self._made(data, item)
        if isinstance(found, str):
            raise ActionRefused(found)
        return distribution(found)

    def _made(self, data: GameData, item: Item) -> str | list[tuple[Item, int]]:
        item.validate(data)
        if item.rarity is not AUGMENTATION_ON:
            return f"{self.name} needs a {AUGMENTATION_ON} item, this one is {item.rarity} ({AUGMENTATION.id})"
        if all(item.free(data, side) <= 0 for side in Side):
            return f"the {item.rarity} item has no free prefix or suffix ({AUGMENTATION.id}: up to its modifier limit)"
        draws = _drawn(data, item, self.tier, "orb_of_augmentation")
        if isinstance(draws, str):
            return draws
        return [(replace(item, mods=(*item.mods, ExplicitMod(mod_id))), weight) for mod_id, weight in draws]
