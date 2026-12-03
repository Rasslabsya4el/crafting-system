"""The floor of a Greater or Perfect orb: a cut of an item's pool by the mod's required level (`currency_tier.floors`).

Per mod type (a tier ladder: the mod `type`, side and domain, as `items.tiers` counts them), the mods of the pool whose required
level is at least the floor stay; when none of the ladder's mods in the pool reaches the floor, the best of them (the highest
required level; every one of them, should two share it) stays instead (`currency_tier.best_tier_stays`). The pool has already
dropped what the item level, the tags, the item's mod groups and its free sides refuse, so "the tiers the item's level allows"
are the ladder's mods in the pool. Each kept mod keeps its weight (`currency_tier.floor_keeps_weights`, an assumed claim).

A ladder's mod that Craft of Exile does not weigh is in `Pool.unweighted`, not in the entries, so it can be no ladder's best tier
here; the cut keeps `unweighted` as it is.
"""

from collections import defaultdict

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Pool, PoolEntry
from crafting_system_poe2.rules import get_rule

FLOORS = get_rule("currency_tier.floors")
BEST_TIER_STAYS = get_rule("currency_tier.best_tier_stays")
FLOOR_KEEPS_WEIGHTS = get_rule("currency_tier.floor_keeps_weights")


def floored(data: GameData, found: Pool, floor: int | None) -> Pool:
    """`found` cut by `floor` (a minimum modifier level); None is no floor, the pool as it is. Entries keep the pool's order."""
    if floor is None:
        return found
    ladders: dict[tuple[str, str, str], list[PoolEntry]] = defaultdict(list)
    for entry in found.entries:
        mod = data.mods[entry.mod_id]
        ladders[(mod.type, mod.generation_type, mod.domain)].append(entry)
    kept: set[str] = set()
    for entries in ladders.values():
        levels = {entry.mod_id: data.mods[entry.mod_id].required_level for entry in entries}
        above = [mod_id for mod_id, level in levels.items() if level >= floor]
        if above:
            kept.update(above)
        else:
            best = max(levels.values())
            kept.update(mod_id for mod_id, level in levels.items() if level == best)
    return Pool(tuple(entry for entry in found.entries if entry.mod_id in kept), found.unweighted)
