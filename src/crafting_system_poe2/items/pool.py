"""The pool of an item: the mods a random add can roll on it now, each with its weight.

A mod is in the pool of an item when all of these hold:

- it is a prefix or a suffix of the base's own domain (`item` for equipment, `misc` for jewels), not essence-only: a crafted mod
  comes from an essence, a desecrated one from a reveal, never from a random add;
- the base's tags let it roll (`Mod.can_roll_on`);
- its required level is at most the item level (`mod_tier.item_level_gate`);
- it shares no mod group with a mod already on the item, crafted, fractured and desecrated mods included;
- its side has a free slot (an unrevealed desecrated slot takes one), by the item's capacity with its limit raises.

Its weight is `ModWeights.weight(mod_id, base_id)`: Craft of Exile's figure of the pinned data patch, taken as the weight
(`mod_weight.craft_of_exile_absolute`, the owner's decision of 2026-12-03). Where Craft of Exile weighs a pair the base's tags refuse
(#1846: the tags of a socket-bound augment such as chronomancy on boots, or of the Genesis Tree), the base's tags win: the mod is not
in the pool (`weighted_but_refused` lists them). A mod the tags admit but Craft of Exile does not weigh (or weighs 0) is not drawn
either; `Pool.unweighted` lists it, so a gap of the weights is seen, never read as a weight.

The pool does not read corruption, sanctification or mirroring: whether an action may add to such an item is the action's rule.
"""

from dataclasses import dataclass

from crafting_system_poe2.data import GameData
from crafting_system_poe2.rules import get_rule

from .model import Item, Side, base_of

WEIGHTS = get_rule("mod_weight.craft_of_exile_absolute")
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
    taken = item.groups(data)
    open_sides = {side for side in Side if item.free(data, side) > 0}
    entries = []
    unweighted = []
    for mod in data.mods.values():
        if mod.domain != base.domain or mod.is_essence_only or mod.generation_type not in (Side.PREFIX.value, Side.SUFFIX.value):
            continue
        side = Side(mod.generation_type)
        if side not in open_sides or mod.required_level > item.item_level or not mod.can_roll_on(base.tags):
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


def weighted_but_refused(data: GameData, base_id: str) -> tuple[str, ...]:
    """The mods of the base's own domain that Craft of Exile weighs on `base_id` and the base's tags refuse (#1846, first kind); the
    pool drops each of them. Sorted. Desecrated mods (#1846, second kind) are not counted: no random add draws them."""
    base = base_of(data, base_id)
    class_id = data.weights.class_of_base.get(base_id)
    if class_id is None:
        return ()
    return tuple(
        sorted(
            mod_id
            for mod_id, weight in data.weights.classes[class_id].weights.items()
            if weight and data.mods[mod_id].domain == base.domain and not data.mods[mod_id].can_roll_on(base.tags)
        )
    )
