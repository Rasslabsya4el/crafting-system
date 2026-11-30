"""Which families the enabled actions can tell apart, and a concrete mod to stand for a slot.

A slot of a compressed state keeps no family unless an enabled action needs it. What an action needs
is its own declaration, `Action.reads(data)` (see `actions.Reads`): an action that reads nothing of
the junk erases it (a Chaos Orb, a Harvest reforge, an essence, a resonator) and needs no slot; one
that reads the junk needs its count, and the families it names (a bench craft: the families of its
mod, because it is refused when one is on the item), or every family when it names none. An action that
adds mods and keeps the junk (`Reads.adding`) needs the pool weight of the junk families, so they are
told apart by family type: side, and the weights and goal contribution of their mods. An action that
declares nothing reads everything, so with one of those every family is told apart.

With `metamods` (the state may hold a lock, an Attack or a Caster metamod) the junk is always kept and
told apart by family type, and the kind of a mod also carries the tags an Attack or Caster metamod looks
at (`"@attack"`, `"@attack+caster"`): an Annulment removes only the mods without a protected tag, so two
slots of one family type that differ in them are not alike. The "~n" of a kind stands for the family type
and never carries the tags itself (they belong to a mod); a family type is told from another one by the
tags of its mods too, so that a family whose mods differ in them is never mistaken for another family.

An action that rerolls the values of the mods an item holds (`Reads.rerolls_values`, a Divine Orb) makes the
result depend on which mod each slot stands for, as far as a roll requirement of the goal looks at its values.
Every ordinary family with a mod whose roll changes what it gives the goal (a rollable mod, `_rolls.py`) is then
told apart by MOD: all its mods have the kind `"$" + mod id`. The prefix is not "=" (that names a pool of families
in `_coarse.py`), "~" (a family type), "@" (the tags of a mod) or "#" (a family without a name).

An action that declares `Reads.input_classes` (the recombinator, ticket #217) makes the kinds of the family types finer: a junk mod has the kind
`"~n%p"`, its family type `n` and its place `p` in it (the position, in the sorted shapes of the family, of the mod's own shape: what it gives the goal
and its weight in the pool), because the action weighs the very mod a slot holds and not only its family. Two slots of one such kind are
interchangeable for the action and for the goal; which family of the type each is stays unknown, and the kernel of the action averages over it
(`_inputs.py`). A mod that is not in the pool of its family (an essence-only mod of a listed family, a tier above the item level) is a kind of its
own, `"$" + mod id`, and the kernel treats it, like a crafted mod, as a named holder of its family: the class slots of the other input may sit
in that family or not, with the chance the families of the type give them.

An action that reads which mods are influence mods of the item (`Reads.influenced`, an Orb of Dominance, an Awakener's Orb; ticket #155) makes
every influence mod of the item's influences a kind of its own, `"$" + mod id` as above: the families of the data hold ordinary and influence
mods together (Percentage Strength has 22 ordinary mods and 9 Shaper, Elder and other ones), so only the mod says which it is, and an Elevated mod
(spawn weight 0 on the influence tag, `data/elevated.json`) is one of them. The ordinary mods keep the kinds they would have had, and the representative of
such a kind is never an influence mod (`representative`), so the item the kernel builds holds no influence mod the state does not name. An item with
no influence has no influence mod and its states are what they were.

A veiled mod is never an ordinary one (ticket #145, ADR-0026). A mod unveiled from the pool (domain `unveiled`) has the kind
`"^" + family key`, whatever the enabled actions tell apart: it can share a family with an ordinary mod (Movement Speed on boots), and
the Veiled Exalted Orb and the Veiled Chaos Orb refuse an item that holds a veiled mod, so the state must know which of the two a
slot is. The veiled placeholder has the kind of its family (`"VeiledPrefix"`), which no ordinary pool lists, and its representative
is always the generic placeholder the orbs put on an item.
"""

from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable

from crafting_system.actions import BLOCKED_TAG, Action, Reads, build_pool, influence_spawn_test, item_tags
from crafting_system.data import GameData, Mod
from crafting_system.data.elevated import is_elevated
from crafting_system.items import GENERIC_PLACEHOLDERS, Item, Rarity, Side
from crafting_system.items.model import EXPLICIT_EXTRA_DOMAINS, UNVEILED_DOMAIN, VEILED_DOMAIN

ALIKE = ""  # the kind of a family that every enabled action treats like any other of its side
TYPE_PREFIX = "~"  # a kind that stands for a family type (pool weight), not for one family
MOD_PREFIX = "$"  # a kind that stands for one mod (a family with a rollable mod, when an action rerolls values): "$<mod id>"
TAG_MARK = "@"  # a kind with the protected tags of its mod: "<kind>@attack", "<kind>@attack+caster"
POSITION_MARK = "%"  # a family-type kind with the place of its mod in the type, when an action declares `Reads.input_classes`: "~3%1"
UNVEILED_PREFIX = "^"  # a kind that stands for a mod unveiled from the pool: "^<family key>", never an ordinary mod of that family
GENERIC_PLACEHOLDER_IDS = frozenset(GENERIC_PLACEHOLDERS.values())
PROTECTED_TAGS = frozenset(BLOCKED_TAG.values())  # the tags an Attack or Caster metamod keeps out of a draw and an Annulment


def family_key(mod: Mod) -> str:
    """The families of a mod as one string; a mod without a family stands alone."""
    return "|".join(mod.families) or f"#{mod.id}"


def base_kind(kind: str) -> str:
    """`kind` without the tags of its mod and the place of its mod in its family type: "~3@attack" -> "~3", "~3%1" -> "~3"."""
    base = kind.partition(TAG_MARK)[0]
    return base.partition(POSITION_MARK)[0] if base.startswith(TYPE_PREFIX) else base


def kind_position(kind: str) -> int | None:
    """The place of the mod in its family type that a kind carries ("~3%1@attack" -> 1); None for a kind without one."""
    base = kind.partition(TAG_MARK)[0]
    if not base.startswith(TYPE_PREFIX) or POSITION_MARK not in base:
        return None
    return int(base.partition(POSITION_MARK)[2])


def kind_tags(kind: str) -> frozenset[str]:
    """The protected tags a kind carries ("~3@attack+caster" -> {"attack", "caster"}); none for a kind without them."""
    tail = kind.partition(TAG_MARK)[2]
    return frozenset(tail.split("+")) if tail else frozenset()


def protected_tags(mod: Mod) -> frozenset[str]:
    """The tags of `mod` that an Attack or Caster metamod looks at."""
    return PROTECTED_TAGS & set(mod.implicit_tags)


def held_families(mod: Mod) -> set[str]:
    """The families a mod on an item occupies, one by one (a mod can have several)."""
    return set(mod.families) or {f"#{mod.id}"}


def kind_families(kind: str) -> set[str]:
    """The families a slot of an ordinary kind that is told apart by name holds: its family key ("A|B") split, a mod without a family ("#id") whole.

    The kind of a mod unveiled from the pool ("^A|B") holds the same families as the key behind its mark. Not for a family type ("~3"),
    a mod kind ("$id"), a crafted slot (a mod id) or ALIKE: those name no family.
    """
    base = base_kind(kind)
    if base.startswith(UNVEILED_PREFIX):
        base = base[len(UNVEILED_PREFIX) :]
    return {base} if base.startswith("#") else set(base.split("|"))


class TypeNumbers:
    """The number of every family type ("~n"), shared by the kinds of all influence sets of one abstraction.

    A family type is `(side, sorted (profile, weight) of its mods)`. The first types asked for are
    numbered in sorted order (the same on every run); a type met later, in another influence set, gets the
    next numbers, so one "~n" always stands for one family type and two pools that read alike share a signature.
    """

    def __init__(self) -> None:
        self._numbers: dict[tuple, int] = {}
        self._sides: dict[str, Side] = {}

    def kinds_of(self, types: Iterable[tuple]) -> dict[tuple, str]:
        """The kind of each family type of `types`, numbering the new ones in sorted order."""
        wanted = set(types)
        for key in sorted(key for key in wanted if key not in self._numbers):
            number = self._numbers[key] = len(self._numbers)
            self._sides[f"{TYPE_PREFIX}{number}"] = Side(key[0])
        return {key: f"{TYPE_PREFIX}{self._numbers[key]}" for key in wanted}

    def side_of(self, kind: str) -> Side:
        return self._sides[kind]


class Kinds:
    """The kind of every ordinary mod, and the representative mods that stand for slots.

    `actions` are the enabled actions. With none that reads the junk, nothing is kept for it. With one
    that adds mods and keeps the junk (`Reads.pool_weight`), a family that no action tells apart by
    name has the kind of its family type: its side and the sorted (`profile(mod)`, weight) of its mods
    in the pool of an empty rare item (with the item's `influences`), `profile` being what a mod gives the goal.
    """

    def __init__(
        self,
        data: GameData,
        base_id: str,
        item_level: int,
        actions: Iterable[Action],
        profile: Callable[[Mod], Hashable] = lambda mod: (),
        *,
        metamods: bool = False,
        influences: frozenset = frozenset(),
        numbers: TypeNumbers | None = None,
        rollable: Callable[[], Iterable[Mod]] = lambda: (),
        alike: bool = False,
        group_influenced: bool = False,
    ):
        self.data = data
        self.group_influenced = group_influenced  # influence mods an enabled action treats alike share one kind (`_influence_groups`, #1238)
        self._groups: dict[str, str] | None = None
        self._reads: dict[Action, Reads] = {}  # `reads`
        self.profile = profile
        self.alike = alike  # the slots of the ordinary mods drawn or held are told apart by side and protected tags alone (`slot_kind`, #1146)
        self.lumped: list[Mod] = []  # the mods `slot_kind` lumped, each once, in the order met (only appended to)
        self._lumped_seen: set[str] = set()
        self.base_id = base_id
        self.item_level = item_level
        self.metamods = metamods
        self.influences = influences
        self._numbers = numbers if numbers is not None else TypeNumbers()
        self.actions = tuple(actions)
        self.tracked = metamods or any(self.reads_junk(action) for action in self.actions)
        self._distinct: set[str] = set()
        self._everything = False
        self.by_weight = metamods
        self.fractures = False  # an enabled action may fracture a mod the item holds
        self.rerolls = False  # an enabled action rerolls the values of the mods the item holds
        self.influenced = False  # an enabled action reads which mods the item holds are influence mods (`Reads.influenced`)
        self._influence_test: Callable[[Mod], bool] | None = None
        self._rollable = rollable
        self._declared_by_mod: set[str] = set()  # the families an enabled action looks inside (`Reads.by_mod`)
        self.classed = False  # an enabled action declares `Reads.input_classes`: a junk mod is a family type and its place in it
        self._tagged: set[str] = set()  # the tags an enabled action restricts a draw to (`Reads.draw_tags`): a family type carries them
        self._levels: set[int] = set()  # the item levels an enabled action draws at (`Reads.draw_levels`): a family type carries the weights there
        for action in self.actions:
            reads = action.reads(data)
            self.fractures = self.fractures or reads.fractures
            self.rerolls = self.rerolls or reads.rerolls_values
            self.influenced = self.influenced or (reads.influenced and reads.junk)
            self.classed = self.classed or (reads.input_classes and reads.junk)
            self._declared_by_mod.update(reads.by_mod)
            if reads.junk and reads.pool_weight:
                self._tagged.update(reads.draw_tags)
                self._levels.update(reads.draw_levels)
            if not reads.junk:
                continue
            self.by_weight = self.by_weight or reads.pool_weight or reads.input_classes
            if reads.families is None:
                self._everything = True
            else:
                self._distinct.update(reads.families)
        self._listed: set[str] | None = None
        self._by_mod: set[str] | None = None
        self._by_family: dict[str, list[Mod]] | None = None
        self._mods_found: dict[tuple[str, Side, frozenset[str], bool], Mod | ValueError] = {}  # `_mod_of` of its arguments, or what it raised
        self._types: dict[str, str] | None = None
        self._places: dict[str, int] = {}  # mod id -> its place in its family type (with `classed`)
        self._members: dict[tuple[Side, str], list[tuple[str, tuple[Mod, ...]]]] = {}
        self._pooled = None

    @property
    def draw_levels(self) -> frozenset[int]:
        """The item levels an enabled action draws at (`Reads.draw_levels`): a family type carries the weights there."""
        return frozenset(self._levels)

    def reads(self, action: Action) -> Reads:
        """`action.reads(self.data)`, asked once per action (every pair asks it, `Abstraction._erases`: 2.4 million times on R05, #1178)."""
        found = self._reads.get(action)
        if found is None:
            found = self._reads[action] = action.reads(self.data)
        return found

    def reads_junk(self, action: Action) -> bool:
        """Whether `action` can see the mods that a Chaos Orb would erase (their number or their families)."""
        return self.reads(action).junk

    def is_influenced(self, mod: Mod) -> bool:
        """Whether `mod` is an influence mod of these kinds' influences that an enabled action tells apart (`Reads.influenced`); never for an item with no influence.

        The test is the one the actions read (`pool.influence_spawn_test`): the first spawn weight of the mod that the item has is the tag of an influence of
        the item, whatever its weight (an Elevated mod has weight 0). Raises what `item_tags` raises for an influenced item of a class with no influence key.
        """
        if not (self.influenced and self.influences):
            return False
        if self._influence_test is None:
            probe = Item.build(self.data, base_id=self.base_id, item_level=self.item_level, rarity=Rarity.RARE, influences=self.influences)
            self._influence_test = influence_spawn_test(self.data, probe)
        return self._influence_test(mod)

    def of(self, mod: Mod) -> str:
        """The kind of an ordinary (not crafted) mod: its family key, its family type's kind, or `ALIKE`.

        With `metamods` it also carries the protected tags of the mod (see the module docstring).
        """
        key = family_key(mod)
        if mod.domain == UNVEILED_DOMAIN:
            kind = UNVEILED_PREFIX + key  # a veiled mod, told apart from the ordinary mods of its family whatever an action reads
        elif key in self._families_by_mod():
            kind = MOD_PREFIX + mod.id
        elif self.is_influenced(mod):
            kind = MOD_PREFIX + self._influence_groups().get(mod.id, mod.id)  # the mod, or the one that stands for its group
        elif self._everything or key in self._distinct or key not in self._listed_families():
            kind = key
        elif self.by_weight:
            types = self._type_kinds()
            kind = types.get((key, mod.generation_type))
            if kind is None:  # a mod on a side where its family has no weight: the family's own type (the one side it has)
                kind = next((found for (name, _), found in types.items() if name == key), key)
            if self.classed and kind.startswith(TYPE_PREFIX):
                place = self._places.get(mod.id)
                kind = f"{kind}{POSITION_MARK}{place}" if place is not None else MOD_PREFIX + mod.id  # a mod the pool of its family lacks stands for itself
        else:
            kind = ALIKE
        if self.metamods:
            tags = protected_tags(mod)
            if tags:
                kind += TAG_MARK + "+".join(sorted(tags))
        return kind

    def slot_kind(self, mod: Mod) -> str:
        """The kind of the slot an ordinary (not crafted) mod fills: `of(mod)`, or with `alike` (the twin of `Abstraction.alike_twin`, #1146) `ALIKE`
        with the mod's protected tags under `metamods`, whatever the enabled actions read; a veiled placeholder or a mod unveiled from the pool keeps
        its own kind (the key holds it exactly, `Pattern.is_veiled`).

        The kinds a fractured mod keeps are `of`'s in both cases (`Abstraction._fractured_id`): only the ordinary slots are lumped.
        """
        if not self.alike or mod.domain in (UNVEILED_DOMAIN, VEILED_DOMAIN):
            return self.of(mod)
        if mod.id not in self._lumped_seen:  # what the bound's build teaches the slot universe (`Pattern.note_lumped`)
            self._lumped_seen.add(mod.id)
            self.lumped.append(mod)
        kind = ALIKE
        if self.metamods:
            tags = protected_tags(mod)
            if tags:
                kind += TAG_MARK + "+".join(sorted(tags))
        return kind

    def number_types(self) -> None:
        """Number the family types of this pool now (when mods are told apart by weight), before another influence set does."""
        if self.by_weight:
            self._type_kinds()

    def side_of(self, kind: str) -> Side:
        """The side of the family type a kind stands for ("~n", with or without tags); `ValueError` for another kind."""
        base = base_kind(kind)
        if not base.startswith(TYPE_PREFIX):
            raise ValueError(f"{kind!r} is not a family type")
        self._type_kinds()
        return self._numbers.side_of(base)

    def is_type_of_side(self, kind: str, side: Side) -> bool:
        """Whether `kind` is a family type ("~n", with or without tags or place) of `side`.

        Not so for the kind `of` gives a mod on a side where its family has no weight in the pool (an essence's mod, such as the Essence of
        Delirium's +2 to Level of Socketed Aura Gems, a suffix of a family the helmet pool lists only in prefixes): the type of the side the
        family has. A slot keeps its own side beside that kind; a fractured mod keeps no side and reads it from the type (`side_of`), so such a
        mod is fractured by its own id (`Abstraction._fractured_id`, #1723).
        """
        return base_kind(kind).startswith(TYPE_PREFIX) and self.side_of(kind) is side

    def shared_families(self, kind: str) -> set[str]:
        """The families a family-type kind ("~n", tags ignored) stands for, or none when it stands for just one."""
        found = self._members_of(self.side_of(kind), base_kind(kind))
        return {family for family, _ in found} if len(found) > 1 else set()

    def is_class(self, kind: str) -> bool:
        """Whether `kind` is a family type with the place of its mod (`Reads.input_classes`): a slot of it stands for a family of the type, which one is unknown."""
        return kind_position(kind) is not None

    def families_of_type(self, side: Side, kind: str) -> list[str]:
        """The families of the family type `kind` on `side`, in pool order (the places of a class kind exist in each of them)."""
        return [family for family, _ in self._members_of(side, base_kind(kind))]

    def representative(self, side: Side, kind: str, taken: set[str], family: str | None = None) -> Mod:
        """A mod to put on a concrete item for a slot of `side` and `kind`, of a family not in `taken`.

        The families of the chosen mod are added to `taken` (single families, as `held_families`).
        With `metamods`, the mod has exactly the protected tags the kind carries. With `family`, the family of a family type that the
        mod must be of (the kernel of a class kind places each slot in a family of its own choosing); the kind's place picks the mod.
        Raises `ValueError` when the item has no room for one more of that kind.
        """
        base, tags = base_kind(kind), kind_tags(kind)
        place = kind_position(kind)
        if base.startswith(MOD_PREFIX):
            mod = self.data.mods[base[len(MOD_PREFIX) :]]
            if mod.generation_type != side.value:
                raise ValueError(f"the mod {mod.id} is not a {side.value} mod")
            if held_families(mod) & taken:
                raise ValueError(f"two slots of the family of {mod.id}: one item cannot hold both")
            taken |= held_families(mod)
            return mod
        if base.startswith(UNVEILED_PREFIX):
            mod = self._mod_of(base[len(UNVEILED_PREFIX) :], side, tags, unveiled=True)
            if held_families(mod) & taken:
                raise ValueError(f"two slots of the family {base[len(UNVEILED_PREFIX) :]}: one item cannot hold both")
            taken |= held_families(mod)
            return mod
        if base != ALIKE and not base.startswith(TYPE_PREFIX):
            mod = self._mod_of(base, side, tags)
            if held_families(mod) & taken:
                raise ValueError(f"two slots of the family {base}: one item cannot hold both")
            taken |= held_families(mod)
            return mod
        for key, mods in self._members_of(side, base):
            if key in taken or (family is not None and key != family):
                continue
            for mod in mods:
                if self.is_influenced(mod):
                    continue  # the state names every influence mod it holds (`$<mod id>`), so an ordinary slot never stands for one
                if place is not None and self._places.get(mod.id) != place:
                    continue
                if not self.metamods or protected_tags(mod) == tags:
                    taken.add(key)
                    return mod
            if place is None and all(self.is_influenced(mod) for mod in mods) and (mod := self._named_only(key, side, tags, taken)) is not None:
                return mod  # the pool holds only influence mods of this family on this side: the slot is a mod an action names (below)
        if place is None:
            # No family of the type has an ordinary mod of the pool on this side with room and the kind's tags. `of` gives a mod that only an
            # action puts on the item by name (an essence's) the type of its family wherever the pool lists the family: on this side in mods
            # that carry other protected tags (#1453: the Screaming Essence of Woe's spell damage on R14's Hunter bow, tagged `caster`, is of
            # the family of the Hunter's untagged Chaos Damage over Time prefixes), on the other side, or in influence mods alone. Holding it
            # takes that weight out of the pool. A slot of such a mod stands for it, found in the data as the mod of a family the pool does not
            # list is (#1290: the Essence of Horror's suffix on a Shaper and Elder helmet is of the family of the influences' "supported by"
            # mods). Without it the state an essence gave was no item, and the bound's build met a key with no member.
            other = Side.SUFFIX if side is Side.PREFIX else Side.PREFIX
            for key, _ in (*self._members_of(side, base), *self._members_of(other, base)):
                if key not in taken and (family is None or key == family) and (mod := self._named_only(key, side, tags, taken)) is not None:
                    return mod
        raise ValueError(f"the state has more {side.value} slots of an ordinary family of that type than the pool has families")

    def _influence_groups(self) -> dict[str, str]:
        """The influence mods that share one kind, each to the id of the mod that stands for its group (#1238); a mod absent stands for itself.

        A group is the influence mods of one family on one side whose first spawn tag the item holds is one influence's, that give the goal
        the same (`profile`) and carry the same protected tags (`protected_tags`: a metamod reads them, and `representative` rebuilds the
        group's first mod), when the family is not told apart by mod and every enabled action that reads the influence mods treats them
        alike (`Action.influence_alike`: the Orb of Dominance when each upgrade is known and stays in the group). Its kind is `"$" + the id of
        its first mod` (the lowest required level, an Elevated mod last), so every reader of a `"$"` kind finds a mod of the group, whose
        families and side are the group's. Only with `group_influenced` (a goal without a roll limit: under one, which mod a slot holds
        decides its roll law, and an Elevated mod picked by the Orb of Dominance is rerolled).

        Exact: two states that differ only in which mod of a group a slot holds have the same results up to that, and the same cost. The
        listing draw of an influenced rare, which draws the influence mods one by one, then draws a group once (R20 with the Orb of
        Dominance: past 12 GB in one kernel with every mod apart).
        """
        if self._groups is not None:
            return self._groups
        self._groups = {}
        readers = [action for action in self.actions if self.reads(action).influenced]
        if not (self.group_influenced and self.influenced and self.influences and readers):
            return self._groups
        probe = Item.build(self.data, base_id=self.base_id, item_level=self.item_level, rarity=Rarity.RARE, influences=self.influences)
        held = frozenset(item_tags(self.data, probe))
        domains = {self.data.base_items[self.base_id].domain} | EXPLICIT_EXTRA_DOMAINS - {"crafted", UNVEILED_DOMAIN}
        by_mod = self._families_by_mod()
        grouped: dict[tuple, list[Mod]] = defaultdict(list)
        for mod in self.data.mods.values():
            if mod.domain not in domains or not mod.families or not self.is_influenced(mod):
                continue
            key = family_key(mod)
            if key in by_mod:
                continue
            tag = next((spawn.tag for spawn in mod.spawn_weights if spawn.tag in held), None)
            grouped[key, mod.generation_type, tag, self.profile(mod), protected_tags(mod)].append(mod)
        for mods in grouped.values():
            if len(mods) < 2:
                continue
            mods.sort(key=lambda mod: (is_elevated(mod), mod.required_level, mod.id))
            group = tuple(mods)
            if all(action.influence_alike(self.data, probe, group) for action in readers):
                for mod in group:
                    self._groups[mod.id] = group[0].id
        return self._groups

    def _families_by_mod(self) -> set[str]:
        """The families told apart by mod: those with a rollable mod, when an enabled action rerolls values, and those an enabled action names (`Reads.by_mod`)."""
        if self._by_mod is None:
            rolled = {family_key(mod) for mod in self._rollable()} if self.rerolls else set()
            self._by_mod = rolled | self._declared_by_mod
        return self._by_mod

    def _listed_families(self) -> set[str]:
        if self._listed is None:
            self._listed = {family.family for family in self._pool()}
        return self._listed

    def _pool(self):
        if self._pooled is None:
            empty = Item.build(
                self.data, base_id=self.base_id, item_level=self.item_level, rarity=Rarity.RARE, influences=self.influences
            )
            self._pooled = build_pool(self.data, empty)
        return self._pooled

    def _named_only(self, key: str, side: Side, tags: frozenset[str], taken: set[str]) -> Mod | None:
        """The ordinary mod of the family `key` on `side` that the data holds and the pool does not (`_mod_of`), for a slot of the family's
        type that no mod of the pool can stand for (`representative`); None when the data has none or its families are `taken`."""
        try:
            mod = self._mod_of(key, side, tags)
        except ValueError:
            return None
        if held_families(mod) & taken:
            return None
        taken |= held_families(mod)
        return mod

    def _members_of(self, side: Side, kind: str) -> list[tuple[str, tuple[Mod, ...]]]:
        """The families (key and its mods) of the pool on `side` with this kind, in pool order."""
        if (side, kind) not in self._members:
            kinds = self._type_kinds() if self.by_weight else {}
            self._members[(side, kind)] = [
                (family.family, tuple(entry.mod for entry in family.mods))
                for family in self._pool()
                if family.side is side
                and family.family not in self._distinct
                and family.family not in self._families_by_mod()
                and (kinds[family.family, family.side.value] if self.by_weight else ALIKE) == kind
            ]
        return self._members[(side, kind)]

    def _type_kinds(self) -> dict[tuple[str, str], str]:
        """The kind of each family of the pool that no action tells apart by name, by `(family, side)`: one per family type, numbered in sorted order.

        A family with mods on both sides has a kind for each side. Its type holds the mods of the other
        side too, because holding the one takes the other out of the pool: a family of one side never
        shares a type with it.
        """
        if self._types is None:
            pool = self._pool()
            shapes = {key: tuple(sorted(self._shape(mod, weights) for mod, weights in mods.values())) for key, mods in self._weighted_mods().items()}
            sides_of: dict[str, list[str]] = defaultdict(list)
            for name, side in shapes:
                sides_of[name].append(side)
            types = {}
            for family in pool:
                if family.family in self._distinct or family.family in self._families_by_mod():
                    continue
                side = family.side.value
                other = tuple(sorted((o, shapes[family.family, o]) for o in sides_of[family.family] if o != side))
                types[family.family, side] = (side, shapes[family.family, side], other)
            kinds = self._numbers.kinds_of(types.values())
            self._types = {name: kinds[kind] for name, kind in types.items()}
            if self.classed:
                for (name, side), mods in self._weighted_mods().items():
                    if (name, side) not in types:
                        continue
                    ordered = types[name, side][1]
                    for mod, weights in mods.values():
                        if weights[0] > 0:  # a mod of the pool (a mod of another level only has weight 0 here)
                            self._places[mod.id] = ordered.index(self._shape(mod, weights))
        return self._types

    def _weighted_mods(self) -> dict[tuple[str, str], dict[str, tuple[Mod, list]]]:
        """For each `(family, side)` of the pool, its mods with their weight in the pool of the item and (`Reads.draw_levels`) at each other level.

        Without a level it is the mods of the pool with their weights. With one, a mod of a family that only the pool at
        that level holds counts too, with weight 0 at the item's level, so that the type tells that family from one without it.
        """
        rows: dict[tuple[str, str], dict[str, tuple[Mod, list]]] = {}
        levels = sorted(self._levels)
        for index, family_pool in enumerate((self._pool(), *(self._pool_at(level) for level in levels))):
            for family in family_pool:
                mods = rows.setdefault((family.family, family.side.value), {})
                for entry in family.mods:
                    mods.setdefault(entry.mod.id, (entry.mod, [0] * (1 + len(levels))))[1][index] = entry.weight
        return rows

    def _pool_at(self, level: int):
        """The pool of an empty rare item of this base at item level `level`, with the influences of these kinds."""
        empty = Item.build(self.data, base_id=self.base_id, item_level=level, rarity=Rarity.RARE, influences=self.influences)
        return build_pool(self.data, empty)

    def _shape(self, mod: Mod, weights: list) -> tuple:
        """What a mod of a family adds to its family type: what it gives the goal and its weight, and with `metamods` its protected tags.

        The tags are in the type (not only in the kind of a mod), so two families that hold the same mods
        apart from their tags never share a type: the representative of a slot is then any family of its type.
        With `Reads.draw_tags` it carries the tags an action draws by, and with `Reads.draw_levels` the weight at each of those levels.
        """
        shape = (self.profile(mod), weights[0])
        if self.metamods:
            shape = (*shape, tuple(sorted(protected_tags(mod))))
        if self._tagged:
            shape = (*shape, tuple(sorted(self._tagged & set(mod.implicit_tags))))
        if len(weights) > 1:
            shape = (*shape, tuple(weights[1:]))
        return shape

    def _mod_of(self, key: str, side: Side, tags: frozenset[str] = frozenset(), *, unveiled: bool = False) -> Mod:
        """A mod of the family `key` on `side` that a slot can hold, found in the data (with `metamods`, with exactly `tags`).

        An ordinary kind never finds a mod unveiled from the pool; `unveiled` finds one of the unveiled domain. Of the
        placeholders of a family it finds the generic one (`VeiledPrefix`, `VeiledSuffix`), the one the orbs put on an item.

        The answer is a function of the arguments and of what the kinds were made with, so it is found once (`_mods_found`): every item a
        kernel is given is built from these mods, one for each slot, and the build of the bound builds an item for each member (#1170).
        """
        found = self._mods_found.get((key, side, tags, unveiled))
        if found is None:
            try:
                found = self._find_mod(key, side, tags, unveiled)
            except ValueError as error:
                found = unraised(error)
            self._mods_found[(key, side, tags, unveiled)] = found
        if isinstance(found, ValueError):
            raise unraised(found)
        return found

    def _find_mod(self, key: str, side: Side, tags: frozenset[str], unveiled: bool) -> Mod:
        """`_mod_of`, searched in the data."""
        if self._by_family is None:
            grouped: dict[str, list[Mod]] = {}
            for mod in self.data.mods.values():
                grouped.setdefault(family_key(mod), []).append(mod)
            self._by_family = grouped
        domain = self.data.base_items[self.base_id].domain
        domains = {UNVEILED_DOMAIN} if unveiled else ({domain} | EXPLICIT_EXTRA_DOMAINS) - {"crafted", UNVEILED_DOMAIN}
        found = [
            mod
            for mod in self._by_family.get(key, ())
            if mod.generation_type == side.value
            and mod.domain in domains
            and (not self.metamods or protected_tags(mod) == tags)
            and not self.is_influenced(mod)
        ]
        if not found:
            raise ValueError(f"no {side.value} mod of the family {key} fits a base like {self.base_id}")
        # the data order decides, except that a signature placeholder comes after the generic one
        return min(found, key=lambda mod: mod.domain == VEILED_DOMAIN and mod.id not in GENERIC_PLACEHOLDER_IDS)


def unraised(error: BaseException) -> BaseException:
    """A copy of `error` that has never been raised: the same type, arguments and attributes, its cause copied so too, and no traceback (#1332).

    A refusal that a cache keeps (a pair's, a refusal class's, an item's, a mod's) is raised again many times. Raised itself, the kept object
    took a traceback each time, and a traceback holds the frames it passed through and the frames that called them (a frame keeps its caller
    once it ends): the frame of the bound's build that met the refusal last, and with it the builder, its kernel keys and its members. On R13
    the abstraction of the first round kept its builder (5.6 GB) and its members' feasibility (1.5 GB) alive through every later round this way.
    So the caches keep a copy that is never raised, and raise a fresh copy of it each time. `with_traceback(None)` before a raise did not
    help: the raise gives the same object its new traceback as it travels."""
    kind = type(error)
    copy = kind.__new__(kind, *error.args)
    copy.__dict__.update(getattr(error, "__dict__", {}))
    if error.__cause__ is not None:
        copy.__cause__ = unraised(error.__cause__)
    copy.__suppress_context__ = error.__suppress_context__
    return copy
