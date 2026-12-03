"""A Lesser, normal or Greater essence on a magic item: it becomes rare and gets the essence's mod as a crafted mod, its magic mods
kept (`essence.lower_tiers_magic_to_rare`, `essence.mod_is_fixed_and_crafted`).

The essence's mods on the item's base are data: `GameData.essence_mods` (Craft of Exile's essence table, #1855). Which of them the
essence gives is `essence_draw` (#1859), for any essence tier, so the Perfect and Corrupted essences' action reads it too:

- an essence whose table lists several mods on the item class gives only those the base's tags let roll there, a mod no spawn tag
  lets roll anywhere kept (`essence.several_mods_roll_on_base`): Enhancement the base's defence type, the Infinite the attributes
  the base rolls, Mark of the Abyssal Lord both its forms;
- of those, a mod of a group the item holds is left out (`essence.several_mods_drawn_uniformly`, `essence.taken_group_refused`), so
  is the mark on an item with a desecrated mod (`essence.abyss_mark_excludes_desecrated`) and a mod whose side is full
  (`essence.abyss_side_equal` for the mark's two forms), and one of the rest is drawn with equal chance.

So `ApplyEssence` has one outcome per mod drawn, each of probability 1 over their number. Refused, each with its reason:

- an id that is not an essence of the data (an alloy is not one), or an essence of another tier (Perfect and Corrupted essences
  replace a mod on a rare, `essence.perfect_and_corrupted_replace`: another action; the six of tier Corrupted, Abyss and Breach
  among them, do not corrupt the item, `essence.corrupted_tier_does_not_corrupt`);
- an item that is not magic, or of a class that is never rare (`affix_count.classes_never_rare`, `affix_count.relics_never_rare`);
- a corrupted, mirrored or sanctified item (`item_mark.*`, `marks.py`);
- an essence that gives no mod on the base, or none left by the rules above;
- an item already at its crafted-mod limit (`mod_limits.crafted_per_item`, with the item's limit raise);
- an item the result would break otherwise (`Item.validate`).

The essence's mod is added whatever the item level (`essence.mod_ignores_item_level`: its `value.item_level_gate` is false; were it
true, an item level below the mod's required level would be refused).
"""

from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, Rarity, Side, crafted_limit, holds_rarity
from crafting_system_poe2.rules import get_rule

from .draw import Lump
from .marks import mark_refusal
from .outcomes import ActionRefused, Outcome

LOWER_TIERS = get_rule("essence.lower_tiers_magic_to_rare")
REPLACING_TIERS = get_rule("essence.perfect_and_corrupted_replace")
CORRUPTED_TIER = get_rule("essence.corrupted_tier_does_not_corrupt")
FIXED_AND_CRAFTED = get_rule("essence.mod_is_fixed_and_crafted")
CRAFTED_PER_ITEM = get_rule("mod_limits.crafted_per_item")
TIERS = frozenset(LOWER_TIERS.value["tiers"])
FROM = Rarity(LOWER_TIERS.value["from"])
TO = Rarity(LOWER_TIERS.value["to"])
ADDS = 1  # one mod, as the claim says (`value.adds`); a test checks the claim still says it
ITEM_LEVEL = get_rule("essence.mod_ignores_item_level")
TAKEN_GROUP = get_rule("essence.taken_group_refused")
ROLLS_ON_BASE = get_rule("essence.several_mods_roll_on_base")
DRAWN = get_rule("essence.several_mods_drawn_uniformly")
ABYSS_SIDES = get_rule("essence.abyss_side_equal")
ABYSS_DESECRATED = get_rule("essence.abyss_mark_excludes_desecrated")


@dataclass(frozen=True, slots=True)
class EssenceDraw:
    """Which mod an essence gives on an item: each mod id with its chance (summing to 1), or, when it gives none, why."""

    chances: tuple[tuple[str, Fraction], ...]
    refusal: str | None = None


def essence_draw(data: GameData, essence_id: str, item: Item) -> EssenceDraw:
    """Which mod essence `essence_id` (of any tier, or an alloy) gives on `item`, the item as it is when the mod is added: for a
    Lesser, normal or Greater essence the magic item made rare, for a Perfect or Corrupted one the rare after its removal.

    See the module docstring for the rules, in their order; each one that leaves no mod is the refusal. Reads no mark, rarity or
    crafted limit: those are the action's.
    """
    essence = data.essences.get(essence_id) or data.alloys.get(essence_id)
    if essence is None:
        raise KeyError(f"no essence or alloy {essence_id!r}")
    item_class = data.base_items[item.base_id].item_class
    listed = data.essence_mods(essence_id, item.base_id)
    if not listed:
        return EssenceDraw((), f"{essence.name} gives no mod on {item_class}")
    missing = [mod_id for mod_id in listed if mod_id not in data.mods]
    if missing:
        return EssenceDraw((), f"{essence.name} gives {missing[0]} on {item_class}, a mod that is not in the game data")
    candidates = list(listed)
    if len(listed) > 1 or not ROLLS_ON_BASE.value["only_when_several"]:
        tags = data.base_items[item.base_id].tags
        candidates = [mod_id for mod_id in candidates if _rolls_on(data, mod_id, tags)]
        if not candidates:
            base = data.base_items[item.base_id].name
            return EssenceDraw(
                (), f"none of the {len(listed)} mods {essence.name} lists on {item_class} rolls on {base} ({ROLLS_ON_BASE.id})"
            )
    groups = item.groups(data)
    free = [mod_id for mod_id in candidates if groups.isdisjoint(data.mods[mod_id].groups)]
    if not free and TAKEN_GROUP.value["refused"]:
        taken = sorted(groups & set(data.mods[candidates[0]].groups))
        if len(candidates) == 1:
            return EssenceDraw(
                (), f"{essence.name} adds {candidates[0]}, and the item already has a mod of its group {taken[0]} ({TAKEN_GROUP.id})"
            )
        return EssenceDraw(
            (),
            f"{essence.name} may add {', '.join(candidates)}, and the item already has a mod of the group of each "
            f"({DRAWN.id}, {TAKEN_GROUP.id})",
        )
    candidates = free or candidates
    desecrated = item.unrevealed or any(mod.desecrated for mod in item.mods)
    if desecrated:
        candidates = [mod_id for mod_id in candidates if ABYSS_DESECRATED.value["group"] not in data.mods[mod_id].groups]
        if not candidates:
            return EssenceDraw((), f"{essence.name} adds Mark of the Abyssal Lord, and the item has a desecrated mod ({ABYSS_DESECRATED.id})")
    open_sides = {side.value for side in Side if item.free(data, side) > 0}
    fitting = [mod_id for mod_id in candidates if data.mods[mod_id].generation_type in open_sides]
    if not fitting:
        sides = sorted({data.mods[mod_id].generation_type for mod_id in candidates})
        return EssenceDraw((), f"{essence.name} adds a {' or '.join(sides)}, and the item's {' and '.join(sides)} slots are full")
    chance = Fraction(1, len(fitting))
    return EssenceDraw(tuple((mod_id, chance) for mod_id in fitting))


def _rolls_on(data: GameData, mod_id: str, tags: tuple[str, ...]) -> bool:
    """Whether a listed mod may be given on a base of `tags`: its spawn tags let it roll there, or no spawn tag lets it roll
    anywhere (`essence.several_mods_roll_on_base`, `value.keep_untagged`)."""
    mod = data.mods[mod_id]
    untagged = not any(tag.can_roll for tag in mod.spawn_tags)
    return (untagged and ROLLS_ON_BASE.value["keep_untagged"]) or mod.can_roll_on(tags)


@dataclass(frozen=True, slots=True)
class ApplyEssence:
    """A Lesser, normal or Greater essence, by the repoe-fork base id of its item (a key of `GameData.essences`)."""

    essence_id: str

    @property
    def name(self) -> str:
        return self.essence_id.rsplit("/", 1)[-1]

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._refusal_or_results(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:  # noqa: ARG002 (no pool draw)
        found = self._refusal_or_results(data, item)
        if isinstance(found, str):
            raise ActionRefused(found)
        return found

    def _refusal_or_results(self, data: GameData, item: Item) -> str | tuple[Outcome, ...]:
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
                + ("" if CORRUPTED_TIER.value["corrupts_item"] or essence.tier != "Corrupted" else f" and does not corrupt it ({CORRUPTED_TIER.id})")
            )
        if item.rarity is not FROM:
            return f"{essence.name} needs a {FROM} item, this one is {item.rarity} ({LOWER_TIERS.id})"
        if not holds_rarity(data, item.base_id, TO):
            return f"an item of class {data.base_items[item.base_id].item_class} is never {TO}, and {essence.name} makes it {TO}"
        draw = essence_draw(data, self.essence_id, replace(item, rarity=TO))
        if draw.refusal is not None:
            return draw.refusal
        limit = crafted_limit(item.raised)
        if sum(1 for mod in item.mods if mod.crafted) >= limit:
            return f"the item already has {limit} crafted mod(s), its limit ({CRAFTED_PER_ITEM.id}, {FIXED_AND_CRAFTED.id})"
        if ITEM_LEVEL.value["item_level_gate"]:
            reachable = [mod_id for mod_id, _ in draw.chances if data.mods[mod_id].required_level <= item.item_level]
            if not reachable:
                names = ", ".join(f"{mod_id} of level {data.mods[mod_id].required_level}" for mod_id, _ in draw.chances)
                return f"{essence.name} adds {names}, above the item level {item.item_level} ({ITEM_LEVEL.id})"
            draw = EssenceDraw(tuple((mod_id, Fraction(1, len(reachable))) for mod_id in reachable))
        outcomes = []
        for mod_id, chance in draw.chances:
            try:  # building the result validates the rest
                result = replace(item, rarity=TO, mods=(*item.mods, ExplicitMod(mod_id, crafted=True)))
                result.validate(data)
            except ItemError as error:
                return f"{essence.name} would add {mod_id}, and the item it makes is not one: {error}"
            outcomes.append(Outcome(result, chance))
        return tuple(outcomes)
