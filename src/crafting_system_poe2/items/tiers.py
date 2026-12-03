"""The tier of a mod on a base, counted from the game data (copied from PoE1's `items/tiers.py`, reworked).

The data has no tier field, so the tier is counted here. A tier ladder is the mods of one mod `type`, one generation type and one
domain that can roll on the base (`Mod.can_roll_on` with the base's tags); `mod_tier.ladder_scope` names those fields. Inside a
ladder the tier of a mod is the best tier (`mod_tier.numbering`: tier 1) plus the number of mods of the ladder with a strictly
higher required level, so tier 1 is the highest required level (`mod_tier.item_level_gate`: better tiers need higher levels). A
tier does not depend on the item level.

A ladder is read on the base's own tags alone: Craft of Exile weighs some mods on bases whose tags refuse them (#1846: the tags of a
socket-bound augment or the Genesis Tree), and those mods have no tier here, as they have no place in the pool (`pool.py`).
A regular jewel's mods are each one mod of its type, so each is tier 1: regular jewels have no tier ladders in PoE2.
"""

from collections import defaultdict
from collections.abc import Mapping
from types import MappingProxyType

from crafting_system_poe2.data import GameData, Mod
from crafting_system_poe2.rules import get_rule

from .errors import TierError, UnknownBaseError, UnknownModError

NUMBERING = get_rule("mod_tier.numbering")
SCOPE = get_rule("mod_tier.ladder_scope")
SCOPE_FIELDS = tuple(SCOPE.value["fields"])

_TABLE_LIMIT = 32
# (id(data), base_id) -> (data, table). Holding `data` keeps its id from being reused while cached. Not thread-safe: one planning
# process reads it from one thread.
_TABLES: dict[tuple[int, str], tuple[GameData, Mapping[str, int]]] = {}


def ladder_key(mod: Mod) -> tuple[str, ...]:
    """The ladder a mod is a rung of: the fields `mod_tier.ladder_scope` names (its mod type, generation type and domain)."""
    return tuple(getattr(mod, name) for name in SCOPE_FIELDS)


def tier_table(data: GameData, base_id: str) -> Mapping[str, int]:
    """The tier of every mod that can roll on the base `base_id` by its tags, by mod id; read-only and cached per data and base."""
    key = (id(data), base_id)
    hit = _TABLES.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    table = _compute_tier_table(data, base_id)
    if key not in _TABLES and len(_TABLES) >= _TABLE_LIMIT:
        del _TABLES[next(iter(_TABLES))]
    _TABLES[key] = (data, table)
    return table


def _compute_tier_table(data: GameData, base_id: str) -> Mapping[str, int]:
    base = data.base_items.get(base_id)
    if base is None:
        raise UnknownBaseError(f"base {base_id} is not in the game data")
    ladders: dict[tuple[str, ...], list[Mod]] = defaultdict(list)
    for mod in data.mods.values():
        if mod.can_roll_on(base.tags):
            ladders[ladder_key(mod)].append(mod)
    best = NUMBERING.value["best"]
    table: dict[str, int] = {}
    for ladder in ladders.values():
        levels = [mod.required_level for mod in ladder]
        for mod in ladder:
            table[mod.id] = best + sum(level > mod.required_level for level in levels)
    return MappingProxyType(table)


def mod_tier(data: GameData, base_id: str, mod_id: str) -> int:
    """The tier of `mod_id` on `base_id`; `TierError` when its tags refuse it there, `UnknownModError` when it is not in the data."""
    table = tier_table(data, base_id)
    if mod_id not in data.mods:
        raise UnknownModError(f"mod {mod_id} is not in the game data")
    if mod_id not in table:
        raise TierError(f"mod {mod_id} has no tier on base {base_id}: the base's tags do not let it roll there")
    return table[mod_id]


def ladder(data: GameData, base_id: str, mod_id: str) -> tuple[tuple[str, int, int], ...]:
    """The tier ladder of `mod_id` on `base_id`: (mod id, tier, required level) of each rung, best tier first."""
    mod_tier(data, base_id, mod_id)
    table = tier_table(data, base_id)
    key = ladder_key(data.mods[mod_id])
    rungs = [(other, tier, data.mods[other].required_level) for other, tier in table.items() if ladder_key(data.mods[other]) == key]
    return tuple(sorted(rungs, key=lambda rung: (rung[1], rung[0])))


def top_tier(data: GameData, base_id: str, mod_id: str, item_level: int) -> int | None:
    """The best tier of the ladder of `mod_id` that an item of `item_level` can roll (`mod_tier.item_level_gate`); None when none."""
    tiers = [tier for _, tier, level in ladder(data, base_id, mod_id) if level <= item_level]
    return min(tiers) if tiers else None
