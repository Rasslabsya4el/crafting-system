"""The pool of an item: the mods a random add can roll on it now, each with its weight.

A mod is in the pool of an item when all of these hold:

- it is a prefix or a suffix of the base's own domain (`item` for equipment, `misc` for jewels), not essence-only: a crafted mod
  comes from an essence, a desecrated one from a reveal, never from a random add;
- the item's tags let it roll (`Mod.can_roll_on` on `Item.tags`: the base's tags, those its implicits add, those of its warping
  runes, and those its explicit mods add, `mod_weight.can_roll_by_item_tags`, `mod_weight.explicit_mods_add_tags`: on an Attuned
  Wand holding a cold spell damage prefix, which adds `no_fire_spell_mods`, no ignite chance suffix rolls, #1988);
- its required level is at most the item level (`mod_tier.item_level_gate`);
- it shares no mod group with a mod already on the item, crafted, fractured and desecrated mods included;
- its side has a free slot (an unrevealed desecrated slot takes one), by the item's capacity with its limit raises.

Its weight is `ModWeights.weight(mod_id, base_id)`: Craft of Exile's figure of the pinned data patch, taken as the weight
(`mod_weight.craft_of_exile_absolute`, the owner's decision of 2026-12-03). The tags decide whether it can roll, Craft of Exile how
often (`mod_weight.can_roll_by_item_tags`): where Craft of Exile weighs a pair the item's tags refuse (#1846: chronomancy on boots
with no Uhtred's Sidereus socketed, the Genesis Tree's tags), the mod is not in the pool (`weighted_but_refused` lists them). A mod
the tags admit but Craft of Exile does not weigh (or weighs 0) is not drawn either (`mod_weight.no_weight_not_drawn`, #1847: every
mod of a trap); `Pool.unweighted` lists it, so a gap of the weights is seen, never read as a weight.

The pool does not read corruption, sanctification or mirroring: whether an action may add to such an item is the action's rule.
"""

from dataclasses import dataclass

from crafting_system_poe2.data import GameData
from crafting_system_poe2.rules import get_rule

from .model import Item, LimitRaise, Side, base_of, item_tags

WEIGHTS = get_rule("mod_weight.craft_of_exile_absolute")
CAN_ROLL = get_rule("mod_weight.can_roll_by_item_tags")
ADDED_TAGS = get_rule("mod_weight.explicit_mods_add_tags")
NO_WEIGHT = get_rule("mod_weight.no_weight_not_drawn")
LEVEL_GATE = get_rule("mod_tier.item_level_gate")


@dataclass(frozen=True, slots=True)
class PoolEntry:
    """One mod of a pool, its side and its weight."""

    mod_id: str
    side: Side
    weight: int


@dataclass(frozen=True, slots=True)
class Pool:
    """The mods an add can roll on an item, sorted by side then mod id, and the mods admitted by every rule but missing a weight."""

    entries: tuple[PoolEntry, ...]
    unweighted: tuple[str, ...]

    def weights(self, side: Side | None = None) -> dict[str, int]:
        """Mod id to weight, of one side or of both."""
        return {entry.mod_id: entry.weight for entry in self.entries if side is None or entry.side is side}

    def total(self, side: Side | None = None) -> int:
        return sum(self.weights(side).values())


def pool(data: GameData, item: Item) -> Pool:
    """The pool of `item` on `data` (the item is validated first)."""
    item.validate(data)
    base = base_of(data, item.base_id)
    tags = item.tags(data)
    taken = item.groups(data)
    open_sides = {side for side in Side if item.free(data, side) > 0}
    entries = []
    unweighted = []
    for mod in data.mods.values():
        if mod.domain != base.domain or mod.is_essence_only or mod.generation_type not in (Side.PREFIX.value, Side.SUFFIX.value):
            continue
        side = Side(mod.generation_type)
        if side not in open_sides or mod.required_level > item.item_level or not mod.can_roll_on(tags):
            continue
        if not taken.isdisjoint(mod.groups):
            continue
        weight = data.weights.weight(mod.id, item.base_id)
        if weight:
            entries.append(PoolEntry(mod.id, side, weight))
        else:
            unweighted.append(mod.id)
    entries.sort(key=lambda entry: (entry.side.value, entry.mod_id))
    return Pool(tuple(entries), tuple(sorted(unweighted)))


def weighted_but_refused(data: GameData, base_id: str, raised: LimitRaise = LimitRaise()) -> tuple[str, ...]:  # noqa: B008
    """The mods of the base's own domain that Craft of Exile weighs on `base_id` and the item's tags (with the warping runes of
    `raised`) refuse (#1846, `mod_weight.can_roll_by_item_tags`); the pool drops each of them. Sorted. Desecrated mods are not
    counted: no random add draws them."""
    base = base_of(data, base_id)
    tags = item_tags(data, base_id, raised)
    class_id = data.weights.class_of_base.get(base_id)
    if class_id is None:
        return ()
    return tuple(
        sorted(
            mod_id
            for mod_id, weight in data.weights.classes[class_id].weights.items()
            if weight and data.mods[mod_id].domain == base.domain and not data.mods[mod_id].can_roll_on(tags)
        )
    )
