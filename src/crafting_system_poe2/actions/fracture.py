"""The Fracturing Orb (#2034): on a rare item with at least four explicit mods and no fractured mod, one mod is fractured.

- Legal on a rare item (`fracturing_orb.locks_mod`, its `applies_to`) holding at least `min_mods` (4) explicit mods. A desecrated
  mod counts toward the four (`fracturing_orb.not_desecrated`), and so does an unrevealed desecrated slot: it is a desecrated mod
  not yet revealed, and Craft of Exile's PoE2 emulator counts it too (`poec_updateActionEnabling`: `iaffixes.length<4` over every
  affix, the unrevealed ones of id -1 included; its copy of 2026-11-18).
- Refused on an item that already holds a fractured mod (`fracturing_orb.locks_mod`: "not fractured yet"; the emulator: "Cannot be
  applied on a fractured item"), and on a corrupted, mirrored or sanctified one (`item_mark.*`, `marks.py`).
- The mod fractured is drawn with equal chance among the explicit mods that are not desecrated (`fracturing_orb.choice_uniform`,
  assumed; `fracturing_orb.not_desecrated`): a crafted (essence) mod included, a revealed desecrated mod and an unrevealed slot
  never. So four mods give 1/4 each, and four with one desecrated give 1/3 to each of the other three. The emulator departs on one
  point: it skips only the unrevealed slots (`affix.id==-1`) and may fracture a revealed desecrated mod; the planner follows the
  wiki's stated claim.

The values of the fractured mod are kept as they are (none are tracked by the actions). Nothing else of the item changes.
"""

from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, Rarity
from crafting_system_poe2.rules import get_rule

from .draw import Lump
from .marks import mark_refusal
from .outcomes import ActionRefused, Outcome, merged

FRACTURE = get_rule("fracturing_orb.locks_mod")
NOT_DESECRATED = get_rule("fracturing_orb.not_desecrated")
UNIFORM = get_rule("fracturing_orb.choice_uniform")

FRACTURE_ON = Rarity(FRACTURE.value["applies_to"])
MIN_MODS = FRACTURE.value["min_mods"]


@dataclass(frozen=True, slots=True)
class Fracture:
    """A Fracturing Orb: one explicit mod of a rare item with four or more, not desecrated, fractured with equal chance."""

    @property
    def name(self) -> str:
        return "Fracturing Orb"

    def refusal(self, data: GameData, item: Item) -> str | None:
        found = self._made(data, item)
        return found if isinstance(found, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:  # noqa: ARG002 (no draw)
        found = self._made(data, item)
        if isinstance(found, str):
            raise ActionRefused(found)
        return found

    def _made(self, data: GameData, item: Item) -> str | tuple[Outcome, ...]:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity is not FRACTURE_ON:
            return f"{self.name} needs a {FRACTURE_ON} item, this one is {item.rarity} ({FRACTURE.id})"
        held = len(item.mods) + len(item.unrevealed)
        if held < MIN_MODS:
            return f"{self.name} needs at least {MIN_MODS} explicit mods, this item has {held} ({FRACTURE.id})"
        if any(mod.fractured for mod in item.mods):  # the reason names no mod: two items of one search key are refused alike
            return f"the item has a fractured mod already, and {self.name} needs an item not fractured yet ({FRACTURE.id})"
        eligible = [mod for mod in item.mods if not mod.desecrated]
        if not eligible:
            return f"every mod of the item is desecrated, and a desecrated mod is never fractured ({NOT_DESECRATED.id})"
        parts: dict[Item, Fraction] = {}
        for chosen in eligible:  # equal chance (`fracturing_orb.choice_uniform`)
            made = replace(item, mods=tuple(replace(mod, fractured=True) if mod == chosen else mod for mod in item.mods))
            held = parts.get(made)
            parts[made] = Fraction(1, len(eligible)) if held is None else held + Fraction(1, len(eligible))
        return merged(parts)
