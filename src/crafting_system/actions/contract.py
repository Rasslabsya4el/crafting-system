"""The one contract every crafting action meets, so a new method is one file and needs no edit elsewhere (ticket #108).

An action is a frozen dataclass that subclasses `Action` and answers five questions (and a sixth, `claims`, that
the base class answers for it unless its file holds several actions):

* `label(data)`: its stable name, the one a route's `do:` and the CLI print ("Chaos Orb", "Harvest
  Reforge Lightning", an essence's own name). Two actions of a catalog can share a label only when
  their `variant` differs (two bench crafts that read alike, told apart by their mod id).
* `outcomes(data, item)`: the exact result on a concrete item (see `ActionOutcomes`), or an
  a refusal when the game refuses (`NotApplicableError`) or no admitted rule covers the item
  (`OutOfScopeError`).
* `resources(data)`: what one use consumes, by price-file name; read from claims of the registry.
* `reads(data)`: what of the item besides its fractured mods the result depends on (`Reads`).
* `adds(data, item)`: what the action puts on the item (`Adds`), so a planner can ask whether it can
  matter for a target without running it.
* `claims(data)`: the ids of the registry claims its result or price depends on, so an answer can name the
  ones marked `approximate` (ADR-0028). The default is every `Rule` held as a module-level constant of the
  module the class is defined in (the `X = get_rule("a.b")` every action file starts with), which is exact
  for a file of one action; an action whose file holds several that read different claims overrides it.

An optional seventh, `twin_key(data, item)`, lets a set of fossils name its twins without a pool (#118).

Two more optional questions carry the two-item actions of batch B3 (ADR-0022, the amendment of ADR-0024, ticket #210),
each with an empty default, so an action that has neither is untouched: `inputs(data, item)` (the `Need`s of the
action: the other items it consumes, each given by the item it starts as and the item it must become) and
`rule_axes(data)` (the `Axis`es of the rules the sources leave open that the action reads, each with its readings).
`outcomes` of an action with axes takes a `Reading` (one value of each axis); `outcomes_under(data, item, reading)` is
the call that works for every action.

`abstraction` builds its states from `reads` and its kernels from `outcomes` alone; `cli` builds its
offers from the catalog (`catalog.py`), `resources` and `adds`; `simulator` calls `outcomes(...).sample`.
None of them imports a concrete action. The defaults of the base class are the safe ones: an action
that declares nothing reads every mod of the item and adds mods it does not name, which is exact but
makes the state space large and no filter can drop it.

**One contract (ticket #108).** Every action subclasses `Action` (`contract.py`) and answers five
questions: `label(data)` (the stable name routes and the CLI use), `outcomes(data, item)` (the exact
result), `resources(data)` (what one use consumes, by price-file name, read from claims), `reads(data)`
(what of the item besides its fractured mods the result depends on: `Reads`) and `adds(data, item)`
(what it puts on the item: `Adds`). The catalog (`catalog.py`) lists the actions of every registered
kind for an item; a module registers its kinds with the `kind` decorator, so a new method is one file
and nothing outside `actions` imports a concrete action: `abstraction`, `cli` and `simulator` use the
contract and the catalog only. See ADR-0024 (extending to new methods and patches).

Two-item actions and rule axes (ticket #210, B3): two more questions, empty by default. `inputs(data, item)` is a tuple of
`Need(start, want)`, the other items one use consumes (ADR-0022); `rule_axes(data)` is a tuple of `Axis(name, readings, plan)`,
the rules the action reads that the sources leave open (ADR-0033). An action with axes takes a `Reading` in `outcomes(data,
item, reading=None)`; `outcomes_under(data, item, reading)` is the call that works for every action, and `model_readings(data,
actions)` lists the readings of a model, the plan's first. `Reads.input_mods` says that the result depends on the mods of the
inputs. A new kind with inputs is correct by default and needs no edit outside `actions`.

Memory Strands (ticket #276, ADR-0041): one more question, `strand_use(data)`, answers a `StrandUse` (`strand_use.py`): whether the
action's random draws cut tiers (`cuts`), the law of the strands it spends (`spend`) and the claims behind both. An action that
answers None, the default, has declared nothing and is refused on an item with one strand or more; at 0 strands nothing changes.
The refusal and the spend are made by `Action.__init_subclass__` around the `outcomes` of every subclass, and `cut_of(data, item)` is
the `cut` an action that draws gives its pool. `strand_claims` lists the claims behind the declaration apart from `claims`.

Sockets (ticket #228, ADR-0046): `Reads` and `Adds` say which part of the sockets an action depends on and which it sets, as three flags each:
`socket_count`, `socket_links` and `socket_colours`. An action that does not declare `adds.socket_*` leaves that part of the sockets as it was
(the contract suite checks it on every fixture item that has sockets), and a socket action (`Adds.socket_action`: it adds no mod) changes no
mod. Like the enchantment, the sockets are a finish step (ADR-0045) and **not** part of `item_state`: the compressed state of the mods does not
hold them, so declaring them changes no state count and no offer.

Foresight (ticket #294, B8, ADR-0055, ADR-0056, the amendment of ADR-0024): three optional declarations, each with a safe default, say how an
action meets Hinekora's Lock. `previewable(data)` answers a `Previewable` (`no`, the default: the action is applied blind under a Lock;
`named`: a source names its preview; `by_item_text`: only the Lock's own text covers it, so its claim is `approximate`), `currency_item(data)`
the price-file name of the currency item it is (all items of one type show one preview, so a state has one option per currency item; None by
default) and `burn(data)` whether it is a currency that changes no mod and may give a Lock up (False by default). `preview_claims(data)` lists
the claims behind a preview, apart from `claims` (as `strand_claims` is), so an answer with no Lock step never lists them. The Lock itself is
`HinekoraLock` (`hinekora_lock.py`); the offer of the options is the planner's (B8-4).

Burns (ticket #295, B8-3, ADR-0056): `burn_refusal(data, item, keeps)` answers why an action that declares `burn` is no burn of an item at a state that
keeps `keeps` (`BurnKeeps`: the quality, the implicits, the enchantment), `burn_outcomes` its result as a burn and `burn_claims` the claims behind the use
as a burn. `burn.py` turns the legal ones into `Burn` actions, which are not in the catalog, so a burn is never a plain offer.
"""

import functools
import itertools
import random
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from functools import cache
from typing import TYPE_CHECKING, ClassVar, Protocol, runtime_checkable

from crafting_system.data import GameData, Mod
from crafting_system.items import Item, Rarity, Side
from crafting_system.rules import Rule

from .cut import Cut
from .draw import Outcome
from .errors import NotApplicableError, OutOfScopeError
from .strand_use import Spent, StrandUse

__all__ = [
    "Action",
    "ActionOutcomes",
    "AddedDraw",
    "Adds",
    "Axis",
    "BurnKeeps",
    "Fixed",
    "ImprintMove",
    "Need",
    "Previewable",
    "ReachDeclared",
    "Reading",
    "Reads",
    "Rerolled",
    "SocketRule",
    "StandIn",
    "model_readings",
]

if TYPE_CHECKING:
    from .outcomes import Outcomes
    from .pool import PoolFamily


@dataclass(frozen=True)
class StandIn:
    """Goods no price list holds, paid as a resource at a fixed price (`Action.stand_ins`, #1518, #1597): a beast recipe's rare beasts of
    any kind, paid as Chaos Orbs. `goods` names one unit ("rare beast of any kind"), `count` the units one use takes, `each` the Chaos one
    unit is paid at, `why` what the price rests on, in a player's words. No market was read for them, so no supply is known."""

    goods: str
    count: int
    each: float
    why: str


SocketShape = Callable[[int, tuple[int, ...]], "tuple[tuple[int, tuple[int, ...], Fraction], ...] | None"]
SocketRoll = Callable[[int], "Mapping[tuple, Fraction] | None"]


@dataclass(frozen=True)
class SocketRule:
    """How a socket action changes the sockets of an item of one base, item level and plain quality (`Action.socket_rule`; ADR-0045, ticket #231).

    The socket finish (`abstraction`) is solved from these rules alone, so the mechanics of each socket action stay with the action. An action that
    changes the count or the links gives `shape`; one that changes the colours gives `roll`.

    * `shape(count, links)`: on an item of `count` sockets in the link groups `links` (sizes in socket order), each result as `(new count, new link
      groups, chance)`, the chances summing to 1. The colours of a result are the item's: carried over, cut from the end, or grown with white
      sockets to the new count (ADR-0046), so they are not given. None where the game refuses the action on such an item.
    * `roll(count)`: the chance of each list of colours (`SocketColour`s in socket order) of `count` sockets that one use rolls, before any exclusion;
      the links stay. None where the game refuses it on that many sockets. With `excludes_current` the result is that roll conditioned on differing
      from the item's colours (a Chromatic Orb never returns them, ADR-0047); without it the roll is the result (a bench colour craft).
    """

    shape: SocketShape | None = None
    roll: SocketRoll | None = None
    excludes_current: bool = False


@dataclass(frozen=True)
class Reads:
    """What of the item an action reads besides its fractured mods (those every action sees).

    * `junk`: the result depends on, or keeps, the ordinary mods that are not fractured and not crafted
      (how many there are per side, and which families, if `families` says so). False means the action
      erases them all and redraws: the result holds none of them and does not look at them, so a state
      need not store them. An action that does not read the junk MUST erase it. The one exception is an
      item with a lock (Prefixes or Suffixes Cannot Be Changed, `metamods.is_lock`): the mods of the locked
      side stay (`metamods.kept_by_lock`), so on such an item the action reads them. A planner may leave the
      junk out of what it gives the action exactly when the item holds no lock (ticket #827).
    * `families`: the families of the junk the result may depend on, as family names, when `junk` is
      true; None means any family (every family of the junk is told apart: exact, but the number of
      states grows). A bench craft names the families of its mod, because it is refused when one is
      on the item; Remove Crafted Mods reads the count only, so the empty set.
    * `pool_weight`: with `junk` true, the result depends on the families of the junk only through
      the weight they take out of the pool, because the action adds mods (an Augmentation, a Regal
      Orb, an Exalted Orb): a family on the item leaves the pool, so what counts is its side, the
      weights of its mods and what they give the goal. Families that match on those are alike, so a
      state keeps one kind per such family type instead of one per family; the number of states
      follows the number of family types, not of families. `families` still names the families told
      apart on top of that (a bench craft's). False means the families are told apart only as
      `families` says.
    * `needs_crafted`: the action can only be used on an item that holds a crafted mod (Remove
      Crafted Mods). A planner offers it only when the start item holds one or some other offered
      action adds one.
    * `needs_veiled`: the action can only be used on an item that holds a veiled placeholder (an Unveil, a Pick: the offer goes with its
      placeholder). A planner offers it only when the start item holds one or some other offered action may put one there
      (`Adds.veils`); otherwise it could never be used and is left out before the walk (#848), as `needs_crafted` is.
    * `block_invariant`: when the junk families that no requirement and no craft tells apart are
      pooled into blocks, the action's kernel pushed through the block map is the same for every
      member of a block (only its legality may differ). An approximate answer built on blocks (ADR-0023)
      uses an action only if it declares this; the default is False, which refuses. Declare it only
      with the proof: an erasing reroll, whose outcome depends on the flags and the fractured mods, a
      deterministic craft, and Annulment (a pool of `n` slots loses one with probability `n / N`,
      whatever families they hold). The contract suite compares the members of blocks on the fixture items.
    * `variants`: with `pool_weight`, the action's kernel on a member of a block depends on the member
      only through the pool weight its pooled families hold, as a linear-fractional function (every
      outcome probability is `(c_0 + sum_j c_j H_j) / (W - sum_j H_j)`, `H_j` the weight held in pool
      `j`), so the best and the worst backup over the members are reached at the lightest or the
      heaviest member of each pool (ADR-0023, "When the members differ: variants"). An approximate
      answer takes those extreme members as the variants of the block. The default is False, which
      refuses; an adding action that keeps the mods (Augmentation, Regal, Exalted) declares it.
    * `fractures`: the action may fracture a mod the item already holds (a Fracturing Orb), so a mod
      that was an ordinary slot becomes a fractured one. The compressed state then stores a fractured mod of
      a family told apart only by its family type as that type, not as a mod id (ticket #69).
    * `rerolls_values`: the action changes the rolled values of mods the item holds, in place (a Divine
      Orb), so the result depends on which mod each slot stands for. The compressed state then tells apart
      the mods that a roll requirement of the goal looks at, by mod id (ticket #71).
    * `by_mod`: names of families whose junk the compressed state tells apart by MOD, not by family: the result depends on
      which mod of the family a slot stands for, not only on which family (a Harvest swap keeps the tier of the mod it changes,
      so it must know the tier; ticket #149). Only families of the drawable pool (one family per mod) can be named. The
      state is larger for it, so name only the families the action looks inside.
    * `influenced`: with `junk`, the result depends on which of the mods the item holds are influence mods of the item (the first spawn
      weight of the mod that the item has is the tag of one of its influences, `pool.influence_spawn_test`) and on which mod each is,
      because the action upgrades one (an Orb of Dominance reads the tier and the Elevated version of the mod) or keeps one by its
      influence (an Awakener's Orb). The compressed state then tells each influence mod of the item's influences apart by MOD, as the kind
      `$<mod id>`, except the mods of a group every such action declares alike (`influence_alike`, #1238), which share the kind of
      their first mod; it keeps the ordinary mods of its families as they were (a family often holds ordinary and influence mods both, so
      `by_mod` by family cannot say it); an Elevated mod is one of them (spawn weight 0 on the influence tag). Nothing changes for an item
      with no influence, and an action that only puts influence mods on the item (an influenced Exalted Orb, a beast recipe) need not
      declare it: the state tells apart what a reader in the same model needs (ticket #155).
    * `refusal_by_families`: with `junk` and `families` a set, whether the game refuses the action reads, of the junk, only how many
      ordinary mods (not fractured, not crafted, not veiled) there are per side and which of them share a family with `families`: a bench
      craft (its family on the item, a full side) or Remove Crafted Mods (no crafted mod). The rest of the item (its flags, fractured and
      crafted mods, a veiled mod, the implicits, the quality, the sockets, the strands) it may read as it likes. Two items alike in all that
      are then refused alike, so a planner asks one of them and takes its refusal for the other (ticket #1178: the bound's build asked a
      bench craft at every member of a key, 789,000 refusals on R05). The default is False; an action whose refusal reads more of the junk
      must not declare it (an Annulment under metamods reads the protected tags of the junk, a Divine Orb its rolls). The contract suite
      swaps a junk mod outside `families` on the fixture items and compares the refusals.
    * `draw_tags`, `draw_levels`: with `pool_weight`, the draw of the action looks at more than the weight of each mod of the
      pool of the item: `draw_tags` are mod tags it restricts a draw to (the tag of a Harvest add), `draw_levels` item levels
      other than the item's at which it draws (the level of a beast). The family types of the state then carry which of those
      tags each mod has, and the weight each mod has at those levels, so two families that differ there are never alike
      (ticket #149). Both are empty for an action that draws from the pool of the item as it is, or does not draw.
    * `implicits`, `quality`, `offer`: the result depends on the implicits of the item (an Eldritch Exalted Orb
      reads the dominant side, an Orb of Conflict both grades), on its catalyst quality, or on the unveil offer
      it holds (a Pick); the compressed state then stores that part of the item (ADR-0027, ticket #142). They
      default to False in the dataclass, as `junk` defaults to True only for the base class: an action that
      overrides `reads` says what it reads, and `Action.reads` itself (an action that declares nothing) reads all
      three, like it reads every mod. An action that reads the offer reads the veiled placeholder, a mod of the
      item, so it must read the junk too.
    * `implicit_lines`: with `implicits`, the action moves an Eldritch implicit to another grade of its own family and variant (an Orb of
      Conflict), so the result depends on which line the implicit is of, not only on what it gives the goal at its present grade. The
      compressed state then keeps the line of an implicit (`ImplicitSide.line`) when a requirement names a mod of that line at any grade
      (ticket #152). False in the dataclass; `Action.reads` (an action that declares nothing) says True.
    * `imprints`: the result depends on the imprints the item holds (a Restore takes one, an Imprint is refused when the cap is reached); the
      compressed state then stores them (ADR-0060, ticket #219). The dataclass default is False, and so is `Action.reads`: an action that
      declares nothing neither reads nor keeps an imprint of its own accord, the kernel carries the imprints through every action that
      returns the item it was given (`Item.changed`) and drops them with an action that builds a new item.
    * `input_mods`: the result depends on the mods of the other items the action consumes (`Action.inputs`: the donor
      of a recombinator or of an Awakener's Orb), not only on the item in hand. `junk` and the other fields speak of
      the item in hand; with `input_mods` the declaration says which of the two items' mods are read: `junk` alone is
      the item in hand, `input_mods` alone the inputs, both is both. The dataclass default is False, as for the other
      new fields; `Action.reads` (an action that declares nothing) says True, like it reads every mod. An action with no
      inputs has nothing to read there and the flag means nothing for it.
    * `input_classes`: with `junk` and `input_mods`, the result depends on the mods of the item and of its inputs only through their *classes*
      (ticket #217, ADR-0062 decision 3, ADR-0033 "As built"): the pool weight of the very mod each holds (its tier, not only its family), what it gives
      the goal, and which mods the two share. The compressed state then tells a junk mod by its family type and its place in it (`Slot.kind`
      `"~n%p"`: the weights of the mods of its family, and which one it is), and the kernel of the action with an input is the average, over the
      names the item and the input could hold in their classes (every family of a type equally likely, no two of one item alike), of the action
      run on those names. The action must answer `with_inputs`. The dataclass default is False; `Action.reads` (an action that declares nothing)
      says False, which tells every family apart by its name (exact).
    * `input_influenced`: with `input_mods`, of each input the action reads only its influences, whether it is corrupted and which influence
      mods it holds, by mod id (an Awakener's Orb; ticket #214, ADR-0062 decision 1): the rest of the input is rerolled and never read. The
      want of a `Need` for that action is then the projection of the input's compressed state (`Abstraction.donor_key`), not the whole state, and
      the abstraction must tell the influence mods apart (some enabled action declares `influenced`). The dataclass default is False, and so is
      `Action.reads`: an action that declares nothing reads the whole input.
    * `socket_count`, `socket_links`, `socket_colours`: the result (its chances, whether the game refuses the item, or another part of
      the sockets) depends on the number of sockets, on the link groups or on the colours of the item (ticket #228, ADR-0046). Carrying
      a part over to the same place unchanged is not reading it: a Jeweller's Orb keeps the colours of the sockets that stay and does
      not read them. The contract suite checks `socket_links` and `socket_colours` by taking the part off (all sockets unlinked, all
      white) on a fixture item that holds sockets. The default is False; `Action.reads` (an action that declares nothing) says True for
      all three. Like the enchantment they are **not** part of `item_state`: the sockets are a finish step (ADR-0045) and stay out of the
      compressed state of the mods.
    * `carried`: with `junk`, sides whose ordinary mods (not fractured, not crafted, not veiled) the action reads only by their count, where
      such a mod shares no family with the pool of the action's one draw (`added_draw`): on an item of the shape the draw is declared for,
      one such mod swapped for another of its side that shares no family with that pool either gives the outcomes of the item before with
      that mod swapped in each result that keeps it, at the same chances, and the same refusal. A Beastcraft side swap carries the side it
      removes from: it removes one of its mods uniformly and draws on the other side, which only a family of that pool held there touches
      (an essence's forced mod can share one). The bound's build then asks the action once for each multiset of what the key reads of those
      slots (`Pattern.carried_view`, #1192). The default is empty; the contract suite swaps such a mod on the fixture items
      (`tests/test_reads_carried.py`).
    """

    junk: bool = True
    families: frozenset[str] | None = None
    pool_weight: bool = False
    needs_crafted: bool = False
    needs_veiled: bool = False
    block_invariant: bool = False
    variants: bool = False
    fractures: bool = False
    rerolls_values: bool = False
    implicits: bool = False
    implicit_lines: bool = False
    quality: bool = False
    offer: bool = False
    input_mods: bool = False
    input_classes: bool = False
    input_influenced: bool = False
    enchantment: bool = False
    imprints: bool = False
    socket_count: bool = False
    socket_links: bool = False
    socket_colours: bool = False
    influenced: bool = False
    by_mod: frozenset[str] = frozenset()
    draw_tags: frozenset[str] = frozenset()
    draw_levels: frozenset[int] = frozenset()
    refusal_by_families: bool = False
    carried: frozenset = frozenset()

    @property
    def item_state(self) -> bool:
        """Whether the action reads the implicits, the quality, the offer or the imprints of the item (ADR-0027, ADR-0060); the enchantment and the sockets are not one of them (ADR-0050, ADR-0045)."""
        return self.implicits or self.quality or self.offer or self.imprints

    @property
    def sockets(self) -> bool:
        """Whether the action reads any part of the sockets (ADR-0046)."""
        return self.socket_count or self.socket_links or self.socket_colours

    @classmethod
    def adding(cls, *, block_invariant: bool = False, variants: bool = False) -> "Reads":
        """The action keeps the junk and adds mods to it: the families count by the pool weight they take out."""
        return cls(junk=True, families=frozenset(), pool_weight=True, block_invariant=block_invariant, variants=variants)

    @classmethod
    def nothing(cls, *, block_invariant: bool = False) -> "Reads":
        """The action reads nothing of the junk (it erases it): rerolls."""
        return cls(junk=False, families=frozenset(), block_invariant=block_invariant)


@dataclass(frozen=True)
class Adds:
    """What an action puts on the item, as far as a planner can tell without running it.

    * `named`: the ids of the mods it adds by name, the same on every use (a bench craft's mod, an
      essence's forced mod on this item class); None when it may add mods it does not name.
    * `crafted`: the named mods are crafted ones.
    * `draws`: it draws mods at random from the pool of the item.
    * `tag`: the mod tag a draw guarantees (a Harvest reforge), None for no guarantee.
    * `single_draw`: the first mod it draws is one draw over the pool of the item with only its
      fractured mods kept, among the mods with `tag` (all when None), so the weight share of ADR-0020
      is its chance (a Chaos Orb, a Harvest reforge).
    * `keeps_crafted`: a crafted mod on the item survives the action. The default is True, the safe
      value: a planner leaves out a bench craft that gives the goal nothing only when every other action
      it offers declares False (they erase the crafted mod, so the craft would only take a slot).
    * `wanted_only`: a planner offers it only for a target that wants a mod it names (`named`), whatever
      else the offers erase or keep (the aspect beasts: they add one fixed suffix and nothing else, so a
      target that does not want it gains nothing from its price and its slot).
    * `fractures`: one finished mod becomes fractured (a Fractured Fossil), so the fractured mods of the
      item change. The default is False; an action that fractures must say so, because pruning by bound
      (#118) holds the fractured mods of the start item fixed for every action it bounds.
    * `needs_roll_limit`: the action changes only rolled values (a Divine Orb), so it can matter only for a target
      with a roll limit (`min_roll`) on a mod that can occur on the item; a planner offers it only then (ticket #71).
      The default is False.
    * `implicits`, `quality`, `offer`: the action adds, replaces, removes or rerolls an implicit (an Ember, a Blessed
      Orb, an Orb of Conflict), sets or changes the catalyst quality (a catalyst), or draws or uses up the unveil
      offer (an Unveil, a Pick). The compressed state then stores that part of the item, so the change is seen
      (ADR-0027, ticket #142). The dataclass default is False, which says the action leaves it alone; `Action.adds`
      itself (an action that declares nothing) says True for all three, like it adds mods it does not name.
    * `enchantment`: the action sets, replaces or removes the enchantment of the item (a Tempering or Tailoring Orb, a
      Harvest quality enchant; ADR-0050, ticket #238). The dataclass default is False, which says it leaves the enchantment
      alone; `Action.adds` itself (an action that declares nothing) says True. Like the reading, it is **not** part of
      `item_state`: the enchantment is a finish step and stays out of the compressed state, so declaring it does not
      change the number of states, and the action is offered like any other.
    * `corrupts`: the action corrupts the item and adds a corrupted implicit drawn from the corrupted pool of its class (a Vaal Orb,
      a Bloodstained resonator, the Locus of Corruption; ADR-0036). It needs `implicits`, since it puts an implicit on the item.
      A corrupted item takes no further action, so every outcome is a corrupted item that is the goal or a dead end, and the plan
      restarts from the start item as it does from any dead end. A planner offers such an action only for a target that asks for a
      corrupted implicit or allows a corrupted item (`Goal.takes_corrupted`); for any other target it is absent from the offers.
      The default is False, which says the action leaves the corruption as it was.
    * `keeps_mods`: with `corrupts`, every outcome that can still be the goal of a target that asks for a corrupted implicit holds
      the explicit mods the item held (a Vaal Orb and the Locus: their other outcomes, the brick among them, are dead ends for that
      target, ADR-0037). The outcome cannot meet an explicit requirement the item did not meet, so a planner offers the action for
      such a target only from a state in which every other requirement already passes (an exact pruning, ADR-0031, ADR-0036). A
      resonator that rerolls the explicit mods itself leaves it False and is never pruned this way. The default is False.
    * `asked_only`: with `corrupts`, the corruption comes with a reroll that exists without it (a Bloodstained resonator rerolls like the
      same fossils without the Bloodstained Fossil), so a planner offers the action only for a target that asks for a corrupted implicit
      (`Goal.asks_corrupted`) and not for one that merely allows a corrupted item: there the same reroll without the corruption is offered
      and the corrupting one would only add a price and an implicit nobody wants (ADR-0038). The default is False: a Vaal Orb or a Locus
      is offered to a target that allows a corrupted item too, because its brick can end in the goal (ADR-0037).
    * `erases_fractured`: with `corrupts`, an outcome at some reading of the action's rule axes takes the fractured mods off the item (the
      Vaal Orb's brick at Craft of Exile's reading, ticket #260). Every outcome is a corrupted item and final, so nothing that holds the
      fractured mods fixed (pruning by bound, #118) sees what follows it; the contract suite then checks only that no result gains a
      fractured mod. The default is False, which says the fractured mods of the item stay as they were (unless `fractures`).
    * `imprints`: the action makes, replaces or uses up an imprint of the item (an Imprint, a Restore), so the compressed state stores the
      imprints the item holds (ADR-0060, ticket #219). The default is False, which says the action leaves the imprints it was given alone
      (or, if it builds a new item, drops them); `Action.adds` itself says False too, because the kernel carries them.
    * `veils`: the action may put a veiled placeholder on an item that holds none (a Veiled Chaos Orb, a Veiled Exalted Orb; #848). The
      dataclass default is False: an action that keeps the mods it was given, or draws from the ordinary pool, never makes one (the
      placeholders are mods of the veiled domain, which no pool holds); `Action.adds` itself (an action that declares nothing) says True.
      A planner reads it to know whether an action that `Reads.needs_veiled` can ever be used.
    * `socket_count`, `socket_links`, `socket_colours`: the action changes the number of sockets (a Jeweller's Orb, a bench craft), the link
      groups (an Orb of Fusing) or the colours (a Chromatic Orb) of the item (ticket #228, ADR-0046). A change of the count changes the other
      two as well, so it needs all three. The default is False, which says the action leaves that part as it was; `Action.adds` itself (an
      action that declares nothing) says True for all three. Like the enchantment they are not part of `item_state`: the sockets are a finish
      step and stay out of the compressed state of the mods (ADR-0045).
    * `rolls_unfollowed`: under a goal with a roll limit the compressed state cannot follow this action's results at some states and can at
      others, and which depends on the mods the item holds. The search cannot drop such an action from part of a group of states it judges
      together, so it would refuse the route; a planner leaves it out for a goal with a roll limit and says so as a model gap of the listing
      (#1195). The default is False. No action declares it since #993: the Orb of Dominance did, for the new tier it puts on and the Elevated
      mod it rerolls (`Finite.rerolled`), until the kernel rolled a new mod and a kept rerolled one by their laws.

    `Adds` describes what the action puts on the item named in advance; for a drawn mod it says only
    that there is a draw, so pruning by proof (#118) goes through `outcomes` for those.
    """

    named: frozenset[str] | None = None
    crafted: bool = False
    draws: bool = True
    tag: str | None = None
    single_draw: bool = False
    keeps_crafted: bool = True
    wanted_only: bool = False
    fractures: bool = False
    needs_roll_limit: bool = False
    implicits: bool = False
    quality: bool = False
    offer: bool = False
    enchantment: bool = False
    corrupts: bool = False
    keeps_mods: bool = False
    asked_only: bool = False
    erases_fractured: bool = False
    imprints: bool = False
    veils: bool = False
    socket_count: bool = False
    socket_links: bool = False
    socket_colours: bool = False
    rolls_unfollowed: bool = False

    def __post_init__(self) -> None:
        if self.socket_count and not (self.socket_links and self.socket_colours):
            raise ValueError("an action that changes the number of sockets changes the link groups and the colours too: declare all three")
        if self.corrupts and not self.implicits:
            raise ValueError("an action that corrupts adds a corrupted implicit, so it must declare `implicits` too")
        if self.keeps_mods and not self.corrupts:
            raise ValueError("`keeps_mods` says what a corrupting action leaves of the explicit mods: it needs `corrupts`")
        if self.asked_only and not self.corrupts:
            raise ValueError("`asked_only` says that a corrupting action is offered only to a target that asks: it needs `corrupts`")
        if self.erases_fractured and not self.corrupts:
            raise ValueError("`erases_fractured` is allowed only to a corrupting action, whose outcomes are final: it needs `corrupts`")

    @property
    def item_state(self) -> bool:
        """Whether the action changes the implicits, the quality, the offer or the imprints of the item (ADR-0027, ADR-0060); the enchantment and the sockets are not one of them (ADR-0050, ADR-0045)."""
        return self.implicits or self.quality or self.offer or self.imprints

    @property
    def sockets(self) -> bool:
        """Whether the action changes any part of the sockets (ADR-0046)."""
        return self.socket_count or self.socket_links or self.socket_colours

    @property
    def only_quality(self) -> bool:
        """Whether the action is declared as a quality action: it sets the quality, adds no mod and draws none, and changes no implicit, offer or corruption (a catalyst).

        Quality changes no odds, so a planner offers such an action only at a state that meets every other requirement of the goal
        (`Abstraction.quality_offer_pruned`, ticket #158). The contract suite checks that no result differs from the item in anything but its quality.
        """
        return (
            self.quality
            and self.named == frozenset()
            and not self.draws
            and not (self.implicits or self.offer or self.corrupts or self.fractures or self.imprints or self.sockets)
        )

    @property
    def only_named(self) -> bool:
        """Whether the action is declared as a certain addition: it names the mods it adds, draws none, and changes no implicit, quality, offer,
        corruption, fracture, imprint, veil, enchantment or socket (a bench craft, an aspect beast).

        Such an action keeps every mod of the item and adds the named ones (crafted when `crafted`), the same on every item that takes it, so
        its one outcome is the item it was given with those mods added. The bound's build reads it so (`PatternBuilder._offers_of_key`, #1193):
        at every member of a key that takes it the successor key is the same. The contract suite checks that no result differs from the item
        but in the named mods added.
        """
        return (
            bool(self.named)
            and not self.draws
            and not (self.implicits or self.quality or self.offer or self.corrupts or self.fractures or self.imprints or self.veils)
            and not (self.enchantment or self.sockets)
        )

    @property
    def only_sockets(self) -> bool:
        """Whether the action is declared as a socket action (`socket_action`): it changes sockets and adds no mod."""
        return self.sockets and self.named == frozenset() and not self.draws

    @classmethod
    def socket_action(cls, *, count: bool = False, links: bool = False, colours: bool = False, **fields) -> "Adds":
        """An action that changes sockets and nothing else: it adds no mod and draws none, so every mod of the item stays (ADR-0046, ADR-0045).

        A change of `count` changes the links and the colours too. The contract suite checks, for an action declared this way, that no
        result differs from the item in any mod.
        """
        if not (count or links or colours):
            raise ValueError("a socket action changes the count, the links or the colours")
        return cls(named=frozenset(), draws=False, socket_count=count, socket_links=links or count, socket_colours=colours or count, **fields)

    @classmethod
    def corrupting(cls, *, keeps_mods: bool = False, **fields) -> "Adds":
        """An action that corrupts the item and adds a corrupted implicit (ADR-0036): it draws, and it changes the implicits."""
        return cls(implicits=True, corrupts=True, keeps_mods=keeps_mods, **fields)

    @classmethod
    def removal(cls, *, keeps_crafted: bool = True) -> "Adds":
        """The action adds nothing (it only removes)."""
        return cls(named=frozenset(), draws=False, keeps_crafted=keeps_crafted)

    @classmethod
    def rerolling(cls) -> "Adds":
        """The action adds and removes no mod and changes values only (a Divine Orb).

        `named` stays None, not an empty set: an empty set would make it a craft that adds nothing, which a
        planner may leave out as useless, and a value reroll is not useless for a target with a roll limit.
        """
        return cls(named=None, draws=False, needs_roll_limit=True)

    @classmethod
    def erasing(cls, **fields) -> "Adds":
        """An action that erases every mod but the fractured ones (and so the crafted ones too)."""
        return cls(keeps_crafted=False, **fields)


@dataclass(frozen=True)
class ImprintMove:
    """How an action moves the imprints of an item, in the terms of the compressed state (ADR-0060, ticket #219).

    Two actions move them: one that **makes** an imprint of the item as it stands (`restore` False: it adds that state to the imprints held,
    or, with `index` k, takes the place of the k-th), and one that **restores** the item to its k-th imprint (`restore` True: the item
    becomes that state and the imprint is used up). The imprints a state holds are a set of states in a stable order, so an index names the
    k-th of them. The action's `outcomes` on an item that holds the same number of imprints says whether the game refuses the move here, and
    gives the item the concrete simulator uses; the compressed state cannot read the move off that item, because a placeholder imprint
    stands for the state it was made at and two states can have one representative item.
    """

    restore: bool = False
    index: int | None = None
    # the most imprints an item holds under a making move (the setting `max_imprints`), None for a restore: what a page reads to say "the
    # imprint the item holds" where it holds one (#1655); not part of the move's identity
    held: int | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.restore and self.index is None:
            raise ValueError("a restore names the imprint it restores")
        if self.index is not None and self.index < 0:
            raise ValueError(f"the imprints are numbered from 0, not {self.index}")


@dataclass(frozen=True)
class Need:
    """Another item an action consumes besides the one in hand: it begins as `start` and must become `want` (ADR-0022).

    The value of a `Need` is what it costs to obtain `want` from `start` (a second process over the same actions, which
    the solver runs), paid on every use of the action, a retry included. The input is destroyed by the use. A repeated
    `Need` in `Action.inputs` is a second copy. `start` and `want` are concrete items of the same data: `start` is
    where the donor begins (a bought base, the item in hand), `want` the item the action is then used with. Which
    items count as one wanted state is decided where the planner builds the donor (ticket #211), not here: the action
    only says what it consumes.
    """

    start: Item
    want: Item


@dataclass(frozen=True)
class Axis:
    """A rule the sources leave open, with the readings it may take (ADR-0033, the glossary's "rule axis").

    `name` is the axis; two actions that read an axis of one name must list the same readings. `readings` are the
    values a reading of the axis may take (at least two, all different, hashable), and `plan` is the one the plan
    uses (the exponent 1, the receiver's mod kept): it must be one of them. Each combination of one value per axis
    is a `Reading`, and each `Reading` is one ordinary model: the solver never learns what an axis is.

    `planned` says that the planner answers at the `plan` reading alone: one exact answer (OR-11), the claim behind the other
    readings named among its approximate inputs (OR-23, ADR-0028), as for any approximate claim. The other readings stay for the
    contract suite. An axis without it is solved by the planner at every reading of its grid (`risk.solve_readings` through
    `planner._plan.solve_each_reading`, #589), and the answer shows the plan's cost interval over them. The Vaal brick's axis is planned (ticket #260).
    """

    name: str
    readings: tuple[Hashable, ...]
    plan: Hashable
    planned: bool = False

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("an axis has a name")
        if len(self.readings) < 2 or len(set(self.readings)) != len(self.readings):
            raise ValueError(f"the axis {self.name!r} needs at least two different readings, got {self.readings!r}")
        if self.plan not in self.readings:
            raise ValueError(f"the plan reading {self.plan!r} of the axis {self.name!r} is not one of {self.readings!r}")


@dataclass(frozen=True)
class Reading:
    """One value of each axis a model reads: the rule set of one ordinary model (ADR-0033). The empty reading has no axes.

    An action looks at its own axes only (`reading[axis]`, or `reading.get(axis, default)`); an axis the reading does
    not hold is read at the plan value of the action's `Axis`, which is what `outcomes(data, item)` with no reading does.
    """

    values: tuple[tuple[str, Hashable], ...] = ()

    @classmethod
    def of(cls, values: Mapping[str, Hashable] | None = None) -> "Reading":
        return cls(tuple(sorted((values or {}).items())))

    def __getitem__(self, axis: str) -> Hashable:
        for name, value in self.values:
            if name == axis:
                return value
        raise KeyError(axis)

    def get(self, axis: str, default: Hashable = None) -> Hashable:
        try:
            return self[axis]
        except KeyError:
            return default

    def __bool__(self) -> bool:
        return bool(self.values)

    def __repr__(self) -> str:
        return "Reading(" + ", ".join(f"{name}={value!r}" for name, value in self.values) + ")"


def model_readings(data: GameData, actions: Iterable["Action"]) -> tuple[Reading, ...]:
    """The readings of the rule set of a model: the product of the axes the `actions` read, the plan reading first.

    5, 2 or 10 readings for the B3 actions (ADR-0033); one empty `Reading` when no action reads an axis, so a model of
    input-free actions has the single reading it always had. Two actions that name one axis must list the same
    readings and the same plan value (`ValueError` otherwise). After the plan reading come the others in the product
    order of the axes by name, each axis in the order of its `readings`.
    """
    axes: dict[str, Axis] = {}
    for action in actions:
        for axis in action.rule_axes(data):
            known = axes.setdefault(axis.name, axis)
            if known != axis:
                raise ValueError(f"two actions read the axis {axis.name!r} with different readings: {known!r} and {axis!r}")
    ordered = [axes[name] for name in sorted(axes)]
    plan = Reading.of({axis.name: axis.plan for axis in ordered})
    every = (Reading.of(dict(zip((axis.name for axis in ordered), values))) for values in itertools.product(*(axis.readings for axis in ordered)))
    return (plan, *(reading for reading in every if reading != plan))


@runtime_checkable
class ActionOutcomes(Protocol):
    """What `Action.outcomes` returns: the whole result, in four ways in.

    * `chance_all(mod_ids)`: the exact chance that the finished item holds all of these mods.
    * `distribution(label)`: the exact distribution of the new mods seen through `label`
      (`Outcome`s that sum to exactly 1); a deterministic action has one outcome of probability 1.
    * `sample(rng)`: one finished item from a seeded `random.Random`, with values rolled.
    * `components` / `fractures`: the mixture the kernel is built from (see `Fixed` and `Outcomes`):
      `(probability, part)` pairs that sum to 1, each part a pool draw (`Outcomes`) or a fixed
      result (`Fixed`), and whether one finished mod is fractured.
    """

    @property
    def components(self) -> tuple[tuple[Fraction, "Outcomes | Fixed | Rerolled"], ...]: ...

    @property
    def fractures(self) -> bool: ...

    def chance_all(self, mod_ids: Iterable[str]) -> Fraction: ...

    def distribution(self, label: Callable[[Mod], Hashable]) -> Mapping[Outcome, Fraction]: ...

    def sample(self, rng: random.Random) -> Item: ...


@dataclass(frozen=True, eq=False)
class Fixed:
    """A result with no random draw: the finished `result` item, every mod added rolled at its lowest values.

    A part of `ActionOutcomes.components` for a deterministic action (a bench craft, Remove Crafted
    Mods, an Orb of Scouring). The kernel finds what it kept by looking for the mods of the item the
    action was given; any other mod of `result` is a new one.

    `rerolled` are the ids of mods of `result` that the action keeps but whose values it rolls afresh (an Orb of Dominance on an Elevated mod), which
    `result` shows at their lowest values: under a goal with a roll limit the kernel spreads such a mod over its law when its slot names the mod,
    and refuses it otherwise (as for `Outcomes.rerolled`; #993, the cases left are #1721). Empty for an action that changes no value (ticket #155).
    """

    data: GameData
    result: Item
    rerolled: frozenset[str] = frozenset()

    @property
    def retained(self) -> Item:
        return self.result


@dataclass(frozen=True, eq=False)
class Rerolled:
    """A result with the same mods, the values of some of them rerolled in place (a Divine Orb, ticket #71).

    A part of `ActionOutcomes.components`, like `Fixed`, for an action that changes values and nothing else.
    `given` is the item the action was used on and `retained` is that same item: no mod is added or removed.
    `changed` are the mods whose values are rerolled, as `(mod id, fractured, crafted)` keys of `given`'s
    mods (the fractured mods and the mods of a side that a lock protects are not in it). Each value of a
    changed mod is drawn uniformly over the integers of its stat's range, independently per stat; with
    `lucky` each value is rolled twice and the better one (the one nearer the stat's `max`) is kept.
    """

    data: GameData
    given: Item
    changed: frozenset[tuple[str, bool, bool]]
    lucky: bool = False

    @property
    def retained(self) -> Item:
        return self.given


class Previewable(StrEnum):
    """How an action is an option of a Hinekora's Lock (ADR-0055)."""

    NO = "no"  # applied blind: still available on a locked item, but its preview is not an option (the default: a new action stays blind)
    NAMED = "named"  # a source names it: the wiki, or the owner from play
    BY_ITEM_TEXT = "by_item_text"  # only the Lock's own text covers it ("the next Currency item"); its claim is `approximate`


@dataclass(frozen=True)
class BurnKeeps:
    """What the compressed state of a query keeps, as far as a burn can touch it (ticket #295, ADR-0056); everything False by default.

    A burn changes no mod, so whether it is legal at a state depends on the few parts of the item that the state does keep:

    * `quality`: the state holds the quality (a target names it, ticket #158). A quality burn is legal only then: it runs out at the maximum
      quality, and a state that does not hold the quality could not see it run out, so the loop would be free.
    * `implicits`: a requirement reads the implicits (ticket #158). A Blessed Orb rerolls them, so it is no burn there.
    * `enchantment`: the target requires the enchantment of the item (ADR-0050). A re-anoint replaces it, so it is no burn there.

    * `sockets`: the target names sockets (ticket #231). The compressed state does not hold them: the finish starts from the sockets the goal item
      has (ADR-0045), the start item's, so a burn that changes them (a Chromatic Orb) would change the finish unseen, and is no burn there
      (`burns_at`). Where no target names sockets a Chromatic Orb is a burn at every state of a socketed class.
    """

    quality: bool = False
    implicits: bool = False
    enchantment: bool = False
    sockets: bool = False


@dataclass(frozen=True)
class AddedDraw:
    """The one mod an action adds at every item of a shape, as the action declares it (`Action.added_draw`, ticket #1074).

    At ANY item with the rarity, the corruption, the influences and the fractured mods of the item it was declared for (whatever else it holds),
    one use keeps those four, keeps every mod but at most ones it removes, and adds ONE mod drawn by weight from the mods of `pool` (with `tag`
    when it is not None) whose family the item does not hold and whose tags its Attack or Caster metamod does not keep out, on ONE side of `free`
    whose room is not filled (`free` is the room of each side at the bare item, its fractured mods and nothing else); which open side, when
    several are, may depend on the item. With `together` the draw is over every side whose room is not filled at once, by weight, as an Exalted
    Orb draws (a beast influence recipe, #1196). That is what the bound of one added mod (`abstraction.add_bound`) ranges over (its scenarios
    draw over the open sides together, as for an Exalted Orb, and close each side in turn, which covers a draw on one of them), so it bounds the
    action at every item of the shape without building its outcomes there; the contract suite compares it with the built outcomes.
    """

    pool: "tuple[PoolFamily, ...]"
    free: Mapping  # Side -> the free slots of that side at the bare item
    tag: str | None = None
    together: bool = False  # the draw is over every open side at once, not on one of them
    removes: "Side | None" = None  # a mod of this side, not fractured, is removed uniformly with the add (a Beastcraft side swap; #1496), unless the side is locked


@dataclass(frozen=True)
class ReachDeclared:
    """What an action declares, without building its outcomes, of one use on an item (`Action.reach_batch`, ticket #1073).

    * `keeps_shape`: every outcome keeps the rarity, the corruption, the influences and the fractured mods of the item (what `keeps_shape` of
      `abstraction` finds by building the outcomes); False when the action may change any of them. The contract suite checks it against the
      built outcomes.
    * `chances`: for each leaf asked about (in the order of `passes`), a number never below the chance that one use puts on the item a mod
      that `passes` says can make that leaf PASSING; exactly 0 only when no such mod can be put on at all. None when the action keeps the shape
      but gives no bound.
    * `together`: a number never below the chance that one use makes every leaf asked about PASSING at once (None: no more than the least of
      `chances` is known). Exactly 0 only when that cannot happen.
    """

    keeps_shape: bool
    chances: tuple[float, ...] | None = None
    together: float | None = None


class Action(ABC):
    """Base of every action; subclass it as a frozen dataclass and fill in the five questions.

    `claims` answers the sixth by itself (see the module docstring); override it only when the module of
    the class holds several actions that read different claims.
    """

    # True only for the draw that opens a bought listing (`actions.listing`, ticket #640): the one action that works on an unopened item,
    # and the unopened item takes no other.
    opens_listing: ClassVar[bool] = False

    def __init_subclass__(cls, **kwargs) -> None:
        """Wrap the `outcomes` a subclass defines in the strand guard (see `strand_use.py`): it refuses an undeclared action on an item with strands and applies the spend of a declared one."""
        super().__init_subclass__(**kwargs)
        own = cls.__dict__.get("outcomes")
        if own is not None and not getattr(own, "_guards_strands", False):
            cls.outcomes = _guarding_strands(own)
        own = cls.__dict__.get("refusal_by_count")
        if own is not None and not getattr(own, "_guards_strands", False):
            cls.refusal_by_count = _counting_strands(own)

    @property
    def variant(self) -> str:
        """What tells this action from another with the same `label` (a bench craft: its mod id); "" for none."""
        return ""

    @abstractmethod
    def label(self, data: GameData | None = None) -> str:
        """The stable name routes and the CLI use."""

    @abstractmethod
    def outcomes(self, data: GameData, item: Item) -> ActionOutcomes:
        """The exact result of one use on `item`; raises `NotApplicableError` or `OutOfScopeError`.

        An action that lists `rule_axes` declares a third parameter, `reading: Reading | None = None`, and uses the
        value of each of its axes (the plan value when the reading is None or lacks the axis); callers go through
        `outcomes_under`, which passes it only to such an action.
        """

    @abstractmethod
    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        """What one use consumes, by price-file name; read from claims. `data` may be None for an action that needs none."""

    def stand_ins(self, data: GameData | None = None) -> Mapping[str, StandIn]:
        """The resources of `resources` that are paid in place of goods no price list holds, each with the goods it stands for (a beast
        recipe's rare beasts of any kind, paid as Chaos Orbs, #1518): a page names the goods, not the resource, and marks their price as a
        stand-in with no supply known (#1597). Empty by default."""
        return {}

    def sure_reason(self, data: GameData | None = None) -> str | None:
        """For a craft that draws its result at random among those the item allows: the rule of that choice in a player's words, which a
        page gives where the craft is sure on every item of a step (the Wild Bristle Matron on a suffix-full item, #1518). None by default."""
        return None

    def reads(self, data: GameData) -> Reads:
        """What of the item the result depends on; the default is everything (see `Reads`): every mod and the implicits, the quality, the offer, the enchantment and the sockets."""
        return Reads(
            implicits=True, implicit_lines=True, quality=True, offer=True, input_mods=True, enchantment=True, socket_count=True, socket_links=True, socket_colours=True
        )

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        """What the action puts on `item`; the default is mods it does not name (a veiled placeholder among them), and a change of the implicits, the quality, the offer, the enchantment and the sockets.

        `data` and `item` may be None for an action whose additions depend on neither (an orb); one
        that needs them (an essence: its forced mod follows the item class) then answers `Adds()`.
        """
        return Adds(implicits=True, quality=True, offer=True, enchantment=True, veils=True, socket_count=True, socket_links=True, socket_colours=True)

    def previewable(self, data: GameData | None = None) -> Previewable:
        """Whether a Hinekora's Lock previews this action (ADR-0055); `Previewable.NO`, blind, by default.

        An action that declares `named` or `by_item_text` also declares `currency_item` and `preview_claims`.
        """
        return Previewable.NO

    def currency_item(self, data: GameData | None = None) -> str | None:
        """The price-file name of the currency item the action is, for a previewable action (ADR-0055): all currency items of one type show the
        same preview, so a state has one option per item. None, the default, for an action that is not previewable."""
        return None

    def rarities(self, data: GameData, item: Item) -> frozenset[Rarity]:
        """The rarities one use on `item` can leave it in (a superset is allowed: the planner then lists a little more); raises as `outcomes` does.

        The default reads them off `outcomes` (the `retained` item of each part). The planner asks every listed action this, to list the offers
        for every rarity the item can reach (`planner/_offers.py` `reached_items`, #973), so an action whose outcomes are dear to build answers
        from its rules instead (a fossil set: a rare item stays rare). The contract suite checks the answer against the finished items.
        """
        return frozenset(part.retained.rarity for _, part in self.outcomes(data, item).components)

    def burn(self, data: GameData | None = None) -> bool:
        """Whether the action is a burn (ADR-0056): a currency that changes no mod and may give a Lock up. False by default."""
        return False

    def burn_refusal(self, data: GameData, item: Item, keeps: BurnKeeps) -> str | None:
        """Why the action is no burn of `item` at a state that keeps `keeps`, or None when it is a legal burn (ticket #295, ADR-0056).

        An action that is not a burn (`burn` False) says so. The default is that the action works on the item (`burn_outcomes` does not
        refuse it); an action with a rule of its own about the state (a quality currency, a Blessed Orb, a re-anoint) overrides it and
        calls `super().burn_refusal` for the rest.
        """
        if not self.burn(data):
            return f"{self.label(data)} is not a burn"
        try:
            self.burn_outcomes(data, item)
        except (NotApplicableError, OutOfScopeError) as refusal:
            return str(refusal)
        return None

    def burn_outcomes(self, data: GameData, item: Item, reading: "Reading | None" = None) -> ActionOutcomes:
        """The result of the action used as a burn on `item`; the same as `outcomes_under` unless the burn assumes something about the item
        (a Chromatic Orb counts an item that states no sockets as having one, `burn_claims`)."""
        return self.outcomes_under(data, item, reading)

    def burn_claims(self, data: GameData | None = None) -> frozenset[str]:
        """The ids of the claims behind the use as a burn, kept apart from `claims` like `preview_claims`: a plan that burns lists them, one that
        does not never does (ADR-0057). Empty, the default, for an action whose burn assumes nothing."""
        return frozenset()

    def preview_claims(self, data: GameData | None = None) -> frozenset[str]:
        """The ids of the claims behind `previewable`, kept apart from `claims` like `strand_claims`: an answer that takes no Lock step lists
        none of them (ADR-0057). Empty, the default, for an action that is not previewable."""
        return frozenset()

    def inputs(self, data: GameData, item: Item | None = None) -> tuple[Need, ...]:
        """The other items one use consumes besides `item` (a recombinator's donor, ADR-0022); none by default.

        Each `Need` is paid on every use. The answer may depend on `item` (the donor an action wants follows the item
        in hand); a planner asks it for the item a state stands for. `item` may be None for an action whose inputs
        do not depend on it, as for `adds`. An action with inputs finds its donor in `outcomes` by asking the same
        question, so `outcomes(data, item)` is the result of using it with these inputs.
        """
        return ()

    def with_inputs(self, wants: tuple[Item, ...]) -> "Action":
        """This action used with the items `wants` as its inputs, in the order of `inputs` (an action that declares `Reads.input_classes` answers it).

        The compressed state averages such an action over the names its inputs could hold, so it needs the same action with other donors. The
        other settings of the action (a count table, a price) stay as they are.
        """
        raise OutOfScopeError(
            "this action cannot be used with other inputs than its own",
            detail=f"{type(self).__name__} cannot be used with other inputs than its own",
        )

    def held_weight_factor(self) -> Fraction | None:
        """The factor a reroll multiplies the weight of every mod of a family the item holds by before it draws (the likelihood Harvest
        reforges, #975); None, the default, for an action whose pool does not read which families the item holds. The bound's build gives
        such an action the relaxed draw (`abstraction/_relaxed.py`) in place of every member of a key."""
        return None

    def swapped_families(self, data: GameData) -> frozenset[str] | None:
        """The families of the mods one use changes into others of the same count and side, nothing else changed (a Harvest swap: the
        families of its rows of the game's Mod Equivalencies table, #1872; the missing mods' table, #1496); None, the default, for any
        other action."""
        return None

    def fracture_picks(self) -> int | None:
        """How many explicit mods one use fractures, for an action whose results on an item it takes are exactly these: for each set of that
        many of the item's explicit mods (a crafted mod, a metamod and a veiled mod included), the item with those mods fractured, each set
        equally likely (a Fracturing Orb: 1; the Talisman fracture beasts: 1 or 2). None, the default, for any other action.

        The bound's build then makes the row of a key from the slots the fracture picks rather than from every member (`abstraction._pattern`,
        "The fractures", #2343). `tests/test_pattern_fractures.py` compares the declaration with `outcomes` for every catalog action that makes it, on the contract's
        fixture items and on Talisman items."""
        return None

    def refusal_by_count(self, data: GameData, item: Item) -> str | None:
        """Why the game refuses one use on `item`, for a refusal that reads of the item only its rarity, corruption and influences, its base and
        item level, and how many explicit mods it holds on each side and how many of them are fractured (the families of no mod): a reason
        where it is such a refusal, None where the action may take the item or refuses it for something else (None, the default, says nothing).

        A reason promises that `outcomes` raises `NotApplicableError` on `item` and on every item alike in all that (a Talisman fracture on a
        fractured item, an Exalted Orb on a full one). The members of a key of the bound's build are alike so, and the build asks one of them
        (`Abstraction.refused_by_count`, #2343). `tests/test_pattern_fractures.py` checks both halves for every catalog action that declares it, on the contract's fixture items (each
        ordinary mod swapped for others of its side) and on Talisman items."""
        return None

    def removal(self) -> str | None:
        """How a use that adds no mod removes mods, for the missing mods' table (#1496): "crafted" (every crafted mod, Remove Crafted Mods),
        "one" (one removable mod, uniformly: an Orb of Annulment); None, the default, for an action that declares neither (read as "removes any
        number")."""
        return None

    def imprint_move(self) -> ImprintMove | None:
        """How the action moves the imprints of the item (`ImprintMove`); None, the default, for an action that does not make or use one.

        An action that answers it declares `Reads.imprints` and `Adds.imprints`, and its `outcomes` must agree with the move: the
        compressed state applies the move to the state, and the contract suite compares it with `outcomes` on concrete items.
        """
        return None

    def for_allowed_corruption(self, data: GameData | None = None) -> "Action":
        """The action as it is offered to a target that allows a corrupted item and asks for no corrupted implicit (ADR-0036); itself by default.

        A corrupting action whose outcome is a dead end for a target that asks for a corrupted implicit can reach the goal of one that only
        allows corruption (the Vaal Orb's brick, a full rare, ADR-0037, ticket #260). The catalog lists the action a target that asks gets;
        the offer filter (`planner._offers.offers_for`) asks this of every corrupting action for a target that only allows, and offers the answer.
        The answer has the same label, so a route names it alike.
        """
        return self

    def socket_rule(
        self, data: GameData, base_id: str, item_level: int, quality: int, reading: "Reading | None" = None
    ) -> SocketRule | None:
        """How the action changes the sockets of an item of `base_id` at `item_level` and `quality` percent, at `reading` (None: the plan's).

        None by default: the action is no step of the socket finish, or it cannot be used on that base at that quality (`SocketRule`; ticket #231).
        """
        return None

    def rule_axes(self, data: GameData) -> tuple[Axis, ...]:
        """The rules the action reads that the sources leave open, each as an `Axis` with its readings; none by default.

        An action that lists an axis takes the `Reading` in `outcomes(data, item, reading=None)`: with `reading` None, or
        a reading that does not hold the axis, it uses the plan value of the axis, so the simulator, which calls
        `outcomes(data, item)`, samples the plan.
        """
        return ()

    def outcomes_under(self, data: GameData, item: Item, reading: Reading | None = None) -> ActionOutcomes:
        """`outcomes` at a reading of the rule set: the call every caller makes, for an action with axes or without.

        An action with no axis is called as it always was, `outcomes(data, item)`, whatever the reading holds, so an
        input-free action is untouched; one with axes gets the reading it was asked (the empty one when None).
        """
        if not self.rule_axes(data):
            return self.outcomes(data, item)
        return self.outcomes(data, item, reading if reading is not None else Reading())  # type: ignore[call-arg]

    def strand_use(self, data: GameData | None = None) -> StrandUse | None:
        """What the action does with Memory Strands (ADR-0041): whether its draws cut tiers, what it spends, and the claims behind it.

        None (the default) says the action has declared nothing: it is refused on an item with one strand or more
        (`OutOfScopeError`), so no action can silently ignore strands, and works as it always did at 0 strands. An action that
        draws mods at random passes `self.cut_of(data, item)` to its pool; the spend is applied by `Action` itself around
        `outcomes` (see `strand_use.py`). `data` may be None, as for `resources`.
        """
        return None

    def strand_claims(self, data: GameData | None = None) -> frozenset[str]:
        """The ids of the claims behind `strand_use`: what a plan that considers strands adds to its approximate inputs (ADR-0028).

        They are kept apart from `claims`, so an answer that does not consider strands never lists the strand claims.
        """
        use = self.strand_use(data)
        return frozenset() if use is None else use.claims

    def cut_of(self, data: GameData | None, item: Item) -> Cut | None:
        """The cut the action's random draws on `item` make: the cut of the count the item has before the craft when the action
        declares `cuts`, None otherwise (a fossil on a stranded item draws from the ordinary pool). It is the `cut` of `build_pool`."""
        use = self.strand_use(data)
        return Cut.of(item) if use is not None and use.cuts else None

    @classmethod
    def reach_batch(
        cls, data: GameData, item: Item, actions: "tuple[Action, ...]", passes: Callable[[Mod], tuple[bool, ...]]
    ) -> "tuple[ReachDeclared | None, ...] | None":
        """For `actions` (all of this class) used once on `item`, what each declares of its shape and its chances (`ReachDeclared`),
        found for all of them at once and without building their outcomes (ticket #1073); None (the default) says the class declares nothing.

        `passes(mod)` says, for each leaf asked about, whether some roll of `mod` makes that leaf PASSING. An entry is None for an action the
        class gives no declaration for (refused on `item`, a model gap, a pool it has no argument for). `item` is the bare item of a shape: its
        fractured mods and nothing else. A planner groups its offers by class and asks each class once.
        """
        return None

    def added_draw(self, data: GameData, item: Item) -> AddedDraw | None:
        """The one mod the action adds at every item of the shape of `item` (`AddedDraw`), read at the bare item of that shape (its fractured mods
        and nothing else), for an action the bare item refuses or that reads more than the families (a Beastcraft side swap: nothing to remove at
        the bare item; an Eldritch Exalted Orb: the implicits pick its side); None (the default) says the action declares none (ticket #1074).
        """
        return None

    def twin_key(self, data: GameData, item: Item) -> Hashable | None:
        """A cheap key such that two actions of the catalog with equal, non-None keys give equal `outcomes`
        on every item of the same base, item level and rarity they apply to (their kernels are equal in every
        state), computed without building a pool. None (the default) says the action offers none; a planner
        then keeps it apart. Used by pruning (#118) to keep only the cheapest of a class of twins.
        """
        return None

    def influence_alike(self, data: GameData, item: Item, mods: tuple[Mod, ...]) -> bool:
        """For an action that declares `Reads.influenced`: whether it treats the influence mods `mods` alike on items like `item` (its base, item
        level and influences; `mods` are one family on one side, decided by one influence tag, and give the goal the same). Alike: whichever of
        them a slot holds, the action gives the same results up to which of `mods` each result holds in that slot, and refuses all of them or
        none. The compressed state then names the group and not the mod (`abstraction._kinds`, #1238). False (the default) keeps them apart.
        """
        return False

    def claims(self, data: GameData | None = None) -> frozenset[str]:
        """The ids of the registry claims the result or the price depends on.

        The default is every rule held as a constant of the module the class is defined in, of the modules
        of its base classes, and, for a module of this package, of the modules of the package it imports
        names from (`draw`, `outcomes`, `pool`, ...), one step and not transitively. It leans to naming too
        many rather than too few, since an approximate input missing from an answer hides an uncertainty
        (ADR-0028). A module that holds several actions reading different claims should override this with
        the exact ids. `data` may be None, as for `resources`; the default ignores it.
        """
        modules = {cls.__module__ for cls in type(self).__mro__ if cls not in (Action, ABC, object)}
        return frozenset().union(*(_module_claims(name) for name in modules))


def _guarding_strands(outcomes: Callable) -> Callable:
    """`outcomes` of an action, run through the strand guard: on an item with no strands it is called as it was.

    With one strand or more an action that has not declared `strand_use` is refused (`OutOfScopeError`), before anything else; a
    declared one gives its result as `outcomes` does, and when it spends, that result is a `Spent` (once: a subclass that calls
    `super().outcomes` is guarded twice and wrapped once).
    """

    @functools.wraps(outcomes)
    def guarded(self, data, item, *args, **kwargs):
        count = getattr(item, "memory_strands", 0)
        if not count:
            return outcomes(self, data, item, *args, **kwargs)
        use = self.strand_use(data)
        if use is None:
            raise OutOfScopeError(
                f"{self.label(data)} has no rule in the model for what it does with Memory Strands, and the item holds {count}: an action that the model does not know is not modelled on a stranded item",
                detail=(
                    f"{self.label(data)} has not declared what it does with Memory Strands (ADR-0041), and the item holds {count}; "
                    "an action that the strand table does not know is not modelled on a stranded item"
                ),
            )
        result = outcomes(self, data, item, *args, **kwargs)
        if isinstance(result, Spent):  # the guard of a superclass already ran (same law), or the action returns another action's result:
            result = result.given  # the spend is this action's own declaration, applied once
        if use.spend is None:
            return result
        return Spent(result, data, use.spend, count, len(item.mods))

    guarded._guards_strands = True  # type: ignore[attr-defined]
    return guarded


def _counting_strands(refusal_by_count: Callable) -> Callable:
    """`refusal_by_count` of an action, as the strand guard of its `outcomes` answers first: None on an item with strands for an action that has
    not declared `strand_use` (its `outcomes` raises a model gap there, not a refusal)."""

    @functools.wraps(refusal_by_count)
    def guarded(self, data, item):
        if getattr(item, "memory_strands", 0) and self.strand_use(data) is None:
            return None
        return refusal_by_count(self, data, item)

    guarded._guards_strands = True  # type: ignore[attr-defined]
    return guarded


PACKAGE = __name__.rpartition(".")[0]
SHARED_BY_ALL = frozenset(
    {__name__, f"{PACKAGE}.catalog", f"{PACKAGE}.errors", f"{PACKAGE}.cut", f"{PACKAGE}.strand_use"}
)  # every action imports these: they say nothing about one (the strand claims are `strand_claims`, not `claims`)


@cache
def _module_claims(name: str) -> frozenset[str]:
    """The rule ids held by module `name`, and by the modules of `actions` it imports names from when it is one."""
    modules = {name}
    if name.startswith(PACKAGE + "."):
        for value in vars(sys.modules[name]).values():
            origin = getattr(value, "__module__", None)
            if isinstance(origin, str) and origin.startswith(PACKAGE + ".") and origin not in SHARED_BY_ALL:
                modules.add(origin)
    held = frozenset(value.id for module in modules for value in vars(sys.modules[module]).values() if isinstance(value, Rule))
    return held - _strand_claim_ids()


@cache
def _strand_claim_ids() -> frozenset[str]:
    """The ids of the claims `cut.py` and `strand_use.py` hold: an action that imports one of them as a constant (the ceiling it declares)
    does not name it in `claims`; they are `strand_claims`, listed on an answer that considers strands."""
    return frozenset(
        value.id
        for module in (f"{PACKAGE}.cut", f"{PACKAGE}.strand_use")
        for value in vars(sys.modules[module]).values()
        if isinstance(value, Rule)
    )
