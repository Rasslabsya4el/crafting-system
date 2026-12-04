"""One random add: the mods an orb can add to an item, each with its weight, cut by the orb's floor, and optionally lumped.

The draw is by Craft of Exile's weights (`items.pool`, `mod_weight.craft_of_exile_absolute`) among the pool's mods, cut by the
floor (`floor.py`, `currency_tier.floors`; a plain orb has none).

Lumping (`lump`): a caller that tells mods apart only by their side, their mod groups and a key of its own (the planner: the
requirements a mod meets, `abstraction.state`) may pass that key; the mods of the pool with one side, one set of groups and one key
are then one draw, of their summed weight, under the first of them in the pool's order. That is exact for such a caller: every later
draw reads of an added mod only its side (the free slots) and its groups (the pool drops the groups an item holds), and a removal
reads only how many removable mods there are. Without `lump`, every mod is a draw of its own.

The pool of an item depends only on its base, item level, warping tags, the groups it holds, the tags its explicit mods add
(`mod_weight.explicit_mods_add_tags`, #1988) and the sides with a free slot (`items.pool`), so it is kept per data and per those,
and not built again for an item that shares them.

A draw is one piece of an action's making: `draws` reports it to the run's net when a caller asks one (`budget.asking`, the planner's
walk under a time or memory limit, #1905), which ends the making at the limit (`budget.NetReached`); nothing outside such a caller.
"""

from collections.abc import Callable, Hashable
from typing import Any

from crafting_system.budget import allowed

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, Pool, Side, pool

from .floor import floored

Lump = Callable[[str], Hashable]
_POOLS: dict[int, tuple[GameData, dict]] = {}
_KEPT_DATA = 4  # results for this many data objects at most are kept
_MISSING = object()


def kept(data: GameData, key: Hashable, compute: Callable[[], Any], *, limit: int = 100_000) -> Any:
    """`compute()`, kept per `data` (by identity) and `key`: the same key on the same data gives the result computed first. At most
    `limit` results of one data are kept (all are dropped past it), so a long-lived process does not grow without end."""
    held = _POOLS.get(id(data))
    if held is None or held[0] is not data:
        if len(_POOLS) >= _KEPT_DATA:
            _POOLS.clear()
        held = (data, {})
        _POOLS[id(data)] = held
    found = held[1].get(key, _MISSING)
    if found is _MISSING:
        found = compute()
        if len(held[1]) >= limit:
            held[1].clear()
        held[1][key] = found
    return found


def pool_of(data: GameData, item: Item, floor: int | None = None) -> Pool:
    """`items.pool(data, item)` cut by `floor`, kept for items of one base, item level, warping tags, groups, added tags and open
    sides (see the module docstring)."""
    open_sides = tuple(side for side in Side if item.free(data, side) > 0)
    key = ("pool", item.base_id, item.item_level, item.raised.tags, item.groups(data), item.added_tags(data), open_sides, floor)
    return kept(data, key, lambda: floored(data, pool(data, item), floor))


def draws(data: GameData, drawn_on: Item, floor: int | None, lump: Lump | None = None) -> str | list[tuple[str, int]]:
    """(mod id, weight) of each draw an orb of `floor` can add to `drawn_on`, lumped by `lump` (see the module docstring), or the
    reason when there is none. One piece of work of the run's net (see the module docstring)."""
    allowance = allowed()
    if allowance is not None:
        allowance.tick()
    drawn_on.validate(data)
    found = pool_of(data, drawn_on, floor)
    entries = found.entries
    if lump is None:
        found_draws = [(entry.mod_id, entry.weight) for entry in entries]
    else:
        lumped: dict[tuple, list] = {}
        for entry in entries:
            key = (entry.side, data.mods[entry.mod_id].groups, lump(entry.mod_id))
            if key in lumped:
                lumped[key][1] += entry.weight
            else:
                lumped[key] = [entry.mod_id, entry.weight]
        found_draws = [(mod_id, weight) for mod_id, weight in lumped.values()]
    if found_draws:
        return found_draws
    reason = f"no mod can roll on this {drawn_on.rarity} item (item level {drawn_on.item_level})"
    return reason + (f"; admitted but not weighed: {', '.join(found.unweighted)}" if found.unweighted else "")
