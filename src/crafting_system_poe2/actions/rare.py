"""The rare-item orbs: Regal, Exalted and Chaos Orbs in three tiers each (plain, Greater, Perfect), the Orb of Alchemy and the Orb of
Annulment (#1891).

- `Regal(tier)`: a magic item becomes rare, keeps its mods and gets one more, drawn from the pool of the rare item it becomes
  (`regal_orb.magic_to_rare`);
- `Exalted(tier)`: a rare item with a free side gets one more mod (`exalted_orb.adds_to_rare`);
- `Chaos(tier)`: on a rare item, one removable mod leaves, drawn with equal chance (`chaos_orb.swaps_one_mod`,
  `chaos_orb.removal_uniform`), then one mod is added, drawn from the pool of the item left, on either side with room
  (`chaos_orb.added_side`); the floor cuts only the added mod (`chaos_orb.floor_on_added_only`). The removed mod's group is free
  again, so the same mod (or another tier of it) may come back;
- `Alchemy()`: a normal or magic item becomes rare with 4 mods, the magic item's mods not kept (`orb_of_alchemy.to_rare_with_four`);
  the 4 are drawn one after another, each from the pool of the item as it stands, so the prefix/suffix split is drawn
  (`orb_of_alchemy.side_split`, Craft of Exile's emulator's reading);
- `Annulment()`: on a magic or rare item, one removable mod leaves, drawn with equal chance (`orb_of_annulment.removes_one`,
  `orb_of_annulment.removal_uniform`); the rarity stays.

A removable mod is every explicit mod that is not fractured (`fracturing_orb.locks_mod`): a crafted (essence) mod and a desecrated
mod included, and each unrevealed desecrated slot counts as one (the removal claims say so). Draws are by Craft of Exile's weights,
cut by the tier's floor (`draw.py`, `currency_tier.floors`: Regal, Exalted and Chaos 35 Greater, 50 Perfect).

Refused, each with its reason: a wrong rarity; a class that is never rare (Regal, Alchemy); a rare with no free side (Exalted);
nothing removable (Chaos, Annulment); an empty pool. An Orb of Alchemy whose pool cannot give 4 mods on some order of draws is
refused (no claim says what the game does then). A corrupted, mirrored or sanctified item is refused (`item_mark.*`, `marks.py`).

The side omens (#2015), each an `omen` field of its orb, the side it acts on (`Side`), or None:

- `Exalted(tier, omen, greater)`: a Sinistral or Dextral Exaltation omen draws the added mod from that side's pool only
  (`omen.sinistral_exaltation`, `omen.dextral_exaltation`); the Greater Exaltation omen (`greater`) adds two mods one after the
  other, each from the pool of the item as it stands, under the orb's floor (`omen.greater_exaltation`); with a side omen too,
  both of that side (`omen.related_ones_stack`). Refused: the omen's side has no free slot (or, Greater, fewer than two free slots
  on the sides it may add to), or some order of draws finds no mod for the second (`omen.side_omens_on_orbs`, Craft of Exile's
  emulator's reading: the craft fails there with nothing spent);
- `Chaos(tier, omen)`: a Sinistral or Dextral Erasure omen removes one removable mod of that side, with equal chance, then adds as
  without it (`omen.sinistral_erasure`, `omen.dextral_erasure`). Refused: no removable mod on that side (`omen.side_omens_on_orbs`;
  the emulator removes nothing and adds, a departure an in-game check settles);
- `Annulment(omen)`: a Sinistral or Dextral Annulment omen removes one removable mod of that side, with equal chance
  (`omen.sinistral_annulment`, `omen.dextral_annulment`). Refused: no removable mod on that side.

Two side omens of one orb together are never an action (`omen.side_omens_on_orbs`). The omen is named in the action's name ("Exalted
Orb with Omen of Sinistral Exaltation"). Other omens (Whittling, Homogenising, Catalysing, Greater Annulment) are not modelled here.
"""

import math
from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side, holds_rarity
from crafting_system_poe2.rules import get_rule

from .draw import Lump, draws, kept
from .magic import OrbTier, floor_of, label
from .marks import mark_refusal
from .outcomes import ActionRefused, Outcome, counted, distribution, merged

REGAL = get_rule("regal_orb.magic_to_rare")
EXALTED = get_rule("exalted_orb.adds_to_rare")
CHAOS = get_rule("chaos_orb.swaps_one_mod")
CHAOS_REMOVAL = get_rule("chaos_orb.removal_uniform")
CHAOS_SIDE = get_rule("chaos_orb.added_side")
CHAOS_FLOOR = get_rule("chaos_orb.floor_on_added_only")
ALCHEMY = get_rule("orb_of_alchemy.to_rare_with_four")
ALCHEMY_SPLIT = get_rule("orb_of_alchemy.side_split")
ANNULMENT = get_rule("orb_of_annulment.removes_one")
ANNULMENT_REMOVAL = get_rule("orb_of_annulment.removal_uniform")
FRACTURED = get_rule("fracturing_orb.locks_mod")
SIDE_OMENS = get_rule("omen.side_omens_on_orbs")
GREATER_EXALTATION = get_rule("omen.greater_exaltation")
STACK = get_rule("omen.related_ones_stack")


def _by_side(*ids: str, key: str) -> dict[Side, object]:
    rules = [get_rule(rule_id) for rule_id in ids]
    return {Side(rule.value["effect"][key]): rule for rule in rules}


EXALTATION = _by_side("omen.sinistral_exaltation", "omen.dextral_exaltation", key="adds_side")
ERASURE = _by_side("omen.sinistral_erasure", "omen.dextral_erasure", key="removes_side")
ANNULMENT_OMENS = _by_side("omen.sinistral_annulment", "omen.dextral_annulment", key="removes_side")
GREATER_ADDS = 2  # `omen.greater_exaltation`'s `value.effect.adds`; a test checks the claim still says it

REGAL_FROM = Rarity(REGAL.value["from"])
REGAL_TO = Rarity(REGAL.value["to"])
EXALTED_ON = Rarity(EXALTED.value["applies_to"])
CHAOS_ON = Rarity(CHAOS.value["applies_to"])
ALCHEMY_FROM = frozenset(Rarity(rarity) for rarity in ALCHEMY.value["from"])
ALCHEMY_TO = Rarity(ALCHEMY.value["to"])
ALCHEMY_MODS = ALCHEMY.value["mods"]
ANNULMENT_ON = frozenset(Rarity(rarity) for rarity in ANNULMENT.value["applies_to"])
ADDS = 1  # Regal, Exalted and Chaos add one mod and Chaos and Annulment remove one, as the claims say; a test checks they still do
SPLIT_DRAWN = "drawn"  # `orb_of_alchemy.side_split`'s value the draw below implements; a test checks the claim still says it

type Removal = ExplicitMod | Side  # a removable explicit mod, or the side of an unrevealed desecrated slot


def removable(item: Item) -> tuple[Removal, ...]:
    """What a random removal may take from `item`: its explicit mods that are not fractured, and each unrevealed slot."""
    return (*(mod for mod in item.mods if not mod.fractured), *item.unrevealed)


def without(item: Item, removed: Removal) -> Item:
    """`item` with `removed` taken off."""
    if isinstance(removed, Side):
        unrevealed = list(item.unrevealed)
        unrevealed.remove(removed)
        return replace(item, unrevealed=tuple(unrevealed), unrevealed_floor=item.unrevealed_floor if unrevealed else None)
    return item.with_mods(tuple(mod for mod in item.mods if mod is not removed and mod != removed))


def removal_side(data: GameData, removed: Removal) -> Side:
    """The side of a removable mod or unrevealed slot."""
    return removed if isinstance(removed, Side) else Side(data.mods[removed.mod_id].generation_type)


def _added(item: Item, mod_id: str) -> Item:
    return item.with_mods((*item.mods, ExplicitMod(mod_id)))


def _with_omens(name: str, *omens: str | None) -> str:
    named = [omen for omen in omens if omen is not None]
    return name if not named else f"{name} with {' and '.join(named)}"


def _side_draws(data: GameData, item: Item, floor: int | None, lump: Lump | None, side: Side | None) -> str | list[tuple[str, int]]:
    """`draws`, kept to the mods of `side` when one is given."""
    found = draws(data, item, floor, lump)
    if isinstance(found, str) or side is None:
        return found
    kept_side = [(mod_id, weight) for mod_id, weight in found if data.mods[mod_id].generation_type == side.value]
    return kept_side or f"no {side} can roll on this {item.rarity} item (item level {item.item_level})"


class _Orb:
    """`refusal` and `outcomes` from `_made`, which returns the reason or the outcomes."""

    __slots__ = ()

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item, None)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:
        found = self._made(data, item, lump)
        if isinstance(found, str):
            raise ActionRefused(found)
        return found

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Regal(_Orb):
    """A Regal Orb of `tier`: magic to rare with one more mod."""

    tier: OrbTier = OrbTier.PLAIN

    @property
    def name(self) -> str:
        return label(self.tier, "Regal Orb")

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not REGAL_FROM:
            return f"{self.name} needs a {REGAL_FROM} item, this one is {item.rarity} ({REGAL.id})"
        if not holds_rarity(data, item.base_id, REGAL_TO):
            return f"an item of class {data.base_items[item.base_id].item_class} is never {REGAL_TO}, and {self.name} makes it {REGAL_TO}"
        drawn_on = replace(item, rarity=REGAL_TO)
        found = draws(data, drawn_on, floor_of("regal_orb", self.tier), lump)
        if isinstance(found, str):
            return found
        return distribution([(_added(drawn_on, mod_id), weight) for mod_id, weight in found])


@dataclass(frozen=True, slots=True)
class Exalted(_Orb):
    """An Exalted Orb of `tier`: one more mod on a rare item with a free side. `omen`, the side a Sinistral or Dextral Exaltation
    omen keeps the add to (`EXALTATION`), or None; `greater`, whether an Omen of Greater Exaltation makes it two adds."""

    tier: OrbTier = OrbTier.PLAIN
    omen: Side | None = None
    greater: bool = False

    @property
    def name(self) -> str:
        return _with_omens(label(self.tier, "Exalted Orb"), *self.omen_names)

    @property
    def omen_names(self) -> tuple[str, ...]:
        """The English names of the omens used with it (their claims' `value.item`), the Greater one first."""
        found = [GREATER_EXALTATION.value["item"]] if self.greater else []
        if self.omen is not None:
            found.append(EXALTATION[self.omen].value["item"])
        return tuple(found)

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not EXALTED_ON:
            return f"{self.name} needs a {EXALTED_ON} item, this one is {item.rarity} ({EXALTED.id})"
        if all(item.free(data, side) <= 0 for side in Side):
            return f"the {item.rarity} item has no free prefix or suffix ({EXALTED.id})"
        adds = GREATER_ADDS if self.greater else ADDS
        sides = Side if self.omen is None else (self.omen,)
        room = sum(max(item.free(data, side), 0) for side in sides)
        if room < adds:
            where = "free prefix or suffix slots" if self.omen is None else f"free {self.omen} slots"
            rules = ", ".join(rule.id for rule in self._rules())
            return f"{self.name} adds {adds} mod(s) and the item has {room} {where} ({rules}, {SIDE_OMENS.id})"
        floor = floor_of("exalted_orb", self.tier)
        if adds == 1:
            found = _side_draws(data, item, floor, lump, self.omen)
            if isinstance(found, str):
                return found if self.omen is None else f"{found} ({EXALTATION[self.omen].id}, {SIDE_OMENS.id})"
            return distribution([(_added(item, mod_id), weight) for mod_id, weight in found])
        level: dict[Item, Fraction] = {item: Fraction(1)}
        for drawn in range(adds):
            following: dict[Item, Fraction] = {}
            for made, probability in level.items():
                found = _side_draws(data, made, floor, lump, self.omen)
                if isinstance(found, str):
                    return f"{self.name} adds {adds} mods, and after {drawn} of them {found} ({GREATER_EXALTATION.id}, {SIDE_OMENS.id})"
                total = sum(weight for _, weight in found)
                for mod_id, weight in found:
                    made_next = _added(made, mod_id)
                    share = probability * Fraction(weight, total)
                    held = following.get(made_next)
                    following[made_next] = share if held is None else held + share
            level = following
        return merged(level)

    def _rules(self) -> tuple:
        found = [GREATER_EXALTATION] if self.greater else []
        if self.omen is not None:
            found.append(EXALTATION[self.omen])
        if self.greater and self.omen is not None:
            found.append(STACK)
        return tuple(found) or (EXALTED,)


@dataclass(frozen=True, slots=True)
class Chaos(_Orb):
    """A Chaos Orb of `tier`: one random mod of a rare item removed, then one added. `omen`, the side a Sinistral or Dextral
    Erasure omen keeps the removal to (`ERASURE`), or None."""

    tier: OrbTier = OrbTier.PLAIN
    omen: Side | None = None

    @property
    def name(self) -> str:
        return _with_omens(label(self.tier, "Chaos Orb"), self.omen_name)

    @property
    def omen_name(self) -> str | None:
        """The omen's English name (its claim's `value.item`), or None for no omen."""
        return None if self.omen is None else ERASURE[self.omen].value["item"]

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not CHAOS_ON:
            return f"{self.name} needs a {CHAOS_ON} item, this one is {item.rarity} ({CHAOS.id})"
        removals = removable(item)
        if not removals:
            return f"the item has no mod a {self.name} can remove: fractured mods stay ({CHAOS.id}, {FRACTURED.id})"
        if self.omen is not None:
            removals = tuple(removed for removed in removals if removal_side(data, removed) is self.omen)
            if not removals:
                return (
                    f"{self.name} removes a {self.omen}, and the item has no {self.omen} it can remove "
                    f"({ERASURE[self.omen].id}, {SIDE_OMENS.id}, {FRACTURED.id})"
                )
        floor = floor_of("chaos_orb", self.tier)  # on the added mod only (`chaos_orb.floor_on_added_only`)
        drawn = []
        for removed in removals:
            left = without(item, removed)
            found = draws(data, left, floor, lump)
            if isinstance(found, str):
                return f"after removing {_named(removed)}, {found}"
            drawn.append((left, found, sum(weight for _, weight in found)))
        # each draw's chance, weight / (total x removals), as an integer over one denominator of all (#2080: no Fraction a draw)
        denominator = math.lcm(*(total for _, _, total in drawn)) * len(removals)
        parts: dict[Item, int] = {}
        for left, found, total in drawn:
            scale = denominator // (total * len(removals))
            for mod_id, weight in found:
                made = _added(left, mod_id)
                parts[made] = parts.get(made, 0) + weight * scale
        return counted(parts, denominator)


def _one_key(mod_id: str) -> None:  # noqa: ARG001 (every mod of one side and groups is one draw)
    return None


@dataclass(frozen=True, slots=True)
class Alchemy(_Orb):
    """An Orb of Alchemy: a normal or magic item becomes rare with 4 new mods.

    Its outcomes without `lump` are every set of four mods the pool can give, hundreds of thousands on a whole pool: ask them so on
    small pools only. `refusal` lumps by side and groups alone, which reaches the same verdict at a few thousand outcomes."""

    @property
    def name(self) -> str:
        return "Orb of Alchemy"

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item, _one_key)
        return found if isinstance(found, str) else None

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity not in ALCHEMY_FROM:
            allowed = " or ".join(sorted(ALCHEMY_FROM))
            return f"{self.name} needs a {allowed} item, this one is {item.rarity} ({ALCHEMY.id})"
        if not holds_rarity(data, item.base_id, ALCHEMY_TO):
            return f"an item of class {data.base_items[item.base_id].item_class} is never {ALCHEMY_TO}, and {self.name} makes it {ALCHEMY_TO}"
        cleared = replace(item, rarity=ALCHEMY_TO, mods=())  # the outcomes depend on nothing else of the item: kept per cleared item
        return kept(data, ("alchemy", cleared, lump), lambda: self._drawn(data, cleared, lump))

    def _drawn(self, data: GameData, cleared: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:
        level: dict[Item, Fraction] = {cleared: Fraction(1)}
        for drawn in range(ALCHEMY_MODS):
            following: dict[Item, Fraction] = {}
            for made, probability in level.items():
                found = draws(data, made, None, lump)
                if isinstance(found, str):
                    return f"{self.name} adds {ALCHEMY_MODS} mods, and after {drawn} of them {found} ({ALCHEMY.id})"
                total = sum(weight for _, weight in found)
                for mod_id, weight in found:
                    following_item = _added(made, mod_id)
                    share = probability * Fraction(weight, total)
                    held = following.get(following_item)
                    following[following_item] = share if held is None else held + share
            level = following
        return merged(level)


@dataclass(frozen=True, slots=True)
class Annulment(_Orb):
    """An Orb of Annulment: one random mod of a magic or rare item removed. `omen`, the side a Sinistral or Dextral Annulment omen
    keeps the removal to (`ANNULMENT_OMENS`), or None."""

    omen: Side | None = None

    @property
    def name(self) -> str:
        return _with_omens("Orb of Annulment", self.omen_name)

    @property
    def omen_name(self) -> str | None:
        """The omen's English name (its claim's `value.item`), or None for no omen."""
        return None if self.omen is None else ANNULMENT_OMENS[self.omen].value["item"]

    def _made(self, data: GameData, item: Item, lump: Lump | None) -> str | tuple[Outcome, ...]:  # noqa: ARG002 (no draw)
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity not in ANNULMENT_ON:
            allowed = " or ".join(sorted(ANNULMENT_ON))
            return f"{self.name} needs a {allowed} item, this one is {item.rarity} ({ANNULMENT.id})"
        removals = removable(item)
        if not removals:
            return f"the item has no mod an {self.name} can remove: fractured mods stay ({ANNULMENT.id}, {FRACTURED.id})"
        if self.omen is not None:
            removals = tuple(removed for removed in removals if removal_side(data, removed) is self.omen)
            if not removals:
                return (
                    f"{self.name} removes a {self.omen}, and the item has no {self.omen} it can remove "
                    f"({ANNULMENT_OMENS[self.omen].id}, {SIDE_OMENS.id}, {FRACTURED.id})"
                )
        parts: dict[Item, Fraction] = {}
        for removed in removals:
            left = without(item, removed)
            held = parts.get(left)
            parts[left] = Fraction(1, len(removals)) if held is None else held + Fraction(1, len(removals))
        return merged(parts)


def _named(removed: Removal) -> str:
    return f"an unrevealed {removed.value}" if isinstance(removed, Side) else removed.mod_id
