"""The state of a PoE2 search: an item with every mod replaced by what the target and the actions can tell of it.

A `Slot` is one explicit mod seen as: its side, its mod groups, its crafted, fractured and desecrated marks, `meets`, the
requirements (by index) the mod is good enough for, which the caller computes from its goal, and `tags`, the tags the mod adds to
the item's (`mod_weight.explicit_mods_add_tags`, #1988: one mod group holds mods that add different tags, the five elements' spell
damage prefixes, so the groups do not tell them). A `State` is the item's rarity, its
slots (a sorted tuple, so the order mods were added in is not seen), its unrevealed desecrated slots, its quality and its
corrupted, sanctified and mirrored marks, and the reveal floor of an unrevealed slot's bone (an Ancient bone's 40, #2025: the reveal
reads it). The item's base, item level, implicits and limit raises are not in it: they are the
constants of one search (no action of #1863, #1891 or #1920 changes them), and whoever builds the states checks that every item
has the start's.

Why two items with one state are one state of the search (exact, not an estimate), for the actions of #1863, #1891 and #1920:

- Transmutation and Augmentation read the rarity, the free slots of each side (the slots per side and the unrevealed ones, against a
  capacity of the constant base, rarity and raises), and the pool, whose mods are cut only by those free sides, by the mod groups
  already on the item and by the tags its mods add (`items.pool`); the weights are the constant base's. The mod drawn is the same
  with the same weight on both items, and the two results again share one state.
- An essence reads the rarity, the crafted mods against the limit, and which mod it gives (`actions.essence_draw`, #1859): its
  listed mods cut by the base's tags (a constant of the search), by the mod groups the item holds, by the free sides (for a Perfect
  or Corrupted essence, #1920, the sides with a free slot or a mod it can remove) and, for the Abyss mark, by a desecrated mod or an
  unrevealed slot. A Perfect or Corrupted essence then removes one removable slot of the drawn mod's side (when that side is full)
  or of both, with equal chance, as a Chaos Orb's removal does below. Groups, sides, crafted, fractured and desecrated marks and
  unrevealed slots are all in the state: the same on both items, and the results share one state.
- Regal, Exalted, Chaos and the Orb of Alchemy add as Transmutation and Augmentation do (the pool of the item they draw on, its
  free sides and its groups); the Alchemy first drops every mod, so it reads only the rarity. A Chaos Orb and an Orb of Annulment
  remove one of the removable slots with equal chance (every slot but a fractured one, and each unrevealed slot): they read how many
  there are and the marks, and the item left after removing one slot is in the state of the state left after removing that slot.
- A Fracturing Orb (#2034) reads the rarity, how many slots and unrevealed slots there are, and the fractured and desecrated marks,
  and fractures one slot that is not desecrated with equal chance: all in the state, and the item left is in the state of the
  state with that slot fractured.
- The goal check reads the base, the rarity and the item level, and matches each mod to the requirements it meets (`meets`), one
  mod to one requirement; it never reads which mod of a ladder it is beyond that.

So a mod's id, its tier and its values are not in the state: two tiers of one ladder (the same groups) that meet the same
requirements are one slot. An action that reads more of the item (a removal that picks by weight or by level, an omen that reads
a mod's tags) needs a finer state, and its ticket says which.

A search keys its states by `keying.Keying`, which on a rare item makes this state smaller still where its offered actions allow
(the crafted mark dropped, a junk mod held as its side and pool weights, `Junk`; #1896); `state_of` itself is unchanged.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Quality, Rarity, Side


@dataclass(frozen=True, slots=True, order=True)
class Slot:
    """One explicit mod as the state holds it; see the module docstring."""

    side: Side
    groups: tuple[str, ...]  # sorted
    meets: tuple[int, ...]  # sorted indices of the requirements the mod is good enough for
    crafted: bool = False
    fractured: bool = False
    desecrated: bool = False
    tags: tuple[str, ...] = ()  # sorted: the tags the mod adds to the item's (`Mod.adds_tags`)


@dataclass(frozen=True, slots=True, order=True)
class Junk:
    """A junk mod of a rare item as one search's key holds it (`keying.py`, #1896): its side, for each floor of the search the pool
    weights (prefix, suffix) its mod groups block, whether it is crafted (kept only while a Perfect or Corrupted essence is
    offered, #1920), whether it is desecrated (a reveal's option, #2025) and whether it is fractured (never removed; a Fracturing Orb
    may fracture a junk mod, #2034). `state_of` never makes one; `Keying` does."""

    side: Side
    weights: tuple[tuple[int, int], ...]
    crafted: bool = False
    desecrated: bool = False  # a junk mod a reveal made (#2025): the bones, Light and the Abyss mark read the mark
    fractured: bool = False


@dataclass(frozen=True, slots=True)
class State:
    """An item of one search as the target and the actions see it; see the module docstring."""

    rarity: Rarity
    slots: tuple[Slot, ...]  # sorted
    unrevealed: tuple[Side, ...] = ()
    quality: Quality = Quality()
    corrupted: bool = False
    sanctified: bool = False
    mirrored: bool = False
    junk: tuple[Junk, ...] = ()  # sorted; only a search's `Keying` fills it, on a rare item
    unrevealed_floor: int | None = None  # the reveal floor of the unrevealed slot's bone (`Item.unrevealed_floor`, #2025)
    _hash: int | None = field(default=None, init=False, compare=False, repr=False)  # `__hash__`'s figure, kept once made (#2080)

    def __hash__(self) -> int:
        """The hash of the compared fields, made once: a search hashes each state it knows many times (its outcomes' sums, the
        solver's tables), and a state's slots hash field by field (#2080)."""
        found = self._hash
        if found is None:
            found = hash((self.rarity, self.slots, self.unrevealed, self.quality, self.corrupted, self.sanctified, self.mirrored,
                          self.junk, self.unrevealed_floor))  # fmt: skip
            object.__setattr__(self, "_hash", found)
        return found

    def __reduce__(self) -> tuple:
        """Pickled without the kept hash: a string's hash differs from one process to another."""
        return (State, (self.rarity, self.slots, self.unrevealed, self.quality, self.corrupted, self.sanctified, self.mirrored,
                        self.junk, self.unrevealed_floor))  # fmt: skip


def state_of(item: Item, data: GameData, meets: Callable[[str], tuple[int, ...]]) -> State:
    """The state of `item`: `meets(mod_id)` gives the sorted indices of the requirements that mod is good enough for."""
    slots = [slot_of(mod, data, meets) for mod in item.mods]
    return State(
        item.rarity, tuple(sorted(slots)), item.unrevealed, item.quality, item.corrupted, item.sanctified, item.mirrored,
        unrevealed_floor=item.unrevealed_floor,
    )


def slot_of(mod: ExplicitMod, data: GameData, meets: Callable[[str], tuple[int, ...]]) -> Slot:
    """The `Slot` of one explicit mod (see the module docstring)."""
    record = data.mods[mod.mod_id]
    return Slot(
        Side(record.generation_type),
        tuple(sorted(record.groups)),
        meets(mod.mod_id),
        mod.crafted,
        mod.fractured,
        mod.desecrated,
        tuple(sorted(record.adds_tags)),
    )
