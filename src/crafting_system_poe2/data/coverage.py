"""How far the weights cover the mods: every pair of an item-domain affix and a base it can roll on, with or without a weight.

A pair counts when the base is an item-domain base that drops (`release_state` "released") and the mod is an item-domain prefix
or suffix that can roll on it by its spawn tags. A pair with no weight is unmatched; a weight on a pair the spawn tags say cannot
roll is listed apart (the two sources disagree there). Desecrated and crafted mods are not counted: they are not drawn by base
spawn tags (the Well of Souls and essences place them).
"""

from collections import Counter
from dataclasses import dataclass

from .model import GameData

COUNTED_DOMAIN = "item"
COUNTED_RELEASE = "released"


@dataclass(frozen=True)
class WeightCoverage:
    rollable: int  # pairs of (mod, base) that can roll
    weighted: int  # of those, the pairs with a weight
    unweighted: tuple[tuple[str, str], ...]  # (mod id, base id) that can roll and have no weight
    weighted_not_rollable: tuple[tuple[str, str], ...]  # (mod id, base id) with a weight the spawn tags say cannot roll

    def unweighted_by_item_class(self, data: GameData) -> Counter:
        return Counter(data.base_items[base].item_class for _, base in self.unweighted)

    def unweighted_mods(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(mod for mod, _ in self.unweighted))

    def unweighted_on_classed_bases(self, data: GameData) -> tuple[tuple[str, str], ...]:
        """The unweighted pairs whose base is in a class of the weight source: a mod the source misses on a base it knows."""
        return tuple(pair for pair in self.unweighted if pair[1] in data.weights.class_of_base)

    def mods_with_no_weight_anywhere(self, data: GameData) -> tuple[str, ...]:
        """The unweighted mods that have no weight on any base at all."""
        weighted = {mod for weight_class in data.weights.classes.values() for mod in weight_class.weights}
        return tuple(mod for mod in self.unweighted_mods() if mod not in weighted)


def weight_coverage(data: GameData) -> WeightCoverage:
    mods = [mod for mod in data.mods.values() if mod.domain == COUNTED_DOMAIN]
    rollable = weighted = 0
    unweighted = []
    weighted_not_rollable = []
    for base in data.base_items.values():
        if base.domain != COUNTED_DOMAIN or base.release_state != COUNTED_RELEASE:
            continue
        tags = frozenset(base.tags)
        for mod in mods:
            weight = data.weights.weight(mod.id, base.id)
            if mod.can_roll_on(tags):
                rollable += 1
                if weight is None:
                    unweighted.append((mod.id, base.id))
                else:
                    weighted += 1
            elif weight is not None:
                weighted_not_rollable.append((mod.id, base.id))
    return WeightCoverage(rollable, weighted, tuple(unweighted), tuple(weighted_not_rollable))
