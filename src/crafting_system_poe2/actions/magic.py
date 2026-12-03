"""The magic orbs: Orb of Transmutation and Orb of Augmentation, each in three tiers (plain, Greater, Perfect).

- `Transmutation(tier)`: a normal item becomes magic with one mod drawn from the pool of the magic item it becomes
  (`orb_of_transmutation.normal_to_magic`);
- `Augmentation(tier)`: a magic item with a free side gets one more mod drawn from its pool (`orb_of_augmentation.adds_to_magic`).

The draw is by Craft of Exile's weights among the pool's mods, cut by the tier's floor (`draw.py`; the plain orb has no floor). The item keeps everything else: base, item level,
implicits, quality, marks. A pool left empty by the cut cannot happen (the cut keeps the best tier of every ladder); an empty pool
(nothing the item's level, tags and sides admit, or nothing weighed) is a refusal.

A corrupted, mirrored or sanctified item is refused (`item_mark.*`, `marks.py`).
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

from .draw import Lump, draws
from .floor import FLOORS
from .marks import mark_refusal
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


def label(tier: OrbTier, name: str) -> str:
    """The name of `name` at `tier`: "Greater Regal Orb"."""
    return name if tier is OrbTier.PLAIN else f"{tier.value.capitalize()} {name}"


@dataclass(frozen=True, slots=True)
class Transmutation:
    """An Orb of Transmutation of `tier`: normal to magic with one mod."""

    tier: OrbTier = OrbTier.PLAIN

    @property
    def name(self) -> str:
        return label(self.tier, "Orb of Transmutation")

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:
        found = self._made(data, item, lump)
        if isinstance(found, str):
            raise ActionRefused(found)
        return distribution(found)

    def _made(self, data: GameData, item: Item, lump: Lump | None = None) -> str | list[tuple[Item, int]]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not TRANSMUTATION_FROM:
            return f"{self.name} needs a {TRANSMUTATION_FROM} item, this one is {item.rarity} ({TRANSMUTATION.id})"
        drawn_on = replace(item, rarity=TRANSMUTATION_TO)
        found = draws(data, drawn_on, floor_of("orb_of_transmutation", self.tier), lump)
        if isinstance(found, str):
            return found
        return [(replace(drawn_on, mods=(ExplicitMod(mod_id),)), weight) for mod_id, weight in found]


@dataclass(frozen=True, slots=True)
class Augmentation:
    """An Orb of Augmentation of `tier`: one more mod on a magic item with a free side."""

    tier: OrbTier = OrbTier.PLAIN

    @property
    def name(self) -> str:
        return label(self.tier, "Orb of Augmentation")

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:
        found = self._made(data, item, lump)
        if isinstance(found, str):
            raise ActionRefused(found)
        return distribution(found)

    def _made(self, data: GameData, item: Item, lump: Lump | None = None) -> str | list[tuple[Item, int]]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not AUGMENTATION_ON:
            return f"{self.name} needs a {AUGMENTATION_ON} item, this one is {item.rarity} ({AUGMENTATION.id})"
        if all(item.free(data, side) <= 0 for side in Side):
            return f"the {item.rarity} item has no free prefix or suffix ({AUGMENTATION.id}: up to its modifier limit)"
        found = draws(data, item, floor_of("orb_of_augmentation", self.tier), lump)
        if isinstance(found, str):
            return found
        return [(replace(item, mods=(*item.mods, ExplicitMod(mod_id))), weight) for mod_id, weight in found]
