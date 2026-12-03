"""A Lesser, normal or Greater essence on a magic item: it becomes rare and gets the essence's mod as a crafted mod, its magic mods
kept (`essence.lower_tiers_magic_to_rare`, `essence.mod_is_fixed_and_crafted`). One outcome, of probability 1.

The essence's mod on the item's base is data: `GameData.essence_mods` (Craft of Exile's essence table, #1855). Refused, each with
its reason:

- an id that is not an essence of the data (an alloy is not one), or an essence of another tier (Perfect and Corrupted essences
  replace a mod on a rare, `essence.perfect_and_corrupted_replace`: another action);
- an item that is not magic, or of a class that is never rare (`affix_count.classes_never_rare`, `affix_count.relics_never_rare`);
- an essence that gives no mod on the base's class, or several (Essence of the Infinite, of Enhancement, of the Abyss: which one
  the game gives is open, #1859, so the action is refused there until it is settled);
- a corrupted, mirrored or sanctified item (`item_mark.*`, `marks.py`);
- an item already at its crafted-mod limit (`mod_limits.crafted_per_item`, with the item's limit raise);
- an item that already has a mod of the essence mod's group (`essence.taken_group_refused`; the item model would refuse the result
  too, `Item.validate`);
- an item the result would break otherwise: the essence mod's side full (`Item.validate`).

The essence's mod is added whatever the item level (`essence.mod_ignores_item_level`: its `value.item_level_gate` is false; were it
true, an item level below the mod's required level would be refused).
"""

from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, Rarity, crafted_limit, holds_rarity
from crafting_system_poe2.rules import get_rule

from .draw import Lump
from .marks import mark_refusal
from .outcomes import ActionRefused, Outcome

LOWER_TIERS = get_rule("essence.lower_tiers_magic_to_rare")
REPLACING_TIERS = get_rule("essence.perfect_and_corrupted_replace")
FIXED_AND_CRAFTED = get_rule("essence.mod_is_fixed_and_crafted")
CRAFTED_PER_ITEM = get_rule("mod_limits.crafted_per_item")
TIERS = frozenset(LOWER_TIERS.value["tiers"])
FROM = Rarity(LOWER_TIERS.value["from"])
TO = Rarity(LOWER_TIERS.value["to"])
ADDS = 1  # one mod, as the claim says (`value.adds`); a test checks the claim still says it
SEVERAL_MODS_ISSUE = "#1859"
ITEM_LEVEL = get_rule("essence.mod_ignores_item_level")
TAKEN_GROUP = get_rule("essence.taken_group_refused")


@dataclass(frozen=True, slots=True)
class ApplyEssence:
    """A Lesser, normal or Greater essence, by the repoe-fork base id of its item (a key of `GameData.essences`)."""

    essence_id: str

    @property
    def name(self) -> str:
        return self.essence_id.rsplit("/", 1)[-1]

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._refusal_or_result(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:  # noqa: ARG002 (one outcome)
        found = self._refusal_or_result(data, item)
        if isinstance(found, str):
            raise ActionRefused(found)
        return (Outcome(found, Fraction(1)),)

    def _refusal_or_result(self, data: GameData, item: Item) -> str | Item:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        essence = data.essences.get(self.essence_id)
        if essence is None:
            kind = "an alloy" if self.essence_id in data.alloys else "not in the game data"
            return f"{self.essence_id} is {kind}, not an essence"
        if essence.tier.lower() not in TIERS:
            return (
                f"{essence.name} is of tier {essence.tier}: only a {', '.join(sorted(TIERS))} essence makes a magic item rare "
                f"({LOWER_TIERS.id}); a Perfect or Corrupted one replaces a mod on a rare ({REPLACING_TIERS.id})"
            )
        if item.rarity is not FROM:
            return f"{essence.name} needs a {FROM} item, this one is {item.rarity} ({LOWER_TIERS.id})"
        if not holds_rarity(data, item.base_id, TO):
            return f"an item of class {data.base_items[item.base_id].item_class} is never {TO}, and {essence.name} makes it {TO}"
        mods = data.essence_mods(self.essence_id, item.base_id)
        item_class = data.base_items[item.base_id].item_class
        if not mods:
            return f"{essence.name} gives no mod on {item_class}"
        if len(mods) > 1:
            return (
                f"{essence.name} lists {len(mods)} mods on {item_class} ({', '.join(mods)}); which one the game gives is open "
                f"({SEVERAL_MODS_ISSUE})"
            )
        mod = data.mods.get(mods[0])
        if mod is None:
            return f"{essence.name} gives {mods[0]} on {item_class}, a mod that is not in the game data"
        if ITEM_LEVEL.value["item_level_gate"] and item.item_level < mod.required_level:
            return (
                f"{essence.name} adds {mod.id} of level {mod.required_level}, above the item level {item.item_level} "
                f"({ITEM_LEVEL.id})"
            )
        taken = sorted(item.groups(data) & set(mod.groups))
        if taken and TAKEN_GROUP.value["refused"]:
            return f"{essence.name} adds {mod.id}, and the item already has a mod of its group {taken[0]} ({TAKEN_GROUP.id})"
        limit = crafted_limit(item.raised)
        if sum(1 for mod in item.mods if mod.crafted) >= limit:
            return f"the item already has {limit} crafted mod(s), its limit ({CRAFTED_PER_ITEM.id}, {FIXED_AND_CRAFTED.id})"
        try:  # building the result validates the rest (the essence mod's side full)
            result = replace(item, rarity=TO, mods=(*item.mods, ExplicitMod(mods[0], crafted=True)))
            result.validate(data)
        except ItemError as error:
            return f"{essence.name} would add {mods[0]}, and the item it makes is not one: {error}"
        return result
