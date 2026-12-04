"""Desecration (#2017, offered in plans by #2025): a bone adds an unrevealed desecrated slot to a rare item, and the Well of Souls
reveals it as the player's choice of one of three options.

- `Desecrate(bone, omen=None)`, an `Action` (`outcomes.py`). A bone is named as the game names it ("Preserved Rib", "Gnawed
  Jawbone", "Ancient Collarbone", "Preserved Cranium"). It is legal on a rare (`desecration.bones_by_item_class`: "Desecrates a
  Rare ...") of its kind: a Jawbone a weapon or quiver, a Rib an armour, a Collarbone an amulet, ring or belt, a Cranium a jewel.
  The kind is read on the base's tags: `armour`, `quiver`, `amulet`, `ring`, `belt`, `jewel`, and a weapon is a base tagged
  `onehand` or `twohand` (the export tags wands, staves and sceptres with no `weapon`). A Gnawed bone needs item level 64 or below
  (`desecration.gnawed_item_level_max`). Refused as well: an item that holds a desecrated mod or an unrevealed slot already
  (`mod_limits.desecrated_per_item`), a corrupted, mirrored or sanctified one (`marks.py`).

  Where the slot goes (`desecration.adds_unrevealed`, `desecration.full_item_removal`, `desecration.free_side_even`):
  - an item with the Mark of the Abyssal Lord loses the mark, never a random mod, and the slot takes the mark's side
    (`desecration.mark_of_abyssal_lord_replaced`), or a Necromancy omen's side when it has room once the mark is gone
    (`desecration.free_side_even`: the omen names the side; refused when that side is still full, as no claim says a second mod
    would go). The "higher tier" the claim gives that slot is not modelled: the slot holds no tier;
  - with Omen of Sinistral (Dextral) Necromancy (`omen.sinistral_necromancy`, `omen.dextral_necromancy`) the slot is a prefix
    (suffix); when that side is full, one of that side's removable mods (`rare.removable`: not fractured) is removed first, each
    with equal chance; refused when it has none;
  - with no omen, on a full item (no side with a free slot) one removable mod is removed first with equal chance and the slot takes
    its side; else the slot takes the free side, or either side with chance 1/2 when both are free (Craft of Exile's emulator).

- `reveal_options(data, item, side, *, floor=None, lump=None)`: the exact distribution over the sets of options a reveal of the
  unrevealed slot on `side` shows (`desecration.reveal_one_of_three`, `desecration.reveal_draw`,
  `desecration.reveal_exclusive_count`): first how many options are exclusive desecrated mods (1, 2 or 3 with chances 4/5, 3/20,
  1/20), drawn by Craft of Exile's weights without replacement and at most one per mod group from the exclusive mods that can roll
  there; then ordinary mods fill the three, drawn the same way from the item's pool (`items.pool`, of the item without the slot:
  groups held cut, tags read as the pool reads them, the item level gating) less the groups of the exclusive options drawn. An
  exclusive mod can roll when it is of the desecrated domain and the side, the item's tags admit it, its level is at most the item
  level (`desecration.exclusive_mod_level`: 65 for equipment, so an item below 65 gets three ordinary options), its groups are not
  held, and Craft of Exile weighs it on the base (`mod_weight.desecrated_as_given`); boots, gloves, helmets, body armours and shields
  have no exclusive prefix in that data (`desecration.no_exclusive_prefixes`, `desecration.no_exclusive_prefixes_shields`), so their
  prefix reveals are three ordinary mods. `floor` is an Ancient bone's (`bone_floor`, `desecration.ancient_floor_on_reveal`): it cuts
  the ordinary options as a Greater orb's floor cuts a pool (`floor.floored`, the best tier of a ladder wholly below it staying), and
  not the exclusive ones (level 65 anyway), as the emulator does. The caller passes the floor; the item keeps its bone's
  (`Item.unrevealed_floor`, set by `Desecrate`, #2025), which `Reveal` passes. With `lump` (as `draw.py` takes it) the mods of one stage with the same groups and key are one option, of their
  summed weight, named by the first of them: exact for a caller that tells mods apart by those only. Without it every mod is its own
  option, and a whole pool gives hundreds of thousands of sets: ask so on small pools only. A corrupted item is not refused here:
  Omen of Putrefaction makes corrupted items with unrevealed slots, which the game reveals.

- `with_echoes(options)`: Omen of Abyssal Echoes (`omen.abyssal_echoes`): the second set of options is drawn by the same rule,
  independently of the first (`desecration.abyssal_echoes_redraw`); the pair of distributions. Whether to reroll and which option
  to keep are the planner's choice (`Reveal`, `planner/choice.py`).

- `Reveal(echoes=False)`, the reveal as a plan step (#2025): `choices` gives the sets of options as items (each option kept: the
  slot gone, the option's mod on the item marked desecrated), the reveal floor read on the item (`Item.unrevealed_floor`, which
  `Desecrate` sets from its bone), and the planner picks one per set (`planner/choice.py`). It costs nothing
  (`desecration.reveal_costs_nothing`); with `echoes` it is the reveal with Omen of Abyssal Echoes, whose second set the planner may
  take instead. `outcomes` is the reveal whose player keeps one shown option at random, each with equal chance: a plain
  distribution for whoever reads it as an action; the planner reads `choices`.

- `AnnulDesecrated()`: an Orb of Annulment with Omen of Light (`omen.light`, `desecration.light_removes_unrevealed`): removes the
  desecrated mod, revealed or not, and nothing else; refused on an item with none.

Not here: the Lich omens (Sovereign, Liege, Blackblooded), Omen of Putrefaction, the Altered Collarbone
(Genesis Tree), the Vertebrae (waystones; no longer drops).
"""

from collections import defaultdict
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction

from crafting_system.budget import allowed

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

from .draw import Lump, kept, pool_of
from .marks import mark_refusal
from .outcomes import ActionRefused, Outcome, merged, sums_to_one
from .rare import FRACTURED, Removal, removable, without

BONES = get_rule("desecration.bones_by_item_class")
GNAWED = get_rule("desecration.gnawed_item_level_max")
ANCIENT = get_rule("desecration.ancient_mod_level_min")
PRESERVED = get_rule("desecration.preserved_no_limit")
ANCIENT_REVEAL = get_rule("desecration.ancient_floor_on_reveal")
ADDS = get_rule("desecration.adds_unrevealed")
FULL_ITEM = get_rule("desecration.full_item_removal")
FREE_SIDE = get_rule("desecration.free_side_even")
MARK = get_rule("desecration.mark_of_abyssal_lord_replaced")
ABYSS_MARK = get_rule("essence.abyss_mark_excludes_desecrated")
PER_ITEM = get_rule("mod_limits.desecrated_per_item")
ONE_OF_THREE = get_rule("desecration.reveal_one_of_three")
REVEAL_DRAW = get_rule("desecration.reveal_draw")
EXCLUSIVE_COUNT = get_rule("desecration.reveal_exclusive_count")
ECHOES = get_rule("desecration.abyssal_echoes_redraw")
NECROMANCY = (get_rule("omen.sinistral_necromancy"), get_rule("omen.dextral_necromancy"))

DESECRATED_DOMAIN = "desecrated"
ON = Rarity.RARE  # "Desecrates a Rare ..." (`desecration.bones_by_item_class`)
OPTIONS = ONE_OF_THREE.value["options"]
EXCLUSIVE_COUNTS = {int(count): Fraction(chance) for count, chance in EXCLUSIVE_COUNT.value["exclusive_count"].items()}
SIDE_CHANCE = {Side(side): Fraction(chance) for side, chance in FREE_SIDE.value.items()}
OMEN_SIDES = {rule.value["item"]: Side(rule.value["effect"]["adds_side"]) for rule in NECROMANCY}
WEAPON_TAGS = frozenset({"onehand", "twohand"})  # a weapon of `desecration.bones_by_item_class`, read on the base's tags
KINDS = {"Jawbone": "jawbone", "Rib": "rib", "Collarbone": "collarbone", "Cranium": "cranium"}
TIERS = {  # tier word -> the kinds it exists for (the claims name Gnawed and Ancient bones of Jawbone, Rib and Collarbone only)
    "Gnawed": ("jawbone", "rib", "collarbone"),
    "Preserved": ("jawbone", "rib", "collarbone", "cranium"),
    "Ancient": ("jawbone", "rib", "collarbone"),
}


def _parsed(bone: str) -> tuple[str, str]:
    """(tier word, kind) of the bone named `bone`; `ValueError` for a name that is no bone this module models."""
    tier, _, word = bone.partition(" ")
    kind = KINDS.get(word)
    if kind is None or kind not in TIERS.get(tier, ()):
        known = ", ".join(f"{t} {w}" for t, kinds in TIERS.items() for w, k in KINDS.items() if k in kinds)
        raise ValueError(f"{bone!r} is not a bone desecration models ({known}); the Vertebrae no longer drops "
                         f"({BONES.id}) and the Altered Collarbone is the Genesis Tree's")
    return tier, kind


def bone_floor(bone: str) -> int | None:
    """The minimum modifier level a reveal of the slot `bone` makes is cut by: an Ancient bone's 40
    (`desecration.ancient_mod_level_min`), None for a Gnawed or Preserved one (`desecration.preserved_no_limit`)."""
    tier, _ = _parsed(bone)
    return ANCIENT.value["mod_level_min"] if tier == "Ancient" else None


def bones_for(data: GameData, base_id: str) -> tuple[str, ...]:
    """The names of the bones this module models that desecrate a rare of `base_id` (its kinds, `desecration.bones_by_item_class`),
    Gnawed, Preserved, then Ancient."""
    kinds = _kinds_of(data, base_id)
    return tuple(
        f"{tier} {word}"
        for tier, tier_kinds in TIERS.items()
        for word, kind in KINDS.items()
        if kind in tier_kinds and kinds & set(BONES.value[kind])
    )


def _kinds_of(data: GameData, base_id: str) -> frozenset[str]:
    """The item kinds of `desecration.bones_by_item_class` the base is, read on its tags (module docstring)."""
    base = data.base_items[base_id]
    tags = frozenset(base.tags) | frozenset(base.implicit_tags)
    kinds = {kind for kind in ("armour", "quiver", "amulet", "ring", "belt", "jewel") if kind in tags}
    if tags & WEAPON_TAGS:
        kinds.add("weapon")
    return frozenset(kinds)


def _side_of(data: GameData, removed: Removal) -> Side:
    return removed if isinstance(removed, Side) else Side(data.mods[removed.mod_id].generation_type)


def _slot_added(item: Item, side: Side, floor: int | None = None) -> Item:
    """`item` with an unrevealed slot on `side` made by a bone of reveal floor `floor` (`bone_floor`), which the slot keeps."""
    return replace(item, unrevealed=(*item.unrevealed, side), unrevealed_floor=floor)


@dataclass(frozen=True, slots=True)
class Desecrate:
    """A bone (`bone`, the game's name) used on a rare, with an Omen of Sinistral or Dextral Necromancy or none (`omen`, its name)."""

    bone: str
    omen: str | None = None

    def __post_init__(self) -> None:
        _parsed(self.bone)
        if self.omen is not None and self.omen not in OMEN_SIDES:
            raise ValueError(f"{self.omen!r} is not an omen a bone takes here; the Necromancy omens are {', '.join(OMEN_SIDES)}")

    @property
    def name(self) -> str:
        return self.bone if self.omen is None else f"{self.bone} with {self.omen}"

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
        tier, kind = _parsed(self.bone)
        if item.rarity is not ON:
            return f"{self.name} needs a {ON} item, this one is {item.rarity} ({BONES.id})"
        allowed_kinds = BONES.value[kind]
        if not _kinds_of(data, item.base_id) & set(allowed_kinds):
            item_class = data.base_items[item.base_id].item_class
            return f"a {kind_word(self.bone)} desecrates a rare {' or '.join(allowed_kinds)}, not a {item_class} ({BONES.id})"
        if tier == "Gnawed" and item.item_level > GNAWED.value["item_level_max"]:
            return (f"a {self.bone} is used on items of item level {GNAWED.value['item_level_max']} or below, this one is "
                    f"{item.item_level} ({GNAWED.id})")
        if item.unrevealed or any(mod.desecrated for mod in item.mods):
            held = "an unrevealed desecrated slot" if item.unrevealed else "a desecrated mod"
            return f"the item holds {held} already; it cannot be desecrated again ({PER_ITEM.id})"
        omen_side = OMEN_SIDES.get(self.omen) if self.omen is not None else None
        floor = bone_floor(self.bone)
        marks = [mod for mod in item.mods if ABYSS_MARK.value["group"] in data.mods[mod.mod_id].groups]
        if marks:
            return self._replacing_mark(data, item, marks[0], omen_side, floor)
        if omen_side is not None:
            if item.free(data, omen_side) > 0:
                return (Outcome(_slot_added(item, omen_side, floor), Fraction(1)),)
            removals = [removed for removed in removable(item) if _side_of(data, removed) is omen_side]
            if not removals:
                return (f"the {omen_side.value}es are full and fractured, and {self.omen} puts the slot there: no {omen_side.value} "
                        f"can make room ({FULL_ITEM.id}, {FRACTURED.id})")
            return _after_removal(data, item, removals, omen_side, floor)
        free = [side for side in Side if item.free(data, side) > 0]
        if not free:
            removals = list(removable(item))
            if not removals:
                return f"the item is full and every mod is fractured: no mod can make room ({FULL_ITEM.id}, {FRACTURED.id})"
            return _after_removal(data, item, removals, None, floor)
        if len(free) == 1:
            return (Outcome(_slot_added(item, free[0], floor), Fraction(1)),)
        return merged({_slot_added(item, side, floor): SIDE_CHANCE[side] for side in Side})

    def _replacing_mark(
        self, data: GameData, item: Item, mark: ExplicitMod, omen_side: Side | None, floor: int | None
    ) -> str | tuple[Outcome, ...]:
        left = without(item, mark)
        side = omen_side or Side(data.mods[mark.mod_id].generation_type)
        if left.free(data, side) <= 0:
            return (f"the bone replaces the Mark of the Abyssal Lord ({MARK.id}), and {self.omen} puts the slot on the full "
                    f"{side.value} side; no claim says a second mod is removed")
        return (Outcome(_slot_added(left, side, floor), Fraction(1)),)


def kind_word(bone: str) -> str:
    """The kind word of a bone's name ("Rib" of "Preserved Rib")."""
    return bone.partition(" ")[2]


def _after_removal(
    data: GameData, item: Item, removals: Sequence[Removal], side: Side | None, floor: int | None
) -> tuple[Outcome, ...]:
    """One of `removals` removed with equal chance, then the slot on `side`, or on the removed mod's side when None."""
    parts: dict[Item, Fraction] = defaultdict(Fraction)
    for removed in removals:
        parts[_slot_added(without(item, removed), side or _side_of(data, removed), floor)] += Fraction(1, len(removals))
    return merged(dict(parts))


@dataclass(frozen=True, slots=True)
class Candidate:
    """A mod a reveal may offer: its id, its mod groups and its weight."""

    mod_id: str
    groups: frozenset[str]
    weight: int


@dataclass(frozen=True, slots=True)
class RevealSet:
    """One set of options a reveal shows (mod ids; three unless the pool runs out) and its exact probability."""

    options: frozenset[str]
    probability: Fraction


@dataclass(frozen=True, slots=True)
class _Bundle:
    groups: frozenset[str]
    weight: int
    members: tuple[tuple[str, int], ...]  # (the first mod of one key, the summed weight of the key's mods)


def _bundles(candidates: Sequence[Candidate], lump: Lump | None) -> list[_Bundle]:
    """The candidates by their groups (one draw picks one bundle, at most one per group), each bundle's mods by `lump`'s key."""
    by_groups: dict[frozenset[str], dict[Hashable, list]] = {}
    for candidate in candidates:
        key = candidate.mod_id if lump is None else lump(candidate.mod_id)
        members = by_groups.setdefault(candidate.groups, {})
        if key in members:
            members[key][1] += candidate.weight
        else:
            members[key] = [candidate.mod_id, candidate.weight]
    return [
        _Bundle(groups, sum(weight for _, weight in members.values()), tuple((mod_id, weight) for mod_id, weight in members.values()))
        for groups, members in by_groups.items()
    ]


def drawn_sets(candidates: Sequence[Candidate], picks: int, lump: Lump | None = None) -> dict[frozenset[str], Fraction]:
    """The sets of mods `picks` draws make from `candidates`, one after another, each by weight among the candidates not yet drawn
    whose groups no drawn mod holds (`desecration.reveal_draw`); fewer when they run out. Probabilities sum to 1."""
    bundles = _bundles(candidates, lump)
    orders: dict[frozenset[int], Fraction] = defaultdict(Fraction)

    def walk(chosen: tuple[int, ...], blocked: frozenset[str], probability: Fraction) -> None:
        if len(chosen) == picks:
            orders[frozenset(chosen)] += probability
            return
        open_ = [index for index, bundle in enumerate(bundles) if index not in chosen and blocked.isdisjoint(bundle.groups)]
        if not open_:
            orders[frozenset(chosen)] += probability
            return
        total = sum(bundles[index].weight for index in open_)
        for index in open_:
            walk((*chosen, index), blocked | bundles[index].groups, probability * Fraction(bundles[index].weight, total))

    walk((), frozenset(), Fraction(1))
    sets: dict[frozenset[str], Fraction] = defaultdict(Fraction)
    for chosen, probability in orders.items():
        partial: dict[frozenset[str], Fraction] = {frozenset(): probability}
        for index in chosen:
            bundle = bundles[index]
            partial = {
                mods | {mod_id}: share * Fraction(weight, bundle.weight)
                for mods, share in partial.items()
                for mod_id, weight in bundle.members
            }
        for mods, share in partial.items():
            sets[mods] += share
    return dict(sets)


def _exclusive(data: GameData, revealed_on: Item, side: Side) -> tuple[Candidate, ...]:
    """The exclusive desecrated mods that can roll on `revealed_on` (the item without the slot) on `side` (module docstring)."""
    key = ("desecrated", revealed_on.base_id, revealed_on.item_level, revealed_on.raised.tags, revealed_on.groups(data),
           revealed_on.added_tags(data), side)

    def compute() -> tuple[Candidate, ...]:
        tags = revealed_on.tags(data)
        taken = revealed_on.groups(data)
        found = []
        for mod in data.mods.values():
            if mod.domain != DESECRATED_DOMAIN or mod.generation_type != side.value or mod.is_essence_only:
                continue
            if mod.required_level > revealed_on.item_level or not mod.can_roll_on(tags) or not taken.isdisjoint(mod.groups):
                continue
            weight = data.weights.weight(mod.id, revealed_on.base_id)
            if weight:
                found.append(Candidate(mod.id, frozenset(mod.groups), weight))
        return tuple(sorted(found, key=lambda candidate: candidate.mod_id))

    return kept(data, key, compute)


def reveal_options(
    data: GameData, item: Item, side: Side, *, floor: int | None = None, lump: Lump | None = None
) -> tuple[RevealSet, ...]:
    """The exact distribution over the sets of options a reveal of `item`'s unrevealed slot on `side` shows (module docstring),
    sorted by their options. `ActionRefused` when the item holds no unrevealed slot on `side` or no mod can be offered."""
    allowance = allowed()
    if allowance is not None:
        allowance.tick()
    item.validate(data)
    side = Side(side)
    if side not in item.unrevealed:
        raise ActionRefused(f"the item holds no unrevealed {side.value} to reveal ({ADDS.id})")
    revealed_on = without(item, side)
    ordinary = tuple(
        Candidate(entry.mod_id, frozenset(data.mods[entry.mod_id].groups), entry.weight)
        for entry in pool_of(data, revealed_on, floor).entries
        if entry.side is side
    )
    exclusive = _exclusive(data, revealed_on, side)
    counts = EXCLUSIVE_COUNTS if exclusive else {0: Fraction(1)}
    sets: dict[frozenset[str], Fraction] = defaultdict(Fraction)
    filled: dict[tuple[frozenset[str], int], dict[frozenset[str], Fraction]] = {}
    for count, chance in counts.items():
        for drawn, probability in drawn_sets(exclusive, count, lump).items():
            blocked = frozenset(group for mod_id in drawn for group in data.mods[mod_id].groups)
            key = (frozenset(group for candidate in ordinary for group in candidate.groups) & blocked, OPTIONS - len(drawn))
            if key not in filled:
                left = [candidate for candidate in ordinary if blocked.isdisjoint(candidate.groups)]
                filled[key] = drawn_sets(left, key[1], lump)
            for rest, share in filled[key].items():
                sets[drawn | rest] += chance * probability * share
    if not any(sets):
        raise ActionRefused(f"no mod can be offered for the unrevealed {side.value} (item level {item.item_level}) ({REVEAL_DRAW.id})")
    if not sums_to_one(sets.values()):
        raise AssertionError(f"reveal probabilities sum to {sum(sets.values())}, not 1")
    return tuple(RevealSet(options, probability) for options, probability in sorted(sets.items(), key=lambda pair: sorted(pair[0])))


def with_echoes(options: tuple[RevealSet, ...]) -> tuple[tuple[RevealSet, ...], tuple[RevealSet, ...]]:
    """A reveal with Omen of Abyssal Echoes: the first set of options and, should the player reroll, the second, drawn by the same
    rule independently of the first (`desecration.abyssal_echoes_redraw`): the same distribution twice."""
    return options, options


REVEAL_PRICE = get_rule("desecration.reveal_costs_nothing")
ECHOES_OMEN = get_rule("omen.abyssal_echoes")
LIGHT = get_rule("omen.light")
LIGHT_UNREVEALED = get_rule("desecration.light_removes_unrevealed")
ANNULMENT_ON = (Rarity.MAGIC, Rarity.RARE)  # an Orb of Annulment acts on a magic or rare item (`actions/rare.py`)


def revealed(item: Item, mod_id: str) -> Item:
    """`item` once its unrevealed slot is revealed as `mod_id`: the slot and its floor gone, the mod on the item marked desecrated."""
    return replace(item, unrevealed=(), unrevealed_floor=None, mods=(*item.mods, ExplicitMod(mod_id, desecrated=True)))


@dataclass(frozen=True, slots=True)
class Reveal:
    """The reveal of an item's unrevealed slot at the Well of Souls, with Omen of Abyssal Echoes when `echoes` (module docstring)."""

    echoes: bool = False

    @property
    def name(self) -> str:
        place = "Reveal the desecrated mod at the Well of Souls"
        return f"{place} with {ECHOES_OMEN.value['item']}" if self.echoes else place

    def _side(self, item: Item) -> Side | str:
        """The side of the slot to reveal, or the reason there is none (a `Side` is a `str` too: test with `isinstance(.., Side)`)."""
        if not item.unrevealed:
            return f"the item holds no unrevealed desecrated slot to reveal ({ADDS.id})"
        if len(item.unrevealed) > 1:
            return f"the item holds {len(item.unrevealed)} unrevealed slots; one reveal of one slot is modelled ({PER_ITEM.id})"
        if item.mirrored:
            return f"a mirrored item cannot be changed ({REVEAL_PRICE.id})"
        return item.unrevealed[0]

    def refusal(self, data: GameData, item: Item) -> str | None:
        item.validate(data)
        side = self._side(item)
        return None if isinstance(side, Side) else side

    def choices(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[tuple[tuple[Item, ...], Fraction], ...]:
        """The sets of options a reveal shows, each as the items its options make (`revealed`), with its exact probability
        (`reveal_options` at the item's own floor, lumped by `lump`). `ActionRefused` when there is no slot to reveal."""
        side = self._side(item)
        if not isinstance(side, Side):
            raise ActionRefused(side)
        shown = reveal_options(data, item, side, floor=item.unrevealed_floor, lump=lump)
        made: dict[str, Item] = {}  # one item per option, shared by the sets that show it (#2080)
        for found in shown:
            for mod_id in found.options:
                if mod_id not in made:
                    made[mod_id] = revealed(item, mod_id)
        return tuple((tuple(made[mod_id] for mod_id in sorted(found.options)), found.probability) for found in shown)

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:
        """The reveal whose player keeps one shown option at random, each with equal chance (no reroll): see the module docstring."""
        parts: dict[Item, Fraction] = defaultdict(Fraction)
        for options, probability in self.choices(data, item, lump):
            for option in options:
                parts[option] += probability / len(options)
        return merged(dict(parts))


@dataclass(frozen=True, slots=True)
class AnnulDesecrated:
    """An Orb of Annulment with Omen of Light: removes the desecrated mod, revealed or not (module docstring)."""

    @property
    def name(self) -> str:
        return f"Orb of Annulment with {LIGHT.value['item']}"

    def _made(self, data: GameData, item: Item) -> str | Item:
        item.validate(data)
        marked = mark_refusal(self.name, item)
        if marked is not None:
            return marked
        if item.rarity not in ANNULMENT_ON:
            return f"{self.name} needs a magic or rare item, this one is {item.rarity}"
        if item.unrevealed:
            return without(item, item.unrevealed[0])
        held = [mod for mod in item.mods if mod.desecrated]
        if not held:
            return f"the item holds no desecrated mod for {LIGHT.value['item']} to remove ({LIGHT.id}, {LIGHT_UNREVEALED.id})"
        return without(item, held[0])

    def refusal(self, data: GameData, item: Item) -> str | None:
        made = self._made(data, item)
        return made if isinstance(made, str) else None

    def outcomes(self, data: GameData, item: Item, lump: Lump | None = None) -> tuple[Outcome, ...]:  # noqa: ARG002 (no draw)
        made = self._made(data, item)
        if isinstance(made, str):
            raise ActionRefused(made)
        return (Outcome(made, Fraction(1)),)
