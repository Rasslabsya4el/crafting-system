"""A flask is never Rare (ticket #1728, `affix_count.classes_never_rare`).

The planner's plan for a Granite Flask was an Orb of Alchemy, then Exalted Orbs and Orbs of Scouring on a Rare flask. The rule reads the
base's item class in the game data (the four flask classes and the tincture), not a list of bases:

* `holds_rarity` is False for Rare on every base of those classes and True on every other class the planner models (jewels included).
* Through the planner's entry, a Granite Flask target with the orbs that make or need a Rare item among its methods is planned with
  Transmutation, Alteration and Augmentation, and no state of its policy is Rare (before the fix: Alchemy, Exalted Orb, Scouring).
* Every action of the catalog on a Normal and a Magic flask is refused or leaves no Rare item; the one exception is the Recombinator, a
  deferred method (OR-37), filed apart.
* A target cannot start from a Rare flask, and an Orb of Scouring that keeps two (fractured) mods leaves a flask Magic.
"""

import random
from pathlib import Path

import pytest
from abstraction_support import real_game_data

import crafting_system.cli  # noqa: F401  (names the page the planner's plan is presented with)
from crafting_system.actions import NotApplicableError, OutOfScopeError
from crafting_system.actions.catalog import catalog_kinds
from crafting_system.actions.magic import TransmutationOrb
from crafting_system.actions.scour import ScouringOrb
from crafting_system.budget import Budget
from crafting_system.items import ExplicitMod, Item, Rarity, holds_rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices.price_file import load_price_file
from crafting_system.rules import get_rule
from crafting_system.targets import TargetError, parse_target

PRICES = Path(__file__).resolve().parent / "fixtures" / "prices" / "references-allflame-2026-07-31.json"
NEVER_RARE = get_rule("affix_count.classes_never_rare").value["item_classes"]
GRANITE = "Metadata/Items/Flasks/FlaskUtility5"
METHODS = (  # the orbs of the old plan and the ones a player uses on a flask
    "transmutation-orb", "alteration-orb", "augmentation-orb", "alchemy-orb", "regal-orb", "exalted-orb", "chaos-orb", "scouring-orb",
    "veiled-chaos-orb",
)
DEFERRED = ("recombinator",)  # OR-37: a deferred method; its Rare result on a flask is filed apart

FLASK_TARGET = """\
base: Granite Flask
item_level: 84
start_item:
  rarity: {rarity}
start: given
requirements:
  - family: FlaskChargesUsed
  - family: FlaskShockImmunityDuringEffect
"""


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def test_the_rule_reads_the_item_class_of_the_base(data):
    classes = {base.item_class for base in data.base_items.values()}
    assert {"LifeFlask", "ManaFlask", "HybridFlask", "UtilityFlask", "Tincture"} <= classes  # every listed class is a class of the data
    for base_id, base in data.base_items.items():
        never = base.item_class in NEVER_RARE
        assert holds_rarity(data, base_id, Rarity.RARE) is not never
        assert holds_rarity(data, base_id, Rarity.MAGIC) and holds_rarity(data, base_id, Rarity.NORMAL)
    jewel = next(base_id for base_id, base in data.base_items.items() if base.name == "Cobalt Jewel")
    assert holds_rarity(data, jewel, Rarity.RARE)


def test_the_planner_makes_no_rare_flask(data):
    target = parse_target(FLASK_TARGET.format(rarity="normal"), data, source="flask.yaml")
    settings = PlanSettings(recipe_starts=False, methods=METHODS, budget=Budget(aim_seconds=60, seconds=300, memory_mb=4000))
    plan = plan_target(data, target, load_price_file(PRICES), settings)
    used = {action.label for action in plan.policy.values()}
    assert used and used <= {"Orb of Transmutation", "Orb of Alteration", "Orb of Augmentation"}, used
    assert all(state.flags.rarity is not Rarity.RARE for state in plan.policy)


def test_every_action_on_a_flask_is_refused_or_leaves_it_below_rare(data):
    normal = Item.build(data, base_id=GRANITE, item_level=84, rarity=Rarity.NORMAL)
    magic = TransmutationOrb().outcomes(data, normal).sample(random.Random(1))
    assert magic.rarity is Rarity.MAGIC and magic.mods
    asked = 0
    for item in (normal, magic):
        for action, kind in catalog_kinds(data, item, strands=True).items():
            if kind in DEFERRED:
                continue
            try:
                outcomes = action.outcomes_under(data, item)
            except (NotApplicableError, OutOfScopeError):
                continue
            asked += 1
            rng = random.Random(2)
            assert all(outcomes.sample(rng).rarity is not Rarity.RARE for _ in range(20)), action.label(data)
    assert asked  # the Magic orbs and the bench crafts work on a flask


def test_a_target_cannot_start_from_a_rare_flask(data):
    with pytest.raises(TargetError, match="UtilityFlask is never rare"):
        parse_target(FLASK_TARGET.format(rarity="rare"), data, source="flask.yaml")



def test_a_scour_that_keeps_two_mods_leaves_a_flask_magic(data):
    kept = tuple(
        ExplicitMod(mod_id, tuple(stat.min for stat in data.mods[mod_id].stats), fractured=True)
        for mod_id in ("FlaskChargesUsed1", "FlaskShockImmunityDuringEffect")
    )
    flask = Item.build(data, base_id=GRANITE, item_level=84, rarity=Rarity.MAGIC, mods=kept)
    assert ScouringOrb().outcomes(data, flask).sample(random.Random(3)).rarity is Rarity.MAGIC
