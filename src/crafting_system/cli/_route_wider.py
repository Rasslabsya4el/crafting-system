"""What a start bought as a wider item changes against the item the plan's chances are of (#1956, OR-7, OR-15).

A start item with no market of its own is priced and searched as a wider item (`prices.trade_pricing.wider_specs`: any rarity but unique,
an open item level, any base of the category). The page names the start by the item it searches and buys (#937); the plan's chances are
worked out on the target's start item. One line says what the difference does to the mods that can roll, read from the game data:
the rarity (the first orbs make the item the start's rarity, and the plan pays them, OR-43), the item level (mods an item below the
plan's level cannot have, mods that join the pool above it) and the base (bases of the kind whose pool is not the plan base's).
"""

from __future__ import annotations

from crafting_system.actions.pool import drawable_mod_ids
from crafting_system.data import GameData
from crafting_system.items.model import MAX_ITEM_LEVEL, MIN_ITEM_LEVEL, Item
from crafting_system.prices import BuySpec

ANY_RARITY = "nonunique"  # the trade site's word for an item of any rarity but unique


def _pool(data: GameData, item: Item, level: int, base_id: str | None = None) -> frozenset[str]:
    """The ids of the mods a draw could give `item` at item level `level` (and on `base_id`, when given), with no mod held."""
    return drawable_mod_ids(data, item.changed(data, item_level=level, base_id=base_id or item.base_id, mods=(), veil_offer=(), implicits=()))


def _mods(count: int) -> str:
    return f"{count} mod{'' if count == 1 else 's'}"


def wider_changes(data: GameData, start: Item, spec: BuySpec) -> str:
    """One line: what buying `spec` instead of `start` changes for the plan, or that it changes nothing the chances depend on.

    `start` is the item the plan works on (`Target.start_item`); `spec` is the search the price was taken with (`searched_spec`).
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
            need = f"item level {needs[0]}" if len(needs) == 1 else f"item levels {needs[0]} to {needs[-1]}"
            parts.append(f"an item of level {low} to {level - 1} lacks up to {_mods(len(lost))} of the plan's pool (they need {need})")
    if high > level:
        gained = _pool(data, start, high) - pool
        if gained:
            first = min(data.mods[mod].required_level for mod in gained if mod in data.mods)
            parts.append(
                f"at item level {first} or more up to {_mods(len(gained))} more join the pool, so a draw finds a wanted mod less often than the plan counts"
            )
    if spec.base_type is None:
        own = data.base_items[start.base_id]
        others = [
            base.id
            for base in data.base_items.values()
            if base.id != own.id and base.item_class == own.item_class and base.domain == own.domain
        ]
        apart = sum(1 for base_id in others if _pool(data, start, level, base_id) != pool)
        if not others:
            parts.append("any base: the game data holds no other base of the kind")
        elif apart:
            parts.append(f"any base: another base has its own implicit, and {apart} of the {len(others)} other bases have another mod pool")
        else:
            parts.append("any base: another base has its own implicit and the same mod pool")
    if not parts:
        return "what the wider item changes: nothing the plan's chances depend on"
    return "what the wider item changes: " + "; ".join(parts)
