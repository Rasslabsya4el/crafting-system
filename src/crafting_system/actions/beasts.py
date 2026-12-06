"""The single-item beast crafts of 3.29 (ticket #147, rules of issues #88 and #93, ADR-0030).

A beast craft consumes red beasts (priced by name) and rare beasts of any kind: `recipe_resources` turns a
recipe of `beastcraft.recipe_beasts` into the resources of an action, the rare beasts at the setting
`rare_creature_price` (default `beastcraft.any_rare_creature_price`, 1 chaos each). The crafts here are the
Talisman fractures and the aspects; the Wild Bristle Matron and the two side-swap beasts are in `beast_mods`.
Several rules rest on Craft of Exile alone and carry the approximate mark (ADR-0028).

The beast crafts (`beasts.py`, ticket #147): `TalismanFracture(1 or 2)` fractures one or two mods of a rare Talisman,
uniformly, as the Fracturing Orb does (4 or 6 mods needed), and `AspectBeast(aspect, level)` adds the suffix that
grants an aspect skill at level 20 or 30, and is offered only when a target names it (`Adds.wanted_only`).
`beast_mods.py` holds `WildBristleMatron()` (adds one of the five metamods, uniformly among those the item allows) and
`BeastSideSwap(Side.PREFIX or Side.SUFFIX, beast_level=83)` (Farric Wolf and Lynx: draws a mod on one side, capped by the
level of the beast and not of the item, then removes one mod of the other side uniformly). A beast craft consumes beasts priced by name and rare beasts of any kind at a setting (`rare_creature_price`, 1 chaos).
Every beast kind is a planner kind (ticket #149), offered by default since #886 (OR-41): the compressed state holds what the crafts read and
change (the aspects are offered only for a target that names an aspect, `Adds.wanted_only`).
"""

from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations

from crafting_system.data import GameData, Mod
from crafting_system.items import ExplicitMod, Item, Rarity, Side
from crafting_system.rules import get_rule

from .catalog import kind
from .contract import Action, Adds, Reads, StandIn
from .draw import Outcome
from .errors import NotApplicableError, OutOfScopeError
from .finite import Finite
from .fracture import FractureOutcomes
from .mixture import Fractured

__all__ = [
    "ANY_RARE_CREATURE",
    "RARE_BEAST",
    "RECIPE_BEASTS",
    "AspectBeast",
    "TalismanFracture",
    "TalismanFractureOutcomes",
    "recipe_resources",
]

RECIPE_BEASTS = get_rule("beastcraft.recipe_beasts")
DEFAULT_BEAST_LEVEL = get_rule("beastcraft.default_beast_level")
ANY_RARE_CREATURE_PRICE = get_rule("beastcraft.any_rare_creature_price")
TALISMAN_FRACTURE = get_rule("beastcraft.talisman_fracture")
FRACTURE_REFUSED_ON_CORRUPTED = get_rule("fracturing_orb.refused_on_corrupted")
BENCH_REFUSED_ON_CORRUPTED = get_rule("bench_craft.refused_on_corrupted")  # the aspect craft adds a mod as the bench does
TALISMAN_FRACTURE_REFUSED = get_rule("beastcraft.talisman_fracture_refused_on_fractured_or_influenced")
TALISMAN_FRACTURE_UNIFORM = get_rule("beastcraft.talisman_fracture_uniform")
ASPECT_MODS = get_rule("beastcraft.aspect_mods")
ASPECT_NEEDS_OPEN_SUFFIX = get_rule("beastcraft.aspect_needs_open_suffix")

ANY_RARE_CREATURE = "any_rare_creature"  # the key of `recipe_beasts` for the rare beasts of any kind
CHAOS_ORB = "Chaos Orb"  # the price-file name the rare beasts are paid in
RARE_BEAST = "rare beast of any kind"  # the goods a recipe's rare beasts of any kind are, one unit (#1597)
RARE_BEAST_PRICE_WORDS = "a fixed price the planner sets: no price list holds them"
TALISMAN_TAG = "talisman"  # the tag of the Talisman bases (bases of the amulet class)
ASPECT_WORDS = {"avian": "Bird", "cat": "Cat", "crab": "Crab", "spider": "Spider"}  # the aspect as it reads in the id of its mod
ASPECT_LEVELS = (20, 30)


def recipe_resources(recipe: str, rare_creature_price: int = ANY_RARE_CREATURE_PRICE.value) -> Mapping[str, int]:
    """What one use of `recipe` consumes by price-file name: its named beasts, and the rare beasts as Chaos Orbs."""
    resources: dict[str, int] = {}
    for name, count in RECIPE_BEASTS.value[recipe].items():
        if name == ANY_RARE_CREATURE:
            resources[CHAOS_ORB] = count * rare_creature_price
        else:
            resources[name] = count
    return resources


class RareBeastFee:
    """A beast recipe whose rare beasts of any kind are paid as Chaos Orbs (`recipe_resources`): its `stand_ins` says so (#1518)."""

    rare_creature_price: int

    def stand_ins(self, data: GameData | None = None) -> Mapping[str, StandIn]:
        chaos = self.resources(data).get(CHAOS_ORB, 0)  # type: ignore[attr-defined]  (the recipe is an Action)
        if not chaos or self.rare_creature_price <= 0:
            return {}
        beasts = chaos // self.rare_creature_price
        return {CHAOS_ORB: StandIn(RARE_BEAST, beasts, float(self.rare_creature_price), RARE_BEAST_PRICE_WORDS)}


def aspect_mod_id(aspect: str, level: int) -> str:
    """The id of the suffix that grants the aspect at the level, read from `beastcraft.aspect_mods`."""
    word = ASPECT_WORDS[aspect]
    for mod_id, granted in ASPECT_MODS.value.items():
        if granted == level and mod_id.startswith(f"Grants{word}Aspect"):
            return mod_id
    raise ValueError(f"the claim beastcraft.aspect_mods holds no mod for the aspect {aspect} at level {level}")


def _is_talisman(data: GameData, item: Item) -> bool:
    base = data.base_items.get(item.base_id)
    return base is not None and TALISMAN_TAG in base.tags


@dataclass(frozen=True, eq=False)
class TalismanFractureOutcomes(FractureOutcomes):
    """One result per mod (that mod fractured) or per pair of mods (both fractured), all equally likely; `fractures` is True.

    `distribution` shows no new mod (every mod was on the item): the outcome of a result is the set of
    `(Fractured(label(mod)), count)` of the mods it fractured, the count adding up when two share a label.
    """

    def distribution(self, label: Callable[[Mod], Hashable]) -> Mapping[Outcome, Fraction]:
        shown: dict[Outcome, Fraction] = {}
        for chance, result in self.results:
            counts: dict[Hashable, int] = {}
            for entry in result.mods:
                if entry.fractured:
                    key = Fractured(label(self.data.mods[entry.mod_id]))
                    counts[key] = counts.get(key, 0) + 1
            outcome = frozenset(counts.items())
            shown[outcome] = shown.get(outcome, Fraction(0)) + chance
        return shown


@dataclass(frozen=True)
class TalismanFracture(RareBeastFee, Action):
    """The beast recipe that fractures one (`count` 1) or two (`count` 2) modifiers of a rare Talisman."""

    count: int
    rare_creature_price: int = ANY_RARE_CREATURE_PRICE.value

    def __post_init__(self) -> None:
        if self.count not in (1, 2):
            raise ValueError(f"a Talisman fracture takes one or two mods, not {self.count}")

    @property
    def _recipe(self) -> str:
        return "fracture_one_talisman" if self.count == 1 else "fracture_two_talisman"

    @property
    def _min_mods(self) -> int:
        return TALISMAN_FRACTURE.value["one" if self.count == 1 else "two"]

    def label(self, data: GameData | None = None) -> str:
        return "Beastcraft Fracture a Talisman Modifier" if self.count == 1 else "Beastcraft Fracture two Talisman Modifiers"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return recipe_resources(self._recipe, self.rare_creature_price)

    def reads(self, data: GameData) -> Reads:
        # As the Fracturing Orb: the count per side, and the pool weight a mod takes out of later draws (the family type of the junk).
        return Reads(junk=True, families=frozenset(), pool_weight=True, fractures=True)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        # It draws nothing, but the fractured copy of a mod is not a mod "named" in advance: `named` stays None.
        return Adds(draws=False, fractures=True)

    def fracture_picks(self) -> int:
        return self.count  # one result per mod, or per pair of distinct mods, fractured, all equally likely

    def refusal_by_count(self, data: GameData, item: Item) -> str | None:
        """Every refusal of the recipe: the rarity, a corruption, the influences, a fractured mod, the base and how many mods the item holds."""
        if item.rarity is not Rarity.RARE:
            return f"a Talisman fracture works on a rare item only, and this item is {item.rarity}"
        if item.corrupted:
            return "the item is corrupted, and a corrupted item takes no Talisman fracture"
        if item.influences or item.fractured_mods:
            return "a Talisman fracture cannot be used on an influenced item or on one that already has a fractured mod"
        if not _is_talisman(data, item):
            return f"the item is on {item.base_id}, which is not a Talisman base"
        if len(item.mods) < self._min_mods:
            return f"fracturing {self.count} mod(s) needs a Talisman with at least {self._min_mods} mods, and this item has {len(item.mods)}"
        return None

    def outcomes(self, data: GameData, item: Item) -> TalismanFractureOutcomes:
        """The outcomes of the recipe on `item`: one result per mod, or per pair of distinct mods, fractured.

        Raises `NotApplicableError` for an item that is not rare, is corrupted, is influenced, has a
        fractured mod, is not on a Talisman base, or has fewer mods than the recipe needs (4, or 6 for
        two). Every explicit mod counts, crafted mods and metamods included.
        """
        reason = self.refusal_by_count(data, item)
        if reason is not None:
            raise NotApplicableError(reason)
        indices = range(len(item.mods))
        picks = [(index,) for index in indices] if self.count == 1 else list(combinations(indices, 2))
        share = Fraction(1, len(picks))
        results = tuple(
            (share, item.changed(data, mods=tuple(replace(m, fractured=index in pick) for index, m in enumerate(item.mods))))
            for pick in picks
        )
        return TalismanFractureOutcomes(data, item, results)


@kind("talisman-fracture", order=83)
def _talisman_fractures(data: GameData, item: Item):
    if item.rarity is Rarity.RARE and _is_talisman(data, item):
        yield TalismanFracture(1)
        yield TalismanFracture(2)


@dataclass(frozen=True)
class AspectBeast(RareBeastFee, Action):
    """The beast recipe that adds the suffix granting an aspect skill, at level 20 or (with The Black Mórrígan) 30."""

    aspect: str
    level: int
    rare_creature_price: int = ANY_RARE_CREATURE_PRICE.value

    def __post_init__(self) -> None:
        if self.aspect not in ASPECT_WORDS:
            raise ValueError(f"the aspect must be one of {sorted(ASPECT_WORDS)}, not {self.aspect!r}")
        if self.level not in ASPECT_LEVELS:
            raise ValueError(f"the aspect level must be one of {ASPECT_LEVELS}, not {self.level!r}")

    @property
    def mod_id(self) -> str:
        return aspect_mod_id(self.aspect, self.level)

    def label(self, data: GameData | None = None) -> str:
        return f"Beastcraft Aspect of the {self.aspect.capitalize()} (level {self.level})"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return recipe_resources(f"aspect_{self.aspect}_{self.level}", self.rare_creature_price)

    def _mod(self, data: GameData) -> Mod:
        mod = data.mods.get(self.mod_id)
        if mod is None:
            raise ValueError(f"the aspect {self.mod_id} is not a mod in the game data")
        return mod

    def reads(self, data: GameData) -> Reads:
        """The craft is refused when an aspect (the family `GrantedSkill`) is on the item, so it tells that family apart."""
        return Reads(junk=True, families=frozenset(self._mod(data).families), block_invariant=True)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        # an ordinary explicit mod, not a crafted one: the domain of the aspect suffixes is `item`
        return Adds(named=frozenset({self.mod_id}), crafted=False, draws=False, wanted_only=True)

    def outcomes(self, data: GameData, item: Item) -> Finite:
        """The outcome of the recipe on `item`: the aspect suffix added at its lowest values, with probability 1.

        Raises `OutOfScopeError` for a normal or magic item (no admitted rule says what the recipe does
        there) and `NotApplicableError` for a corrupted item, one with no free suffix, or one that holds
        an aspect already (the family `GrantedSkill`). There is no item level gate.
        """
        mod = self._mod(data)
        base = data.base_items.get(item.base_id)
        if base is None or base.domain != mod.domain:
            raise NotApplicableError(f"the aspect {self.mod_id} is of domain {mod.domain} and does not fit the base {item.base_id}")
        if item.rarity is not Rarity.RARE:
            raise OutOfScopeError(
                f"the item is {item.rarity.value}, and the model has no rule for what an aspect craft does to it",
                detail=f"the item is {item.rarity}; no admitted rule says what an aspect craft does to it",
            )
        if item.corrupted:
            raise NotApplicableError("the item is corrupted, and a corrupted item takes no aspect craft")
        side = Side(mod.generation_type)
        if item.free_slots(data, side) <= 0:
            raise NotApplicableError(f"the item has no free {side.value} slot for the aspect {self.mod_id}")
        if item.blocks(data, mod):
            raise NotApplicableError(f"the item holds a mod that shares a family with the aspect {self.mod_id}")
        low = tuple(min(stat.min, stat.max) for stat in mod.stats)
        added = item.add_mod(data, ExplicitMod(mod.id, low, crafted=False))
        return Finite(data, item, ((Fraction(1), added),))


@kind("aspect-beast", order=84)
def _aspect_beasts(data: GameData, item: Item):
    if item.rarity is not Rarity.RARE:
        return
    base = data.base_items.get(item.base_id)
    for aspect in ASPECT_WORDS:
        for level in ASPECT_LEVELS:
            mod = data.mods.get(aspect_mod_id(aspect, level))
            if mod is not None and base is not None and base.domain == mod.domain:  # equipment only: a jewel or a flask takes no aspect mod
                yield AspectBeast(aspect, level)
