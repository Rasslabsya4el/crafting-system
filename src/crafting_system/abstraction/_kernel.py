"""The abstraction of one base at one item level: compression, family types, the cached kernels."""

import math
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from fractions import Fraction
from typing import NamedTuple
from functools import reduce
from operator import attrgetter

from crafting_system import budget
from crafting_system.actions import (
    BLOCKING,
    Action,
    ActionOutcomes,
    ConsumesInputsError,
    LOCKED_SIDE,
    Fixed,
    Fractured,
    ImprintMove,
    Need,
    NotApplicableError,
    Outcomes,
    OutOfScopeError,
    Reading,
    Rerolled,
    allowed_by_tags,
    build_pool,
    floating,
    is_lock,
    is_table_family,
    partners,
)
from crafting_system.actions import PLAN_READING, Recounted, Spent, WeightReading, add_fractured, kept_tier_weights
from crafting_system.data import GameData, Mod
from crafting_system.items import (
    EldritchSide,
    ExplicitMod,
    ImplicitError,
    ImplicitMod,
    Influence,
    Item,
    ItemError,
    Metamod,
    PlainQuality,
    Quality,
    Rarity,
    Side,
    base_implicits,
    eldritch_grade,
    eldritch_side,
    is_corrupted_implicit,
    is_craftable_version,
    placeholder_families,
    spawn_weight,
    with_base_implicits,
)
from crafting_system.items.model import CRAFTED_DOMAIN, UNVEILED_DOMAIN, VEILED_DOMAIN
from crafting_system.items.words import base_words, mod_words, mod_words_of

from ._gaps import ModelGaps, Prunings
from ._goal import Goal, Status
from ._inputs import input_kernel
from ._recent import Recent, kept_entries
from ._kinds import GENERIC_PLACEHOLDER_IDS, MOD_PREFIX, TYPE_PREFIX, UNVEILED_PREFIX, Kinds, TypeNumbers, base_kind, held_families, protected_tags, unraised
from ._rolls import Cells, RollLaw, implicit_roll_law, implicit_values_for, is_rollable, multinomial, roll_law
from ._state import (
    CompressedState,
    Flags,
    FracturedMod,
    ImplicitSide,
    OfferedMod,
    Slot,
    best_of,
    implicit_line,
    implicit_status_of,
    status_of,
)

Label = Hashable  # the contribution to every leaf as ints (a `RollLaw` for a mod whose roll changes it); with junk slots kept, also the side and the kind
FamilyType = tuple[Side, tuple[tuple[Label, Fraction, bool], ...]]
ONE = Fraction(1)
_SLOT_KEY = attrgetter("key")
_ROLLED_BY_A_DRAW = "an action that draws a new implicit and rolls its value is not modelled; only an action that sets the implicit to a fixed result is"
_ROLLED_BY_A_FRACTURE = "a roll limit on a forced or rerolled mod of a draw that fractures one of its mods is not modelled yet"
Expanded = tuple[tuple[tuple[Status, ...], tuple[Slot, ...], Fraction], ...]  # (best of the new mods, the slots they add, chance)


class _Signature(tuple):
    """A pool signature that remembers its hash: nested tuples of Fractions are slow to hash, and it keys every cache lookup."""

    def __hash__(self) -> int:
        try:
            return self._hash  # type: ignore[attr-defined]
        except AttributeError:
            self._hash = value = tuple.__hash__(self)
            return value


@dataclass(frozen=True)
class CacheStats:
    """How the kernel cache was used: `kernels` distinct signatures computed, `hits` requests served by one."""

    kernels: int
    hits: int


PIECE_BITS = 8 * 1024  # `integer_weights` counts a piece of work for each kilobyte of an integer it makes (#2312)


def integer_weights(kernel: Mapping[CompressedState, Fraction]) -> dict[CompressedState, int]:
    """The kernel as integers proportional to its probabilities, with no common factor.

    Each weight is the common denominator of every outcome over its own, so a kernel of many outcomes whose chances have large coprime
    denominators gives one very large integer per outcome: a draw kernel's weights took a process from 4.3 to 8 GB in about 30 s, past its
    6,144 MB net, with no question of the net between (#2312: the kernel's kill took the plan in hand with it). Under a net on the clock
    (`budget.asking`) the making asks it as it folds the common denominator in, one distinct denominator at a time (one `math.lcm` over every
    outcome's was about 25 s with no question possible, #2318), as it makes each distinct denominator's quotient once, and as it scales and
    divides the outcomes (in place: the scaled and the divided weights are never held both), one piece of work per kilobyte of each integer
    made (`PIECE_BITS`; `budget.Allowance.tick`: at most every `budget.ASK_EVERY` pieces and `budget.ASK_SECONDS`), so at most about a megabyte
    a question for each kind of integer made, and the kernel is left unmade at the net (`budget.NetReached`) and the search stops there with
    its plan in hand. The weights are the same exact integers with a net or without. Nothing is asked outside a net, nor counted in a count."""
    if not kernel:
        return {}
    allowance = budget.allowed()
    tick = allowance.tick if allowance is not None and allowance.ask is not None else None
    chances = [(state, chance.numerator, chance.denominator) for state, chance in kernel.items()]
    # each distinct denominator once (#2318): the outcomes of a draw share few of them, and the common one and its quotients are made once each
    denominators = {denominator for _, _, denominator in chances}
    if tick is None:
        common = math.lcm(*denominators)
        factors = {denominator: common // denominator for denominator in denominators}
        weights = {state: numerator * factors[denominator] for state, numerator, denominator in chances}
        divisor = reduce(math.gcd, weights.values())
    else:
        # one piece of work per `PIECE_BITS` of an integer made: a weight is about as large as the common denominator, so 1,024 outcomes between
        # two questions could be gigabytes; counted by size, the questions come about every `budget.ASK_EVERY` such slices whatever the size.
        # The common denominator is folded one denominator at a time, so its making asks too: one call of `math.lcm` over every outcome's
        # denominator was about 25 s with no question (#2318)
        common = 1
        for denominator in denominators:
            common = math.lcm(common, denominator)
            tick(1 + common.bit_length() // PIECE_BITS)
        pieces = 1 + common.bit_length() // PIECE_BITS
        factors = {}
        for denominator in denominators:
            factors[denominator] = common // denominator
            tick(pieces)
        weights = {}
        divisor = 0
        for state, numerator, denominator in chances:
            weight = weights[state] = numerator * factors[denominator]
            if divisor != 1:
                divisor = math.gcd(divisor, weight)
            tick(pieces)
        del factors
    if divisor != 1:  # divided in place: the scaled weights and the divided ones are never held both (#2318)
        pieces = 1 + (common // divisor).bit_length() // PIECE_BITS
        for state, weight in weights.items():
            weights[state] = weight // divisor
            if tick is not None:
                tick(pieces)
    return weights


def _low_values(mod: Mod) -> tuple[int, ...]:
    return tuple(min(stat.min, stat.max) for stat in mod.stats)


Origins = dict[tuple[str, bool, bool], "FracturedMod | Slot"]  # (mod id, fractured, crafted) of the item given to an action
KEPT_VIEW = True  # an action that erases the ordinary mods, at an item whose lock keeps one side, is given the item without the other side's (`_kept_sides`, #1352); False: the whole item
CRAFTED_VIEW = True  # an action that erases the ordinary and the crafted mods (`Adds.keeps_crafted` False) is given the item without the crafted mods that hold no metamod (`_reads_crafted`, #1358); False: with every crafted mod
METAMOD_FAMILIES = frozenset(metamod.value for metamod in Metamod)
TYPES_KEPT = 65_536  # the families of pool tables whose type is remembered by object (`Abstraction._pool_types`); past it the memory starts again
SHARED_PAIRS = 4_096  # the prepared pairs kept from state to state (`Abstraction._shared_by`): past it the least recently used leaves. It is the size
# of a cache, the same for every route: a pair holds an item, its splits and, for each part, a tuple of the families of its pool. Those are the
# families of the pool table (`actions.pool._Table`), shared by every pair, unless the action reweighs the pool (a fossil set), which makes about
# 120 small objects a part: some kilobytes to some tens of kilobytes a pair, so at most a few hundred megabytes at the cap

DISTRIBUTION_SHARE, DISTRIBUTION_BYTES = 1 / 16, 500  # each of the label distributions' memos (`_cache`, `_expanded`) may hold this share of the
# memory net, in outcomes of about this many bytes (`_recent.kept_entries`, #1366). R04's first plan, on main 8a350184 (`.claude/scratch/t1366/p6-R04`):
# the walk made the kernels of the fossil sets at its chain's states, and the two memos grew by about 1 KB an outcome (3.3 million outcomes,
# 635 distributions after 296 kernels; a Tangled Fossil set adds about 169 distributions of 650,000 outcomes) until the 12 GB net cut the chain.
# Kept whole, they grow with every state the search reads; a distribution let go is made again when it is asked again, the same.
# A search counted in states (#1105) counts the outcomes of a distribution each time it is made, a remake too: where such a run stops may then
# depend on the net, a setting of the machine, as with `_pattern.LISTS_SHARE`; below a generation (about 800,000 outcomes at a 12 GB net) nothing is
# remade and the count is the count of a whole memo.
DISTRIBUTIONS_KEPT: int | None = None  # a generation of each, in outcomes, set by hand (the tests); None: from the net


def _distributions_kept() -> int:
    return DISTRIBUTIONS_KEPT or kept_entries(DISTRIBUTION_SHARE, DISTRIBUTION_BYTES)


def _distribution_memo() -> Recent:
    """A memo of label distributions keyed by pool signature, weighed by their outcomes, its generation a share of the net when it is written."""
    return Recent(_distributions_kept, weigh=len)


class _View(NamedTuple):
    """What the kernel of one action reads of a state: the projection of the state by what the action reads (`Abstraction._view`).

    It has the fields of a `CompressedState` that the item given to the action is built from, and no other: no `status` (the kernel reads the
    mods, not what they give the goal), and of the slots only the crafted ones when the action erases the ordinary mods. Everything the kernel of
    a mixture is computed from after `_prepare` is this object and the action, so a field left out of it cannot be read: there is none to read.
    """

    flags: Flags
    fractured: tuple[FracturedMod, ...]
    slots: tuple[Slot, ...]
    implicits: tuple[ImplicitSide, ...]
    quality: "Quality | PlainQuality | None"
    offer: tuple[OfferedMod, ...]
    imprints: tuple[CompressedState, ...]
    strands: int
    replaced: tuple[str, ...]


@dataclass
class _Prepared:
    """What one action says about one state: its outcomes, where each mod of the item given to it came from, its pool signatures."""

    outcomes: ActionOutcomes | None  # None: the pair is refused, and `refusal` is what `_prepare` raises for it
    origins: Origins
    signatures: tuple[Hashable, ...] | None = None
    splits: "tuple[_Split, ...] | None" = None  # the split of every part, read once for `kernel` and `kernel_key`
    item: Item | None = None  # the item the state stands for, as the action was given it
    imprints: tuple[CompressedState, ...] = ()  # the imprints of the state it was prepared for (ADR-0060)
    donors: tuple[Item, ...] = ()  # the inputs the outcomes were made with, when the kernel averages over them (`_inputs.py`): a result copies their implicits
    key: Hashable | None = None  # the key of the mixture's kernel (`Abstraction._mixture_key`), made once for the pair
    refusal: ValueError | None = None  # the refusal of the pair (`NotApplicableError` or `OutOfScopeError`): of the action, or of the key when `outcomes` is there


@dataclass(frozen=True)
class _Split:
    """A part's retained item read back into state terms: the fractured mods and slots it keeps, the new ones, the flags."""

    flags: Flags
    fractured: tuple[FracturedMod, ...]
    kept: tuple[Slot, ...]  # slots of mods the item already had
    new: tuple[Slot, ...]  # slots of mods the action put on it (stored: crafted ones, and every one when junk is kept)
    status: tuple[Status, ...]  # what the mods that stay give each leaf
    new_ids: tuple[str, ...]  # ids of the new mods, in the order of the retained item
    implicits: tuple[ImplicitSide, ...] = ()  # the Eldritch pair of the retained item and the implicits of the base a requirement names (ADR-0027); () when not kept
    quality: Quality | PlainQuality | None = None
    offer: tuple[OfferedMod, ...] = ()
    imprints: tuple[CompressedState, ...] = ()  # the states the retained item was imprinted at (ADR-0060); () when not kept or when no imprint can be used on it
    rolled: tuple[tuple[int, Cells], ...] = ()  # (index in `implicits`, roll law) of each implicit the action rolled afresh whose roll a requirement looks at (ticket #158); `implicits` shows them at their lowest values
    strands: int = 0  # the Memory Strand count of the retained item: the count before the craft for a spending action, whose spend `_mixture_kernel` spreads (ticket #277)
    replaced: tuple[str, ...] = ()  # the base implicits a corrupted implicit took the place of (`CompressedState.replaced`, ticket #528)
    rolls: tuple["_Roll", ...] = ()  # each mod of the result whose values the action rolls and a roll limit tells apart (#993): `kept`, `new` and `status` show it unrolled
    unrolled: tuple[Status, ...] = ()  # with `rolls`: what the mods that stay give each leaf, the rolled ones left out


@dataclass(frozen=True)
class _Roll:
    """A mod of a split whose values the action rolls in their range, with the law of that roll (#993).

    A new mod (forced by an essence, crafted at the bench, or put on by a fixed result) rolls its values like a drawn one; a kept mod that the
    action rolls afresh (`rerolled`: an Orb of Dominance's Elevated mod, an Awakener's Orb's kept influenced mod) rolls them like under a Divine
    Orb. `at` is its index in `_Split.kept` (`kept`) or `_Split.new`, or -1 for a new mod the split keeps no slot for (the junk is not kept);
    `mod_id` is the id of a new mod, which a crafted slot needs to read its canonical id again at each roll; `cells` the law (`_rolls.roll_law`).
    """

    at: int
    kept: bool
    mod_id: str
    crafted: bool
    cells: Cells


class _Context:
    """What depends on the influences of an item: the kinds, the labels of drawn mods. It holds no tier (ticket #484): a requirement reads
    the natural tier from the game data (`Wanted.tier_ok`), and a state never stores one."""

    def __init__(self, influences: frozenset[Influence], kinds: Kinds):
        self.influences = influences
        self.kinds = kinds
        self.labels: dict[str, Label] = {}
        self.lucky_labels: dict[str, Label] = {}  # the labels of a draw that rolls every value twice and keeps the better
        self.laws: dict[tuple[str, bool, bool], Cells] = {}  # (mod id, lucky, crafted) -> the roll law


def adds_metamod(data: GameData, action: Action) -> bool:
    """Whether `action` adds a lock or an Attack/Caster metamod: by name (a bench craft of one), or as a crafted mod it picks among the families it
    reads (the Wild Bristle Matron). An `Abstraction` with such an action tracks the protected tags of every mod and family (`metamods`), on every
    state; the planner's price cut (#1069) asks it to know which offers make the model that fine."""
    blocking = {metamod.value for metamod in BLOCKING}
    adds = action.adds(data)
    if adds.named is None:
        families = action.reads(data).families
        return bool(adds.crafted and families and blocking & set(families))
    return any(blocking & set(data.mods[mod_id].families) for mod_id in adds.named if mod_id in data.mods)


class Abstraction:
    """Design D for one base and item level: compress items, and get the exact kernel of an action.

    `actions` are the enabled actions that read the mods besides the fractured ones (`Action.reads`);
    an action that reads none of them is always known. They decide what a state keeps of the mods that
    are not fractured: with none that reads them (the default) only the crafted mods are kept; with
    one, every such mod is a slot of its side and kind (see `Kinds`). `kernel` refuses an action that
    reads them and is not enabled.

    `metamods` says that items may hold a lock (`Prefixes` / `Suffixes Cannot Be Changed`) or an Attack or
    Caster metamod; it is True whenever an enabled action adds one by name. The state then keeps every mod
    as a slot (a lock makes a reroll keep the locked side), told apart by family type and by the tags a
    metamod looks at, and `compress` refuses an item that holds one when it is False.

    `reading` (ticket #210) is the value of each rule axis the enabled actions read (`actions.model_readings`): the
    abstraction is then the ordinary model of that reading, and every kernel is taken at it. None is the plan's reading,
    and an input-free action has no axis, so for it nothing changes. With `allow_inputs` False (the planner, until
    the solver is given the donors, ticket #212) an action that consumes other items (`Action.inputs`) on the item of
    a state is refused with `OutOfScopeError`, so that it is never priced as if its inputs were free.

    The kinds of the mods are those of the pool of the item's influences, so an influence family is a family type. The kernel of a random action is cached by pool signature: two states whose pools have
    the same multiset of family types share one label distribution.

    `enchantment` is the mod id of the enchantment of the start item, or None. No action adds or removes one, so it is a constant of
    the problem and not part of the state; the items the kernel rebuilds from a state hold it, so that an action sees what the
    concrete item shows (the enchantment that lets an item hold two crafted mods, ADR-0053), and `compress` refuses an item whose
    enchantment is another.
    """

    def __init__(
        self,
        data: GameData,
        goal: Goal,
        base_id: str,
        item_level: int,
        actions: Iterable = (),
        *,
        metamods: bool = False,
        enchantment: str | None = None,
        reading: Reading | None = None,
        allow_inputs: bool = True,
        weights: WeightReading = PLAN_READING,
        alike: bool = False,
    ):
        if not isinstance(weights, WeightReading):
            raise ValueError(f"the reading of the kept tiers is a WeightReading, got {weights!r}")
        self.data = data
        self._weights = weights
        self._alike = alike  # a twin of `alike_twin`: the ordinary slots are told apart by side and protected tags alone (#1146)
        self._fracturing: dict[Action, bool] = {}  # an action -> whether it may fracture a mod it draws (`lumps`)
        self._crafted_kept: dict[Action, bool] = {}  # an action -> whether a crafted mod survives it (`Adds.keeps_crafted`; `_reads_crafted`)
        self._by_count: dict[Action, bool] = {}  # an action -> whether it declares `Action.refusal_by_count` (`refused_by_count`, #2343)
        self._metamod_kinds: dict[str, bool] = {}  # a crafted slot's mod id -> whether the mod is a metamod (`_view`)
        self.gaps = ModelGaps()  # the actions the model had no rule for, written by whoever walks this abstraction (ticket #506)
        self.prunings = Prunings()  # the offers left out of the states that cannot use them (K13)
        self._reading = reading
        self._allow_inputs = allow_inputs
        goal = goal.resolved(data, base_id, item_level)  # a leaf built by hand with a `min_tier` reads it from the data (#457)
        self.goal = goal
        self.base_id = base_id
        self.item_level = item_level
        self.enchantment = enchantment
        if enchantment is not None:  # a mod id that does not fit the base is the caller's error, raised here and not at the first kernel
            Item.build(data, base_id=base_id, item_level=item_level, rarity=Rarity.RARE, enchantment=enchantment)
        actions = tuple(actions)
        self._made_with = (actions, metamods, enchantment, reading, allow_inputs, weights)  # what `alike_twin` builds its twin with
        self._metamods = metamods or any(adds_metamod(data, action) for action in actions)
        self._roll_leaves = tuple(leaf for leaf in goal.leaves if leaf.has_roll_limit)  # a roll limit: a drawn mod rolls its values
        self._has_laws = bool(self._roll_leaves)
        self._roll_ids = frozenset().union(*(leaf.mod_ids for leaf in self._roll_leaves))
        self._implicit_roll_leaves = tuple(leaf for leaf in goal.implicits if leaf.has_roll_limit)  # a roll limit on an implicit: an implicit rolled afresh has a law (ticket #158)
        self._numbers = TypeNumbers()
        self._actions = actions
        reads, adds = [action.reads(data) for action in actions], [action.adds(data) for action in actions]
        self._tracks_implicits = bool(goal.implicits) or any(r.implicits for r in reads) or any(a.implicits for a in adds)
        self._tracks_quality = goal.quality is not None or any(r.quality for r in reads) or any(a.quality for a in adds)
        self._tracks_offer = any(r.offer for r in reads) or any(a.offer for a in adds)
        self._tracks_imprints = any(r.imprints for r in reads) or any(a.imprints for a in adds)
        self._snapshots: dict[Item, CompressedState] = {}  # the compressed state of an imprint, by the item it holds
        placeholders = placeholder_families(data)  # no ordinary mod has one: an action that reads one refuses by whether the item holds a veiled mod
        self._veiled_aware = self._tracks_offer or any(r.junk and (r.families is None or bool(r.families & placeholders)) for r in reads)
        self._sets_enchantment = any(a.enchantment for a in adds)  # the state never holds the enchantment (ADR-0050); this only lets `compress` see a result
        self._no_implicit = ImplicitSide(0, (Status.ABSENT,) * len(goal.implicits))
        # the implicits of the base a requirement names: the state keeps what each gives the goal after the Eldritch pair; one that nobody names decides nothing
        named = frozenset().union(*(leaf.mod_ids for leaf in goal.implicits))
        base = data.base_items.get(base_id)
        self._base_named = tuple(sorted(mod_id for mod_id in (base.implicits if base is not None else ()) if mod_id in named and mod_id in data.mods))
        self._implicit_values: dict[tuple[str, int, tuple[Status, ...]], tuple[int, ...]] = {}
        self._implicit_laws: dict[tuple[str, int], Cells] = {}
        # whether an enabled action takes a quality action off the states where it cannot help (`quality_offer_pruned`)
        self._quality_last = not goal.takes_corrupted or (goal.asks_corrupted and not any(a.corrupts and not a.keeps_mods for a in adds))
        # the quality is a finish (#159): once every other requirement passes only the quality actions are needed, since no other enabled action
        # changes the quality (a restart only gives back the start's, which no state is below: the quality of the type asked only rises)
        self._quality_finish = self._quality_last and goal.quality is not None and not any(a.quality and not a.only_quality for a in adds)
        # the lines a requirement names, when an enabled action moves an implicit inside its line: the state keeps the line of a side that holds one of them
        self._named_lines = (
            frozenset(implicit_line(mod_id) for leaf in goal.implicits for mod_id in leaf.mod_ids)
            if any(r.implicit_lines for r in reads)
            else frozenset()
        )
        self._eldritch: dict[tuple[EldritchSide, int], list[Mod]] | None = None
        self._implicit_mods: dict[tuple[EldritchSide, int, tuple[Status, ...], str], Mod] = {}
        self._offered_ids: dict[tuple[frozenset[Influence], str, tuple[Status, ...]], str] = {}
        self._offer_groups: dict[tuple[frozenset[Influence], str, tuple[Status, ...]], tuple[str, ...]] = {}  # (influences, canonical id, contribution) -> the ids it stands for, sorted
        self._contexts: dict[frozenset[Influence], _Context] = {}
        self._kinds = self._new_context(frozenset()).kinds
        if self._tracks_offer and not self._kinds.tracked:
            raise ValueError(
                "an action that reads or draws the unveil offer must read the junk: the veiled placeholder is a mod of the item"
            )
        self._canonical_group: dict[tuple, list[Mod]] | None = None
        self._canonical: dict[tuple[frozenset[Influence], str, tuple[Status, ...], bool], str] = {}
        self._prepared_by: dict[Hashable, _Prepared] = {}  # (action, view) -> the pair, for a view that holds the whole state: dropped after each state
        self._shared_by: dict[Hashable, _Prepared] = {}  # the same for a view smaller than its state (many states have it): kept, the latest used last
        self._items_by: dict[tuple[_View, bool], tuple[Item, Origins] | ValueError] = {}  # (view, erasing) -> `_item_of` of it, or what it raised (`_item_of_view`)
        self._enabled_checked: set[Action] = set()  # the actions `_check_enabled` passed
        self._refused_by: dict[Hashable, NotApplicableError] = {}  # the refusal class of a pair (`_refusal_class`) -> the game's refusal of it
        self._junk_of: dict[int, tuple[Item, int, tuple[tuple[str, frozenset[str]], ...]]] = {}  # id of an item -> (it, its rest, its junk)
        self._rests: dict[Hashable, int] = {}  # the item without its junk, apart from its count per side -> its number (`_junk_parts`)
        self._profiles: dict[CompressedState, tuple[int, tuple[tuple[str, frozenset[str]], ...], frozenset[str]] | None] = {}  # `refusal_class_of`
        self.share_refusals = True  # False: every pair asks the action whether it is refused (the reference of ticket #1178)
        self.refusals_shared = 0  # how many pairs took the refusal of another item of their refusal class (`_refusal_class`)
        self._free_lock: bool | None = None  # whether the game data has a lock outside the crafted domain (`_holds_lock`)
        self._lock_mods: dict[str, bool] = {}  # mod id -> whether it is a lock (Prefixes or Suffixes Cannot Be Changed)
        self.share_items = True  # False: every prepared pair builds its own item and asks validated results (the reference of ticket #935)
        self.project = True  # False: every action is prepared on the whole state (the reference the projection is tested against)
        self.outcome_calls = 0  # how many times an action was asked for its outcomes (`_outcomes`)
        self._has_partners: bool | None = None  # whether the pool of an empty rare item has a family with mods on both sides
        self._cache: Recent[dict[Hashable, Fraction]] = _distribution_memo()  # signature -> its label distribution, the ones read lately (#1366)
        self._input_kernels: dict[Hashable, dict[CompressedState, Fraction]] = {}  # the kernels averaged over the names of an input (`_inputs.py`)
        self._expanded: Recent[Expanded] = _distribution_memo()  # signature -> that distribution in state terms, the ones read lately (#1366)
        self._types_of: dict[tuple, tuple[object, int]] = {}  # (id of a pool family, tag, influences, blocked tags, lucky) -> (the family, the number of its type)
        self._type_numbers: dict[FamilyType, int] = {}  # a family type -> its number in the pool signatures of this abstraction
        self._signatures: dict[Hashable, Hashable] = {}  # one object per equal pool signature, so a lookup by it is an identity hit
        self._drawn_slots: dict[tuple, Slot] = {}
        self._drawn_best: dict[tuple, tuple[Status, ...]] = {}
        self._fractures: dict[Hashable, tuple[tuple[Hashable, Fraction], ...]] = {}
        self._spread: dict[tuple[RollLaw, int], list] = {}
        self._unrolled: set[Hashable] = set()  # signatures of fracturing pools that hold no rollable mod
        self._kernels = 0
        self._hits = 0
        self._approx: tuple = (_distribution_memo(), _distribution_memo(), {}, {})  # the caches of the distributions made in floats (`approximate`)

    @contextmanager
    def approximate(self):
        """Within the block the label distributions are made in floats, and cached apart from the exact ones (ticket #626).

        A float distribution is the exact one to about 1e-13 (`actions.draw.floating`): enough for a lower bound that shrinks every chance and gives the mass that is
        missing to a state that costs nothing (`abstraction._pattern`), and about 20 times faster to make. It must never reach an exact kernel, so the caches
        it fills (`_cache`, `_expanded`, `_fractures`, `_input_kernels`) are a second set that this block swaps in for its length.
        """
        names = ("_cache", "_expanded", "_fractures", "_input_kernels")
        saved = tuple(getattr(self, name) for name in names)
        for name, apart in zip(names, self._approx):
            setattr(self, name, apart)
        try:
            with floating():
                yield
        finally:
            self._approx = tuple(getattr(self, name) for name in names)
            for name, kept in zip(names, saved):
                setattr(self, name, kept)

    @property
    def weights(self) -> WeightReading:
        """What the kept tiers weigh after a cut in every kernel of this abstraction (ADR-0042, ticket #277): the plan reading of the claim
        `memory_strands.weights_of_kept_tiers` by default. Each reading is one ordinary model, as for `reading`."""
        return self._weights

    def _outcomes(self, action: Action, item: Item):
        """`action.outcomes_under` on `item` at this abstraction's reading, its cutting draws at `weights` (every kernel asks the action through here)."""
        self.outcome_calls += 1
        with kept_tier_weights(self._weights):
            return action.outcomes_under(self.data, item, self._reading)

    @property
    def reading(self) -> Reading | None:
        """The reading of the rule axes this abstraction's kernels are taken at (None: the plan's; each reading is one ordinary model, ADR-0033)."""
        return self._reading

    def inputs(self, state: CompressedState, action: Action) -> tuple[Need, ...]:
        """The `Need`s of `action` used on the item `state` stands for (`Action.inputs`); empty for an input-free action.

        The kernel of an action with inputs is the result of using it with them (the action finds its donor itself);
        what the donor is worth is the solver's, and which wanted states the planner builds for it is ticket #211.
        Raises what `kernel` raises when the action refuses the state's item.
        """
        self._check_enabled(action)
        return action.inputs(self.data, self._prepare(state, action).item)

    def donor_key(self, state: CompressedState, action: Action) -> Hashable:
        """What `action` reads of an input whose compressed state is `state`: the key of the want (ADR-0062 decision 1, tickets #214 and #217).

        Two inputs with one key give the action the same kernel on every state, so an acquisition ends at the first state with the wanted key,
        whatever else that state holds. One method for every action, a branch for each that reads a projection of its input:

        * `Reads.input_influenced` (an Awakener's Orb) reads the input's influences, whether it is corrupted and which influence mods it holds,
          each by mod id: the key is those three, and the ordinary mods, the values and the goal's statuses of the input are dropped.
          Raises `ValueError` when no enabled action tells the influence mods apart (`Reads.influenced`).
        * `Reads.input_classes` (a recombinator) reads the input's junk by class: the key is the compressed input without what the action never
          reads of it, the rarity (the action refuses a normal item, and the result's rarity follows its mods, so magic and rare are one), the
          unveil offer and the imprints (the result is a new item); the corruption stays (a corrupted input is refused).
        * Any other action reads the whole input, and its key is `state` itself.
        """
        self._check_enabled(action)
        reads = action.reads(self.data)
        if reads.input_mods and reads.input_influenced:
            if not self._kinds.influenced:
                raise ValueError("the key of an input that is read by its influence mods needs a state that tells them apart (an enabled action declaring `Reads.influenced`)")
            influences = state.flags.influences
            kinds = self._context(influences).kinds if influences else self._kinds
            named = sorted(
                slot.kind
                for slot in state.slots
                if base_kind(slot.kind).startswith(MOD_PREFIX) and kinds.is_influenced(self.data.mods[base_kind(slot.kind)[len(MOD_PREFIX) :]])
            )
            return (influences, state.flags.corrupted, tuple(named))
        if self._averages_inputs(action):
            flags = replace(state.flags, rarity=Rarity.NORMAL if state.flags.rarity is Rarity.NORMAL else Rarity.RARE)
            return replace(state, flags=flags, offer=(), imprints=())
        return state

    def reaches_donor(self, action: Action) -> Callable[[CompressedState, CompressedState], bool]:
        """The want predicate of the acquisition processes for `action`'s inputs: `state` reaches `want` when their `donor_key`s are equal."""
        return lambda state, want: self.donor_key(state, action) == self.donor_key(want, action)

    @property
    def keeps_junk(self) -> bool:
        """Whether a state stores the ordinary mods that are not fractured (an enabled action reads them)."""
        return self._kinds.tracked

    @property
    def tells_influenced(self) -> bool:
        """Whether a state tells the influence mods of the item's influences apart by mod: an enabled action reads which mods are influenced (`Reads.influenced`, ticket #155)."""
        return self._kinds.influenced

    @property
    def rerolls_values(self) -> bool:
        """Whether an enabled action rerolls the values of the mods an item holds (a Divine Orb): rollable mods are then slots by mod id."""
        return self._kinds.rerolls

    @property
    def tracks_implicits(self) -> bool:
        """Whether a state holds the Eldritch pair: an enabled action reads or changes the implicits, or the goal asks for one."""
        return self._tracks_implicits

    @property
    def tracks_quality(self) -> bool:
        """Whether a state holds the catalyst quality: an enabled action reads or changes it."""
        return self._tracks_quality

    @property
    def sets_enchantment(self) -> bool:
        """Whether an enabled action declares that it sets the enchantment (`Adds.enchantment`, ADR-0050, ticket #238).

        It never makes the state hold the enchantment: the state is the same size with such an action or without it, and
        what the actions read of the enchantment is the start item's (the constant `enchantment`). It only means `compress`
        accepts a finished item whose enchantment is not the start item's, so a result of that action can be compared.
        An action that declares nothing says it may set one (`Action.adds`), so it turns this on too.
        """
        return self._sets_enchantment

    @property
    def tracks_offer(self) -> bool:
        """Whether a state holds the unveil offer: an enabled action reads, draws or uses it."""
        return self._tracks_offer

    def features(self) -> frozenset[str]:
        """The detail a state of this model keeps beyond the mods the goal names, each by name: what the enabled actions (and the goal) make the
        model tell apart. Two abstractions of one target with the same features keep the same kind of state; one with more keeps finer ones.
        The planner's widening in rounds (`planner._rounds`, #1069) groups offers by the features they add, without reading any action."""
        kinds = self._kinds
        named = {
            "junk": kinds.tracked,
            "pool weights": kinds.by_weight,
            "fractures": kinds.fractures,
            "rolled values": kinds.rerolls,
            "influence mods": kinds.influenced,
            "family places": kinds.classed,
            "every family": kinds._everything,
            "draw tags": bool(kinds._tagged),
            "draw levels": bool(kinds._levels),
            "families by mod": bool(kinds._declared_by_mod),
            "metamods": self._metamods,
            "implicits": self._tracks_implicits,
            "quality": self._tracks_quality,
            "unveil offer": self._tracks_offer,
            "imprints": self._tracks_imprints,
            "veiled mods": self._veiled_aware,
        }
        return frozenset(name for name, on in named.items() if on)

    @property
    def tracks_imprints(self) -> bool:
        """Whether a state holds the imprints of the item: an enabled action makes or uses one (ADR-0060)."""
        return self._tracks_imprints

    @property
    def models_metamods(self) -> bool:
        """Whether the state models the lock and Attack/Caster metamods (`metamods`, or an enabled action adds one)."""
        return self._metamods

    @property
    def stats(self) -> CacheStats:
        """How many label distributions were computed and how many requests reused one."""
        return CacheStats(self._kernels, self._hits)

    def alike_twin(self) -> "Abstraction":
        """A new twin of this abstraction whose ordinary slots are told apart by side and protected tags alone (`Kinds.slot_kind`; #1146, ADR-0065).

        The same goal, item, enabled actions and readings, and the same numbers of the family types (a fractured mod keeps the kind it has
        here). Only the kernel of an action that erases the ordinary slots (`lumps`) is asked of it, on a state of this abstraction: that
        kernel reads no ordinary slot of the state, and its outcomes differ from this one's only in the kinds of their ordinary slots, so they
        fall on the same pattern keys (`Pattern.key`) with the same chances, from far fewer outcomes. Its states are not states of this one.
        Each call makes a new twin (one for each `Pattern`), so what a twin lumped (`lumped_mods`) is what that build drew, whatever ran before.
        """
        actions, metamods, enchantment, reading, allow_inputs, weights = self._made_with
        twin = Abstraction(
            self.data, self.goal, self.base_id, self.item_level, actions, metamods=metamods, enchantment=enchantment, reading=reading,
            allow_inputs=allow_inputs, weights=weights, alike=True,
        )
        twin._numbers = self._numbers  # before any context of the twin numbers a type: the kinds of the types are this one's
        twin._contexts.clear()
        twin._kinds = twin._new_context(frozenset()).kinds
        twin.share_items, twin.project, twin.share_refusals = self.share_items, self.project, self.share_refusals
        twin.imprints_worth_saving = self.imprints_worth_saving
        return twin

    def types_numbered(self) -> int:
        """How many family types ("~n") this abstraction and its twin have numbered (`TypeNumbers`, shared): numbers only grow, so two equal
        counts are one numbering (`_pattern.PatternBuilder.version`, #1384)."""
        return len(self._kinds._numbers._numbers)

    def lumps(self, state: CompressedState, action: Action) -> bool:
        """Whether the bound's build may take the kernel of `action` at `state` from the alike twin (#1146, ADR-0065): the action erases the
        ordinary slots (`_erases`) and fractures no mod it draws (a Fractured Fossil: the fractured mod is in the key, and the twin's labels lump
        the mods a fine label tells apart, so the mod it fractures could be another). Never in a world that tracks no junk (`Kinds.tracked`
        False): there the labels keep no kind, the twin's kernel is the fine one, and the search would make it a second time in its own cache."""
        if not self._kinds.tracked or not self._erases(state, action):
            return False
        found = self._fracturing.get(action)
        if found is None:
            found = self._fracturing[action] = bool(action.adds(self.data).fractures)
        return not found

    def lumped_mods(self, read: dict[frozenset[Influence], int]) -> list[tuple[frozenset[Influence], Mod]]:
        """The ordinary mods this abstraction lumped into a slot (`Kinds.slot_kind` with `alike`) that the reader has not read, with their
        influences; `read` (influences -> how many of that context's it has read) is brought up to date."""
        found = []
        for influences, context in self._contexts.items():
            lumped = context.kinds.lumped
            found.extend((influences, mod) for mod in lumped[read.get(influences, 0) :])
            read[influences] = len(lumped)
        return found

    @property
    def enabled(self) -> tuple[Action, ...]:
        """The enabled actions that read the ordinary mods (the ones `actions` of the constructor named)."""
        return self._kinds.actions

    def kind_of(self, mod: Mod, influences: frozenset[Influence] = frozenset()) -> str:
        """The kind a slot of the ordinary mod `mod` gets on an item with these influences: `ALIKE` ("") or its family key or type."""
        return self._kinds.of(mod) if not influences else self._context(influences).kinds.of(mod)

    def crafted_slot(self, mod_id: str) -> Slot:
        """The slot a crafted mod of this id makes (its canonical id, its contribution, low rolls)."""
        return self._slot_of(ExplicitMod(mod_id, _low_values(self.data.mods[mod_id]), crafted=True), frozenset())

    # --- what depends on the influences ----------------------------------------------------------------

    def _new_context(self, influences: frozenset[Influence]) -> _Context:
        kinds = Kinds(
            self.data,
            self.base_id,
            self.item_level,
            self._actions,
            lambda mod: self._profile(mod, influences),
            metamods=self._metamods,
            influences=influences,
            numbers=self._numbers,
            rollable=lambda: self._rollable_mods(influences),
            alike=self._alike,
            group_influenced=not self._has_laws,
        )
        context = self._contexts[influences] = _Context(influences, kinds)
        return context

    def _context(self, influences: frozenset[Influence]) -> _Context:
        """The kinds and labels for items with these influences, built when first asked for.

        The kinds are built on the pool of an item with the influences, so an influence family is a family type. No tier is
        kept (ticket #484): the old fall-back from the pool's tiers to the base's tier table decided nothing the kinds and labels read.
        """
        found = self._contexts.get(influences)
        if found is None:
            self._kinds.number_types()  # the types of the plain pool keep the numbers they would have without influences
            found = self._new_context(influences)
        return found

    def compress(self, item: Item) -> CompressedState:
        """The compressed state of a concrete item.

        Raises `ValueError` for an item of another base or item level than this abstraction's and
        `OutOfScopeError` for an item that holds a lock or an Attack/Caster metamod when `metamods` is False.
        """
        if item.base_id != self.base_id or item.item_level != self.item_level:
            raise ValueError(
                f"item on {item.base_id} at level {item.item_level} does not fit an abstraction "
                f"of {self.base_id} at level {self.item_level}"
            )
        if item.enchantment != self.enchantment and not self._sets_enchantment:
            raise ValueError(
                f"item with enchantment {item.enchantment!r} does not fit an abstraction built with enchantment {self.enchantment!r}: "
                "the enchantment is a constant of the problem, pass it as `enchantment`"
            )
        if not self._metamods:
            held = item.metamods(self.data) & BLOCKING
            if held:
                names = ", ".join(sorted(metamod.value for metamod in held))
                raise OutOfScopeError(
                    "the item holds a lock or an Attack or Caster metamod, and this search was not set up to model one",
                    detail=(
                        f"the item holds a metamod ({names}) and this abstraction was built with metamods=False: "
                        "pass metamods=True to model what a lock or an Attack/Caster metamod changes"
                    ),
                )
        if self._tracks_offer:
            self._refuse_out_of_scope_veil(item)
        influences = item.influences
        fractured = sorted(
            (FracturedMod(self._fractured_id(entry, influences), self._contribution(entry)) for entry in item.fractured_mods),
            key=lambda entry: (entry.mod_id, entry.contribution),
        )
        status = best_of(
            len(self.goal.leaves), (self._contribution(entry) for entry in item.mods)
        )
        slots = sorted(
            (
                self._slot_of(entry, influences)
                for entry in item.mods
                if not entry.fractured and (entry.crafted or self._kinds.tracked)
            ),
            key=lambda slot: slot.key,
        )
        flags = Flags(item.rarity, item.corrupted, item.influences, item.unopened)
        return CompressedState(
            flags,
            tuple(fractured),
            status,
            tuple(slots),
            *self._held_by(item, influences),
            strands=item.memory_strands,
            replaced=self._replaced_of(item),
        )

    def _refuse_out_of_scope_veil(self, item: Item) -> None:
        """Raise `OutOfScopeError` for an item with a signature placeholder or with two: out of v1 (grill B2).

        Every placeholder shares the family `VeiledPrefix` or `VeiledSuffix`, so a state would hold a signature placeholder as the
        generic one and unveil it from the generic pool. The actions refuse such an item, and so does the state that stands for it.
        """
        held = [entry for entry in item.mods if self.data.mods[entry.mod_id].domain == VEILED_DOMAIN]
        if len(held) > 1:
            raise OutOfScopeError(
                "the item holds two veiled mods: a start item with a double veil is not modelled",
                detail="the item holds two veiled placeholders; a start item with a double veil is out of scope (grill B2)",
            )
        if held and held[0].mod_id not in GENERIC_PLACEHOLDER_IDS:
            raise OutOfScopeError(
                "the item holds a veiled mod of a particular kind: only the plain veiled prefix and suffix are modelled",
                detail=f"the item holds the signature placeholder {held[0].mod_id}; only the generic VeiledPrefix and VeiledSuffix are modelled (grill B2)",
            )

    def _held_by(
        self, item: Item, influences: frozenset[Influence], imprints: tuple[CompressedState, ...] | None = None
    ) -> tuple[tuple[ImplicitSide, ...], Quality | None, tuple[OfferedMod, ...], tuple[CompressedState, ...]]:
        """The implicits, the quality, the offer and the imprints of an item as a state keeps them: each is empty unless an enabled action reads or changes it.

        The imprints are compressed from the item's own (`compress`), or, when the caller gives them (`_split`: the imprints of the state
        the action was used on), carried through if the result still holds imprints (see `_carried`).
        """
        return (
            self._implicit_pair(item.implicits) if self._tracks_implicits else (),
            item.quality if self._tracks_quality else None,
            self._offer_of(item.veil_offer, influences) if self._tracks_offer else (),
            (self._imprints_of(item) if imprints is None else self._carried(item, imprints)) if self._tracks_imprints else (),
        )

    def _imprints_of(self, item: Item) -> tuple[CompressedState, ...]:
        """The compressed states of the imprints an item holds, as the set of them in a stable order (ADR-0060).

        An imprint cannot be used on a corrupted item or on one with a fractured mod (ADR-0034), and an imprint made before a
        Fracturing Orb could never be used, so such an item holds none: the state forgets them. A result that fractures a mod
        after its retained item (a Fractured Fossil) is cleared where the state is built (`_add_fractured`).
        """
        if not item.imprints or item.corrupted or item.fractured_mods:
            return ()
        found = set()
        for snapshot in item.imprints:
            state = self._snapshots.get(snapshot)
            if state is None:
                state = self._snapshots[snapshot] = self.compress(snapshot)
            found.add(state)
        return tuple(sorted(found, key=lambda held: held.order_key))

    @staticmethod
    def _carried(retained: Item, imprints: tuple[CompressedState, ...]) -> tuple[CompressedState, ...]:
        """The imprints of the state an action was used on, as its result keeps them (ADR-0060).

        The item given to an action holds one placeholder imprint for each the state holds, and an action that returns the item it was
        given (`Item.changed`) returns them with it, so the state's imprints stay; an action that builds a new item (a recombinator, an
        Allflame copy) returns none, and so does a result that can have none used on it (corrupted, or holding a fractured mod).
        """
        if not retained.imprints or retained.corrupted or retained.fractured_mods:
            return ()
        return imprints

    def is_goal(self, state: CompressedState) -> bool:
        """Whether `state` meets the goal: the requirements (`meets_requirements`), and the corruption the target says.

        As for `Target.is_met_by` (ADR-0036): a corrupted state is a goal only for a goal that asks for a corrupted implicit or
        allows a corrupted item, and a state that is not corrupted is never a goal of one that asks (the goal is a corrupted item).
        The corrupted implicit an action adds is not kept in the state: the action that corrupts decides it, outcome by outcome.
        """
        if state.flags.corrupted:
            if not self.goal.takes_corrupted:
                return False
        elif self.goal.asks_corrupted:
            return False
        return self.meets_requirements(state)

    def unmet(self, state: CompressedState) -> int:
        """How many parts of the goal `state` does not meet: the requirements' leaves (`Goal.unmet`), each implicit wanted that no implicit passes,
        the quality, and a corruption the goal refuses or asks for (one each). Zero exactly when `is_goal`. A count, not a cost (#1142)."""
        missing = self.goal.unmet(state.status)
        missing += sum(
            1 for index in range(len(self.goal.implicits)) if not any(side.contribution[index] is Status.PASSING for side in state.implicits)
        )
        missing += 0 if self.quality_is_met(state) else 1
        if state.flags.corrupted:
            missing += 0 if self.goal.takes_corrupted else 1
        elif self.goal.asks_corrupted:
            missing += 1
        return missing

    def meets_requirements(self, state: CompressedState) -> bool:
        """Whether `state` meets every requirement but the corruption: the explicit mods, the implicits wanted and the quality wanted (ticket #158)."""
        return self.meets_all_but_quality(state) and self.quality_is_met(state)

    def meets_all_but_quality(self, state: CompressedState) -> bool:
        """Whether `state` meets every requirement but the corruption and the quality: the status of the leaves, and for each implicit wanted one implicit of the item that passes it."""
        if not self.goal.is_met(state.status):
            return False
        wanted = len(self.goal.implicits)
        if not wanted:
            return True
        return all(any(side.contribution[index] is Status.PASSING for side in state.implicits) for index in range(wanted))

    def quality_is_met(self, state: CompressedState) -> bool:
        """Whether the quality of `state` meets the quality wanted (always, when the goal wants none)."""
        return self.goal.quality is None or self.goal.quality.is_met_by(state.quality)

    def quality_last_action(self, action: Action) -> bool:
        """Whether `quality_offer_pruned` can prune `action` at some state: it only sets the quality and the quality is met last (#159)."""
        return self._quality_last and action.adds(self.data).only_quality

    def quality_finish_only(self, state: CompressedState, action: Action) -> bool:
        """Whether `action`, which does not only set the quality, is not needed at `state` because the quality is all that is left (#159).

        At a state that meets every requirement but the quality, the cheapest way on is the quality actions alone: no other enabled action
        changes the quality, so whatever it does the item still needs the same quality after it, and a restart gives back the start's quality,
        which is no higher (only a quality action of the type asked moves it, and only up). So leaving the other actions out there changes no
        value: the bound's model (`_pattern.PatternBuilder`) does, which keeps it from copying the item's whole graph once per quality percent.
        """
        if not self._quality_finish or action.adds(self.data).only_quality:
            return False
        return self.meets_all_but_quality(state) and not self.quality_is_met(state)

    _rarest: tuple[frozenset[int], frozenset[int]] | None = None  # `rarest_leaves`, read once
    imprints_worth_saving = False  # the planner's rule (#1567): an imprint is made only of an item worth coming back to (`imprint_offer_pruned`)

    def imprint_offer_pruned(self, state: CompressedState, action: Action) -> bool:
        """Whether an imprint (a new one or one that replaces another; a restore never) is left out at `state` by the planner's rule (#1567).

        A player imprints an item he wants to come back to: one that already holds a wanted mod and nothing he would have to take off
        again, so that a miss of the next slam or annulment is undone by restoring it, and one whose progress is dear to make again: it
        holds the wanted mod hardest to roll (`rarest_leaves`: least weight in the base's pool; R17's +1 to all Skill Gems, 50 against
        200 to 1,000 for the others). An item that holds no mod, a crafted one (a bench mod comes off and goes back on at its price), more
        mods than wanted mods pass on it (so at least one is unwanted, a veiled placeholder and a fractured mod counted as held), or not
        the rarest wanted mod is not worth a beast; and an item of more than one mod is worth one only once it holds every rare wanted mod
        (one that weighs less than half the commonest wanted mod: R17's +1 to all Skill Gems and +1 to Lightning Skill Gems): the
        rarest alone is the item a player annuls down to, the rare ones together the base he slams the common ones on. Without the
        last two tests, on R17 every rare Talisman holding any of its wanted mods was imprinted: the bound of the second round had
        118,033 keys, with the rarest alone 54,495, against 27,267 with both, and neither found a plan in its share. It reads only the statuses, the crafted slots and the count
        of the other mods, which a pattern key holds (`_pattern.PatternKey`): every member of a key answers alike, so the bound's build,
        which asks one member, leaves out at a key exactly what the search leaves out at each of its states. Only with `imprints_worth_saving` set (the
        planner sets it on the model it plans with): unlike `quality_offer_pruned` this is not exact, it removes options, so the answer
        names it as a limit (`planner._limits.pruning_limits`, `PRUNED_IMPRINT`). The fractured mods are kept by every action and count as held.
        The kernel never reads it: a given route that imprints elsewhere is walked as the game plays it; the search leaves the imprint out
        of such a state (`planner._envelope_plan`) and the bound's build out of such a key (`_pattern.PatternBuilder._move`).
        """
        if not self.imprints_worth_saving:
            return False
        move = action.imprint_move()
        if move is None or move.restore:
            return False
        if any(slot.crafted for slot in state.slots):
            return True
        held = len(state.slots) + len(state.fractured)
        if held == 0 or held > sum(1 for each in state.status if each is Status.PASSING):
            return True
        rarest, rare = self.rarest_leaves()
        if rarest and not any(state.status[leaf] is Status.PASSING for leaf in rarest):
            return True
        return held > 1 and not all(state.status[leaf] is Status.PASSING for leaf in rare)

    def rarest_leaves(self) -> tuple[frozenset[int], frozenset[int]]:
        """The wanted mods hardest to roll on this base (`imprint_offer_pruned`, #1567), and the rare ones: the leaves whose rolled mods (a
        prefix or a suffix of the item's level or below) weigh least in the base's pool, among the leaves the pool can roll at all; and
        those that weigh less than half the commonest wanted mod. The half is chosen, not derived: R17 is the only evidence (its wanted mods
        weigh 50 and 200 against 800 to 1,000, so any factor from 0.2 to 0.8 gives the same set); #1588 derives it. Read once."""
        if self._rarest is None:
            base = self.data.base_items.get(self.base_id)
            weights: dict[int, int] = {}
            for index, leaf in enumerate(self.goal.leaves):
                total = 0
                for mod_id in leaf.mod_ids:
                    mod = self.data.mods.get(mod_id)
                    if base is not None and mod is not None and mod.generation_type in ("prefix", "suffix") and mod.required_level <= self.item_level:
                        total += spawn_weight(mod, base.tags)
                if total > 0:
                    weights[index] = total
            least, most = min(weights.values(), default=0), max(weights.values(), default=0)
            self._rarest = (
                frozenset(index for index, weight in weights.items() if weight == least),
                frozenset(index for index, weight in weights.items() if 2 * weight < most),
            )
        return self._rarest

    def quality_offer_pruned(self, state: CompressedState, action: Action) -> bool:
        """Whether an action that only sets the quality (a catalyst: `Adds.only_quality`) is not an action of `state` (ticket #158, ADR-0029).

        Quality changes no odds, so it is the last requirement to meet: such an action is offered only at a state that meets every other
        requirement and not yet the quality. Anywhere else it changes nothing the goal sees now, and the same catalysts put on later cost
        the same (exact pruning, ADR-0031; the plan is the same, the graph smaller). It is never pruned for a goal that takes a corrupted
        item while an enabled action corrupts and rerolls the mods itself (a Bloodstained resonator): a corrupted item takes no catalyst,
        so the catalysts must go on before it, at a state that does not meet the mods yet.
        """
        if not self._quality_last or not action.adds(self.data).only_quality:
            return False
        return not (self.goal.quality is not None and self.meets_all_but_quality(state) and not self.quality_is_met(state))

    def kernel(self, state: CompressedState, action: Action) -> Mapping[CompressedState, Fraction]:
        """The exact distribution of the next compressed state after `action` on `state`.

        Raises what the action raises for the item the state stands for (`NotApplicableError`,
        `OutOfScopeError`), `OutOfScopeError` for a roll limit on a new mod that lands fractured or is forced by a draw that
        fractures, and for a Fractured Fossil whose pool holds a mod a roll limit tells apart (a mod the action draws, forces, crafts
        or puts on as a fixed result is fine: its roll is spread over its law, #993), and `ValueError` for a state of another goal and for an
        action that reads the mods besides the fractured ones and was not enabled.
        """
        if len(state.status) != len(self.goal.leaves):
            raise ValueError(
                f"the state has {len(state.status)} statuses but the goal has {len(self.goal.leaves)} leaves: "
                "it comes from another abstraction"
            )
        self._check_enabled(action)
        prepared = self._prepared(state, action)
        move = action.imprint_move()
        if move is not None:
            return self._imprint_kernel(state, action, move)
        if self._averages_inputs(action):
            return input_kernel(self, state, action, prepared)
        return self._mixture_kernel(prepared)

    def _imprint_kernel(self, state: CompressedState, action: Action, move: ImprintMove) -> dict[CompressedState, Fraction]:
        """The one state an imprint or a restore leads to (ADR-0060): the game's refusal has been raised by `_prepared`, the move is applied here.

        An imprint adds the state, without its imprints, to the set held (or takes the place of the k-th); a restore makes the k-th
        the state, holding the others. Both are certain. An imprint of a state already held and a restore onto the state the item is in
        are refused here (`NotApplicableError`): neither can help, the first changes nothing and the second only uses an imprint up, so
        the planner never offers them (ADR-0060). `action.outcomes` is not asked for them, and the contract suite takes care not to
        fix them in an item whose placeholder is equal to the state.
        """
        if not self._tracks_imprints:
            raise ValueError(f"{action!r} moves the imprints of the item, and the state does not keep them: declare `imprints` in its reads and adds")
        use = action.strand_use(self.data)
        if state.strands and use is not None and use.changes_count:  # the move is applied here, not through `outcomes`, so a spend would be lost (#277)
            raise ValueError(f"{action!r} moves the imprints and declares a strand spend, which the kernel of an imprint move does not apply")
        bare = replace(state, imprints=())
        held = list(state.imprints)
        if move.restore:
            target = held[move.index]  # `_prepared` refused an index the item has no imprint for
            if target == bare:
                raise NotApplicableError("the item already is in the state of this imprint, and restoring it would only use the imprint up")
            del held[move.index]
            return {replace(target, imprints=tuple(held)): Fraction(1)}
        if bare in held:
            raise NotApplicableError("the item already is in the state of one of its imprints, and a second imprint of that state never helps")
        if move.index is not None:
            del held[move.index]
        held.append(bare)
        return {replace(state, imprints=tuple(sorted(held, key=lambda entry: entry.order_key))): Fraction(1)}

    def prime(self, requests: Iterable[tuple[CompressedState, Action]], *, workers: int | None = None, ask: Callable[[], None] | None = None) -> int:
        """Compute ahead, in a process pool, the label distributions that `kernel` of these (state, action) pairs would compute.

        Changes no result, only when the work is done (ticket #250; `_prime.py`). Returns the number of distributions it made;
        0 with one worker (`CRAFTING_WORKERS=1`), where there is no fork, or when fewer than two are missing.
        """
        from ._prime import prime

        return prime(self, requests, workers=workers, ask=ask)

    def kernel_key(self, state: CompressedState, action: Action) -> Hashable:
        """A key of the kernel of `action` on `state`, cheaper than the kernel: equal keys, equal kernels.

        `kernel_key(state, a) == kernel_key(state, b)` implies `kernel(state, a) == kernel(state, b)`
        exactly (the converse does not hold: two kernels can be equal under different keys), so of the
        actions that share a key at a state only one needs offering. It builds no state and no integer
        weights, which is where the time of `kernel` goes; it makes the same checks (state width,
        enabled, a fixed result that fractures) and raises what `kernel` raises before the distribution.

        What the kernel reads is, per part of the outcomes, its probability `share`, its pool signature
        (the cached label distribution; `("fixed",)` for a fixed result) and its split (flags, fractured
        mods, kept and new slots, the status of the mods that stay); parts add up in a dict, so their
        order does not matter and equal parts count (a multiset). Not in it: the `state` itself (the
        kernel reads it only through the item given to the action, which the splits already carry),
        and `_Split.new_ids`, which only names the new mods (the forced mods of two essences can differ
        in id and give one kernel). A result that FRACTURES also reads the pool of each part (the
        fractured mod is spread over its families; `_add_fractured`) and the forced mod, so for such a
        part the key adds `part.forced` and the families of the pool with their mod ids and weights. A
        `Rerolled` part also reads which of the kept slots are rerolled (`changed`), so the key adds them.

        The same holds at two states: equal keys at `s` and `t` (and any two actions), equal kernels (the search shares a kernel by its
        key across states; tickets #827, #886). The argument, in three steps:

        1. The state is read through its view only. `_prepare` makes the pair from `(action, _view(state))` and from nothing else (`_build`
           is given the view, a tuple with no other field of the state), and `_mixture_kernel` is given the pair, not the state. Before
           the pair, `_prepare` reads the state twice: to refuse an offer or a listing the action cannot take (no kernel, no key), and
           to choose the view. The view leaves out the status, which no step reads, and the ordinary slots and the offer where the
           action erases them (`_erases`: it does not read the junk, `Reads.junk`, and the item has no lock to keep a side; the
           contract of `Reads.junk` says both), and at an item whose lock keeps one side the ordinary slots of the other side (`_kept_sides`,
           #1352: the action keeps none of them and reads none). Where it erases the ordinary mods and the crafted ones too (`Adds.keeps_crafted`
           False: a Chaos Orb, an essence, a fossil set, a Harvest reforge, an Alteration, a Scouring), the view leaves out every crafted slot
           that holds no metamod (`_reads_crafted`, #1358): at an item with no lock (the case of `_erases`) the action keeps of the item the
           fractured mods alone (`metamods.kept_by_reroll`; the contract suite checks no result keeps a crafted mod it was given), its
           refusals and its pool read of the crafted mods their metamods (a blocking metamod, an Attack or Caster metamod), which the view
           keeps, and the item given without the others is the same item but for mods it erases unread. That the refusals and the pool read
           no other crafted mod is read off each such action (no declaration says it; `test_abstraction_crafted_view.py` checks it by brute
           force): a new erasing action that reads one must declare `keeps_crafted` True. An imprint move and a kernel
           averaged over inputs do read the whole state, and their key is the kernel itself.
        2. Everything `_mixture_kernel` reads of a pair is in the key. Per part it calls one of `_add_fixed` (the split), `_add_drawn` (the
           split and the distribution of the signature), `_add_rerolled` (the split, the rerolled slots, `("rerolled", lucky)`) and
           `_add_fractured` (the split, the entries of the signature and the forced mod, the families of the pool with their mods and
           weights, and the forced mod); the shares, `fractures` and the counts a spend leaves are in the key as they are. Of the split,
           every field is in the key but `new_ids`, which no step of the kernel reads (it names the new mods).
        3. A distribution is a function of its pool signature (`_pool_signature`: the head of the draw and the family types of the pool;
           `test_abstraction_cache_exactness.py` and the oracles test it). The signature names each family type by a number of this
           abstraction (`_pool_types`), one number for each distinct type, so signatures are equal exactly when the types are. The kernel
           reads a part's draws only through caches keyed by that signature (`_expanded_distribution`, `_fracture_entries`): within one
           state two actions of one signature already share one distribution, so this is the lemma every kernel rests on, and sharing a
           kernel across states adds no assumption to it.

        So the key is built from the same pair the kernel is built from and holds every part of it the kernel reads; a key says
        nothing about another `Abstraction`, whose numbers are its own. The envelope search therefore shares a kernel by its key with no
        sampled check (#886; `planner._envelope.CHECK_SHARED` builds every shared kernel again, for the tests).
        """
        if len(state.status) != len(self.goal.leaves):
            raise ValueError(
                f"the state has {len(state.status)} statuses but the goal has {len(self.goal.leaves)} leaves: "
                "it comes from another abstraction"
            )
        self._check_enabled(action)
        prepared = self._prepared(state, action)
        move = action.imprint_move()
        if move is not None:  # the kernel of an imprint or a restore is one certain state, cheap: the key is the kernel itself
            return ("imprint", tuple(self._imprint_kernel(state, action, move)))
        if self._averages_inputs(action):  # the kernel is the average over the names of the inputs: its own key is the kernel
            return ("input classes", frozenset(input_kernel(self, state, action, prepared).items()))
        if prepared.key is None and prepared.refusal is None:
            try:
                prepared.key = self._mixture_key(prepared)
            except (NotApplicableError, OutOfScopeError) as refusal:
                prepared.refusal = unraised(refusal)
        if prepared.refusal is not None:
            raise unraised(prepared.refusal)
        return prepared.key

    def _mixture_key(self, prepared: _Prepared) -> Hashable:
        """The key of the kernel of a mixture (`kernel_key`), from the prepared pair alone: the state is not read here."""
        outcomes = prepared.outcomes
        self._check_parts(outcomes)
        parts: Counter = Counter()
        for (share, part), signature, split in zip(
            outcomes.components, self._signatures_of(prepared), self._splits_of(prepared)
        ):
            key = (share, signature, split.flags, split.fractured, split.kept, split.new, split.status, split.implicits, split.quality, split.offer, split.imprints, split.rolled, split.strands, split.replaced, split.rolls, split.unrolled)
            if split.rolled and not isinstance(part, Fixed):
                raise OutOfScopeError(_ROLLED_BY_A_DRAW)
            if split.rolls and outcomes.fractures and not isinstance(part, Fixed):
                raise OutOfScopeError(_ROLLED_BY_A_FRACTURE)
            if isinstance(part, Rerolled):  # which of the kept slots are rerolled decides the kernel
                key = (*key, tuple(sorted(self._rerolled_slots(part, prepared.origins)[1], key=_SLOT_KEY)))
            if outcomes.fractures and not isinstance(part, Fixed):
                self._refuse_rollable_fracture(part, signature)
                pool = tuple(
                    (family.family, tuple((entry.mod.id, entry.weight) for entry in family.mods))
                    for family in part.pool
                )
                key = (*key, part.forced, pool)
            parts[key] += 1
        if isinstance(outcomes, Spent | Recounted):  # the counts the spend leaves (ticket #277), or the new count of a Remembrance (#278)
            return (outcomes.fractures, frozenset(parts.items()), tuple(sorted(outcomes.strands_after.items())))
        return (outcomes.fractures, frozenset(parts.items()))

    def _averages_inputs(self, action: Action) -> bool:
        """Whether the kernel of `action` is the average over the names of the item and its inputs in their classes (`Reads.input_classes`, ticket #217)."""
        return self._kinds.classed and action.reads(self.data).input_classes

    def _check_parts(self, outcomes: ActionOutcomes) -> None:
        """Refuse the mixtures of parts that no kernel is defined for (a fracture needs all pool draws or all fixed results)."""
        parts = [part for _, part in outcomes.components]
        fixed = [isinstance(part, Fixed) for part in parts]
        if outcomes.fractures and any(fixed) and not all(fixed):
            raise ValueError("a mixture of fixed results and pool draws cannot fracture a mod: only pool draws (a Fractured Fossil) or fixed results (a Fracturing Orb) do")
        if outcomes.fractures and any(isinstance(part, Rerolled) for part in parts):
            raise ValueError("a rerolled result cannot fracture a mod")

    def _check_enabled(self, action: Action) -> None:
        """Refuse an action that reads the item's mods, implicits, quality or offer and was not enabled (`ValueError`); an action passed is not
        checked again (the answer reads the action and the enabled ones alone, and every kernel and key asks it: #1170)."""
        if action in self._enabled_checked:
            return
        self._check_enabled_once(action)
        self._enabled_checked.add(action)

    def _check_enabled_once(self, action: Action) -> None:
        reads = action.reads(self.data)
        if not (reads.junk or reads.item_state) or action in self._kinds.actions:
            return
        if reads.input_classes and any(reads == other.reads(self.data) for other in self._kinds.actions):
            return  # the states are made from the reads alone: a recombinator with another donor reads what an enabled one does, and the planner finds its donors as it goes (ADR-0062)
        if reads.junk:
            raise ValueError(f"{action!r} reads the mods of the item and is not among the enabled actions")
        raise ValueError(f"{action!r} reads the implicits, the quality or the offer of the item and is not among the enabled actions")

    def signature(self, state: CompressedState, action: Action) -> Hashable:
        """What decides the label distribution: equal signatures share one cached distribution.

        It is `(tag, blocked tags, kept mods, free prefixes, free suffixes, totals, sorted family types of the
        pool)` for a random action. A resonator with one pool and no Fractured Fossil has the signature of that
        pool, so it shares its distribution with any other action of an equal pool (a Chaos Orb, a set
        whose fossils change no weight of this item); a mixture (Tangled, Glyphic) or a Fractured Fossil
        has `("fossils", fractures, the parts)`, each part its probability and the signature of its
        pool, with the label of its forced mod when a mod is fractured. An action with a fixed result
        (a bench craft) draws nothing and has no cache: its signature is `("fixed", action)`, which
        names the action and does not decide its kernel. A `Rerolled` part (a Divine Orb) is the same:
        its signature `("rerolled", lucky)` names the kind only, and the kernel also reads which kept slots
        are rerolled (`kernel_key` carries them).

        The forced mod of an essence is not in it: it is a kept mod, so the pool already leaves out its
        family, the kept count and the free slots already count it, and it cannot change the draw.
        """
        self._check_enabled(action)
        prepared = self._prepared(state, action)
        outcomes = prepared.outcomes
        if all(isinstance(part, Fixed) for _, part in outcomes.components):
            return ("fixed", action)
        self._check_parts(outcomes)
        signatures = self._signatures_of(prepared)
        if len(signatures) == 1 and not outcomes.fractures:
            return signatures[0]
        parts = Counter(
            (share, signature, self._forced_label(part) if outcomes.fractures else None)
            for (share, part), signature in zip(outcomes.components, signatures)
        )
        return ("fossils", outcomes.fractures, frozenset(parts.items()))

    def reachable(self, starts: Iterable[CompressedState], actions: Iterable[Action]) -> frozenset[CompressedState]:
        """Every state reachable from `starts` by any of `actions`, the starts included.

        An action that the game refuses at a state, or that the model has no rule for there, is skipped there.
        """
        actions = tuple(actions)
        seen = set(starts)
        queue = deque(seen)
        while queue:
            state = queue.popleft()
            for action in actions:
                try:
                    successors = self.kernel(state, action)
                except (NotApplicableError, OutOfScopeError):  # the states reachable by the actions that can be applied; a test helper (no caller in `src`)
                    continue
                for successor in successors:
                    if successor not in seen:
                        seen.add(successor)
                        queue.append(successor)
        return frozenset(seen)

    def estimate(self, starts: Iterable[CompressedState], actions: Iterable[Action], **options):
        """How big the graph of `actions` from `starts` is, without building it (`Estimate`, ADR-0023).

        Equal to what `reachable` and the kernels would give (goals not expanded); see `_estimate.py`. Raises
        `EstimateRefused` for an action the count has no rule for.
        """
        from ._estimate import estimate

        return estimate(self, starts, actions, **options)

    def family_types(
        self, tag: str | None = None, fossils: Action | None = None
    ) -> Mapping[FamilyType, tuple[str, ...]]:
        """The families of the full pool of an empty rare item of this base and level, by family type.

        `tag` is the guaranteed tag of a Harvest reforge or None. With `fossils`, an action that
        reweighs the pool (a resonator), the pool is the one it makes: the weights carry the factors and
        blocks of its fossils, so families that no fossil of the set tells apart share a type (a mixture,
        Tangled or Glyphic, has no one pool: `ValueError`). The value is the sorted family ids.
        """
        empty = Item.build(self.data, base_id=self.base_id, item_level=self.item_level, rarity=Rarity.RARE)
        pool = build_pool(self.data, empty)
        if fossils is not None:
            (_, part), *others = fossils.outcomes(self.data, empty).components
            if others:
                raise ValueError(f"{fossils!r} is a mixture of pools: it has no one set of family types")
            pool = part.pool
        if partners(pool):
            raise OutOfScopeError(
                "a family with mods on both sides of the item (a jewel) is not modelled yet",
                detail="the family types of a pool with a family that has mods on both sides are not modelled",
            )
        grouped: dict[FamilyType, list[str]] = defaultdict(list)
        for family in pool:
            grouped[self._family_type(family, tag, frozenset())].append(family.family)
        return {kind: tuple(sorted(names)) for kind, names in grouped.items()}

    def _contribution(self, entry: ExplicitMod) -> tuple[Status, ...]:
        return tuple(status_of(leaf, entry.mod_id, entry.values, entry.crafted) for leaf in self.goal.leaves)

    # --- the implicits, the quality and the offer (ADR-0027) ---------------------------------------------

    def _implicit_pair(self, implicits: tuple[ImplicitMod, ...]) -> tuple[ImplicitSide, ...]:
        """The implicits of an item as a state keeps them: the Searing Exarch side, the Eater of Worlds side, then each implicit of the base a requirement names.

        An Eldritch implicit is the grade it has and what it gives each implicit wanted, the roll included. An implicit of the base is
        what it gives them (all ABSENT when the item does not hold it: a replacer took its place, #484); one that no requirement names decides nothing and is not kept
        (ticket #158). A corrupted implicit is not kept either: a corrupted item is final and the action that corrupts decides it (ADR-0036).
        """
        sides = {side: self._no_implicit for side in EldritchSide}
        base: dict[str, ImplicitSide] = {}
        for entry in implicits:
            mod = self.data.mods[entry.mod_id]
            if is_corrupted_implicit(mod):
                continue  # a corrupted item is final and the state keeps no corrupted implicit: the action that corrupts decides it (ADR-0036)
            side = eldritch_side(mod)
            if side is None:
                if entry.mod_id in self._base_named:
                    base[entry.mod_id] = ImplicitSide(0, self._implicit_contribution(entry))
                continue
            line = implicit_line(entry.mod_id)
            sides[side] = ImplicitSide(entry.grade, self._implicit_contribution(entry), line if line in self._named_lines else "")
        return (sides[EldritchSide.EXARCH], sides[EldritchSide.EATER], *(base.get(mod_id, self._no_implicit) for mod_id in self._base_named))

    def _implicit_contribution(self, entry: ImplicitMod) -> tuple[Status, ...]:
        return tuple(implicit_status_of(leaf, entry.mod_id, entry.grade, entry.values) for leaf in self.goal.implicits)

    def _implicit_index(self, mod_id: str) -> int | None:
        """The position in `CompressedState.implicits` of the entry for the implicit `mod_id`; None for one the state does not keep."""
        mod = self.data.mods[mod_id]
        side = eldritch_side(mod)
        if side is not None:
            return 0 if side is EldritchSide.EXARCH else 1
        return 2 + self._base_named.index(mod_id) if mod_id in self._base_named else None

    def _roll_of(self, mod: Mod, grade: int, contribution: tuple[Status, ...]) -> tuple[int, ...]:
        """The values an implicit `mod` holds when it gives `contribution`: the lowest the roll allows, so a state that no requirement tells apart by a roll is held at the mod's lowest values.

        Raises `OutOfScopeError` when no roll of the mod gives it (a state this abstraction never makes).
        """
        key = (mod.id, grade, contribution)
        found = self._implicit_values.get(key)
        if found is None:
            found = implicit_values_for(self.goal.implicits, mod, grade, contribution)
            if found is None:
                raise OutOfScopeError(
                    f"no roll of {mod_words(mod)} gives the values that the goal asks of the implicits",
                    detail=f"no roll of {mod.id} gives {[int(v) for v in contribution]} to the implicits wanted",
                )
            self._implicit_values[key] = found
        return found

    def _implicit_mod(self, side: EldritchSide, grade: int, contribution: tuple[Status, ...], line: str = "") -> Mod:
        """The Eldritch mod that stands for a side of the pair: of the `line` when the state keeps one, else the smallest id of the side
        and grade that gives `contribution` (and, when lines are kept, is of a line nobody names, so that a move inside its line gives nothing either)."""
        key = (side, grade, contribution, line)
        found = self._implicit_mods.get(key)
        if found is None and line:
            found = self.data.mods.get(f"{line}{grade}")
            if found is None or eldritch_side(found) is not side:
                raise OutOfScopeError(
                    f"the game data holds no {side.value} implicit of the kind the item holds",
                    detail=f"the game data holds no {side.value} implicit {line}{grade}",
                )
            self._implicit_mods[key] = found
        elif found is None:
            if self._eldritch is None:
                grouped: dict[tuple[EldritchSide, int], list[Mod]] = defaultdict(list)
                for mod in self.data.mods.values():
                    mod_side = eldritch_side(mod)
                    if mod_side is None:
                        continue
                    try:
                        grouped[(mod_side, eldritch_grade(mod))].append(mod)
                    except ImplicitError:
                        continue  # an id without a grade: not a mod an action can put on an item
                self._eldritch = grouped
            for mod in sorted(self._eldritch.get((side, grade), ()), key=lambda mod: mod.id):
                if implicit_line(mod.id) not in self._named_lines and (
                    implicit_values_for(self.goal.implicits, mod, grade, contribution) is not None
                ):
                    found = mod
                    break
            else:
                raise OutOfScopeError(
                    f"no Eldritch mod of the {side.value} side and grade {grade} gives the values that the goal asks of the implicits",
                    detail=(
                        f"no Eldritch mod of the {side.value} side and grade {grade} gives {[int(v) for v in contribution]}"
                        " to the implicits wanted"
                    ),
                )
            self._implicit_mods[key] = found
        return found

    def offered_kind_ids(self, state: CompressedState, position: int) -> tuple[str, ...]:
        """The mod ids the `position`-th mod (from 0) of a state's offer stands for: the unveiled mods of its families and side that give
        the leaves the same and can spawn on this base, sorted (one kind of the offer, `_offered_id`). A page names them all, since the
        player sees any one of them in the window (R24: the Movement Speed mod with Avoid being Chilled stands for the one with Movement
        Speed if not Hit Recently too)."""
        entry = state.offer[position]
        influences = state.flags.influences
        canonical = self._offered_id(self.data.mods[entry.mod_id], entry.contribution, influences)
        return self._offer_groups.get((influences, canonical, entry.contribution), (entry.mod_id,))

    def _offer_of(self, offer: tuple[str, ...], influences: frozenset[Influence]) -> tuple[OfferedMod, ...]:
        """The mods of an unveil offer as the state keeps them: each by the canonical id of its kind and what it gives each leaf.

        They stay in the order the item stores them (mod id order), so that the k-th is the mod `Pick(k)` takes on the item and
        on the state alike; two offers whose mods stand for the same kinds in the same order are one state.
        """
        entries = []
        for mod_id in offer:
            mod = self.data.mods[mod_id]
            contribution = self._drawn_contribution(mod, False, influences)
            entries.append(OfferedMod(self._offered_id(mod, contribution, influences), contribution))
        return tuple(entries)

    def _offered_id(self, mod: Mod, contribution: tuple[Status, ...], influences: frozenset[Influence]) -> str:
        """The smallest id among the unveiled mods of the families and side of `mod` that give `contribution` and can spawn on this base.

        With `metamods` the mods must also carry the same tags an Attack or Caster metamod looks at, as a canonical id does: the
        slot a pick makes has them in its kind. The ids it stands for are kept (`_offer_groups`).
        """
        key = (influences, mod.id, contribution)
        found = self._offered_ids.get(key)
        if found is None:
            tags = self.data.base_items[self.base_id].tags
            group = self._canonical_groups()[self._group_key(mod)]
            wanted = protected_tags(mod)
            matching = sorted(
                other.id
                for other in group
                if spawn_weight(other, tags) > 0
                and self._drawn_contribution(other, False, influences) == contribution
                and (not self._metamods or protected_tags(other) == wanted)
            ) or [mod.id]
            found = self._offered_ids[key] = matching[0]
            self._offer_groups[(influences, found, contribution)] = tuple(matching)
        return found

    def _offered_mod_ids(self, offer: tuple[OfferedMod, ...], influences: frozenset[Influence]) -> tuple[str, ...]:
        """The ids of an item that holds the offer of a state: for each entry a mod of its kind, the ids rising as the entries do.

        An item sorts the ids of its offer, and the k-th of them is the mod `Pick(k)` takes, so the entries are given ids in
        increasing order: each the smallest of its kind above the one before (the first is the canonical id itself, and one exists
        for every offer an item can hold, since the ids of the item are such a choice). Raises `ValueError` for entries no item holds.
        """
        ids: list[str] = []
        previous = ""
        for entry in offer:
            canonical = self._offered_id(self.data.mods[entry.mod_id], entry.contribution, influences)
            chosen = next((other for other in self._offer_groups[(influences, canonical, entry.contribution)] if other > previous), None)
            if chosen is None:
                raise ValueError(f"the offer {[e.mod_id for e in offer]} is not the offer of an item: no mod of {entry.mod_id}'s kind is left above {previous!r}")
            ids.append(chosen)
            previous = chosen
        return tuple(ids)

    def _drawn_contribution(
        self, mod: Mod, crafted: bool = False, influences: frozenset[Influence] = frozenset()
    ) -> tuple[Status, ...]:
        """What `mod` gives each leaf when an action draws, forces or crafts it: the leaf's judgement (`status_of`) at its low rolls.

        The tier is the leaf's (`Wanted.tier_ok`, the natural tier in the game data), so a crafted, forced or veiled mod with no
        natural tier never meets a tier leaf. `influences` are those of the item the mod lands on; the judgement does not read them.
        """
        return tuple(status_of(leaf, mod.id, _low_values(mod), crafted) for leaf in self.goal.leaves)

    def passes(self, mod: Mod, leaf: int) -> bool:
        """Whether `mod`, drawn by an action (low rolls), gives leaf number `leaf` the status PASSING."""
        return self._drawn_contribution(mod)[leaf] is Status.PASSING

    def _law(self, mod: Mod, influences: frozenset[Influence], lucky: bool = False, crafted: bool = False) -> Cells:
        """The roll law of `mod` against the goal's leaves; see `_rolls.py`."""
        context = self._context(influences)
        key = (mod.id, lucky, crafted)
        law = context.laws.get(key)
        if law is None:
            law = context.laws[key] = roll_law(self.goal.leaves, mod, crafted, lucky)
        return law

    def _rollable_mods(self, influences: frozenset[Influence]):
        """The ordinary mods a roll limit can tell apart by their values: those named by a leaf whose law has more than one outcome."""
        seen: set[str] = set()
        for mod_id in self._roll_ids:
            mod = self.data.mods.get(mod_id)
            if mod is not None and mod.domain != "crafted" and mod_id not in seen:
                seen.add(mod_id)
                if is_rollable(self._law(mod, influences)):
                    yield mod

    def _profile(self, mod: Mod, influences: frozenset[Influence] = frozenset()) -> Hashable:
        """What `mod` gives each leaf as ints (the part of a family type that the goal decides); a `RollLaw` for a rollable mod.

        The law holds the fair and the lucky outcomes, so that two families that roll alike when fair but not
        when lucky are never one family type.
        """
        if not self._has_laws:
            return tuple(int(status) for status in self._drawn_contribution(mod, False, influences))
        cells = self._law(mod, influences)
        return RollLaw(cells, self._law(mod, influences, True)) if is_rollable(cells) else cells[0][0]

    def _guard_roll(self, mod: Mod) -> None:
        """Raise `OutOfScopeError` when a leaf names `mod` and limits its roll, for the two places that read a new mod at its low values only: a new
        mod that lands fractured, and the forced mod of a draw that fractures one of its mods (#993 spreads every other new mod over its law)."""
        for leaf in self.goal.leaves:
            if mod.id in leaf.mod_ids and leaf.has_roll_limit and is_rollable(self._law(mod, frozenset())):
                raise OutOfScopeError(
                    f"a roll limit on a new mod that is fractured, or forced by a draw that fractures one of its mods, is not modelled yet ({mod_words(mod)})",
                    detail=f"a roll limit on a new mod that is fractured, or forced by a draw that fractures one of its mods, is not modelled yet (mod {mod.id})",
                )

    def _label(self, mod: Mod, influences: frozenset[Influence] = frozenset(), lucky: bool = False) -> Label:
        """The label of a drawn mod: its contribution to every leaf, as ints; with junk slots kept, also its side and kind.

        A mod whose roll changes what it gives the goal (a rollable mod) is labelled by its roll law (a `RollLaw`,
        with `lucky` the law of values rolled twice, the better kept); `_distribution` spreads it over the rolls.
        """
        context = self._context(influences)
        labels = context.lucky_labels if lucky else context.labels
        label = labels.get(mod.id)
        if label is None:
            if self._has_laws:
                cells = self._law(mod, influences, lucky)
                ints = RollLaw(cells) if is_rollable(cells) else cells[0][0]
            else:
                ints = tuple(int(status) for status in self._drawn_contribution(mod, False, influences))
            label = (ints, mod.generation_type, context.kinds.slot_kind(mod)) if context.kinds.tracked else ints
            labels[mod.id] = label
        return label

    def _labeller(self, influences: frozenset[Influence], lucky: bool = False):
        """`_label` as a function of the mod alone, for the influences of one item."""
        return lambda mod: self._label(mod, influences, lucky)

    def _slot_of(self, entry: ExplicitMod, influences: frozenset[Influence]) -> Slot:
        """The slot of a mod of a concrete item that is not fractured."""
        mod = self.data.mods[entry.mod_id]
        side, contribution = Side(mod.generation_type), self._contribution(entry)
        if entry.crafted:
            return Slot(side, self._canonical_id(entry, influences), contribution, True)
        return Slot(side, self._context(influences).kinds.slot_kind(mod), contribution)

    def _canonical_id(self, entry: ExplicitMod, influences: frozenset[Influence]) -> str:
        """The canonical id of a mod of a concrete item (see `_canonical_for`)."""
        return self._canonical_for(self.data.mods[entry.mod_id], self._contribution(entry), entry.crafted, influences)

    def _group_key(self, mod: Mod) -> tuple:
        """What a canonical id stands for: the mods of the same families, side and domain.

        A veiled mod is told apart (ticket #145): a placeholder stands for itself only (the placeholders of the masters share the
        family of the generic one), and, while an enabled action reads the veiled families, the craftable version of an unveiled
        mod, which the Veiled Exalted Orb refuses, never stands for another crafted mod of its family (without such an action
        nothing refuses by it, so the merge stays and a B1 state is what it was).
        """
        if mod.domain == VEILED_DOMAIN:
            return (mod.families, mod.generation_type, mod.domain, mod.id)
        return (mod.families, mod.generation_type, mod.domain, self._veiled_aware and is_craftable_version(self.data, mod))

    def _canonical_groups(self) -> dict[tuple, list[Mod]]:
        """Every mod of the data by `_group_key`: the mods a canonical id stands for."""
        if self._canonical_group is None:
            groups: dict[tuple, list[Mod]] = defaultdict(list)
            for mod in self.data.mods.values():
                groups[self._group_key(mod)].append(mod)
            self._canonical_group = groups
        return self._canonical_group

    def _canonical_for(
        self, own: Mod, contribution: tuple[Status, ...], crafted: bool, influences: frozenset[Influence]
    ) -> str:
        """The smallest id among the mods of the same families, side and domain that give `contribution`.

        With `metamods`, the mods must also carry the same tags an Attack or Caster metamod looks at.
        """
        key = (influences, own.id, contribution, crafted)
        found = self._canonical.get(key)
        if found is None:
            group = self._canonical_groups()[self._group_key(own)]
            tags = protected_tags(own)
            matching = [
                mod.id
                for mod in group
                if self._drawn_contribution(mod, crafted, influences) == contribution
                and (not self._metamods or protected_tags(mod) == tags)
            ]
            found = min(matching) if matching else min(mod.id for mod in group)
            self._canonical[key] = found
        return found

    def _fractured_id(self, entry: ExplicitMod, influences: frozenset[Influence]) -> str:
        """The id a fractured mod of a concrete item has in the state.

        Its canonical id, except when an enabled action may fracture a mod the item holds
        (`Reads.fractures`) and the mod's family is told apart only by its family type: the state then holds
        the kind of that type ("~3", with the mod's tags), the same as the slot the mod was before it was fractured.
        A fractured mod holds no side, and `_item_of` reads it from the type, so the kind is kept only when it is a type of the mod's own
        side; a mod whose kind is the type of its family's other side (an essence's mod off the pool's side) keeps its canonical id (#1723:
        the Essence of Delirium's suffix on a helmet became a fourth prefix, and the bound's build met a key with no member).
        """
        if self._kinds.fractures and not entry.crafted:
            kinds = self._context(influences).kinds
            mod = self.data.mods[entry.mod_id]
            kind = kinds.of(mod)
            if mod.generation_type in (Side.PREFIX.value, Side.SUFFIX.value) and kinds.is_type_of_side(kind, Side(mod.generation_type)):
                return kind
        return self._canonical_id(entry, influences)

    def _item_of(
        self,
        state: CompressedState,
        erasing: bool,
        avoid: frozenset[str] = frozenset(),
        placement: Mapping[tuple[str, int], str] | None = None,
    ) -> tuple[Item, Origins]:
        """A concrete item the state stands for: its fractured mods, its crafted mods, and (unless
        the action erases them) one representative mod for every other slot, of distinct families.
        With it, where each of its mods came from (a fractured mod or a slot of the state).
        `avoid` are families the representative of a fractured family type must not be (to try its siblings). `placement` names the family a class
        kind stands for (`Kinds.representative(family=)`): `("slot", i)` for the i-th slot of the state, `("fractured", i)` for the i-th fractured mod.

        Raises `ItemError` when the state is not an item (a normal item with mods) and `ValueError`
        when it holds more mods of a kind than the base has families.
        """
        flags = state.flags
        influences = flags.influences
        origins: Origins = {}
        mods = []
        types = []  # fractured mods that the state holds as a family type: a concrete mod is found for each below
        for position, entry in enumerate(state.fractured):
            if entry.mod_id.startswith(TYPE_PREFIX):
                types.append((position, entry))
                continue
            crafted = self.data.mods[entry.mod_id].domain == "crafted"  # a Fracturing Orb may fracture a crafted mod
            mods.append(
                ExplicitMod(
                    entry.mod_id,
                    _low_values(self.data.mods[entry.mod_id]),
                    fractured=True,
                    crafted=crafted,
                )
            )
            origins[(entry.mod_id, True, crafted)] = entry
        taken = {
            family
            for entry in state.fractured
            if not entry.mod_id.startswith(TYPE_PREFIX)
            for family in held_families(self.data.mods[entry.mod_id])
        }
        for slot in state.slots:
            if slot.crafted:
                mod = self.data.mods[slot.kind]
                taken |= held_families(mod)
                mods.append(ExplicitMod(mod.id, _low_values(mod), crafted=True))
                origins[(mod.id, False, True)] = slot
        if types or not erasing:
            kinds = self._context(influences).kinds
            for position, entry in types:
                blocked = taken | avoid
                mod = kinds.representative(kinds.side_of(entry.mod_id), entry.mod_id, blocked, (placement or {}).get(("fractured", position)))
                taken |= blocked - avoid
                mods.append(
                    ExplicitMod(mod.id, _low_values(mod), fractured=True)
                )
                origins[(mod.id, True, False)] = entry
            if not erasing:
                for position, slot in enumerate(state.slots):
                    if not slot.crafted:
                        mod = kinds.representative(slot.side, slot.kind, taken, (placement or {}).get(("slot", position)))
                        mods.append(ExplicitMod(mod.id, _low_values(mod)))
                        origins[(mod.id, False, False)] = slot
        item = Item.build(
            self.data,
            base_id=self.base_id,
            item_level=self.item_level,
            rarity=flags.rarity,
            influences=flags.influences,
            corrupted=flags.corrupted,
            unopened=flags.unopened,
            mods=tuple(mods),
            implicits=self._implicits_of(state),
            quality=state.quality,
            veil_offer=() if erasing else self._offered_mod_ids(state.offer, influences),  # an action that erases the junk erases the placeholder
            enchantment=self.enchantment,
            imprints=tuple(self._item_of(held, False)[0] for held in state.imprints),  # each imprint is the whole item as it was, whatever the action erases
            memory_strands=state.strands,
        )
        return item, origins

    def _implicits_of(self, state: CompressedState) -> tuple[ImplicitMod, ...]:
        """The implicits of the item a state stands for (ticket #484: an item carries every implicit of its base until a replacer takes its place).

        For each Eldritch side that holds one, the mod that stands for it; for each implicit of the base that a requirement names, that implicit
        when the state says the item holds it; the other implicits of the base as `with_base_implicits` has them (the one rule, ticket #528):
        none beside an Eldritch implicit, else each at the low end of its range but those the state says a corrupted implicit took
        (`CompressedState.replaced`; the state keeps no corrupted implicit, ADR-0036). Each at values that give what the state holds.
        """
        implicits = []
        gone = set(state.replaced)
        for side, held in zip(EldritchSide, state.implicits):  # the pair is in the order of EldritchSide: Searing Exarch, then Eater of Worlds
            if held.grade:
                mod = self._implicit_mod(side, held.grade, held.contribution, held.line)
                implicits.append(ImplicitMod(mod.id, held.grade, self._roll_of(mod, held.grade, held.contribution)))
        for mod_id, held in zip(self._base_named, state.implicits[2:]):
            if any(held.contribution):  # all ABSENT: the item does not store it
                implicits.append(ImplicitMod(mod_id, 0, self._roll_of(self.data.mods[mod_id], 0, held.contribution)))
            else:
                gone.add(mod_id)
        return with_base_implicits(self.data, self.data.base_items[self.base_id], tuple(implicits), frozenset(gone))

    def _replaced_of(self, item: Item) -> tuple[str, ...]:
        """`CompressedState.replaced` of `item`: the implicits of its base that no requirement names and that it does not hold although the
        rest of what the state keeps of its implicits says it does (`with_base_implicits` on them): a corrupted implicit took their place.

        `()` unless the state keeps the implicits and the item is corrupted; then `()` too when it holds an Eldritch implicit or every base implicit.
        """
        if not self._tracks_implicits or not item.corrupted:
            return ()
        visible = tuple(
            entry
            for entry in item.implicits
            if not is_corrupted_implicit(self.data.mods[entry.mod_id])
            and (entry.mod_id in self._base_named or eldritch_side(self.data.mods[entry.mod_id]) is not None)
        )
        held = {entry.mod_id for entry in item.implicits}
        derived = with_base_implicits(self.data, self.data.base_items[self.base_id], visible, frozenset(self._base_named))
        return tuple(sorted(entry.mod_id for entry in derived if entry.mod_id not in held))

    def release_prepared(self, *, keep_erased: bool = False) -> None:
        """Drop the pairs `_prepare` holds for one state (a pool for each state, so a long walk must not keep them).

        With `keep_erased` the pairs whose view is smaller than their state stay (`_shared_by`): an action that erases the ordinary mods is
        prepared on the flags, the fractured and the crafted mods alone, and every state that shares them finds the same pair (tickets #626,
        #827). They are kept up to `SHARED_PAIRS`, the least recently used leaving first. Without it everything is dropped. The items of the
        views (`_item_of_view`) and the refusals of the refusal classes (`_refusal_class`) are dropped either way.
        """
        self._prepared_by.clear()
        self._items_by.clear()
        self._refused_by.clear()
        self._junk_of.clear()
        self._rests.clear()
        self._profiles.clear()
        if not keep_erased:
            self._shared_by.clear()

    def memo_count(self) -> int:
        """How many label distributions this abstraction keeps, exact and in floats (`_cache`): what `release_memos` drops."""
        return sum(memo.distinct() if isinstance(memo, Recent) else len(memo) for memo in (self._cache, self._approx[0]))

    def release_memos(self) -> int:
        """Drop every memo of the kernels: the prepared pairs (`release_prepared`), the label distributions and their reading in state terms
        (`_cache`, `_expanded`, exact and in floats, `approximate`), the fractures, the input kernels, the roll spreads and the pool signatures
        they are keyed by. Returns how many label distributions were dropped.

        Each is a function of its key and this abstraction's settings, made again on the next ask, so a kernel asked after this is the kernel
        asked before (only slower to make). What numbers the states (`_numbers`, the family types and their numbers, the drawn slots) stays: a
        state made before is a state of this abstraction after. A plan keeps its abstraction to read its policy's actions (`PackedPolicy`); a
        finished round's plan lets these go (`_rounds.widen`'s `release`, #1076): R12's round of five offers filled them with 4,078 distributions
        of 11.7 million outcomes (12.4 GB) in the last search round its share allowed, and its plan, the cheapest so far, held them through every
        later round, each of which then stopped at once at the 12 GB memory net."""
        self.release_prepared()
        dropped = self.memo_count()
        for memo in (self._cache, self._expanded, self._fractures, self._input_kernels, *self._approx, self._spread, self._signatures, self._unrolled):
            memo.clear()
        return dropped

    def _prepared(self, state: CompressedState, action: Action) -> _Prepared:
        """`_prepare`, refusing an action that consumes other items when `allow_inputs` is False (every kernel goes through here)."""
        prepared = self._prepare(state, action)
        if not self._allow_inputs and action.inputs(self.data, prepared.item):
            raise ConsumesInputsError(
                "the action consumes other items, and the planner does not price them yet, so it would count them as free",
                detail=(
                    "the action consumes other items, and the planner does not price them yet (ticket #212): "
                    "its kernel would count them as free"
                ),
            )
        return prepared

    def _holds_lock(self, state: CompressedState) -> bool:
        """Whether the item of `state` may hold a lock (Prefixes or Suffixes Cannot Be Changed), which keeps the mods of its side through a reroll.

        A lock is found by its family (`Item.metamods`). The crafted slots and the fractured mods held by id are looked up; an ordinary slot and a
        fractured family type stand for mods that are not of the crafted domain (the item refuses a crafted mod not flagged so), so when the game
        data has a lock outside the crafted domain the answer is True for every state.
        """
        if self._free_lock is None:
            self._free_lock = any(mod.domain != CRAFTED_DOMAIN and is_lock(mod) for mod in self.data.mods.values())
        if self._free_lock:
            return True
        return any(self._is_lock(slot.kind) for slot in state.slots if slot.crafted) or any(
            self._is_lock(entry.mod_id) for entry in state.fractured if not entry.mod_id.startswith(TYPE_PREFIX)
        )

    def _is_lock(self, mod_id: str) -> bool:
        found = self._lock_mods.get(mod_id)
        if found is None:
            found = self._lock_mods[mod_id] = is_lock(self.data.mods[mod_id])
        return found

    def _erases(self, state: CompressedState, action: Action) -> bool:
        """Whether `action` erases every ordinary mod of the item of `state`, so that its kernel reads none of them.

        An action that does not read the junk erases it (`Reads.junk`, checked by the contract suite); the one exception is an item with a lock,
        whose side stays (`metamods.kept_by_lock`). So: the action does not read the junk and the item holds no lock. Without `metamods` no state
        holds one (`compress` refuses the item).
        """
        if not self.project:
            return not self._kinds.reads_junk(action) and not self._metamods  # the reference: with `metamods` the whole state, as before #827
        if self._kinds.reads_junk(action):
            return False
        return not self._metamods or not self._holds_lock(state)

    def _kept_sides(self, state: CompressedState, action: Action) -> frozenset | None:
        """The sides whose ordinary slots the kernel of `action` reads at `state`, when the action erases the ordinary mods but the item's lock keeps
        one side (#1352); None when it reads them all or erases them all (`_erases`).

        An action that does not read the junk (`Reads.junk` False: a Chaos Orb, an essence, a fossil set) erases every ordinary mod but those a lock
        keeps: what it leaves of the item before its draws is `metamods.kept_by_reroll` (the fractured mods and every mod on a locked side), and it
        reads no other ordinary mod (the contract of `Reads.junk`, which `_erases` rests on when the item has no lock). So its kernel reads the
        ordinary slots of the locked side only, and the item it is given leaves the other side's out (`_view`): every state that differs only in
        the slots of the side it erases makes the same pair. The lock is a crafted or a fractured mod (`_holds_lock`), which the view keeps; with a
        lock outside the crafted domain in the game data an ordinary slot could be one, and the whole item is read, as before.
        """
        if not (KEPT_VIEW and self.project and self._metamods) or self._kinds.reads_junk(action):
            return None
        if self._free_lock is None:
            self._free_lock = any(mod.domain != CRAFTED_DOMAIN and is_lock(mod) for mod in self.data.mods.values())
        if self._free_lock:
            return None
        ids = [slot.kind for slot in state.slots if slot.crafted] + [entry.mod_id for entry in state.fractured if not entry.mod_id.startswith(TYPE_PREFIX)]
        families = {family for mod_id in ids if self._is_lock(mod_id) for family in self.data.mods[mod_id].families}
        sides = frozenset(side for metamod, side in LOCKED_SIDE.items() if metamod.value in families)
        return sides if sides and len(sides) < len(LOCKED_SIDE) else None

    def _reads_crafted(self, action: Action) -> bool:
        """Whether the kernel of `action`, where it erases the ordinary mods (`_erases`), may read a crafted mod that holds no metamod (#1358).

        An action that erases the crafted mods too (`Adds.keeps_crafted` False: a Chaos Orb, an essence, a fossil set, a Harvest reforge, an
        Alteration, a Scouring; the contract suite checks that no result keeps one) leaves of the item before its draws `metamods.kept_by_reroll`
        alone: the fractured mods and the mods of a locked side, and `_erases` holds only at an item with no lock. Its refusals read of the crafted
        mods their metamods (`refuse_blocking_metamod`, a pool an Attack or Caster metamod blocks), which the view keeps. So it reads no other
        crafted mod: True for every other action, and with `CRAFTED_VIEW` off."""
        if not (CRAFTED_VIEW and self.project):
            return True
        found = self._crafted_kept.get(action)
        if found is None:
            found = self._crafted_kept[action] = bool(action.adds(self.data, None).keeps_crafted)
        return found

    def _is_metamod(self, mod_id: str) -> bool:
        found = self._metamod_kinds.get(mod_id)
        if found is None:
            found = self._metamod_kinds[mod_id] = not METAMOD_FAMILIES.isdisjoint(self.data.mods[mod_id].families)
        return found

    def _view(self, state: CompressedState, erasing: bool, kept: frozenset | None = None, crafted: bool = True) -> _View:
        """The projection of `state` an action's kernel reads: all but the status, and without the ordinary slots and the offer when it erases them
        (and, with `crafted` False, without the crafted slots that hold no metamod: `_reads_crafted`); with `kept` (`_kept_sides`), without the
        ordinary slots of the sides a lock does not keep."""
        if erasing:
            slots = tuple(slot for slot in state.slots if slot.crafted and (crafted or self._is_metamod(slot.kind)))
            return _View(state.flags, state.fractured, slots, state.implicits, state.quality, (), state.imprints, state.strands, state.replaced)
        slots = state.slots if kept is None else tuple(slot for slot in state.slots if slot.crafted or slot.side in kept)
        return _View(state.flags, state.fractured, slots, state.implicits, state.quality, state.offer, state.imprints, state.strands, state.replaced)

    def _prepare(self, state: CompressedState, action: Action) -> _Prepared:
        """The outcomes of `action` on the item `state` stands for (cached), and where that item's mods came from.

        An action that reads no junk erases it, so the item holds only the crafted slots (`_erases`); on an item with a lock it does not, because
        the lock keeps the mods of its side: the item then holds every slot, and what the action keeps is read back from `origins`, the rest is
        dropped.

        The pair is made once for each (action, view) and the action is asked for its outcomes once (ticket #827): `_view` is the projection of
        the state by what the action reads, and the item, the outcomes, the checks and a refusal are all computed from the view and the action
        (`_build`), never from the state. A view that holds the whole state is dropped after the state (`release_prepared`); a smaller one, which
        many states share, is kept from state to state.
        """
        if state.offer and not action.reads(self.data).offer:
            raise NotApplicableError(
                "the item holds an unveil offer, a choice node (ADR-0026): the only actions there are the picks, and there is no way to decline"
            )
        if state.flags.unopened != action.opens_listing:
            raise NotApplicableError(
                "the bought item's mods are not drawn yet, and the draw that opens it is the only action there"
                if state.flags.unopened
                else "the item is already open: the draw of a bought item's mods works only on the listing"
            )
        erasing = self._erases(state, action)
        view = self._view(state, erasing, None if erasing else self._kept_sides(state, action), not erasing or self._reads_crafted(action))
        key = (action, view)
        shared = erasing  # the view leaves the ordinary mods out: every state with these flags, fractured and crafted mods has it
        store = self._shared_by if shared else self._prepared_by
        prepared = store.get(key)
        if prepared is None:
            try:
                prepared = self._build(view, erasing, action)
            except (NotApplicableError, OutOfScopeError) as refusal:
                prepared = _Prepared(None, {}, refusal=unraised(refusal))
            store[key] = prepared
            if shared and len(store) > SHARED_PAIRS:
                del store[next(iter(store))]
        elif shared:
            store[key] = store.pop(key)  # the latest used is last
        if prepared.outcomes is None:
            raise unraised(prepared.refusal)
        return prepared

    def _build(self, view: _View, erasing: bool, action: Action) -> _Prepared:
        """The prepared pair of `action` and the item `view` stands for. Raises what the action raises for it, and the gaps of the checks."""
        try:
            item, origins = self._item_of_view(view, erasing)
        except ItemError:
            bare = Item.build(
                self.data,
                base_id=self.base_id,
                item_level=self.item_level,
                rarity=view.flags.rarity,
                influences=view.flags.influences,
                corrupted=view.flags.corrupted,
                enchantment=self.enchantment,
                memory_strands=view.strands,
            )
            self._outcomes(action, bare)
            raise
        refusal_class = self._refusal_class(view, action, item)
        if refusal_class is not None:
            known = self._refused_by.get(refusal_class)
            if known is not None:
                self.refusals_shared += 1
                raise unraised(known)
        try:
            outcomes = self._outcomes(action, item)  # a refusal of the action comes first
        except NotApplicableError as refusal:
            self._refusal_depends_on_the_family(view, erasing, action, origins)
            if refusal_class is not None:
                self._refused_by[refusal_class] = unraised(refusal)
            raise
        self._check_type_blind(view, outcomes, item)
        self._check_fracture_without_partners(view, outcomes)
        self._check_same_item_space(outcomes)
        return _Prepared(outcomes, origins, item=item, imprints=view.imprints)

    def _item_of_view(self, view: _View, erasing: bool) -> tuple[Item, Origins]:
        """`_item_of(view, erasing)`, made once for each view however many actions are prepared on it (ticket #935).

        Every action that reads the ordinary mods has the whole state as its view, so at one state they were each given an item built and
        validated anew, the same item: `_item_of` reads only the view and `erasing`, and returns a frozen item and origins that no caller
        changes. What it raised (a state that is no item: `ItemError`, `ValueError`) is kept and raised again. They are dropped with the pairs
        (`release_prepared`), and only then: the pairs of the views hold their items anyway, so keeping them as long costs no memory of its own.

        Kept fewer, they were built again and again: the bound's build asks every offer of a key at every member of it, offer after offer
        (`PatternBuilder._offers_of_key`), so a key of more members than the items kept went through them in a cycle, each found gone, and
        every pair built its item anew (#1170: R05 at N = 10,000, 1,000,318 items for 1,000,535 keys asked, 64 kept).
        """
        if not self.share_items:
            return self._item_of(view, erasing)
        key = (view, erasing)
        found = self._items_by.get(key)
        if found is None:
            try:
                found = self._item_of(view, erasing)
            except ValueError as error:  # `ItemError` is a `ValueError`
                found = unraised(error)
            self._items_by[key] = found
        if isinstance(found, ValueError):
            raise unraised(found)
        return found

    def _refusal_class(self, view: _View, action: Action, item: Item) -> Hashable | None:
        """What decides whether the game refuses `action` on `item`, for an action that declares `Reads.refusal_by_families`; None for any other.

        Such an action's refusal reads, of the junk (the ordinary mods: not fractured, not crafted, not veiled), only their number per side and
        those of them that share a family with `Reads.families`; the rest of the item it may read as it likes. So the class is the action, the
        item without its junk with the junk's count per side (`_junk_parts`), and the ids of the junk mods that share a family with the action's:
        two items of one class are refused alike (and with the same exception: the refusal of the first is kept, `_build`). The bound's build
        asks every offer at every member of a key (`PatternBuilder._offers_of_key`), and the members of a key differ in their junk alone: a bench
        craft refused at a key (its side full, the crafted mods at their limit, its family in a crafted or fractured mod) was asked at each of
        them (#1178: 789,000 of the 1,000,568 pairs of R05 at N = 10,000). The class is made from the item the action is given, never from the
        state, so a representative mod the item holds for a slot is read as the action reads it.

        A view whose refusal may depend on which family a fractured family type stands for (`_refusal_depends_on_the_family`) has no class: its
        answer is made at each pair. A refusal is kept until `release_prepared`, as the pairs are.
        """
        if not self.share_refusals:
            return None
        reads = self._kinds.reads(action)
        if not (reads.refusal_by_families and reads.junk and reads.families is not None) or self._fractured_family_may_decide(view):
            return None
        found = self._junk_of.get(id(item))
        if found is None or found[0] is not item:
            found = self._junk_of[id(item)] = (item, *self._junk_parts(item))
        _, rest, junk = found
        families = reads.families
        return (action, rest, tuple(mod_id for mod_id, held in junk if not held.isdisjoint(families)))

    def refusal_class_of(self, action: Action) -> Callable[[CompressedState], Hashable | None] | None:
        """The refusal class `kernel_key(state, action)` looks up (`_refusal_class`), as a function of the state; None for an action with none.

        The bound's build asks an action that declares `Reads.refusal_by_families` at every member of a key, and nearly every pair is a refusal
        already met in its class (#1256: R04's round of bench crafts, 2.3 million pairs, 2.28 million of them refused so). Each such pair went the
        whole way of `kernel_key` to find it (the view, the item, the class, the exception), 12 microseconds a pair. Here the class of a state is
        made as `_build` makes it: from the item of the state's view (`_item_of_view`; the action reads the junk, so it does not erase it and the
        view is the whole state), its number without the junk (`_junk_parts`) and its junk mods that share a family with the action's. What the
        item gives is kept per state until `release_prepared`, so a state asked for every offer of its key makes it once. The function gives
        None for a state whose class `_build` would not make (a fractured family type that may decide, a state that is no item: `kernel_key`
        answers it), and `refused_in_class` tells whether the class holds a refusal. With `share_refusals` off there is no class.
        """
        if not self.share_refusals:
            return None
        reads = self._kinds.reads(action)
        if not (reads.refusal_by_families and reads.junk and reads.families is not None):
            return None
        families, profiles = reads.families, self._profiles

        def of(state: CompressedState) -> Hashable | None:
            profile = profiles.get(state, profiles)
            if profile is profiles:
                profile = profiles[state] = self._junk_profile(state)
            if profile is None:
                return None
            rest, junk, held = profile
            if held.isdisjoint(families):
                return (action, rest, ())
            return (action, rest, tuple(mod_id for mod_id, own in junk if not own.isdisjoint(families)))

        return of

    def refused_in_class(self, refusal_class: Hashable, count: bool = True) -> bool:
        """Whether a pair of `refusal_class` (`refusal_class_of`) was refused: then `kernel_key` raises that refusal at every pair of the class
        (`_build`), and the pair is counted as `kernel_key` counts it (`refusals_shared`; not with `count` off, for a pair `kernel_key` was
        asked and has counted)."""
        if refusal_class in self._refused_by:
            if count:
                self.refusals_shared += 1
            return True
        return False

    def refusal_names_no_junk(self, action: Action) -> bool:
        """Whether the refusal class of `action` (`refusal_class_of`) holds no junk mod at any state: the action declares
        `Reads.refusal_by_families` and names no family (Remove Crafted Mods, a Fracturing Orb). Its class at a state is then the action and
        the item without its junk, with the junk's count per side: the same at two states that differ in their junk alone."""
        if not self.share_refusals:
            return False
        reads = self._kinds.reads(action)
        return bool(reads.refusal_by_families and reads.junk and reads.families is not None and not reads.families)

    def refused_by_count(self, state: CompressedState, action: Action) -> bool:
        """Whether the game refuses `action` on the item of `state` by a refusal that reads of its mods only how many there are on each side
        and how many are fractured (`Action.refusal_by_count`, #2343): then `kernel_key` raises `NotApplicableError` at `state` and at every
        state that differs from it in its ordinary slots alone with as many on each side (the members of one key of the bound's build).

        False where the action declares no such refusal, where it erases the ordinary mods (its item leaves them out, so their count is not the
        item's), at a state `_prepare` answers before the item (an unveil offer held, an unopened listing), at a state with a fractured mod
        known only by a family type of several families (its item holds one family of the type: `_fractured_family_may_decide`; the
        declaration reads no family, but the other refusals of such a state are each asked as before), at a state that is no item, and with
        `share_refusals` off (every pair asks the action, as before #1178)."""
        if not self.share_refusals:
            return False
        declared = self._by_count.get(action)
        if declared is None:
            declared = self._by_count[action] = type(action).refusal_by_count is not Action.refusal_by_count
        if not declared or state.offer or state.flags.unopened or self._erases(state, action):
            return False
        view = self._view(state, False, self._kept_sides(state, action), True)
        if self._fractured_family_may_decide(view):
            return False
        try:
            item, _ = self._item_of_view(view, False)
        except ValueError:  # `ItemError` is a `ValueError`: `kernel_key` answers it
            return False
        return action.refusal_by_count(self.data, item) is not None

    def _junk_profile(self, state: CompressedState) -> tuple[int, tuple[tuple[str, frozenset[str]], ...], frozenset[str]] | None:
        """The parts of the refusal class of `state` that no action changes (`refusal_class_of`): the number of its item without the junk, its
        junk mods with their families, and the union of those families; None where `_build` makes no class or `_item_of_view` raises, and
        where `_prepare` refuses the pair before it (an unveil offer held, an unopened listing): `kernel_key` answers those itself."""
        if state.offer or state.flags.unopened:
            return None
        view = self._view(state, False)
        if self._fractured_family_may_decide(view):
            return None
        try:
            item, _ = self._item_of_view(view, False)
        except ValueError:
            return None
        found = self._junk_of.get(id(item))
        if found is None or found[0] is not item:
            found = self._junk_of[id(item)] = (item, *self._junk_parts(item))
        _, rest, junk = found
        return rest, junk, frozenset().union(*(own for _, own in junk))

    def _junk_parts(self, item: Item) -> tuple[int, tuple[tuple[str, frozenset[str]], ...]]:
        """The number of `item` without its junk, with the junk's count per side (`_refusal_class`), and the junk mods with their families."""
        mods = self.data.mods
        kept: list[ExplicitMod] = []
        junk: list[tuple[str, frozenset[str]]] = []
        sides: Counter = Counter()
        for entry in item.mods:
            mod = mods[entry.mod_id]
            if entry.fractured or entry.crafted or mod.domain in (VEILED_DOMAIN, UNVEILED_DOMAIN):
                kept.append(entry)
            else:
                junk.append((entry.mod_id, frozenset(mod.families)))
                sides[mod.generation_type] += 1
        rest = (
            tuple(getattr(item, field.name) for field in fields(item) if field.name != "mods"),
            tuple(kept),
            tuple(sorted(sides.items())),
        )
        number = self._rests.get(rest)
        if number is None:
            number = self._rests[rest] = len(self._rests)
        return number, tuple(junk)

    def _fractured_family_may_decide(self, state: CompressedState | _View) -> bool:
        """Whether the state holds a fractured mod known only by a family type of several families: a refusal there may depend on the family
        (`_refusal_depends_on_the_family`)."""
        held = [entry for entry in state.fractured if entry.mod_id.startswith(TYPE_PREFIX)]
        if not held:
            return False
        kinds = self._context(state.flags.influences).kinds
        return any(kinds.shared_families(entry.mod_id) for entry in held)

    def _refusal_depends_on_the_family(
        self, state: CompressedState, erasing: bool, action: Action, origins: Origins
    ) -> None:
        """Raise `OutOfScopeError` when the game's refusal of the representative item is not the game's answer for the state.

        A fractured mod held as a family type stands for any family of the type, and a refusal that comes
        from its family (an essence forcing a mod of it, a reforge whose tag it lacks) may not hold for the
        others. Each other family of the type is tried as the fractured mod; if one is accepted the refusal
        depends on the family. If all of them are refused too, the caller re-raises the refusal.
        """
        if not self._fractured_family_may_decide(state):
            return
        held = [entry for entry in state.fractured if entry.mod_id.startswith(TYPE_PREFIX)]
        avoid: set[str] = set()
        while True:
            before = len(avoid)
            for (mod_id, fractured, crafted), origin in origins.items():
                if fractured and not crafted and isinstance(origin, FracturedMod) and origin.mod_id.startswith(TYPE_PREFIX):
                    avoid |= held_families(self.data.mods[mod_id])
            if len(avoid) == before:
                return  # the representative did not change: every family of the type has been tried
            try:
                other, origins = self._item_of(state, erasing, frozenset(avoid))
            except (ItemError, ValueError):
                return  # no other family of the type is left to try
            try:
                self._outcomes(action, other)
            except NotApplicableError:
                continue
            raise OutOfScopeError(
                "the item holds a fractured mod known only by its family, and whether the game refuses this action depends on which family was fractured",
                detail=(
                    "the item holds a fractured mod known only as a family type, and whether the game refuses this action "
                    "depends on which family of the type was fractured"
                ),
            )

    def _check_same_item_space(self, outcomes: ActionOutcomes) -> None:
        """Refuse a result that is an item of another base or another item level than this abstraction's (a recombinator).

        A state stands for the items of one base at one item level, so the state of such a result does not exist. The enchantment
        is not checked here: it is a constant of the problem and not part of the state (ADR-0050). Raises `OutOfScopeError`.
        """
        for _, part in outcomes.components:
            made = part.retained
            if (made.base_id, made.item_level) != (self.base_id, self.item_level):
                raise OutOfScopeError(
                    f"the result is an item on {base_words(self.data, made.base_id)} at item level {made.item_level}, and this search stands for items on {base_words(self.data, self.base_id)} at item level {self.item_level}: the state of another base or item level is not modelled",
                    detail=(
                        f"the result is an item on {made.base_id} at item level {made.item_level}, and this abstraction stands for items on "
                        f"{self.base_id} at item level {self.item_level}: the state of another base or item level is not modelled"
                    ),
                )

    def _check_fracture_without_partners(self, state: CompressedState, outcomes: ActionOutcomes) -> None:
        """Refuse a fracture, or a fractured mod known only as a family type, on a pool with a family that has mods on both sides.

        The family types of such a pool carry the other side of the family (`Kinds._type_kinds`), but the spread of a fractured
        type over the families that have it (`_add_fractured`) has no test with them, so a Cobalt or Viridian Jewel does not
        get a planned fracture. Raises `OutOfScopeError`.
        """
        if not (outcomes.fractures or any(entry.mod_id.startswith(TYPE_PREFIX) for entry in state.fractured)):
            return
        if self._has_partners is None:
            empty = Item.build(self.data, base_id=self.base_id, item_level=self.item_level, rarity=Rarity.RARE)
            self._has_partners = bool(partners(build_pool(self.data, empty)))
        if self._has_partners:
            raise OutOfScopeError(
                "a fracture on an item whose pool has a family with mods on both sides (a Cobalt or Viridian Jewel) is not modelled yet",
                detail=(
                    "a fracture on an item whose pool has a family with mods on both sides (a Cobalt or Viridian Jewel) "
                    "is not modelled in the compressed state"
                ),
            )

    def _check_type_blind(self, state: CompressedState, outcomes: ActionOutcomes, given: Item | None = None) -> None:
        """Refuse a draw that could tell apart the families behind a fractured mod held as a family type.

        A fractured mod of such a state stands for any family of its type (`_fractured_id`), which is exact
        only while the action draws from the plain pool: a guaranteed tag (a Harvest reforge), another weight
        (a fossil) or a forced mod of one of those families (an essence) can tell them apart, and the kernel
        of the one representative would then be wrong for the others. A fixed result (Annulment, Scouring, a
        bench craft, the Fracturing Orb) never draws, and a type of one family has nobody to be mistaken for. The plain pool is that of
        the part's retained item, or one side of the pool of the retained item or of the item `given` to the action at a level an enabled
        action draws at (`Reads.draw_levels`; a Beastcraft side swap draws one side at the beast level from the item before its removal,
        #1433): a family type carries the side and the weights at those levels, so such a pool cannot tell the families of a type apart.
        Raises `OutOfScopeError`.
        """
        held = [entry for entry in state.fractured if entry.mod_id.startswith(TYPE_PREFIX)]
        if not held:
            return
        influences = state.flags.influences
        kinds = self._context(influences).kinds
        members = set().union(*(kinds.shared_families(entry.mod_id) for entry in held))
        if not members:
            return
        for _, part in outcomes.components:
            if isinstance(part, (Fixed, Rerolled)):
                continue  # neither draws: a fractured mod keeps its value whatever its family is
            forced = set() if part.forced is None else held_families(self.data.mods[part.forced])
            plain = part.tag is None and (part.pool == build_pool(self.data, part.retained) or self._side_at_draw_level(part, given))
            if forced & members or not plain:
                raise OutOfScopeError(
                    "the item holds a fractured mod known only by its family, and this action draws from a pool that can tell the families of that kind apart, so the result would depend on which family was fractured",
                    detail=(
                        "the item holds a fractured mod known only as a family type, and this action draws from a pool "
                        "that can tell the families of that type apart (a guaranteed tag, other weights, or a forced mod "
                        "of one of them), so the result would depend on which family was fractured"
                    ),
                )

    def _side_at_draw_level(self, part: Outcomes, given: Item | None) -> bool:
        """Whether the pool of `part` is one side of the pool of its retained item or of `given` at a level an enabled action draws at
        (`_check_type_blind`)."""
        levels = self._kinds.draw_levels
        if not levels or not part.pool:
            return False
        sides = {family.side for family in part.pool}
        if len(sides) != 1:
            return False
        (side,) = sides
        items = (part.retained,) if given is None or given == part.retained else (part.retained, given)
        return any(
            part.pool == tuple(family for family in build_pool(self.data, item.changed(self.data, item_level=level)) if family.side is side)
            for item in items
            for level in levels
        )

    def _mixture_kernel(self, prepared: _Prepared) -> dict[CompressedState, Fraction]:
        """The kernel of a result that is a mixture of parts: each part gives its states, weighted by its probability.

        A part is a fixed result (the mods that stay, the new ones), a rerolled result (the same mods, the
        values of some rolled afresh) or a pool draw (the same, then the new draws seen through the label);
        with a fracture one finished mod also becomes fractured.

        It is given the prepared pair and not the state: what it reads of the state is what `_prepare` put into the pair from the
        state's view (`kernel_key`, step 1).
        """
        outcomes = prepared.outcomes
        self._check_parts(outcomes)
        signatures = self._signatures_of(prepared)
        result: dict[CompressedState, Fraction] = defaultdict(Fraction)
        for (whole, part), signature, unrolled in zip(outcomes.components, signatures, self._splits_of(prepared)):
            if unrolled.rolls and outcomes.fractures and not isinstance(part, Fixed):
                raise OutOfScopeError(_ROLLED_BY_A_FRACTURE)
            for split, chance in self._rolled_splits(unrolled):  # a forced, crafted or rerolled mod a roll limit tells apart: each roll (#993)
                share = whole if chance == 1 else whole * chance
                if isinstance(part, Fixed):
                    self._add_fixed(result, share, split)  # a fixed result that fractures a mod holds it fractured already
                elif split.rolled:
                    raise OutOfScopeError(_ROLLED_BY_A_DRAW)
                elif isinstance(part, Rerolled):
                    self._add_rerolled(result, share, part, prepared.origins, split)
                elif outcomes.fractures:
                    self._add_fractured(result, share, part, signature, split)
                else:
                    self._add_drawn(result, share, part, signature, split)
        if isinstance(outcomes, Spent | Recounted):  # a Remembrance sets the count anew: the same spread over its law (#278)
            return self._spread_spend(result, outcomes.strands_after)
        return dict(result)

    @staticmethod
    def _spread_spend(result: Mapping[CompressedState, Fraction], after: Mapping[int, Fraction]) -> dict[CompressedState, Fraction]:
        """The states of a spending action's result over the counts its spend leaves (ADR-0041, ticket #277).

        The states of `result` hold the count before the craft (the retained item keeps it, and the cut used it); the spend is
        independent of the mods drawn, so each state splits over `after`, the exact distribution of the count after the craft.
        """
        spread: dict[CompressedState, Fraction] = defaultdict(Fraction)
        allowance = budget.allowed()  # a search counted in states counts each state added (#1105)
        for state, chance in result.items():
            for count, each in after.items():
                if allowance is not None:
                    allowance.add("spread state")
                spread[replace(state, strands=count)] += chance * each
        return dict(spread)

    def _splits_of(self, prepared: _Prepared) -> tuple[_Split, ...]:
        """The split of every part of the outcomes (cached on `prepared`)."""
        if prepared.splits is None:
            given = prepared.item.influences if prepared.item is not None else None
            prior = prepared.item.implicits if prepared.item is not None else ()
            prior = (*prior, *(entry for donor in prepared.donors for entry in donor.implicits))  # an implicit copied from an input is not rolled afresh
            prepared.splits = tuple(
                self._split(
                    part.retained, prepared.origins, part.rerolled if isinstance(part, Outcomes | Fixed) else frozenset(), prepared.imprints, given, prior,
                    isinstance(part, Outcomes) and part.rolls_lucky,
                )
                for _, part in prepared.outcomes.components
            )
        return prepared.splits

    def _split(
        self,
        retained: Item,
        origins: Origins,
        rerolled: frozenset[str] = frozenset(),
        given: tuple[CompressedState, ...] = (),
        before: frozenset[Influence] | None = None,
        prior: tuple[ImplicitMod, ...] = (),
        lucky: bool = False,
    ) -> _Split:
        """Read a part's retained item back into state terms.

        `rerolled` are the ids of kept mods whose values the action rolls afresh (an Awakener's Orb keeps the tier of an
        influenced mod and rerolls its value; an Orb of Dominance its Elevated mod): under a goal with a roll limit a kept slot whose
        roll it tells apart spreads over the law of its mod (`_Split.rolls`, `_rerolled_law`, #993); one whose mod the slot does not say
        raises `OutOfScopeError`.

        A mod the item given to the action held is the fractured mod or slot it came from; a fractured
        mod whose unfractured form was a slot is that slot turned into a fractured mod (a Fracturing
        Orb); any other mod is new: its contribution is that of its table tier at low rolls, and it is a
        slot when it is crafted or when junk is kept. A new mod a roll limit tells apart (an essence's forced mod, a bench craft, a
        fixed result's new tier) rolls its values in its range like a drawn one, `lucky` with a Sanctified Fossil as the sampler rolls it:
        the split records its law (`_Split.rolls`) and `_rolled_splits` spreads it (#993). Raises `OutOfScopeError` for such a mod that
        lands fractured.

        `before` are the influences of the item the action was given. When the result has others and an action tells the influence mods
        apart (`Reads.influenced`), a kept slot is read again in the context of the result: whether a mod is an influence mod is
        decided by the influences of the item that holds it (ticket #155).

        `prior` are the implicits of the item the action was given. An implicit of the result that the item did not hold, or whose id is
        in `rerolled`, is rolled afresh by the action (an Ember's, a Blessed Orb's): when a requirement looks at its roll the split
        records its law (`_Split.rolled`) and `implicits` shows it at its lowest values (ticket #158).
        """
        influences = retained.influences
        flags = Flags(retained.rarity, retained.corrupted, influences)
        fractured: list[FracturedMod] = []
        kept: list[Slot] = []
        new: list[Slot] = []
        new_ids: list[str] = []
        contributions: list[tuple[Status, ...]] = []
        rolls: list[_NewRoll] = []
        steady: list[tuple[Status, ...]] = []  # the contributions of every mod that stays but the rolled new ones
        for entry in retained.mods:
            origin = origins.get((entry.mod_id, entry.fractured, entry.crafted))
            if origin is None and entry.fractured:
                origin = self._fractured_slot(origins.get((entry.mod_id, False, entry.crafted)), entry, influences)
            if isinstance(origin, FracturedMod):
                fractured.append(origin)
                contributions.append(origin.contribution)
            elif isinstance(origin, Slot):
                if before is not None and before != influences and self._kinds.influenced and not origin.crafted:
                    origin = self._reread(origin, entry, influences)
                cells = self._rerolled_law(origin, entry, influences) if entry.mod_id in rerolled and self._has_laws else None
                if cells is not None:  # the action keeps the mod and rolls its value afresh: the slot spreads over its law (#993)
                    rolls.append(_Roll(len(kept), True, origin.kind, origin.crafted, cells))
                else:
                    steady.append(origin.contribution)
                kept.append(origin)
                contributions.append(origin.contribution)
            else:
                mod = self.data.mods[entry.mod_id]
                contribution = self._drawn_contribution(mod, entry.crafted, influences)
                cells = self._law(mod, influences, lucky and not entry.crafted, entry.crafted) if self._has_laws else None
                if cells is not None and not is_rollable(cells):
                    cells = None
                if cells is not None and entry.fractured:
                    self._guard_roll(mod)  # a new mod that is fractured as it lands: its fractured id is not read at each roll
                contributions.append(contribution)
                new_ids.append(mod.id)
                at = -1
                if entry.fractured:
                    fractured.append(FracturedMod(self._canonical_of_mod(mod, influences), contribution))
                elif entry.crafted:
                    at = len(new)
                    new.append(Slot(Side(mod.generation_type), self._canonical_id(entry, influences), contribution, True))
                elif self._kinds.tracked:
                    at = len(new)
                    new.append(Slot(Side(mod.generation_type), self._context(influences).kinds.slot_kind(mod), contribution))
                if cells is not None:  # a forced, crafted or fixed-result mod rolls its values in its range like a drawn one (#993)
                    rolls.append(_Roll(at, False, mod.id, entry.crafted, cells))
                else:
                    steady.append(contribution)
        fractured.sort(key=lambda entry: (entry.mod_id, entry.contribution))
        status = best_of(len(self.goal.leaves), contributions)
        held = self._held_by(retained, influences, given)
        rolled = self._rolled_implicits(retained, prior, rerolled) if self._implicit_roll_leaves else ()
        unrolled = best_of(len(self.goal.leaves), (*(entry.contribution for entry in fractured), *steady)) if rolls else ()
        return _Split(
            flags, tuple(fractured), tuple(kept), tuple(new), status, tuple(new_ids), *held, rolled, retained.memory_strands, self._replaced_of(retained),
            tuple(rolls), unrolled,
        )

    def _rolled_implicits(self, retained: Item, prior: tuple[ImplicitMod, ...], rerolled: frozenset[str]) -> tuple[tuple[int, Cells], ...]:
        """The implicits of `retained` that the action rolled afresh and whose roll changes what they give the goal, with their laws.

        New to the item (an Ember's, a Conflict's), or named in `rerolled` (a Blessed Orb's, an Ember that draws the mod it replaces).
        A law of one outcome changes nothing, and is left out.
        """
        held = {entry.mod_id for entry in prior}
        found = []
        for entry in retained.implicits:
            mod = self.data.mods[entry.mod_id]
            index = None if is_corrupted_implicit(mod) else self._implicit_index(entry.mod_id)
            if index is None or (entry.mod_id in held and entry.mod_id not in rerolled):
                continue
            key = (entry.mod_id, entry.grade)
            cells = self._implicit_laws.get(key)
            if cells is None:
                cells = self._implicit_laws[key] = implicit_roll_law(self.goal.implicits, mod, entry.grade)
            if is_rollable(cells):
                found.append((index, cells))
        return tuple(found)

    def _rerolled_law(self, slot: Slot, entry: ExplicitMod, influences: frozenset[Influence]) -> Cells | None:
        """The law of a kept slot whose values the action rolls afresh (`rerolled`), None when its roll changes nothing the goal sees (#993).

        As under a Divine Orb (`_slot_law`): a slot of kind `"$<mod id>"` knows its mod and rolls by its law; a crafted slot or a mod unveiled
        from the pool whose law could tell the roll apart raises `OutOfScopeError` there. Any other slot does not say which mod of its family it
        stands for: when the mod the item shows for it is rollable, that raises `OutOfScopeError` too (the kept mod would keep the contribution
        of its old roll, and the model cannot tell which that was).
        """
        cells = self._slot_law(slot, influences, False)
        if cells is not None or slot.crafted or base_kind(slot.kind).startswith(MOD_PREFIX):
            return cells
        if is_rollable(self._law(self.data.mods[entry.mod_id], influences)):
            raise OutOfScopeError(
                f"the goal has a roll limit and the action keeps the mod {mod_words_of(self.data, entry.mod_id)} but rolls its value afresh: the kept mod would keep the contribution of its old roll, and the model cannot tell which that was",
                detail=(
                    f"the goal has a roll limit and the action keeps mod {entry.mod_id} but rolls its value afresh: "
                    "the kept slot does not say which mod of its family it stands for"
                ),
            )
        return None

    def _rolled_splits(self, split: _Split) -> tuple[tuple[_Split, Fraction], ...]:
        """The split as the concrete rolls of its rolled mods make it, each with its chance; the split itself, with chance 1, without one (#993).

        The rolls are independent of each other and of the draws (claim `affix_pool.values_uniform_integers`): each mod of `rolls` takes every
        outcome of its law, its slot (if any) the contribution of that outcome (a crafted slot its canonical id at it, as `compress` reads a crafted
        mod), and the status is what the mods that stay give at that roll.
        """
        if not split.rolls:
            return ((split, ONE),)
        influences = split.flags.influences
        spread: list[tuple[tuple[Slot, ...], tuple[Slot, ...], tuple[Status, ...], Fraction]] = [(split.kept, split.new, split.unrolled, ONE)]
        for roll in split.rolls:
            following = []
            for kept, new, status, before in spread:
                for ints, each in roll.cells:
                    contribution = tuple(Status(value) for value in ints)
                    kept_now, new_now = kept, new
                    if roll.at >= 0:
                        slots = list(kept if roll.kept else new)
                        slot = slots[roll.at]
                        kind = slot.kind
                        if slot.crafted and not roll.kept:
                            kind = self._canonical_for(self.data.mods[roll.mod_id], contribution, True, influences)
                        slots[roll.at] = Slot(slot.side, kind, contribution, slot.crafted)
                        kept_now, new_now = (tuple(slots), new) if roll.kept else (kept, tuple(slots))
                    following.append((kept_now, new_now, tuple(map(max, status, contribution)), before * each))
            spread = following
        merged: dict[tuple, Fraction] = defaultdict(Fraction)
        for kept, new, status, chance in spread:
            merged[(kept, new, status)] += chance
        return tuple(
            (replace(split, kept=kept, new=new, status=status, rolls=(), unrolled=()), chance) for (kept, new, status), chance in merged.items()
        )

    def _reread(self, slot: Slot, entry: ExplicitMod, influences: frozenset[Influence]) -> Slot:
        """A kept slot of an ordinary mod as the context of `influences` names it (an action gave the item another influence); the slot itself when its kind is the same."""
        kind = self._context(influences).kinds.of(self.data.mods[entry.mod_id])
        return slot if kind == slot.kind else Slot(slot.side, kind, slot.contribution)

    def _fractured_slot(self, slot, entry: ExplicitMod, influences: frozenset[Influence]) -> FracturedMod | None:
        """The fractured mod that the slot `slot` becomes when the action fractures its mod `entry`; None when it is no slot.

        The identity is the one `compress` gives the concrete fractured mod: a crafted mod keeps its canonical
        id (the slot's kind), a family told apart only by its family type keeps that kind (when an enabled
        action may fracture the mods the item holds) where it is a type of the slot's side, any other family the canonical id at the
        slot's contribution (#1723).
        """
        if not isinstance(slot, Slot):
            return None
        if slot.crafted or (self._kinds.fractures and self._context(influences).kinds.is_type_of_side(slot.kind, slot.side)):
            return FracturedMod(slot.kind, slot.contribution)
        own = self.data.mods[entry.mod_id]
        return FracturedMod(self._canonical_for(own, slot.contribution, False, influences), slot.contribution)

    def fractured_successor(self, state: CompressedState, picked: Sequence[Slot]) -> CompressedState | None:
        """The state of the item of `state` with the mods of the slots `picked` fractured and nothing else changed (one result of an action that
        declares `Action.fracture_picks`, #2343), made without the item: the slots less those picked, the fractured mods with each picked
        slot's as `_fractured_slot` makes it, and no imprint (the kernel forgets them on a fractured item). None where a picked slot's fractured
        mod reads which mod it stands for (an ordinary family told apart by name: its canonical id at the slot's contribution): the caller then
        makes the kernel. The bound's build checks it against the kernel of the first member of a key it makes (`_pattern._Fractures.learn`)."""
        influences = state.flags.influences
        added = []
        for slot in picked:
            if not (slot.crafted or (self._kinds.fractures and self._context(influences).kinds.is_type_of_side(slot.kind, slot.side))):
                return None
            added.append(FracturedMod(slot.kind, slot.contribution))
        slots = list(state.slots)
        for slot in picked:
            slots.remove(slot)
        fractured = tuple(sorted((*state.fractured, *added), key=lambda entry: (entry.mod_id, entry.contribution)))
        return replace(state, fractured=fractured, slots=tuple(slots), imprints=())

    def _add_fixed(self, result: dict[CompressedState, Fraction], share: Fraction, split: _Split) -> None:
        """Add the state of a fixed result; the states of it when it rolls an implicit afresh that a requirement looks at, each with the chance of its roll."""
        slots = tuple(sorted((*split.kept, *split.new), key=lambda slot: slot.key))
        spread: list[tuple[tuple[ImplicitSide, ...], Fraction]] = [(split.implicits, ONE)]
        for index, cells in split.rolled:  # the implicits are rolled independently of each other
            spread = [
                (
                    (*implicits[:index], replace(implicits[index], contribution=tuple(Status(value) for value in ints)), *implicits[index + 1 :]),
                    before * each,
                )
                for implicits, before in spread
                for ints, each in cells
            ]
        allowance = budget.allowed()  # asked, never counted: a fixed result's states are not counted in states (#1105), but a net on the clock asks here too (#1238)
        for implicits, chance in spread:
            if allowance is not None:
                allowance.tick()
            result[CompressedState(split.flags, split.fractured, split.status, slots, implicits, split.quality, split.offer, split.imprints, split.strands, split.replaced)] += share * chance

    def _add_drawn(
        self, result: dict[CompressedState, Fraction], share: Fraction, part: Outcomes, signature, split: _Split
    ) -> None:
        """Add the states of one pool: what stays, the forced mod and the new draws (slots when junk is kept).

        What the draws add does not depend on the state, only on the signature, so `_expanded_distribution`
        has it ready (the status and the sorted slots of each outcome); per state this merges it with
        the mods that stay.
        """
        stays = sorted((*split.kept, *split.new), key=_SLOT_KEY)
        stays_tuple = tuple(stays)
        flags, fractured, stay_status = split.flags, split.fractured, split.status
        held = (split.implicits, split.quality, split.offer, split.imprints, split.strands, split.replaced)
        whole = share == 1
        allowance = budget.allowed()  # a search counted in states counts each state added (#1105)
        for best, drawn, chance in self._expanded_distribution(signature, part):
            if allowance is not None:
                allowance.add()
            if not drawn:
                slots = stays_tuple
            elif not stays:
                slots = drawn
            else:
                slots = tuple(sorted(stays + list(drawn), key=_SLOT_KEY))
            state = CompressedState(flags, fractured, tuple(map(max, stay_status, best)), slots, *held)
            weight = chance if whole else share * chance
            before = result.get(state)
            result[state] = weight if before is None else before + weight

    def _add_fractured(
        self,
        result: dict[CompressedState, Fraction],
        share: Fraction,
        part: Outcomes,
        signature,
        split: _Split,
    ) -> None:
        """Add the states of one pool of a result that fractures one finished mod (a Fractured Fossil's).

        One finished mod is fractured, uniformly. The distribution of the pair (the fractured mod, the
        rest) is cached by pool signature at the level of family types (see `_fracture_entries`); here
        each type is spread over the families of this pool that have it, the fractured mod being any of
        them with the same chance.
        """
        influences = split.flags.influences
        self._refuse_rollable_fracture(part, signature)
        allowance = budget.allowed()  # a search counted in states counts each state added (#1105)
        families: dict[FamilyType, list] = defaultdict(list)
        for family in part.pool:
            families[self._family_type(family, None, influences)].append(family)
        for (kind, family_type, label, best, rest), chance in self._fracture_entries(part, signature):
            if kind == "none":
                options = [(None, chance)]
            elif kind == "forced":
                options = [(self.data.mods[part.forced], chance)]
            else:
                members = families[family_type]
                options = [(self._mod_with_label(family, label, influences), chance / len(members)) for family in members]
            status = tuple(max(a, b) for a, b in zip(split.status, best))
            slots = [*split.kept] if kind == "forced" else [*split.kept, *split.new]
            if rest is not None:
                slots += [
                    Slot(Side(side), slot_kind, tuple(Status(value) for value in ints))
                    for (ints, side, slot_kind), count in rest
                    for _ in range(count)
                ]
            slots.sort(key=lambda slot: slot.key)
            for mod, each in options:
                if allowance is not None:
                    allowance.add()
                fractured, imprints = split.fractured, split.imprints
                if mod is not None:
                    imprints = ()  # the result fractures a mod, and no imprint can be used on a fractured item (ADR-0034)
                    entry = FracturedMod(
                        self._canonical_of_mod(mod, influences), self._drawn_contribution(mod, False, influences)
                    )
                    fractured = tuple(sorted((*fractured, entry), key=lambda e: (e.mod_id, e.contribution)))
                result[CompressedState(split.flags, fractured, status, tuple(slots), split.implicits, split.quality, split.offer, imprints, split.strands, split.replaced)] += share * each

    def _mod_with_label(self, family, label: Label, influences: frozenset[Influence]) -> Mod:
        """A mod of `family` with the label `label`: the mods of one family that share a label share a canonical id."""
        for entry in family.mods:
            if self._label(entry.mod, influences) == label:
                return entry.mod
        raise ValueError(f"the family {family.family} has no mod labelled {label!r}")

    def _canonical_of_mod(self, mod: Mod, influences: frozenset[Influence]) -> str:
        """The id of `mod` as a fractured mod, at low rolls (see `_fractured_id`)."""
        return self._fractured_id(ExplicitMod(mod.id, _low_values(mod), fractured=True), influences)

    def _forced_label(self, part: Outcomes) -> Label | None:
        if part.forced is None:
            return None
        mod = self.data.mods[part.forced]
        self._guard_roll(mod)  # a draw that fractures reads its forced mod at its low values (`_add_fractured`): a roll limit on it has no law there
        return self._label(mod, part.retained.influences)

    def _fracture_entries(self, part: Outcomes, signature: Hashable) -> tuple[tuple[Hashable, Fraction], ...]:
        """How a Fractured Fossil splits the finished item of one pool, cached by pool signature.

        Each entry is `((kind, family type, label, best, rest), probability)` where `kind` says what was
        fractured: "none" (the item has no mod), "forced" (the forced mod) or "pool" (a drawn mod of the
        given family type and label); `best` is what the finished mods give each leaf (the fractured one
        included) and `rest`, with junk kept, the other drawn mods as `(label, count)` pairs (None
        otherwise). The probability of a "pool" entry is that of all the families of the type together:
        families of one type are interchangeable in the draw, so each is the fractured one with an equal
        share (`_add_fractured` divides). It takes one walk of the exact engine, with each mod's family type
        marked in the label, read once per type with that type alone marked (#934).
        """
        key = (signature, self._forced_label(part))
        found = self._fractures.get(key)
        if found is not None:
            self._hits += 1
            return found
        influences = part.retained.influences
        if partners(part.pool):
            raise OutOfScopeError(
                "a fracture on an item whose pool has a family with mods on both sides is not modelled yet",
                detail="a fracture on an item whose pool has a family with mods on both sides is not modelled",
            )
        label_of = self._labeller(influences)
        owner: dict[str, FamilyType] = {}
        for family in part.pool:
            family_type = self._family_type(family, None, influences)
            for entry in family.mods:
                owner[entry.mod.id] = family_type
        types = list(dict.fromkeys(owner.values())) or [None]
        numbers = {family_type: number for number, family_type in enumerate(types)}

        def marked(number: int) -> Callable[[Mod], Label]:
            def label(mod: Mod) -> Label:
                return (label_of(mod), "forced" if mod.id == part.forced else "type" if owner.get(mod.id) == types[number] else "")

            return label

        def every_mark(mod: Mod) -> Label:
            return (label_of(mod), "forced" if mod.id == part.forced else numbers.get(owner.get(mod.id), ""))

        # one walk of the engine for every type (#934): each mod marked with the number of its family type, and each type read as a view of
        # that walk with that type alone marked, which is the distribution one run with that type marked gives, in its order (see
        # `exact_distributions`). The entries are then made run after run as before, so they are the same numbers in the same order. A run
        # after the first takes only an outcome where a mod of its type was drawn (no other fractures a mod of it), so its view holds those alone.
        views = [marked(number) for number in range(len(types))]
        needed = [None] + [(lambda value, number=number: value[1] == number) for number in range(1, len(types))]
        merged: dict[Hashable, Fraction] = defaultdict(Fraction)
        allowance = budget.allowed()
        tick = None if allowance is None else allowance.tick
        for number, shown in enumerate(part.distributions(every_mark, list(zip(views, needed)))):
            forced = None if part.forced is None else views[number](self.data.mods[part.forced])
            mixed: dict[Hashable, Fraction] = defaultdict(Fraction)
            add_fractured(mixed, shown, forced, ONE, True)
            for outcome, chance in mixed.items():
                if tick is not None:
                    tick()  # `merged` grows with the outcomes: the run's net is asked as it does (#2220)
                split = self._split_fractured(outcome, first=number == 0)
                if split is not None:
                    kind, fractured_label, best, rest = split
                    merged[(kind, types[number] if kind == "pool" else None, fractured_label, best, rest)] += chance
        entries = tuple(merged.items())
        self._fractures[key] = entries
        self._kernels += 1
        return entries

    def _split_fractured(self, outcome, *, first: bool):
        """One outcome of the marked run as `(kind, label of the fractured mod, best, rest)`, or None to skip it.

        The run that marks a type reports only the mods of that type as fractured ("pool"); the item
        without a mod and the forced mod are the same in every run, so only the `first` takes them.
        """
        counts: Counter = Counter()
        chosen = None
        for found, count in outcome:
            if isinstance(found, Fractured):
                chosen = found.label
            else:
                counts[found[0]] += count
        if chosen is None:
            kind = "none"
        elif chosen[1] == "forced":
            kind = "forced"
        elif chosen[1] == "type":
            kind = "pool"
        else:
            return None
        if kind != "pool" and not first:
            return None
        ints = (lambda label: label[0]) if self._kinds.tracked else (lambda label: label)
        best = best_of(len(self.goal.leaves), (ints(label) for label in counts))
        fractured_label = None if chosen is None else chosen[0]
        rest = None
        if self._kinds.tracked:
            if kind == "pool":
                counts[fractured_label] -= 1
            rest = frozenset((label, count) for label, count in counts.items() if count > 0)
        return kind, fractured_label, best, rest

    def _family_type(
        self,
        family,
        tag: str | None,
        influences: frozenset[Influence],
        blocked: frozenset[str] = frozenset(),
        lucky: bool = False,
    ) -> FamilyType:
        """The side and the sorted (label, weight, whether the guaranteed draw may pick it) of the mods of a family.

        A guaranteed draw (`tag`) picks only a mod with the tag and none of the `blocked` tags
        (an Attack or Caster metamod the item keeps).
        """
        return (
            family.side,
            tuple(
                sorted(
                    (
                        self._label(entry.mod, influences, lucky),
                        entry.weight,
                        tag is not None and tag in entry.mod.implicit_tags and allowed_by_tags(entry.mod, blocked),
                    )
                    for entry in family.mods
                )
            ),
        )

    def _pool_types(self, pool: Iterable, tag: str | None, influences: frozenset[Influence], blocked: frozenset[str], lucky: bool) -> tuple[int, ...]:
        """The family types of the families of `pool` as sorted numbers: the one loop of a pool's signature over its families (tickets #881, #827).

        A family type gets a number the first time it is met (`_type_numbers`: equal types, one number, so two pools have the same numbers
        exactly when they have the same types), and a family is read into its type once (`_types_of`, by the family object: the families of a
        pool are those of its table, the same objects for every item, `actions.pool._Table`). So a pool costs one lookup for each family, and no
        weight is compared. Nothing but `_family_type` reads a mod here: a compiled loop over the numbers can take this function's place.
        """
        seen = self._types_of
        numbered = self._type_numbers
        numbers = []
        for family in pool:
            key = (id(family), tag, influences, blocked, lucky)
            found = seen.get(key)
            if found is not None and found[0] is family:
                numbers.append(found[1])
                continue
            kind = self._family_type(family, tag, influences, blocked, lucky)
            number = numbered.setdefault(kind, len(numbered))
            if is_table_family(family):  # a family made for one call (a pool under fossil weights, a marked pool) is not met again
                if len(seen) >= TYPES_KEPT:
                    seen.clear()
                seen[key] = (family, number)  # the family is held, so its `id` stays its own
            numbers.append(number)
        numbers.sort()
        return tuple(numbers)

    def _signatures_of(self, prepared: _Prepared) -> tuple[Hashable, ...]:
        """The signature of every part of the outcomes (one, unless the action is a mixture)."""
        if prepared.signatures is None:
            prepared.signatures = tuple(
                ("fixed",)
                if isinstance(part, Fixed)
                else ("rerolled", part.lucky)
                if isinstance(part, Rerolled)
                else self._pool_signature(part)
                for _, part in prepared.outcomes.components
            )
        return prepared.signatures

    def _pool_signature(self, part: Outcomes) -> Hashable:
        free = part.free
        influences = part.retained.influences
        signature = _Signature(
            (
                part.tag,
                part.guaranteed_blocked,
                len(part.retained.mods),
                free[Side.PREFIX],
                free[Side.SUFFIX],
                tuple(sorted(part.totals.items())),
                self._pool_types(part.pool, part.tag, influences, part.guaranteed_blocked, part.rolls_lucky),
                tuple(  # the families with mods on both sides: which one-sided types are two sides of one family
                    sorted(
                        self._pool_types(sides, part.tag, influences, part.guaranteed_blocked, False)
                        for sides in partners(part.pool).values()
                    )
                ),
            )
        )
        return self._signatures.setdefault(signature, signature)

    def _expanded_distribution(self, signature: Hashable, part: Outcomes) -> Expanded:
        """`_distribution` read into state terms, cached by signature: `(best, slots, chance)` for each outcome.

        `best` is what the new mods give each leaf (the per-leaf maximum, as `Status`), `slots` the slots
        they add, sorted by `Slot.key` (none when the junk is not kept), `chance` its probability.
        """
        cached = self._expanded.get(signature)
        if cached is not None:
            self._hits += 1
            return cached
        width = len(self.goal.leaves)
        tracked = self._kinds.tracked
        entries = []
        allowance = budget.allowed()  # the build asks the run's net as it grows, one question per `budget.ASK_EVERY` entries at most (#2220); nothing under a count
        tick = None if allowance is None else allowance.tick
        for drawn, chance in self._distribution(signature, part).items():
            if tick is not None:
                tick()
            if tracked:
                best = best_of(width, (ints for (ints, _, _), _ in drawn))
                slots = sorted(
                    (self._drawn_slot(ints, side, kind) for (ints, side, kind), count in drawn for _ in range(count)),
                    key=_SLOT_KEY,
                )
            else:
                best, slots = tuple(Status(value) for value in drawn), []
            entries.append((self._drawn_best.setdefault(best, best), tuple(slots), chance))
        cached = self._expanded[signature] = tuple(entries)
        return cached

    def _drawn_slot(self, ints: tuple[int, ...], side: str, kind: str) -> Slot:
        """The slot of a new mod with the label `(ints, side, kind)`, one object for all the states."""
        key = (ints, side, kind)
        slot = self._drawn_slots.get(key)
        if slot is None:
            slot = self._drawn_slots[key] = Slot(Side(side), kind, tuple(Status(value) for value in ints))
        return slot

    def _distribution(self, signature: Hashable, part: Outcomes) -> dict[Hashable, Fraction]:
        """The probability of what the new mods give, cached by signature.

        The key is the best label per leaf among the new mods; with junk slots kept it is the whole
        outcome, the set of `(label, how many new mods got it)`.
        """
        cached = self._cache.get(signature)
        if cached is not None:
            self._hits += 1
            return cached
        width = len(self.goal.leaves)
        tracked = self._kinds.tracked
        # a search counted in states counts each outcome of concrete rolls (#1105; the draws count in `exact_distributions`): here when the
        # outcome is its own, in `_concrete` as its list is built when roll laws spread it (#1137)
        allowance = budget.allowed()
        laws = self._has_laws
        merged: dict[Hashable, Fraction] = defaultdict(Fraction)
        for outcome, chance in part.distribution(self._labeller(part.retained.influences, part.rolls_lucky)).items():
            for concrete, each in self._concrete(outcome, allowance) if laws else ((outcome, ONE),):
                if allowance is not None and not laws:
                    allowance.add("outcome")
                weight = chance if each == 1 else chance * each
                if tracked:
                    merged[concrete] += weight
                else:
                    merged[tuple(best_of(width, (label for label, _ in concrete)))] += weight
        cached = dict(merged)
        self._cache[signature] = cached
        self._kernels += 1
        return cached

    def _walk_shared(self, part: Outcomes) -> bool:
        """Whether the plan being made holds the walk `_distribution` would ask for `part` (`actions.draw.DrawStore`, #1194); False for a
        part that does not say."""
        shared = getattr(part, "shared", None)
        return shared is not None and shared(self._labeller(part.retained.influences, part.rolls_lucky))

    def _concrete(self, outcome, allowance: "budget.Allowance | None" = None) -> tuple[tuple[Hashable, Fraction], ...]:
        """One outcome of the engine, whose labels may be roll laws, as the outcomes of concrete rolls with their chances.

        n mods that share a law (and, with junk kept, a side and a kind) spread over the outcomes of the law with
        the multinomial chance; the counts are merged onto the labels of the concrete rolls. An outcome with no
        law is itself, with chance 1.

        With an `allowance` (a search counted in states, #1105) each entry is counted as it is built (#1137): an outcome of the last law (or
        the outcome itself) on the "outcome" count, an entry spread over the laws before it on the "roll" count.
        """
        tracked = self._kinds.tracked
        plain: dict[Hashable, int] = {}
        laws = []
        for label, count in outcome:
            core = label[0] if tracked else label
            if isinstance(core, RollLaw):
                laws.append((core, label[1:] if tracked else (), count))
            else:
                plain[label] = count
        if not laws:
            if allowance is not None:
                allowance.add("outcome")
            return ((outcome, ONE),)
        states: list[tuple[dict[Hashable, int], Fraction]] = [(plain, ONE)]
        last = len(laws) - 1
        for at, (law, rest, count) in enumerate(laws):
            key = (law, count)
            spreads = self._spread.get(key)
            if spreads is None:
                spreads = self._spread[key] = multinomial(law.cells, count)
            stage = "outcome" if at == last else "roll"
            following = []
            for counts, chance in states:
                for spread, each in spreads:
                    if allowance is not None:
                        allowance.add(stage)
                    merged = dict(counts)
                    for ints, taken in spread:
                        label = (ints, *rest) if tracked else ints
                        merged[label] = merged.get(label, 0) + taken
                    following.append((merged, chance * each))
            states = following
        return tuple((frozenset(counts.items()), chance) for counts, chance in states)

    def _refuse_rollable_fracture(self, part: Outcomes, signature: Hashable) -> None:
        """Raise `OutOfScopeError` when the pool of a draw that fractures one of its mods holds a rollable mod.

        The fractured mod is found by marking its family type in the label, and the fracture entries are not
        spread over the rolls of a law: that is not built, so such a pool is refused (a Fractured Fossil whose
        pool holds a mod a roll limit tells apart).
        """
        if not self._has_laws or signature in self._unrolled:
            return
        influences = part.retained.influences
        for family in part.pool:
            for entry in family.mods:
                if is_rollable(self._law(entry.mod, influences)):
                    raise OutOfScopeError(
                        f"a roll limit on a mod of the pool of a draw that fractures one of its mods is not modelled yet ({mod_words(entry.mod)})",
                        detail=f"a roll limit on a mod of the pool of a draw that fractures one of its mods is not modelled yet (mod {entry.mod.id})",
                    )
        self._unrolled.add(signature)

    # --- a Divine Orb: the same mods, some values rolled afresh -----------------------------------------

    def _rerolled_slots(self, part: Rerolled, origins: Origins) -> tuple[list[Slot], list[Slot]]:
        """The slots of the item given to the action that stay as they are, and those whose values it rerolls."""
        if any(fractured for _, fractured, _ in part.changed):
            raise ValueError("a rerolled result does not change a fractured mod")
        unchanged: list[Slot] = []
        rerolled: list[Slot] = []
        for entry in part.given.mods:
            key = (entry.mod_id, entry.fractured, entry.crafted)
            origin = origins[key]
            if isinstance(origin, Slot):
                (rerolled if key in part.changed else unchanged).append(origin)
        return unchanged, rerolled

    def _slot_law(self, slot: Slot, influences: frozenset[Influence], lucky: bool) -> Cells | None:
        """The roll law of the mod a slot stands for when a reroll of values changes it; None for a slot a reroll cannot change.

        Only a slot of kind `"$<mod id>"` (a mod of a family whose roll the goal looks at) can change. A crafted
        slot knows only the canonical id of its mod: it is refused (`OutOfScopeError`) when any mod it may stand for
        is rollable, because the range of the real mod is not known.
        """
        if not self._has_laws:
            return None
        if slot.crafted:
            own = self.data.mods[slot.kind]
            group = self._canonical_groups()[self._group_key(own)]
            if any(mod.id in self._roll_ids and is_rollable(self._law(mod, influences, lucky, True)) for mod in group):
                raise OutOfScopeError(
                    f"a Divine Orb rerolls a crafted mod ({mod_words(own)}) that a roll limit looks at: the range of the real mod is not known, so its new roll cannot be modelled",
                    detail=(
                        f"a Divine Orb rerolls a crafted mod ({own.id}) that a roll limit looks at: the range of the real mod "
                        "is not known from its canonical id, so its new roll cannot be modelled"
                    ),
                )
            return None
        base = base_kind(slot.kind)
        if base.startswith(UNVEILED_PREFIX):  # a mod unveiled from the pool: the slot knows its family, not which of the family's mods it is
            key = base[len(UNVEILED_PREFIX) :]
            family = () if key.startswith("#") else tuple(key.split("|"))  # a mod without a family is a kind "^#<id>": the group of the family-less ones
            group = self._canonical_groups().get((family, slot.side.value, UNVEILED_DOMAIN, False), ())
            if any(mod.id in self._roll_ids and is_rollable(self._law(mod, influences, lucky)) for mod in group):
                raise OutOfScopeError(
                    "a Divine Orb rerolls a mod unveiled from the pool that a roll limit looks at: the item does not say which mod of the family it is, so its new roll cannot be modelled",
                    detail=(
                        f"a Divine Orb rerolls a mod unveiled from the pool ({base}) that a roll limit looks at: "
                        "the slot does not say which mod of the family it is, so its new roll cannot be modelled"
                    ),
                )
            return None
        if not base.startswith(MOD_PREFIX):
            return None
        cells = self._law(self.data.mods[base[len(MOD_PREFIX) :]], influences, lucky)
        return cells if is_rollable(cells) else None

    def _add_rerolled(
        self, result: dict[CompressedState, Fraction], share: Fraction, part: Rerolled, origins: Origins, split: _Split
    ) -> None:
        """Add the states of a result that rolls the values of some mods afresh.

        The fractured mods and the slots that are not changed stay as they are. Each changed slot of a rollable
        mod gets a new contribution drawn from the law of its mod, independently of the others, and the status
        of every leaf is the best over all the mods again. Equal states add up.
        """
        if not self._kinds.tracked:
            raise ValueError("a rerolled result needs the mods of the item as slots: the action must read the junk")
        influences = split.flags.influences
        unchanged, rerolled = self._rerolled_slots(part, origins)
        fixed = list(unchanged)
        laws: list[tuple[Slot, Cells]] = []
        for slot in rerolled:
            cells = self._slot_law(slot, influences, part.lucky)
            if cells is None:
                fixed.append(slot)
            else:
                laws.append((slot, cells))
        outcomes: list[tuple[tuple[Slot, ...], Fraction]] = [((), ONE)]
        for slot, cells in laws:
            outcomes = [
                (chosen + (Slot(slot.side, slot.kind, tuple(Status(value) for value in ints)),), before * each)
                for chosen, before in outcomes
                for ints, each in cells
            ]
        width = len(self.goal.leaves)
        held = [entry.contribution for entry in split.fractured]
        for chosen, chance in outcomes:
            slots = sorted((*fixed, *chosen), key=_SLOT_KEY)
            status = best_of(width, (*held, *(slot.contribution for slot in slots)))
            result[CompressedState(split.flags, split.fractured, status, tuple(slots), split.implicits, split.quality, split.offer, split.imprints, split.strands, split.replaced)] += share * chance
