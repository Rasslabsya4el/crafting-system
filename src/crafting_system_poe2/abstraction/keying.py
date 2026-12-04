"""The key of one search's states: `state_of`'s state, made smaller on a rare item where no offered action can tell the difference (#1896).

`Keying(data, start, meets, actions)` is built once per search, from its start item, its goal (`meets`, the requirements each mod
meets) and the actions it offers. `keying(item)` is `state_of(item, data, meets)`, except on a rare item when every offered action
reads of a rare item only what `items.pool` reads (`reads_only_the_pool_on_a_rare`):

1. the crafted mark is dropped from every slot. No such action reads it on a rare: the lower essences act on magic items only
   (`essence.lower_tiers_magic_to_rare`), a Chaos Orb and an Orb of Annulment remove a crafted mod with the same chance as any other
   (`chaos_orb.removal_uniform`, `orb_of_annulment.removal_uniform`), an Exalted or Chaos Orb reads the item's groups and free sides,
   and the goal check reads no mark. No action makes a rare item magic again, so the mark is never read later either.
2. a junk slot is held only as its side, the pool weights it blocks and whether it is fractured (`Junk`). A mod group set is junk when no mod of it meets a
   requirement and it is clean: every mod that can be on the item (the pool of the start made rare, the start's own mods and every
   essence's mod on the base) whose groups meet it has exactly these groups, every tier ladder of the pool (`floor.py`'s ladder:
   type, side, domain) with a mod of it has only mods of it, and the tags explicit mods add (`mod_weight.explicit_mods_add_tags`,
   #1988) leave it alone: none of its mods adds a tag that changes whether a mod of the search rolls, and none is a mod whose
   rolling such a tag changes (`_tag_touched`). Its weights are, for each floor an offered Exalted or Chaos Orb draws under (no
   floor for the plain orb), the pool weight of its mods on each side after that floor's cut.

Why part 2 is exact. Two rare items X and Y of one key hold the same explicit slots, the same unrevealed slots and the same multiset
of `Junk` (so the same count of slots per side), and differ only in which clean junk group sets stand behind equal `Junk`. The
actions that act on a rare item and read the item do it so:

- a removal (Chaos, Annulment) is uniform over the removable slots (every slot but a fractured one, junk or not: the key holds
  the fractured mark of each); X and Y have as many, and removing a slot of one key from each leaves items of one key again;
- an add (Exalted, Chaos after its removal) draws from the pool: the mods of the base and item level whose side is free (the same on
  X and Y), whose groups meet none the item holds and whose spawn tags the item's tags admit, cut by the orb's floor per ladder. The
  item's tags are the base's, its implicits' and warping runes' (constants of the search) and those its explicit mods add: the same
  on X and Y, since a slot holds the tags its mod adds and no junk mod adds one that acts. A clean set's mods are blocked exactly by
  holding that set and by nothing else (no added tag touches them), and its ladders hold only its mods, so the floor cuts them the
  same whatever else the item holds. The pool of X is then the common part (the same on X and Y) plus the clean sets X does not
  hold; the junk sets of one weight class that X does not hold are the class's sets less the ones X holds, as many as Y's and of the
  same weights. Each draw lands in the key of its side and its `Junk` (or its explicit slot), with the same summed weight on X and
  Y;
- a Fracturing Orb (#2034, `actions/fracture.py`) reads the rarity, how many explicit slots and unrevealed slots the item holds,
  whether one is fractured and which are desecrated, all of which the key holds (a desecrated junk slot keeps its mark, `Junk.desecrated`), and fractures one
  slot that is not desecrated with equal chance: X and Y have as many, and fracturing a slot of one key on each (an explicit slot,
  or a `Junk` that keeps its weights and takes the fractured mark) leaves items of one key. It reads no crafted mark (a crafted mod
  is fractured as any other) and no pool, so it is in `POOL_ONLY_ON_A_RARE` with the orbs. A fractured junk mod stays junk: it
  blocks the same pool weights and is never removed, on X as on Y;
- the goal check reads only which mods meet which requirements, and no junk mod meets one.

So every action gives X and Y the same distribution over keys, and the goal check the same verdict: the search may keep either.

The side omens of the rare orbs (#2015, `actions/rare.py`) keep the orbs in `POOL_ONLY_ON_A_RARE`, since what they read is still
only the pool and the slots per side:

- a side-restricted removal (Chaos with a Sinistral or Dextral Erasure omen, Annulment with a Sinistral or Dextral Annulment omen)
  is uniform over the removable slots of one side; the key holds each slot's side (an explicit slot's, a `Junk`'s, an unrevealed
  slot's), so X and Y have as many removable slots on that side, and removing a slot of one key from each leaves items of one key.
  Whether it is refused reads only whether that side has a removable slot, which the key holds (a fractured junk slot keeps its
  fractured mark, `Junk.fractured`): the same on X and Y;
- a side-restricted add (Exalted with a Sinistral or Dextral Exaltation omen) draws from the pool's mods of one side: the argument
  above restricted to that side, whose weights `Junk` holds per side; whether it is refused reads that side's free slots;
- a double add (the Greater Exaltation omen, with or without a side omen) is two such adds one after the other, each from the item
  as it stands: the first gives X and Y the same distribution over keys, and the second, from items of one key, again; whether it is
  refused reads the free slots and whether some order of draws finds an empty pool, both of the key. Its floor is the orb's, among
  the floors `Junk` is weighed under.

Desecration (#2025, `actions/desecration.py`) is in `POOL_ONLY_ON_A_RARE` too, with two cuts the key makes while it is offered
(`_desecration_cuts`):

- a bone (`Desecrate`) reads the rarity, the base's kind and item level (constants), whether the item holds a desecrated mod or an
  unrevealed slot (in the key: a desecrated slot is never junk, an unrevealed slot is held by its side), the free slots per side and
  the removable slots of a side (as the side-restricted removal above), and whether it holds the Mark of the Abyssal Lord: so a
  group set holding the mark's group is never junk while a bone is offered. The slot it adds keeps the bone's reveal floor, which
  the key holds (`State.unrevealed_floor`);
- a reveal (`Reveal`) draws its ordinary options from the pool of the item without its slot, cut by the slot's floor, as an
  Exalted Orb draws (the argument of part 2, with the floors of the offered bones among the floors `Junk` is weighed under), and its
  exclusive options from the desecrated mods that can roll on the base, blocked by the groups held: those mods count among the mods
  that can be on the item when a group set is judged clean (a set one of them touches is not junk), and the tags they add or read
  among the tags that may touch a mod (`_tag_touched`). The option kept is a desecrated slot; one of a junk group set is held as
  `Junk` with its desecrated mark (`Junk.desecrated`): two items of one key show sets of options that lead to the same keys, a junk
  option of one set's groups on X where Y shows another set of the same weights, which is junk again with the same mark. Which
  option the player keeps reads only the values of those keys;
- an Orb of Annulment with Omen of Light (`AnnulDesecrated`) removes the one desecrated slot or unrevealed slot, both in the key.

Part 1 and 2 hold for the actions `reads_only_the_pool_on_a_rare` lists. A Perfect or Corrupted essence (`ReplaceWithEssence`,
#1920) reads of a rare two things more, and while one is offered the key keeps them (`READS_CRAFTED_AND_ITS_GROUPS`):

- it is refused on an item at its crafted-mod limit (`essence.on_item_with_crafted_mod`), so the crafted mark is kept on a rare, on
  a junk mod too (`Junk.crafted`; part 1 off);
- which mod it adds, and whether it is refused, reads the item's groups against the groups of the mods it may give (and the
  desecrated marks and the free sides, which the key holds), so a group set that meets one of those groups is not junk, except on a
  crafted mod while the crafted limit is one: that item is at its limit, every such essence is refused on it whatever its groups,
  and once a removal takes the crafted mod its groups are gone with it. Only for a set whose pool weights are zero or shared with no
  other junk set (`_read_free`): with weights equal to another set's, an Exalted or Chaos Orb would add, on the item holding the
  other set, a mod of the read set (an explicit slot) and, on the item holding the read set, a mod of the other (junk).

The rest of it is a removal, uniform over the removable slots of one side or of both (`essence.replace_mod_drawn_first`), which the
key holds as Chaos's removal is held, and the add of a fixed crafted mod, the same on two items of one key. With a Crystallisation
omen (`ReplaceWithEssence.omen`, #1934) it reads nothing more: the removal is uniform over the removable slots of the omen's side,
and which mods may be drawn reads whether that side has a removable slot and which sides are free
(`omen.crystallisation_with_essence`), all of which the key holds (a fractured junk slot keeps its mark, `Junk.fractured`). So with those two cuts part
2's argument holds for it too. Any other action (an omen that reads a mod's tags) turns both parts off, and the search keys by
`state_of` alone. A test fails when `actions` exports an action this module has not classed.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields, replace

from crafting_system_poe2.actions import (
    Action,
    Alchemy,
    AnnulDesecrated,
    Annulment,
    ApplyEssence,
    Augmentation,
    Chaos,
    Desecrate,
    Exalted,
    Fracture,
    Regal,
    ReplaceWithEssence,
    Reveal,
    Transmutation,
    bone_floor,
    floor_of,
    floored,
)
from crafting_system_poe2.actions.desecration import ABYSS_MARK, DESECRATED_DOMAIN
from crafting_system_poe2.actions.essence import FROM as ESSENCE_FROM
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side, crafted_limit, item_tags, pool

from .state import Junk, Slot, State, slot_of, state_of

# The actions that read of a rare item only its rarity, its free sides, its mod groups and how many removable slots it has: the
# magic orbs and the essences refuse a rare item (`ApplyEssence` is the lower essences' action, magic items only, and refuses a
# Perfect or Corrupted essence: those replace a mod on a rare, `essence.perfect_and_corrupted_replace`, another action), Regal and
# Alchemy make one from a magic or normal item, Exalted and Chaos add from the pool (Chaos after a uniform removal), Annulment
# removes uniformly, a Fracturing Orb fractures one slot not desecrated uniformly (it reads the count of slots and their fractured
# and desecrated marks, which the key holds). A test checks that every essence of the data is refused on a rare, and that `actions` exports no action
# this tuple leaves out.
# Desecration's three (#2025) with the cuts of `_desecration_cuts`, and the Fracturing Orb (#2034) (module docstring).
POOL_ONLY_ON_A_RARE: tuple[type, ...] = (
    Transmutation, Augmentation, ApplyEssence, Regal, Exalted, Chaos, Alchemy, Annulment, Desecrate, Reveal, AnnulDesecrated, Fracture,
)  # fmt: skip
# The actions that draw on a rare item, by their key in `currency_tier.floors`: their floors are the floors `Junk` is weighed under.
DRAWS_ON_A_RARE: dict[type, str] = {Exalted: "exalted_orb", Chaos: "chaos_orb"}
# The actions that read of a rare item, beyond the pool, its crafted marks and its groups against the mods they add (see the module
# docstring): the Perfect and Corrupted essences, with or without a Crystallisation omen.
READS_CRAFTED_AND_ITS_GROUPS: tuple[type, ...] = (ReplaceWithEssence,)


def reads_only_the_pool_on_a_rare(data: GameData, action: Action) -> bool:  # noqa: ARG001 (data: for an action classed by its data)
    """Whether `action` reads of a rare item only what the pool reads (see the module docstring)."""
    if isinstance(action, ApplyEssence):
        return ESSENCE_FROM is not Rarity.RARE
    return isinstance(action, POOL_ONLY_ON_A_RARE)


@dataclass(frozen=True)
class Keying:
    """The key of one search's states; see the module docstring. `reader` is the first offered action that reads more of a rare
    than the pool and is not of `READS_CRAFTED_AND_ITS_GROUPS` (then the key is `state_of`'s), `floors` the floors the junk weights
    are taken under, `junk` the weights of each clean junk group set (its sorted groups), `crafted` whether the crafted mark is kept
    on a rare (an action of `READS_CRAFTED_AND_ITS_GROUPS` is offered), `read` the junk group sets such an action reads (a slot of
    one is junk only when the slot is crafted and the set is in `read_free`: the crafted limit is one, so the item is at it and
    every such action is refused whatever its groups; `_read_free` says which sets)."""

    data: GameData
    meets: Callable[[str], tuple[int, ...]]
    reader: Action | None
    floors: tuple[int | None, ...]
    junk: dict[tuple[str, ...], tuple[tuple[int, int], ...]]
    crafted: bool = False
    read: frozenset[tuple[str, ...]] = frozenset()
    read_free: frozenset[tuple[str, ...]] = frozenset()
    _held: dict[tuple, tuple] = field(default_factory=dict, init=False, compare=False, repr=False)  # each mod's `_keyed`, by its id and marks

    @classmethod
    def of(cls, data: GameData, start: Item, meets: Callable[[str], tuple[int, ...]], actions: Iterable[Action]) -> "Keying":
        actions = tuple(actions)
        replacing = [action for action in actions if isinstance(action, READS_CRAFTED_AND_ITS_GROUPS)]
        reader = next(
            (
                action
                for action in actions
                if not reads_only_the_pool_on_a_rare(data, action) and not isinstance(action, READS_CRAFTED_AND_ITS_GROUPS)
            ),
            None,
        )
        floors = {floor_of(DRAWS_ON_A_RARE[type(action)], action.tier) for action in actions if type(action) in DRAWS_ON_A_RARE}
        floors |= _reveal_floors(actions)
        ordered = tuple(sorted(floors, key=lambda floor: -1 if floor is None else floor))
        read_groups = frozenset(
            group
            for action in replacing
            if action.essence_id in data.essences
            for mod_id in data.essence_mods(action.essence_id, start.base_id)
            if mod_id in data.mods
            for group in data.mods[mod_id].groups
        )
        junk = {} if reader is not None else _clean_junk(data, start, meets, ordered, _desecration_cuts(data, start, actions))
        read = frozenset(groups for groups in junk if not read_groups.isdisjoint(groups))
        free = _read_free(junk, read) if crafted_limit(start.raised) == 1 else frozenset()
        return cls(data, meets, reader, ordered, junk, bool(replacing), read, free)

    def __call__(self, item: Item) -> State:
        if self.reader is not None or item.rarity is not Rarity.RARE:
            return state_of(item, self.data, self.meets)
        held = self._held
        slots, junk = [], []
        for mod in item.mods:
            marks = (mod.mod_id, mod.crafted, mod.fractured, mod.desecrated)
            found = held.get(marks)
            if found is None:
                found = held[marks] = self._keyed(mod)
            (junk if found[2] else slots).append(found)
        if len(slots) > 1:
            slots.sort(key=_order)
        if len(junk) > 1:
            junk.sort(key=_order)
        return State(
            item.rarity, tuple(found[1] for found in slots), item.unrevealed, item.quality, item.corrupted, item.sanctified,
            item.mirrored, tuple(found[1] for found in junk), item.unrevealed_floor,
        )  # fmt: skip

    def _keyed(self, mod: ExplicitMod) -> tuple[tuple, Slot | Junk, bool]:
        """What one mod is in the key (#2080: kept per mod id and marks, `_held`): its order (the fields `Slot` or `Junk` sort by,
        so the key's slots sort as `sorted` sorts them), its `Slot` or `Junk`, and whether it is junk. `state_of`'s slot, then
        the cuts of the module docstring."""
        slot = slot_of(mod, self.data, self.meets)
        weights = self.junk.get(slot.groups)  # a fractured (#2034) or desecrated (#2025) junk mod keeps its marks in `Junk`
        if weights is not None and slot.groups in self.read and not (slot.crafted and slot.groups in self.read_free):
            weights = None
        if weights is None:
            kept = slot if self.crafted else replace(slot, crafted=False)
            return _fields_of(kept), kept, False
        held = Junk(slot.side, weights, self.crafted and slot.crafted, desecrated=slot.desecrated, fractured=slot.fractured)
        return _fields_of(held), held, True


def _fields_of(held: Slot | Junk) -> tuple:
    """The fields of a `Slot` or `Junk` in order: what its `order=True` comparison compares, so sorting by it sorts as `sorted` does."""
    return tuple(getattr(held, each.name) for each in fields(held))


def _order(found: tuple) -> tuple:
    return found[0]


def _read_free(
    junk: dict[tuple[str, ...], tuple[tuple[int, int], ...]], read: frozenset[tuple[str, ...]]
) -> frozenset[tuple[str, ...]]:
    """The read group sets a crafted slot of which may be junk at a crafted limit of one: those whose pool weights are zero under
    every floor (no pool draw tells them apart) or shared with no other junk set (no other set's `Junk` is the same). A read set of
    nonzero weights equal to another set's stays explicit even crafted: an Exalted or Chaos Orb would add the other set's mods on one
    item and the read set's (an explicit slot, not crafted) on the other, and the two would not be of one key."""
    free = set()
    for groups in read:
        weights = junk[groups]
        if all(weight == 0 for pair in weights for weight in pair) or sum(other == weights for other in junk.values()) == 1:
            free.add(groups)
    return frozenset(free)


@dataclass(frozen=True)
class _Cuts:
    """What desecration adds to the junk test (module docstring): the exclusive desecrated mods that can be on the item, and the
    mod groups no junk set may hold (the Abyss mark's, while a bone is offered)."""

    exclusive: frozenset[str] = frozenset()
    never_junk: frozenset[str] = frozenset()


def _reveal_floors(actions: tuple[Action, ...]) -> set[int | None]:
    """The reveal floors when a reveal is offered: None (a slot of a Preserved or Gnawed bone, or one the start holds) and the
    offered bones' (`bone_floor`: an Ancient bone's 40)."""
    if not any(isinstance(action, Reveal) for action in actions):
        return set()
    return {None} | {bone_floor(action.bone) for action in actions if isinstance(action, Desecrate)}


def _desecration_cuts(data: GameData, start: Item, actions: tuple[Action, ...]) -> _Cuts:
    """The cuts of `_Cuts` for the offered actions."""
    never = frozenset({ABYSS_MARK.value["group"]}) if any(isinstance(action, Desecrate) for action in actions) else frozenset()
    if not any(isinstance(action, Reveal) for action in actions):
        return _Cuts(never_junk=never)
    base = data.base_items[start.base_id]
    tags = frozenset(base.tags) | frozenset(base.implicit_tags) | frozenset(item_tags(data, start.base_id, start.raised))
    exclusive = frozenset(
        mod.id
        for mod in data.mods.values()
        if mod.domain == DESECRATED_DOMAIN and not mod.is_essence_only and mod.generation_type in {side.value for side in Side}
        and data.weights.weight(mod.id, start.base_id) and any(spawn.tag in tags for spawn in mod.spawn_tags)
    )  # fmt: skip
    return _Cuts(exclusive, never)


def _clean_junk(
    data: GameData,
    start: Item,
    meets: Callable[[str], tuple[int, ...]],
    floors: tuple[int | None, ...],
    cuts: _Cuts = _Cuts(),  # noqa: B008 (a frozen value)
) -> dict[tuple[str, ...], tuple[tuple[int, int], ...]]:
    """The weights of each clean junk group set of the search (see the module docstring); `cuts`, desecration's (`_Cuts`)."""
    found = pool(data, replace(start, rarity=Rarity.RARE, mods=(), unrevealed=()))
    in_pool = {entry.mod_id for entry in found.entries}
    essence_mods = {mod_id for essence_id in data.essences for mod_id in data.essence_mods(essence_id, start.base_id)}
    on_item = in_pool | essence_mods | {mod.mod_id for mod in start.mods} | cuts.exclusive  # the start's own mods too (#1988 checker)
    by_groups: dict[tuple[str, ...], set[str]] = {}
    for mod_id in on_item:
        by_groups.setdefault(tuple(sorted(data.mods[mod_id].groups)), set()).add(mod_id)

    def ladder(mod_id: str) -> tuple[str, str, str]:
        mod = data.mods[mod_id]
        return (mod.type, mod.generation_type, mod.domain)

    ladders: dict[tuple[str, str, str], set[str]] = {}
    for mod_id in in_pool:
        ladders.setdefault(ladder(mod_id), set()).add(mod_id)
    cut = [floored(data, found, floor) for floor in floors]
    touched = _tag_touched(data, start, on_item, bool(cuts.exclusive))
    if touched is None:
        return {}
    junk = {}
    for groups, mods in by_groups.items():
        touching = {mod_id for mod_id in on_item if not set(groups).isdisjoint(data.mods[mod_id].groups)}
        if touching != mods or any(meets(mod_id) for mod_id in mods) or not touched.isdisjoint(mods):
            continue
        if not cuts.never_junk.isdisjoint(groups) or not cuts.exclusive.isdisjoint(mods):
            continue
        if any(not ladders[ladder(mod_id)] <= mods for mod_id in mods & in_pool):
            continue
        junk[groups] = tuple(
            tuple(sum(entry.weight for entry in pool_cut.entries if entry.mod_id in mods and entry.side is side) for side in Side)
            for pool_cut in cut
        )
    return junk


def _tag_touched(data: GameData, start: Item, on_item: set[str], desecrated: bool = False) -> frozenset[str] | None:
    """The mods of `on_item` that the tags explicit mods add touch (`mod_weight.explicit_mods_add_tags`, #1988), or None.

    An added tag acts when some mod of the base's domain reads it among its spawn tags before the first of the search's constant tags
    (the base's, its implicits', its warping runes'), so that holding a mod that adds it changes whether that mod rolls. Touched are
    the mods of `on_item` that read an acting tag so and those that add one. None when an added tag would let a mod roll that the
    constant tags refuse (the pool would grow by mods outside `on_item`; no mod of the pinned export does): the key keeps no junk.
    With `desecrated` (a reveal is offered, #2025) the desecrated domain's mods are read too, as the reveal's exclusive options."""
    constant = item_tags(data, start.base_id, start.raised)
    added = {tag for mod_id in on_item for tag in data.mods[mod_id].adds_tags} - constant
    acting: set[str] = set()
    touched: set[str] = set()
    domain = data.base_items[start.base_id].domain
    for mod in data.mods.values():
        if mod.domain != domain and not (desecrated and mod.domain == DESECRATED_DOMAIN):
            continue
        for spawn in mod.spawn_tags:
            if spawn.tag in constant:
                break
            if spawn.tag in added:
                if spawn.can_roll:
                    return None
                acting.add(spawn.tag)
                if mod.id in on_item:
                    touched.add(mod.id)
    touched.update(mod_id for mod_id in on_item if not acting.isdisjoint(data.mods[mod_id].adds_tags))
    return frozenset(touched)
