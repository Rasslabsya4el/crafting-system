"""What a start bought as a wider item changes against the item the plan's chances are of (#1956, OR-7, OR-15).

A start item with no market of its own is priced and searched as a wider item (`prices.trade_pricing.wider_specs`: any rarity but unique,
an open item level, any base of the category). The page names the start by the item it searches and buys (#937); the plan's chances are
worked out on the target's start item. One line says what the difference does to the mods that can roll, read from the game data:
the rarity (the first orbs make the item the start's rarity, and the plan pays them, OR-43), the item level (mods an item below the
plan's level cannot have, mods that join the pool above it) and the base (bases of the kind whose pool is not the plan base's).
"""

from __future__ import annotations

from crafting_system.actions import drawable_mod_ids
from crafting_system.actions.pool import item_tags
from crafting_system.data import GameData
from crafting_system.items import spawn_weight
from crafting_system.items.model import MAX_ITEM_LEVEL, MIN_ITEM_LEVEL, Item
from crafting_system.prices import BuySpec

ANY_RARITY = "nonunique"  # the trade site's word for an item of any rarity but unique


def _pool(data: GameData, item: Item, level: int, base_id: str | None = None) -> frozenset[str]:
    """The ids of the mods a draw could give `item` at item level `level` (and on `base_id`, when given), with no mod held."""
    return drawable_mod_ids(data, item.changed(data, item_level=level, base_id=base_id or item.base_id, mods=(), veil_offer=(), implicits=()))


def _mods(count: int) -> str:
    return f"{count} mod{'' if count == 1 else 's'}"


def _wanted(mods: frozenset[str], wanted: frozenset[str]) -> str:
    count = len(mods & wanted)
    return "none of them a wanted mod" if not count else f"{count} of them a tier of a wanted mod"


NAMED_BASES = 8  # the bases of another pool a line names, the rest counted


def _direction(data: GameData, start: Item, pool: frozenset[str], gained: frozenset[str], wanted: frozenset[str]) -> str:
    """Which way the mods a higher item level adds move the plan's chances, where the data tells it (#2124): none of them wanted, so a
    wanted mod of each side they join rolls less often, by the share of that side's weight they hold. "" where a gained mod is wanted (the
    way is then the plan's to work out) or no wanted mod shares their side."""
    if gained & wanted:
        return ""
    tags = item_tags(data, start)
    said = []
    for side in ("prefix", "suffix"):
        have = [data.mods[mod] for mod in pool if mod in data.mods and data.mods[mod].generation_type == side]
        new = [data.mods[mod] for mod in gained if mod in data.mods and data.mods[mod].generation_type == side]
        if not new or not any(mod.id in wanted for mod in have):
            continue
        old_weight, new_weight = sum(spawn_weight(mod, tags) for mod in have), sum(spawn_weight(mod, tags) for mod in new)
        if old_weight and new_weight:
            said.append(f"a wanted {side} rolls less often (the added {side}es hold ≈{100 * new_weight / (old_weight + new_weight):.0f}% of the {side}es' weight)")
    return f": on such an item {' and '.join(said)}, so the plan's chances are a little high for it" if said else ""


def wider_changes(data: GameData, start: Item, spec: BuySpec, planned: str | None = None, wanted: frozenset[str] = frozenset()) -> str:
    """One line: what buying `spec` instead of `start` changes for the plan, or that it changes nothing the chances depend on.

    `start` is the item the plan works on (`Target.start_item`); `spec` is the search the price was taken with (`searched_spec`). `planned` names
    the plan's item where no other line of the step does; `wanted` are the ids of the target's wanted mods at any tier: each count of mods the
    item level adds or takes says how many of them are wanted, which is what moves the plan's chances (crafter on R12).
    """
    parts: list[str] = []
    rarity = start.rarity.value
    if spec.rarity != rarity:
        bought = "any rarity" if spec.rarity == ANY_RARITY else spec.rarity.capitalize()
        parts.append(f"{bought}: the plan's first orbs make it {rarity.capitalize()} whatever it is, and their cost is counted")
    level = start.item_level
    pool = _pool(data, start, level)
    low = spec.item_level_min if spec.item_level_min is not None else MIN_ITEM_LEVEL  # a search with no lower end finds any level
    high = spec.item_level_max if spec.item_level_max is not None else MAX_ITEM_LEVEL
    if low < level:
        lost = pool - _pool(data, start, low)
        if lost:
            needs = sorted({data.mods[mod].required_level for mod in lost if mod in data.mods})
            need = str(needs[0]) if len(needs) == 1 else f"s {needs[0]} to {needs[-1]}"  # "item level 84", "item levels 76 to 84"
            parts.append(f"an item of level {low} to {level - 1} lacks up to {_mods(len(lost))} of the plan's pool (they need item level{'' if len(needs) > 1 else ' '}{need}; {_wanted(lost, wanted)})")
    if high > level:
        gained = _pool(data, start, high) - pool
        if gained:
            first = min(data.mods[mod].required_level for mod in gained if mod in data.mods)
            parts.append(
                f"at item level {first} or more the pool gains up to {_mods(len(gained))} ({_wanted(gained, wanted)}), which the plan's chances do not count"
                + _direction(data, start, pool, gained, wanted)
            )
    if spec.base_type is None:
        own = data.base_items[start.base_id]
        others = [
            base.id
            for base in data.base_items.values()
            if base.id != own.id and base.item_class == own.item_class and base.domain == own.domain
        ]
        apart = [base_id for base_id in others if _pool(data, start, level, base_id) != pool]
        if not others:
            parts.append("any base: the game data holds no other base of the kind")
        elif apart:  # named, so a player can leave them out of his search (#2124: "3 of the 48 other bases" named none)
            names = sorted({data.base_items[base_id].name for base_id in apart})
            said = ", ".join(names[:NAMED_BASES]) + (f" and {len(names) - NAMED_BASES} more" if len(names) > NAMED_BASES else "")
            parts.append(f"any base: another base has its own implicit, and these have another mod pool, so buy none of them: {said}")
        else:
            parts.append("any base: another base has its own implicit and the same mod pool")
    head = "what the wider item changes" + (f" against the item the plan is worked out on, {planned}" if planned else "") + ": "
    return head + ("; ".join(parts) if parts else "nothing the plan's chances depend on")
