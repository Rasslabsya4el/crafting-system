"""How far the weights cover the mods: every pair of a drawn affix and a base it can roll on, with or without a weight.

A pair counts when the base drops (`release_state` "released"), is not a placeholder (`is_placeholder`: the "Random X" gamble
bases of item class HiddenItem and the `[DNT]` bases, which the game never hands out as items to craft, #1847) and is of a counted
domain (`item`: equipment; `misc`: the jewels, #1858), and the mod is a prefix or suffix of the base's own domain that can roll on it
by its spawn tags, read on the base's tags and the tags its implicits add (`mod_weight.can_roll_by_item_tags`; a warping rune's tags
are an item's, not a base's, so not read here). A pair with no weight is unmatched (`mod_weight.no_weight_not_drawn`: never drawn);
a weight on a pair the spawn tags say cannot roll is listed apart (the two sources disagree there; the tags win). Desecrated and
crafted mods are not counted: they are not drawn by base spawn tags (the Well of Souls and essences place them).
"""

from collections import Counter
from dataclasses import dataclass, field

from .model import BaseItem, GameData

COUNTED_DOMAINS = ("item", "misc")
COUNTED_RELEASE = "released"
PLACEHOLDER_CLASS = "HiddenItem"
PLACEHOLDER_PREFIX = "[DNT]"


def is_placeholder(base: BaseItem) -> bool:
    """Whether the base is a placeholder of the export, not an item to craft: a "Random X" gamble base or a `[DNT]` base."""
    return base.item_class == PLACEHOLDER_CLASS or base.name.startswith(PLACEHOLDER_PREFIX)


@dataclass(frozen=True)
class WeightCoverage:
    rollable: int  # pairs of (mod, base) that can roll
    weighted: int  # of those, the pairs with a weight
    unweighted: tuple[tuple[str, str], ...]  # (mod id, base id) that can roll and have no weight
    weighted_not_rollable: tuple[tuple[str, str], ...]  # (mod id, base id) with a weight the spawn tags say cannot roll
    by_domain: dict[str, tuple[int, int]] = field(default_factory=dict)  # per counted domain: (rollable, weighted)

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
    mods_by_domain = {domain: [mod for mod in data.mods.values() if mod.domain == domain] for domain in COUNTED_DOMAINS}
    counts = {domain: [0, 0] for domain in COUNTED_DOMAINS}
    unweighted = []
    weighted_not_rollable = []
    for base in data.base_items.values():
        if base.domain not in mods_by_domain or base.release_state != COUNTED_RELEASE or is_placeholder(base):
            continue
        tags = frozenset(base.tags).union(base.implicit_tags)
        count = counts[base.domain]
        for mod in mods_by_domain[base.domain]:
            weight = data.weights.weight(mod.id, base.id)
            if mod.can_roll_on(tags):
                count[0] += 1
                if weight is None:
                    unweighted.append((mod.id, base.id))
                else:
                    count[1] += 1
            elif weight is not None:
                weighted_not_rollable.append((mod.id, base.id))
    return WeightCoverage(
        rollable=sum(c[0] for c in counts.values()),
        weighted=sum(c[1] for c in counts.values()),
        unweighted=tuple(unweighted),
        weighted_not_rollable=tuple(weighted_not_rollable),
        by_domain={domain: (c[0], c[1]) for domain, c in counts.items()},
    )
