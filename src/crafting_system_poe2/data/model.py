"""The typed model of the PoE2 game data: the repoe-fork PoE2 export, and Craft of Exile's mod weights.

Plain frozen records with tuples, no knowledge of crafting beyond two lookups (`Mod.can_roll_on`, `ModWeights.weight`).
Wherever the raw data is a list or an object, the order of the raw file is kept. Words: a mod's `groups` are the raw `groups`
(mods sharing one exclude each other); its `type` is the raw `type`, which is not the group.

PoE2's client data carries no real spawn weights: every weight in the export is 0 or 1, so a mod keeps, per base tag, only
whether it can roll (`SpawnTag.can_roll`), never a number. The numbers come from a separate source, `ModWeights`, keyed by mod
and by Craft of Exile's class of bases, with its provenance.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class StatRange:
    """One stat of a mod and the range its value rolls in."""

    id: str
    min: int
    max: int


@dataclass(frozen=True, slots=True)
class SpawnTag:
    """A base tag and whether the mod can roll on a base whose first matching tag it is (the export's weight 1 or 0)."""

    tag: str
    can_roll: bool


@dataclass(frozen=True, slots=True)
class Mod:
    """One mod (one tier of one group) of the item, misc (jewel), crafted or desecrated domain, prefix or suffix."""

    id: str
    name: str
    text: str | None
    type: str
    groups: tuple[str, ...]
    domain: str
    generation_type: str
    required_level: int
    stats: tuple[StatRange, ...]
    is_essence_only: bool
    spawn_tags: tuple[SpawnTag, ...]
    adds_tags: tuple[str, ...]
    implicit_tags: tuple[str, ...]
    grants_skill_gems: tuple[str, ...]

    def can_roll_on(self, tags: tuple[str, ...] | frozenset[str]) -> bool:
        """Whether the mod can roll on a base with `tags`: the first of its spawn tags the base has decides; none, it cannot."""
        for spawn in self.spawn_tags:
            if spawn.tag in tags:
                return spawn.can_roll
        return False


@dataclass(frozen=True, slots=True)
class BaseItem:
    """A base item type. `tags` keep their order; `implicits` are mod ids; `requirements` are level, str, dex, int (0 if none).

    `implicit_tags` are the tags its implicit mods add (their `adds_tags`, in order, each once): Grasping Mail's "Can roll Ring
    Modifiers" adds `ring`, `genesis_tree_caster` and `genesis_tree_minion`. Which mods can roll on the base is read on `tags` and
    these together (`mod_weight.can_roll_by_item_tags`).
    """

    id: str
    name: str
    item_class: str
    domain: str
    drop_level: int
    tags: tuple[str, ...]
    implicits: tuple[str, ...]
    release_state: str
    requirements: tuple[int, int, int, int]
    inventory_size: tuple[int, int]  # width, height: the grid size, which caps augment sockets
    implicit_tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ItemClass:
    """An item class by its id (the `item_class` of a base), with its display name and category id."""

    id: str
    name: str
    category_id: str | None


@dataclass(frozen=True, slots=True)
class ModPool:
    """One entry of `mods_by_base`: an item class (by display name), a set of base tags, the bases that have them, and the mod
    ids that can roll there per generation type (`prefix`, `suffix`, `corrupted`, ...), plus the conditional mods."""

    item_class_name: str
    tags: tuple[str, ...]
    bases: tuple[str, ...]
    mods: Mapping[str, tuple[str, ...]]
    conditional_mods: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AugmentStat:
    id: str
    local: bool


@dataclass(frozen=True, slots=True)
class AugmentEffect:
    """What an augment gives in one category of items (`Body Armour`, `Martial Weapon`, ...)."""

    category: str
    targets: tuple[str, ...]
    stats: tuple[AugmentStat, ...]
    stat_text: tuple[str, ...]
    bonded_stats: tuple[AugmentStat, ...]
    bonded_stat_text: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Augment:
    """A rune, soul core, idol or other augment, keyed by its base item id."""

    id: str
    type_id: str
    type_name: str
    required_level: int | None
    limit: str | None
    effects: tuple[AugmentEffect, ...]


@dataclass(frozen=True, slots=True)
class TranslationCondition:
    min: int | None
    max: int | None
    negated: bool | None


@dataclass(frozen=True, slots=True)
class TranslationLine:
    """One English wording of a stat translation, used when every condition holds for its stats' values."""

    string: str
    format: tuple[str, ...]
    conditions: tuple[TranslationCondition, ...]
    index_handlers: tuple[tuple[str, ...], ...]


@dataclass(frozen=True, slots=True)
class StatTranslation:
    """How a set of stat ids reads in English, and the trade site's stat ids for it."""

    ids: tuple[str, ...]
    lines: tuple[TranslationLine, ...]
    trade_stat_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WeightProvenance:
    """Where weights come from: `kind` ("absolute" for Craft of Exile's: `mod_weight.craft_of_exile_absolute`), the source's name,
    its data patch and date."""

    kind: str
    source: str
    data_patch: str
    date: str


@dataclass(frozen=True, slots=True)
class WeightClass:
    """One class of bases of the weight source (Craft of Exile's: e.g. the dexterity body armours), all of one item class,
    and the weight of every mod that can roll on them."""

    id: int
    item_class: str
    bases: tuple[str, ...]
    weights: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class ModWeights:
    """The weights of mods, per class of bases, with their provenance. A base is in at most one class."""

    provenance: WeightProvenance
    classes: Mapping[int, WeightClass]
    class_of_base: Mapping[str, int]
    dropped: Mapping[str, int]  # what of the source was not matched, by reason, with its count

    def weight(self, mod_id: str, base_id: str) -> int | None:
        """The weight of `mod_id` on `base_id`, or None when the source gives none (the base or the mod is not in it).

        Not gated by `Mod.can_roll_on`: Craft of Exile also weighs mods that only a warping rune, an implicit or the Genesis Tree
        lets roll (spawn tags `destruction`, `ring`, `genesis_tree_caster`, ...), which the base's own tags refuse. The item model
        decides: the tags say whether a mod can roll, this figure how often (`mod_weight.can_roll_by_item_tags`); None means it is
        never drawn (`mod_weight.no_weight_not_drawn`).
        """
        class_id = self.class_of_base.get(base_id)
        if class_id is None:
            return None
        return self.classes[class_id].weights.get(mod_id)


@dataclass(frozen=True, slots=True)
class Essence:
    """An essence or an alloy (`is_alloy`), keyed by the repoe-fork base id of its item, with its tier as the source names it
    (`Lesser`, `Normal`, `Greater`, `Perfect`, `Corrupted`, `Alloy`) and, per item class, the mods it gives there in the
    source's order. Several mods for one class are the alternatives the source lists (see `essences.py`)."""

    id: str
    name: str
    tier: str
    is_alloy: bool
    mods: Mapping[str, tuple[str, ...]]

    def mods_for(self, item_class: str) -> tuple[str, ...]:
        """The mods this essence gives on `item_class`, or () when it does not apply there."""
        return self.mods.get(item_class, ())


_NONE: Mapping = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class GameData:
    """Everything normalized for one pin; the mappings are read-only and keep file order."""

    version: str
    mods: Mapping[str, Mod]
    base_items: Mapping[str, BaseItem]
    item_classes: Mapping[str, ItemClass]
    tags: tuple[str, ...]
    mod_pools: tuple[ModPool, ...]
    augments: Mapping[str, Augment]
    stat_translations: tuple[StatTranslation, ...]
    weights: ModWeights
    essences: Mapping[str, Essence] = _NONE  # the 82 essences of 0.5.5.5, from Craft of Exile's file (#1855)
    alloys: Mapping[str, Essence] = _NONE  # the 13 Verisium alloys (league craft of 0.5, not planned yet)

    def essence_mods(self, essence_id: str, base_id: str) -> tuple[str, ...]:
        """The mods essence (or alloy) `essence_id` gives on base `base_id`, or () when it gives none there.

        An essence id that is neither an essence nor an alloy is a `KeyError`; so is an unknown base.
        """
        essence = self.essences.get(essence_id) or self.alloys.get(essence_id)
        if essence is None:
            raise KeyError(f"no essence or alloy {essence_id!r}")
        base = self.base_items.get(base_id)
        if base is None:
            raise KeyError(f"no base item {base_id!r}")
        return essence.mods_for(base.item_class)


def conflicts(a: Mod, b: Mod) -> bool:
    """Whether two mods exclude each other: they share any group. A mod with no group conflicts with nothing."""
    return not set(a.groups).isdisjoint(b.groups)
