"""A fractured mod whose kind is the family type of its family's other side (#1723).

The Essence of Delirium gives a helmet the suffix `SocketedAuraGemLevelsEssence1` ("+2 to Level of Socketed Aura Gems"), of the family
`IncreaseSpecificSocketedGemLevel`, which the Lich's Circlet's pool lists only in prefixes. With a Fracturing Orb among the offers the
kinds tell families apart by their type, and `Kinds.of` gives the essence's suffix the type of its family's one side: a prefix type. A slot
keeps its own side beside the kind, so the unfractured suffix was an item; a fractured mod keeps no side and `Abstraction._item_of` read it
from the type, so a rare holding the fractured suffix and three prefixes became an item of four prefixes, which the base refuses. The
bound's build met that key and found no member of it ("the planner met a fault of its own"), on the owner's helmet with the player's
methods (#1713) and on the hand-made target below.

The fix: a fractured mod keeps the kind of its family type only where the type is of its own side (`Kinds.is_type_of_side`), in both
places that name a fractured mod (`_fractured_id` for an item, `_fractured_slot` for a slot the Fracturing Orb fractures); otherwise it
keeps its canonical id, as every fractured mod of a family told apart by name does.

Hand-worked number: a rare Lich's Circlet with the aura gems suffix and three junk prefixes, wanted the aura suffix and the bench's
+(29-35)% Lightning Resistance (`EinharMasterLightningResist3_`, a suffix: one of the two open suffixes takes it). The craft costs three
Chaos Orbs (the game data's bench option), 1 Chaos each, so the plan is that one craft at 3 Chaos, whether the aura suffix starts
fractured or not; the Fracturing Orb among the methods only makes the bound's build reach the key of the fault.
"""

from fractions import Fraction
from pathlib import Path

import pytest
from abstraction_support import real_game_data

import crafting_system.cli  # noqa: F401  (names the page the planner's plan is presented with)
from crafting_system.abstraction import Abstraction, Goal
from crafting_system.abstraction._kinds import TYPE_PREFIX
from crafting_system.budget import Budget
from crafting_system.items import ExplicitMod, Item, Rarity, Side
from crafting_system.planner import PlanSettings, offers_for, plan_target
from crafting_system.prices.price_file import load_price_file
from crafting_system.targets import parse_target

PRICES = Path(__file__).resolve().parent / "fixtures" / "prices" / "references-allflame-2026-07-31.json"
AURA = "SocketedAuraGemLevelsEssence1"  # the Essence of Delirium's helmet suffix, +2 to Level of Socketed Aura Gems
FAMILY = "IncreaseSpecificSocketedGemLevel"
PREFIXES = ("IncreasedLife1", "IncreasedMana1", "ItemFoundRarityIncreasePrefix1")
CRAFT = "EinharMasterLightningResist3_"  # the bench's +(29-35)% to Lightning Resistance, three Chaos Orbs

TARGET = """\
base: Lich's Circlet
item_level: 85
start_item:
  rarity: rare
  mods:
    - mod: SocketedAuraGemLevelsEssence1
      values: [2]
      fractured: {fractured}
    - {{mod: IncreasedLife1, values: [10]}}
    - {{mod: IncreasedMana1, values: [15]}}
    - {{mod: ItemFoundRarityIncreasePrefix1, values: [8]}}
start: given
requirements:
  - family: IncreaseSpecificSocketedGemLevel
    mod: SocketedAuraGemLevelsEssence1
  - family: LightningResistance
    mod: EinharMasterLightningResist3_
"""


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def _target(data, fractured: bool):
    return parse_target(TARGET.format(fractured="true" if fractured else "false"), data, source="lich-1723.yaml")


def _ability(data):
    target = _target(data, False)
    goal = Goal.from_target(target)
    chosen = offers_for(data, goal, target.base_id, target.start_item).offers
    actions = [offer.action for offer in chosen if offer.label in ("Fracturing Orb", "Essence of Delirium", "Chaos Orb")]
    assert len(actions) == 3
    return Abstraction(data, goal, target.base_id, target.item_level, actions), target


def _item(data, target, fractured: bool) -> Item:
    low = lambda mod_id: tuple(min(stat.min, stat.max) for stat in data.mods[mod_id].stats)  # noqa: E731
    return Item.build(
        data, base_id=target.base_id, item_level=target.item_level, rarity=Rarity.RARE,
        mods=(ExplicitMod(AURA, low(AURA), fractured=fractured), *(ExplicitMod(mod_id, low(mod_id)) for mod_id in PREFIXES)),
    )  # fmt: skip


def test_the_essences_suffix_has_the_kind_of_a_prefix_type(data):
    ability, _ = _ability(data)
    kinds = ability._context(frozenset()).kinds
    assert ability._kinds.fractures  # the Fracturing Orb is offered: families are told apart by type
    assert data.mods[AURA].generation_type == "suffix" and FAMILY in data.mods[AURA].families
    kind = kinds.of(data.mods[AURA])
    assert kind.startswith(TYPE_PREFIX) and kinds.side_of(kind) is Side.PREFIX  # the type of the family's one side in the pool
    assert not kinds.is_type_of_side(kind, Side.SUFFIX) and kinds.is_type_of_side(kind, Side.PREFIX)


def test_the_fractured_suffix_keeps_its_id_and_the_state_is_an_item(data):
    ability, target = _ability(data)
    state = ability.compress(_item(data, target, True))
    assert [entry.mod_id for entry in state.fractured] == [AURA]  # before #1723: the prefix type "~0"
    back, _ = ability._item_of(state, False)  # before #1723: CapacityError, four prefixes
    assert sorted((data.mods[entry.mod_id].generation_type, entry.fractured) for entry in back.mods) == [
        ("prefix", False), ("prefix", False), ("prefix", False), ("suffix", True)
    ]  # fmt: skip
    assert ability.compress(back) == state


def test_a_fractured_mod_of_its_own_sides_type_keeps_the_type(data):
    ability, target = _ability(data)
    item = Item.build(
        data, base_id=target.base_id, item_level=target.item_level, rarity=Rarity.RARE,
        mods=(ExplicitMod("IncreasedLife1", (10,), fractured=True), ExplicitMod("IncreasedMana1", (15,))),
    )  # fmt: skip
    state = ability.compress(item)
    (entry,) = state.fractured
    assert entry.mod_id.startswith(TYPE_PREFIX)  # unchanged: a mod on its type's side is fractured as the type
    assert ability._context(frozenset()).kinds.side_of(entry.mod_id) is Side.PREFIX


def test_every_result_of_the_fracturing_orb_is_an_item(data):
    ability, target = _ability(data)
    orb = next(action for action in ability._kinds.actions if action.label(data) == "Fracturing Orb")
    state = ability.compress(_item(data, target, False))
    results = ability.kernel(state, orb)
    assert sum(results.values()) == 1 and len(results) == 4  # one result per mod fractured, a quarter each
    assert all(chance == Fraction(1, 4) for chance in results.values())
    aura = [after for after in results if [entry.mod_id for entry in after.fractured] == [AURA]]
    assert len(aura) == 1  # the suffix fractured, by its id (before #1723: the prefix type)
    assert aura[0] == ability.compress(_item(data, target, True))  # the state of the item the orb gives
    for after in results:
        ability._item_of(after, False)  # each is an item


@pytest.mark.parametrize("fractured", [True, False])
def test_the_planner_crafts_the_resistance_for_three_chaos(data, fractured):
    settings = PlanSettings(recipe_starts=False, methods=("bench-craft", "Fracturing Orb"), budget=Budget(aim_seconds=60, seconds=300, memory_mb=4000))
    plan = plan_target(data, _target(data, fractured), load_price_file(PRICES), settings)  # before #1723: PlanError, "a fault of its own"
    assert plan.mean_remaining == pytest.approx(3.0)
    assert {action.label for action in plan.policy.values()} == {"Bench craft +(29-35)% to Lightning Resistance"}
    option = next(option for option in data.bench_options if option.actions.add_explicit_mod == CRAFT)
    assert [(entry.item_id, entry.count) for entry in option.cost] == [("Metadata/Items/Currency/CurrencyRerollRare", 3)]
