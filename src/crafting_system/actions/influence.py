"""The influence crafts of a single item: the six influenced Exalted Orbs, the Orb of Dominance and the beast influence recipes
(ticket #154, rules of research ticket #86 and grill B2, ADR-0030; claims `influence.*`, `dominance.*` and `influence_beast.*`).

* `InfluencedExaltedOrb(influence)` (Shaper's, Elder's, Crusader's, Hunter's, Redeemer's, Warlord's): adds its influence and one
  mod of that influence to a rare item of item level 68 or more that has an open slot. The mod is drawn through the shared add
  (item level, family exclusion, side capacity, spawn weights, the lock and Attack/Caster metamods) but only among the mods of the
  orb's influence. Refused on any influenced item (the orb's own influence included), on a fractured item and on one with an
  Eldritch implicit.
* `OrbOfDominance`: on a magic or rare body armour, boots, gloves or helmet with at least two influenced mods, removes one
  influenced mod and upgrades another by one tier (a top-tier mod becomes its Elevated version, `data/elevated.json`; an Elevated
  mod is rerolled). Both picks are uniform, the removal first, so each ordered pair has chance 1/(n(n-1)). A side that
  `Prefixes` / `Suffixes Cannot Be Changed` locks is left out of both picks; the Attack and Caster metamods are ignored.
* `BeastInfluenceRecipe(influence)`: the six beast recipes "Add a Mod to a <influence> Item", on a rare item that has the influence. They
  add one mod as a plain Exalted Orb does on that item: from its whole pool (its base's mods and the mods of its influences, each at its
  weight), not from the influence's mods only (Maxroll's Beastcrafting Guide, 2025-06-13: "It is functionally the same as an Exalted Orb.
  It does not guarantee an influenced modifier", #1538); one secondary source, so the claim keeps its approximate mark.

Each answers with an exact list or pool draw. The influenced Exalted Orbs are a planner kind since #818 (a beta method, batch B2, OR-37): a
goal built from a target names an influenced mod by its family and tier, as any mod, and the plan offers the six orbs by default (OR-41). The
offers' floors class the orb TERMINAL (`planner/_offer_kinds`: it reads the implicits and changes the influences, so it leaves the start's
shape), so its lower bound in the envelope search is its price. The Orb of Dominance is a planner kind since #1195 (batch B2, OR-37),
offered by default (OR-41): a goal names the next tier of an influenced mod by its family and tier, and an Elevated mod by `mod:` (it has no
natural tier); the offers' floors class it TERMINAL too (it reads the junk and the influenced mods and adds a mod it does not name), so its
lower bound is its price. The beast recipes are a planner kind since #1196 (batch B2, OR-37), offered by default (OR-41): they keep every
mod and add one mod drawn from the item's whole pool (#1538), and their class declares that draw for a shape that holds the influence
(`added_draw`), so the offers' floors class them ADD there, with the bound of one added mod; a shape without the influence refuses them, and
as additions that keep every mod (`Reads.variants`, #1571) they are set aside on it (`_raised_add`, #973). The answer names their approximate claim (`influence_beast.adds_a_mod_of_that_influence`). The compressed state tells
the influenced mods apart where Dominance reads them and keeps the Elevated tier since ticket #155 (below). A mod an action puts on the item is
rolled at its lowest values (`Finite`), as for every action that lists its results.

The influence crafts (`influence.py`, ticket #154, ADR-0030): `InfluencedExaltedOrb(Influence.SHAPER)` and its five siblings add the influence and one mod of
that influence (an `Outcomes` over the pool `influence_pool(data, item, influence)`; refused on an influenced, fractured or Eldritch-implicit item, below item level
68, and when no mod is legal); `OrbOfDominance()` removes one influenced mod and upgrades another (a `Finite`, each ordered pair of the n influenced mods on
unlocked sides 1/(n(n-1)); a top-tier mod becomes its Elevated version from `data/elevated.json`); `BeastInfluenceRecipe(Influence.SHAPER)` adds one mod of the item's whole
pool, as an Exalted Orb, to an item that has the influence (one secondary source, approximate, #1538). The orbs are a planner kind since #818, Dominance since #1195, the recipes since #1196.

The compressed state (ticket #155, ADR-0030 amendment). `OrbOfDominance` declares `Reads.influenced` (an Awakener's Orb does too): the state then tells
each influence mod of the item's influences apart by MOD (the kind `$<mod id>`), because the families of the data hold ordinary and influence mods
together and the result depends on which mod it is (its next tier, its Elevated version, whether it is one at all); the other mods stay as the
actions that read them ask (by side for Dominance alone). An Elevated mod is an influence mod (weight 0 on the influence tag) and has no natural tier (the item stores none, #484): the judgement of a requirement
reads the data, and an Elevated mod is in no tier table. The
influenced Exalted Orb only puts influence mods on the item and the beast recipe a mod of the item's pool; they declare nothing new; layer 1 passes for them, for the orb
and for the Awakener's Orb on every item they reach together (`tests/test_abstraction_dominance.py`).

Memory Strands (ticket #286, ADR-0041 and its amendments; the declarations are `strand_use`, their claims `strand_claims`, and neither is among `claims()`):

* `InfluencedExaltedOrb` declares what the plain Exalted Orb declares: its draw cuts (the pool `influence_pool` is built with `cut=self.cut_of(data, item)`)
  and it spends a uniform number on 0 to a ceiling that follows the mods on the item before the craft, 16, 22, 26, 32, 34, 38 for 0 to 5
  (claim `memory_strands.spend_exalted_by_mod_count`; the wiki lists the influenced Exalted Orbs with the Exalted Orb).
* `OrbOfDominance` declares no cut and no spend (claim `memory_strands.cut_follows_spend_table`, `approximate`). No source speaks of the Orb of
  Dominance and strands: the evidence is that the wiki's spend list is closed and does not name it, and that the emulator's spend table has no row
  for it, which is where it cuts. It also draws nothing from a tier table: it removes one influenced mod and moves another to the next tier or to Elevated.
* `BeastInfluenceRecipe` declares no cut and no spend (claims `memory_strands.not_spent_by`, `memory_strands.cut_follows_spend_table`): the wiki says
  Beastcrafting does not consume strands. It draws as an Exalted Orb, but without its cut: the pool is built without one.
"""

import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from types import ModuleType

from crafting_system.data import GameData, Mod
from crafting_system.data.elevated import is_elevated, load_elevated
from crafting_system.items import ExplicitMod, Influence, Item, Rarity, Side
from crafting_system.items.words import mod_words
from crafting_system.rules import Rule, get_rule

from . import add, metamods, outcomes, pool
from .add import add_one_mod, refuse_if_nothing_to_draw
from .beasts import ANY_RARE_CREATURE, ANY_RARE_CREATURE_PRICE, CHAOS_ORB, RareBeastFee
from .catalog import kind, listing_gap
from .contract import Action, AddedDraw, Adds, Reads
from .cut import Cut
from .errors import NotApplicableError, OutOfScopeError
from .finite import Finite
from .harvest_influence import influence_spawn_test
from .metamods import locked_sides, on_locked_side
from .outcomes import Outcomes
from .pool import INFLUENCE_TAGS, PoolFamily, build_pool, item_tags, tiers_of
from .rolls import roll_values
from .strand_use import CUT_FOLLOWS_SPEND_TABLE, NOT_SPENT_BY, SPEND_EXALTED, SpendLaw, StrandUse

__all__ = [
    "BeastInfluenceRecipe",
    "InfluencedExaltedOrb",
    "OrbOfDominance",
    "beast_recipe_resources",
    "influence_pool",
]

EXALT_ADDS_INFLUENCE_AND_ONE_MOD = get_rule("influence.exalt_adds_influence_and_one_mod")
EXALT_REFUSED_ON_INFLUENCED = get_rule("influence.exalt_refused_on_influenced_item")
EXALT_REFUSED_ON_FRACTURED = get_rule("influence.exalt_refused_on_fractured_item")
EXALT_REFUSED_ON_ELDRITCH_IMPLICIT = get_rule("influence.exalt_refused_on_eldritch_implicit")
EXALT_RARE_WITH_OPEN_SLOT = get_rule("influence.exalt_rare_with_open_slot")
EXALT_MIN_ITEM_LEVEL = get_rule("influence.exalt_min_item_level")
EXALT_DRAWS_FROM_THAT_INFLUENCE = get_rule("influence.exalt_draws_from_that_influence_only")
EXALT_CATALYST_IGNORED = get_rule("influence.exalt_catalyst_quality_ignored")
EXALT_RESPECTS_METAMODS = get_rule("influence.exalt_respects_metamods")
EXALT_REFUSED_ON_CORRUPTED = get_rule("influence.exalt_refused_on_corrupted")
EXALT_REFUSED_WITHOUT_LEGAL_MOD = get_rule("influence.exalt_refused_without_legal_mod")
EXALT_COST = get_rule("influence.cost")
EXALT_CONQUEROR_TYPE_BLOCKS = get_rule("influence.exalt_conqueror_respects_type_blocks_since_3_9_2c")
INFLUENCE_STAYS_ON_THE_ITEM = get_rule("influence.state_is_on_the_item")
ONE_INFLUENCE_TWO_BY_AWAKENER = get_rule("influence.one_normally_two_by_awakener")

DOMINANCE_GATE = get_rule("dominance.gate")
DOMINANCE_REMOVES_ONE_UPGRADES_ANOTHER = get_rule("dominance.removes_one_upgrades_another")
DOMINANCE_PICKS_UNIFORM = get_rule("dominance.picks_uniform_remove_first")
DOMINANCE_UPGRADE = get_rule("dominance.upgrade_next_tier_top_becomes_elevated")
DOMINANCE_UPGRADE_IGNORES_ITEM_LEVEL = get_rule("dominance.upgrade_ignores_item_level")
DOMINANCE_ELEVATED_STEP_NO_ITEM_LEVEL = get_rule("dominance.elevated_step_has_no_item_level")
DOMINANCE_ELEVATED_ONLY_BY_DOMINANCE = get_rule("dominance.elevated_mods_only_by_dominance")
DOMINANCE_LOCKS = get_rule("dominance.respects_side_locks_ignores_type_blocks")
DOMINANCE_ELEVATED_MAPPING = get_rule("dominance.elevated_mapping_is_coe_table")
DOMINANCE_ELEVATED_MAPPING_POEDB = get_rule("dominance.elevated_mapping_poedb")
DOMINANCE_REFUSED_ON_CORRUPTED = get_rule("dominance.refused_on_corrupted")
DOMINANCE_NEVER_FRACTURED = get_rule("dominance.influenced_item_is_never_fractured")
DOMINANCE_COST = get_rule("dominance.cost")
INFLUENCED_MODS = get_rule("harvest_reforge.influence_mod_is_influence_spawn")

BEAST_RECIPES = get_rule("influence_beast.recipes")
BEAST_USES_ITEM_LEVEL = get_rule("influence_beast.uses_item_level")
BEAST_ADDS_A_MOD_OF_THAT_INFLUENCE = get_rule("influence_beast.adds_a_mod_of_that_influence")
BEAST_REFUSED_ON_CORRUPTED = get_rule("influence_beast.refused_on_corrupted")
EXALTED_ADDS_ONE_MOD = get_rule("exalted_orb.adds_one_mod")  # the recipe draws as an Exalted Orb (#1538)

ONE, ZERO = Fraction(1), Fraction(0)
MIN_INFLUENCED_MODS = 2  # the Orb of Dominance removes one influenced mod and upgrades another
MAX_INFLUENCES = 2  # an item holds one influence, or two from an Awakener's Orb (`influence.one_normally_two_by_awakener`)
WORDS = {influence: influence.value.capitalize() for influence in Influence}  # Shaper, Elder, ... as the orbs and recipes read


def _claims_of(own: Iterable[Rule], *helpers: ModuleType) -> frozenset[str]:
    """The ids of the rules `own` and of the rules held as constants by the `helpers`: what an answer that uses the action reads."""
    return frozenset(rule.id for rule in own) | frozenset(
        value.id for module in helpers for value in vars(module).values() if isinstance(value, Rule)
    )


def _low(mod: Mod) -> tuple[int, ...]:
    return tuple(min(stat.min, stat.max) for stat in mod.stats)


def influence_tag(data: GameData, item: Item, influence: Influence) -> str:
    """The spawn tag of `influence` on the item class of `item`, such as `helmet_shaper` (`affix_pool.influence_tags`).

    Raises `OutOfScopeError` for an item class with no admitted class key (jewels and flasks take no influence).
    """
    base = data.base_items.get(item.base_id)
    class_key = None if base is None else INFLUENCE_TAGS.value["classes"].get(base.item_class)
    if class_key is None:
        raise OutOfScopeError(
            f"the item class ({'unknown' if base is None else base.item_class}) takes no influence in the model, so the influence mods of its pool are not modelled",
            detail=(
                f"the item class ({'unknown' if base is None else base.item_class}) has no admitted influence class key, "
                "so the influence mods of its pool are not modelled"
            ),
        )
    return f"{class_key}_{INFLUENCE_TAGS.value['influences'][influence.value]}"


def influence_pool(data: GameData, item: Item, influence: Influence, cut: Cut | None = None) -> tuple[PoolFamily, ...]:
    """The mods that one more draw on `item` can add from `influence` alone, grouped by family.

    `item` has the influence (its tag is among the tags of the spawn weights). A mod belongs to the influence when the first
    entry of its spawn weights that the item has is the influence's tag, the test of `harvest_reforge.influence_mod_is_influence_spawn`;
    it is then drawn at that weight, through the item level gate, the families on the item, and the Attack/Caster metamods.

    `cut` is the tier cut of the draw (ADR-0040; None: no cut). `build_pool` makes it on the mods the level gate admits for the tags of `item`,
    which include the influence's tag, before the influence test above: a tier table is the mods of one type among those, and the influence
    keeps its weights from what is left. The strand count of the cut is the one the caller put in the `Cut`: the item's count before the craft.
    """
    tag, tags = influence_tag(data, item, influence), item_tags(data, item)

    def decided_by_the_influence(mod: Mod) -> Fraction:
        return ONE if next((entry.tag for entry in mod.spawn_weights if entry.tag in tags), None) == tag else ZERO

    return build_pool(data, item, factor=decided_by_the_influence, cut=cut)


def _draw_one(data: GameData, retained: Item, influence: Influence, what: str, cut: Cut | None = None) -> Outcomes:
    """One more mod of `influence` on `retained`, which keeps every mod it has and holds the influence; refused when none is legal.

    `cut` is the tier cut of the draw (None: the pool is not cut), made by the caller from the item the craft was used on.
    """
    pool_ = influence_pool(data, retained, influence, cut)
    refuse_if_nothing_to_draw(data, retained, pool_, what)
    return Outcomes(data, retained, pool_, {len(retained.mods) + 1: ONE}, None)


# --- the six influenced Exalted Orbs -------------------------------------------------------------------------------


@dataclass(frozen=True)
class InfluencedExaltedOrb(Action):
    """One Shaper's, Elder's, Crusader's, Hunter's, Redeemer's or Warlord's Exalted Orb."""

    influence: Influence

    def __post_init__(self) -> None:
        if not isinstance(self.influence, Influence):
            raise ValueError(f"the influence of an influenced Exalted Orb must be an Influence, not {self.influence!r}")

    def label(self, data: GameData | None = None) -> str:
        return f"{WORDS[self.influence]}'s Exalted Orb"

    def strand_use(self, data: GameData | None = None) -> StrandUse:
        # ADR-0041 table, "the Exalted Orb and the influenced Exalted Orbs (ADR-0030)": the draw cuts, and the ceiling follows the explicit mods on
        # the item before the craft, 16, 22, 26, 32, 34, 38 for 0 to 5; the same declaration as `ExaltedOrb`
        by_mods = SPEND_EXALTED.value["ceiling_by_mods_before"]
        return StrandUse.cutting(SpendLaw.by_mods(*(by_mods[count] for count in sorted(by_mods))), SPEND_EXALTED)

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return {EXALT_COST.value[self.influence.value]: 1}

    def reads(self, data: GameData) -> Reads:
        # The families on the item decide which mods of the influence are out of the pool, and the pool is that of the new influence,
        # which the state's family types (made for the influences the item has now) do not cover: every family is told apart. The
        # orb is refused on an item with an Eldritch implicit.
        return Reads(junk=True, families=None, pool_weight=False, implicits=True)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds(named=None, draws=True)

    def claims(self, data: GameData | None = None) -> frozenset[str]:
        own = (
            EXALT_ADDS_INFLUENCE_AND_ONE_MOD, EXALT_REFUSED_ON_INFLUENCED, EXALT_REFUSED_ON_FRACTURED, EXALT_REFUSED_ON_ELDRITCH_IMPLICIT,
            EXALT_RARE_WITH_OPEN_SLOT, EXALT_MIN_ITEM_LEVEL, EXALT_DRAWS_FROM_THAT_INFLUENCE, EXALT_CATALYST_IGNORED,
            EXALT_RESPECTS_METAMODS, EXALT_CONQUEROR_TYPE_BLOCKS, EXALT_REFUSED_ON_CORRUPTED, EXALT_REFUSED_WITHOUT_LEGAL_MOD, EXALT_COST,
            INFLUENCE_STAYS_ON_THE_ITEM, ONE_INFLUENCE_TWO_BY_AWAKENER,
        )
        return _claims_of(own, add, pool, outcomes, metamods)

    def outcomes(self, data: GameData, item: Item) -> Outcomes:
        """The outcomes of using the orb on `item`: its influence, and one more mod of that influence.

        Raises `NotApplicableError` for an item that is not rare, is corrupted, already has an influence, has a fractured mod or an
        Eldritch implicit, is below item level 68, has no open slot, or for which no mod of the influence is legal;
        `OutOfScopeError` for an item class that takes no influence (a jewel).
        """
        what = self.label()
        if item.rarity is not Rarity.RARE:
            raise NotApplicableError(f"{what} works on a rare item only, and this item is {item.rarity}")
        if item.corrupted:
            raise NotApplicableError(f"the item is corrupted, and a corrupted item takes no {what}")
        if item.influences:
            raise NotApplicableError(f"{what} cannot be used on an item that already has an influence")
        if item.fractured_mods:
            raise NotApplicableError(f"{what} cannot be used on an item with a fractured mod")
        if item.eldritch_implicits(data):
            raise NotApplicableError(f"{what} cannot be used on an item with an Eldritch implicit")
        if item.item_level < EXALT_MIN_ITEM_LEVEL.value:
            raise NotApplicableError(
                f"{what} needs item level {EXALT_MIN_ITEM_LEVEL.value} (no mod of an influence can roll below it), and this item is level {item.item_level}"
            )
        retained = item.changed(data, influences=frozenset({self.influence}))
        # The cut is made on the pool of `retained`, which holds the new influence, so the tier tables it counts are those the pool admits for that
        # influence at this item level. Its strand count is the one `item` has before the craft (`changed` keeps it, so `Cut.of(retained)` is the same
        # cut); the spend comes after it.
        return _draw_one(data, retained, self.influence, what, self.cut_of(data, item))


@kind("influenced-exalted-orb", order=76, reads_item_state_while_not_planner="any")  # it reads the implicits: refused on an Eldritch implicit
def _influenced_exalted_orbs(data: GameData, item: Item):
    # The catalog is asked once, for the start item. A normal or magic item becomes rare on the way (an essence, a Regal Orb), so the orbs are
    # listed for it too (they were listed for a rare item only before #818). What no later item of a plan loses is checked here, so they are
    # not offered where they can never act: an influence, a fractured mod, corruption and an item level under 68 stay for good (an Eldritch
    # implicit and the rarity can change, and are `outcomes`'s refusals).
    if item.influences or item.fractured_mods or item.corrupted or item.item_level < EXALT_MIN_ITEM_LEVEL.value:
        return
    try:  # an item class with no influence class key (a jewel, a flask) has no influence pool in the model: a model gap, said (#511)
        influence_tag(data, item, Influence.SHAPER)
    except OutOfScopeError as error:
        listing_gap(error)
        return
    for influence in Influence:
        yield InfluencedExaltedOrb(influence)


# --- the Orb of Dominance ------------------------------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class DominanceResults(Finite):
    """The results of an Orb of Dominance, whose `sample` rolls the values of the mod it upgrades (#993): the next tier it puts on (a new mod,
    like any modifier, `affix_pool.values_uniform_integers`) and the Elevated mod it picks (`dominance.upgrade_next_tier_top_becomes_elevated`),
    uniformly over the integers of each stat, as the kernel spreads them under a roll limit. The exact results show both at their lowest values."""

    def sample(self, rng: random.Random) -> Item:
        index = rng.choices(range(len(self.results)), weights=[float(chance) for chance, _ in self.results])[0]
        result = self.results[index][1]
        held = {(entry.mod_id, entry.fractured, entry.crafted) for entry in self.given.mods}
        rolled = self.rerolled_each[index] if self.rerolled_each else self.rerolled
        mods = tuple(
            replace(entry, values=roll_values(rng, self.data.mods[entry.mod_id]))
            if (entry.mod_id, entry.fractured, entry.crafted) not in held or entry.mod_id in rolled
            else entry
            for entry in result.mods
        )
        return result.changed(self.data, mods=mods)


@dataclass(frozen=True)
class OrbOfDominance(Action):
    """One Orb of Dominance.

    `elevated` are the `(top-tier mod id, Elevated mod id)` pairs the orb knows; None (the default) takes the committed mapping
    of `data/elevated.json`, which holds for the export it was made for and for no other.
    """

    elevated: tuple[tuple[str, str], ...] | None = None

    def label(self, data: GameData | None = None) -> str:
        return "Orb of Dominance"

    def strand_use(self, data: GameData | None = None) -> StrandUse:
        # ADR-0041 table: no cut, no spend, `approximate`. No source speaks of the Orb of Dominance and strands: the wiki's spend list is closed and
        # does not name it, and the emulator's table has no row for it (`memory_strands.cut_follows_spend_table`). Nothing is drawn from a tier
        # table either: it removes one influenced mod and moves another to the next tier or to Elevated.
        return StrandUse.untouched(CUT_FOLLOWS_SPEND_TABLE)

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return dict(DOMINANCE_COST.value)

    def reads(self, data: GameData) -> Reads:
        # Which mods are influenced, and which mod each is (its tier, its Elevated version), decide the result; nothing else of the junk does, it only
        # counts by side. The state tells the influence mods apart by mod (`influenced`), but
        # for the groups whose upgrades stay inside (`influence_alike`, #1238). The side locks are crafted mods of the item, which a state
        # always holds.
        return Reads(junk=True, families=frozenset(), pool_weight=False, influenced=True)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        # It removes one mod and puts the next tier of another on the item: a mod it does not name in advance. Under a roll limit the kernel rolls
        # the new tier by its law and the Elevated mod it rerolls by the law of its slot (#993), so it no longer declares `rolls_unfollowed` (#1195).
        return Adds(named=None, draws=False)

    def claims(self, data: GameData | None = None) -> frozenset[str]:
        own = (
            DOMINANCE_GATE, DOMINANCE_REMOVES_ONE_UPGRADES_ANOTHER, DOMINANCE_PICKS_UNIFORM, DOMINANCE_UPGRADE,
            DOMINANCE_UPGRADE_IGNORES_ITEM_LEVEL, DOMINANCE_ELEVATED_STEP_NO_ITEM_LEVEL, DOMINANCE_ELEVATED_ONLY_BY_DOMINANCE,
            DOMINANCE_LOCKS, DOMINANCE_ELEVATED_MAPPING, DOMINANCE_ELEVATED_MAPPING_POEDB, DOMINANCE_REFUSED_ON_CORRUPTED, DOMINANCE_NEVER_FRACTURED, DOMINANCE_COST,
            INFLUENCED_MODS, INFLUENCE_TAGS, INFLUENCE_STAYS_ON_THE_ITEM, ONE_INFLUENCE_TWO_BY_AWAKENER,
        )
        return _claims_of(own, metamods)

    def influence_alike(self, data: GameData, item: Item, mods: tuple[Mod, ...]) -> bool:
        """Alike when the upgrade of each of `mods` is known and is one of `mods` (#1238): both picks are uniform over the influenced mods, so
        which mod of the group a slot holds changes only which mod of the group the result holds there. A mod whose upgrade the data cannot
        name (`OutOfScopeError`) refuses where the others do not, so its group is kept apart by mod."""
        ids = {mod.id for mod in mods}
        tiers = tiers_of(data, item)
        for mod in mods:
            try:
                upgraded = self._upgraded(data, item, ExplicitMod(mod.id, _low(mod)), tiers)
            except OutOfScopeError:
                return False
            if upgraded.mod_id not in ids:
                return False
        return True

    def _elevated_of(self, data: GameData) -> Mapping[str, str]:
        return dict(self.elevated) if self.elevated is not None else load_elevated().for_data(data)

    def _upgraded(self, data: GameData, item: Item, entry: ExplicitMod, tiers: Mapping[str, int]) -> ExplicitMod:
        """`entry` one tier better (a top-tier mod: its Elevated version; an Elevated mod: itself), at the lowest values of the new mod.

        The next tier is a mod of the held mod's own influence: on an item with two influences, two mods of one type can both
        spawn (Elder's and Crusader's maximum Mana), and the next tier of an Elder mod is never the other influence's mod. The
        tier is the data's (`tiers_of`); the item stores none.
        """
        mod = data.mods[entry.mod_id]
        if is_elevated(mod):
            return ExplicitMod(mod.id, _low(mod))
        if mod.id not in tiers:
            raise OutOfScopeError(
                f"the influenced mod {mod_words(mod)} has no tier on this item, so its upgrade is not modelled",
                detail=f"the influenced mod {mod.id} has no tier on this item, so its upgrade is not modelled",
            )
        held_tags = frozenset(item_tags(data, item))

        def decided_by(other: Mod) -> str | None:
            return next((spawn.tag for spawn in other.spawn_weights if spawn.tag in held_tags), None)

        chain = [
            other for other in map(data.mods.__getitem__, tiers)
            if (other.type, other.generation_type, other.domain) == (mod.type, mod.generation_type, mod.domain)
            and decided_by(other) == decided_by(mod)
        ]
        better = [other for other in chain if other.required_level > mod.required_level]
        if not better:
            elevated_id = self._elevated_of(data).get(mod.id)
            if elevated_id is None or elevated_id not in data.mods:
                raise OutOfScopeError(
                    f"{mod_words(mod)} is a top-tier mod and no Elevated version of it is known for data version {data.version}",
                    detail=(
                        f"{mod.id} is a top-tier mod and no Elevated version of it is known for data version {data.version} "
                        "(dominance.elevated_mapping_is_coe_table; `python -m crafting_system.data elevated` lists what it could not link)"
                    ),
                )
            return ExplicitMod(elevated_id, _low(data.mods[elevated_id]))
        level = min(other.required_level for other in better)
        next_tier = [other for other in better if other.required_level == level]
        if len(next_tier) != 1:
            raise OutOfScopeError(
                f"the next tier of {mod_words(mod)} is ambiguous: several mods share the next required level",
                detail=f"the next tier of {mod.id} is ambiguous ({', '.join(sorted(other.id for other in next_tier))} share required level {level})",
            )
        # the chain only picks the mod; its tier is the data's, the item stores none
        return ExplicitMod(next_tier[0].id, _low(next_tier[0]))

    def outcomes(self, data: GameData, item: Item) -> Finite:
        """The outcomes of using the orb on `item`: one result per ordered pair (removed, upgraded) of influenced mods, each 1/(n(n-1)).

        An influenced mod is one the item's influence tags decide (`harvest_reforge.influence_mod_is_influence_spawn`); the n of them
        on an unlocked side are the candidates of both picks. A mod an Elevated mod already is stays the same mod (its values are
        rerolled, which this list does not show). Raises `NotApplicableError` for a normal or corrupted item, a class that is no body
        armour, boots, gloves or helmet, and fewer than two influenced mods; `OutOfScopeError` for an influenced item with a fractured
        mod or a candidate whose upgrade the data cannot name (a top-tier mod with no known Elevated version).
        """
        if item.rarity is Rarity.NORMAL:
            raise NotApplicableError("an Orb of Dominance works on a magic or rare item only, and this item is normal")
        if item.corrupted:
            raise NotApplicableError("the item is corrupted, and a corrupted item takes no Orb of Dominance")
        item_class = data.base_items[item.base_id].item_class
        if item_class not in DOMINANCE_GATE.value:
            raise NotApplicableError(f"an Orb of Dominance works on body armour, boots, gloves and helmets only, and this item is a {item_class}")
        if item.influences and item.fractured_mods:
            raise OutOfScopeError(
                "an influenced item with a fractured mod does not exist in the game",
                detail="an influenced item with a fractured mod does not exist in the game (dominance.influenced_item_is_never_fractured)",
            )
        locked = locked_sides(data, item)
        is_influenced = influence_spawn_test(data, item)
        eligible = [
            entry for entry in item.mods if not on_locked_side(data, entry, locked) and is_influenced(data.mods[entry.mod_id])
        ]
        if len(eligible) < MIN_INFLUENCED_MODS:
            raise NotApplicableError(
                f"an Orb of Dominance needs {MIN_INFLUENCED_MODS} influenced mods on a side that is not locked, and this item has {len(eligible)}"
            )
        tiers = tiers_of(data, item)
        upgraded = {entry.mod_id: self._upgraded(data, item, entry, tiers) for entry in eligible}
        share = Fraction(1, len(eligible) * (len(eligible) - 1))
        results = []
        rerolled = []
        for removed in eligible:
            for chosen in eligible:
                if chosen is removed:
                    continue
                mods = tuple(
                    upgraded[entry.mod_id] if entry is chosen else entry for entry in item.mods if entry is not removed
                )
                results.append((share, item.changed(data, mods=mods)))
                # an Elevated mod that is picked keeps its mod and has its values rolled afresh: the result shows it at its lowest values, and
                # the kernel rolls it by its law (`Fixed.rerolled`, #993); an Elevated mod the orb does not pick keeps its values
                rerolled.append(frozenset({chosen.mod_id}) if is_elevated(data.mods[chosen.mod_id]) else frozenset())
        return DominanceResults(data, item, tuple(results), rerolled_each=tuple(rerolled))


@kind("orb-of-dominance", order=77)
def _orb_of_dominance(data: GameData, item: Item):
    # The catalog is asked once, for the start item (as for the influenced Exalted Orbs, #818): a normal or magic item becomes rare on the
    # way, and an item with no influence takes one from an influenced Exalted Orb (item level 68 or more, no fractured mod), after which its
    # influenced mods are drawn like any other. What no later item of a plan loses is checked here, so the orb is not offered where it can
    # never act: the class, corruption, a fractured mod (an influenced item never holds one) and, with no influence, an item level under 68.
    # The rarity and the count of influenced mods change on the way, and are `outcomes`'s refusals.
    if data.base_items[item.base_id].item_class not in DOMINANCE_GATE.value or item.corrupted or item.fractured_mods:
        return
    if item.influences or item.item_level >= EXALT_MIN_ITEM_LEVEL.value:
        yield OrbOfDominance()


# --- the beast influence recipes -----------------------------------------------------------------------------------


def beast_recipe_resources(influence: Influence, rare_creature_price: int = ANY_RARE_CREATURE_PRICE.value) -> Mapping[str, int]:
    """What one use of the recipe of `influence` consumes by price-file name: its beasts, and the rare beasts as Chaos Orbs."""
    resources: dict[str, int] = {}
    for name, count in BEAST_RECIPES.value[influence.value].items():
        if name == ANY_RARE_CREATURE:
            resources[CHAOS_ORB] = count * rare_creature_price
        else:
            resources[name] = count
    return resources


@dataclass(frozen=True)
class BeastInfluenceRecipe(RareBeastFee, Action):
    """The beast recipe "Add a Mod to a <influence> Item": one more mod, drawn from the item's whole pool as an Exalted Orb draws (#1538)."""

    influence: Influence
    rare_creature_price: int = ANY_RARE_CREATURE_PRICE.value

    def __post_init__(self) -> None:
        if not isinstance(self.influence, Influence):
            raise ValueError(f"the influence of a beast influence recipe must be an Influence, not {self.influence!r}")

    def label(self, data: GameData | None = None) -> str:
        return f"Beastcraft Add a Mod to a {WORDS[self.influence]} Item"

    def strand_use(self, data: GameData | None = None) -> StrandUse:
        # ADR-0041 table: beast crafts neither cut nor spend (wiki: strands are not consumed by Beastcrafting; the emulator has no spend row for them)
        return StrandUse.untouched(NOT_SPENT_BY, CUT_FOLLOWS_SPEND_TABLE)

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return beast_recipe_resources(self.influence, self.rare_creature_price)

    def reads(self, data: GameData) -> Reads:
        # As an Exalted Orb reads (#1571): since #1538 the recipe draws one mod of the item's whole pool, less the families held, exactly as
        # an Exalted Orb does and keeps every mod, so the pure junk on the item matters to it only by the pool weight it takes out. That is the
        # `EXTREMES` argument of `abstraction._pattern` (one draw by pool weight); reading every family apart (`Mode.ALL`) told apart members
        # whose outcomes are the same, 520,707 kernels against 9,123 on R14's fourth group (H54).
        return Reads.adding(variants=True)

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds(named=None, draws=True)

    def added_draw(self, data: GameData, item: Item) -> AddedDraw | None:
        """One mod of the item's whole pool (an Exalted Orb's draw, #1538), less the families held, on the sides with room, drawn over them
        together (`Action.added_draw`, #1074, #1196): every item of the shape of `item` holds the same influences and item level, so its pool is
        the bare item's less the families it holds, and the recipe keeps every mod. None where the shape refuses it (not rare, corrupted, without
        the influence): the offers' floors then refuse it at the bare item and set it aside on the shape, as an Exalted Orb's (#973, #1571)."""
        if item.rarity is not Rarity.RARE or item.corrupted or self.influence not in item.influences:
            return None
        bare = item.changed(data, mods=tuple(entry for entry in item.mods if entry.fractured))
        try:
            pool_ = build_pool(data, bare)
        except OutOfScopeError:
            return None  # no pool is modelled for the item: nothing is declared, the offer stays terminal
        return AddedDraw(pool_, {side: bare.free_slots(data, side) for side in Side}, together=True)

    def claims(self, data: GameData | None = None) -> frozenset[str]:
        own = (BEAST_RECIPES, BEAST_USES_ITEM_LEVEL, BEAST_ADDS_A_MOD_OF_THAT_INFLUENCE, BEAST_REFUSED_ON_CORRUPTED, EXALTED_ADDS_ONE_MOD,
               ANY_RARE_CREATURE_PRICE)
        return _claims_of(own, add, pool, outcomes, metamods)

    def outcomes(self, data: GameData, item: Item) -> Outcomes:
        """The outcomes of the recipe on `item`: one more mod of the item's whole pool, drawn as an Exalted Orb draws it (#1538).

        Raises `NotApplicableError` for an item that is not rare, is corrupted, does not have the influence, has no open slot or has
        no legal mod.
        """
        what = self.label()
        if item.rarity is not Rarity.RARE:
            raise NotApplicableError(f"a beast influence recipe works on a rare item only, and this item is {item.rarity}")
        if item.corrupted:
            raise NotApplicableError("the item is corrupted, and a corrupted item takes no beast craft")
        if self.influence not in item.influences:
            raise NotApplicableError(f"{what} needs an item with {WORDS[self.influence]} influence")
        # It draws as an Exalted Orb but WITHOUT its cut: a beast craft is never cut (`strand_use`), so no cut is passed and the pool is the
        # ordinary one whatever count the item has.
        return add_one_mod(data, item, what)


@kind("beast-influence-recipe", order=88)
def _beast_influence_recipes(data: GameData, item: Item):
    # The catalog is asked once, for the start item (as for the orbs, #818, #1195): a normal or magic item becomes rare on the way, and an item
    # takes an influence on the way, from an influenced Exalted Orb (none held) or an Awakener's Orb (one held), both from item level 68. So the
    # recipe of every influence is listed where the item may gain one, and the recipes of the influences it holds where it may not. What no later
    # item of a plan loses is checked here: corruption, and a fractured mod (an influenced item never holds one, and no influence comes to a
    # fractured item). The rarity and the influences held are `outcomes`'s refusals.
    if item.corrupted or item.fractured_mods:
        return
    try:  # an item class with no influence class key (a jewel, a flask) has no influence pool in the model: a model gap, said (#511, #818)
        influence_tag(data, item, Influence.SHAPER)
    except OutOfScopeError as error:
        listing_gap(error)
        return
    gains = len(item.influences) < MAX_INFLUENCES and item.item_level >= EXALT_MIN_ITEM_LEVEL.value
    later = sorted(set(Influence) - item.influences) if gains else []
    for influence in (*sorted(item.influences), *later):  # the influences held first: the recipes that may act at the start
        yield BeastInfluenceRecipe(influence)
