"""PoE2 targets (#1864) on a committed excerpt of the pinned data (`fixtures/targets/`, made by its `make_excerpt.py`): the goal
check on hand-written items, and the refusals of targets a base cannot hold.

Hand-worked numbers (from the excerpt's records, repoe-fork 0.5.5.10), on Tasalian Greaves (tags str_armour, boots, armour):
- MovementVelocity1..6 (levels 1, 16, 33, 46, 65, 82; 10% to 35%): 6 tiers, MovementVelocity6 tier 1, MovementVelocity5 tier 2.
  TimeInfluenceMovementSpeed1 is of the same group but rolls only on chronomancy, so it is no rung here.
- FireResist1..8 (levels 1, 12, 24, 36, 48, 60, 71, 82): FireResist8 tier 1; at item level 70 the best is FireResist6, tier 3.
  ColdResist and LightningResist have 8 rungs too, with their 8th at level 82.
- ChaosResist1..6 (levels 16, 30, 44, 56, 68, 81; 4-7% to 24-27%): ChaosResist4 (16-19%; the guide's 18% is its example roll) is tier 3. The hand
  wraps' ChaosResistance mods have no spawn tag, so they are no rung.
- ReducedAilmentDuration has three ladders on these boots: ReducedFreezeDuration, ReducedChillDuration, ReducedShockDuration.
- Capacity (claims `affix_count.*`): magic 1 + 1, rare 3 + 3.
"""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, LimitRaise, Rarity, Side
from crafting_system_poe2.targets import (
    MOVEMENT_SPEED_BOOTS,
    REFERENCE_TARGETS,
    Missing,
    Requirement,
    Target,
    TargetError,
    find_base,
    resolve_target,
)

FIXTURES = Path(__file__).parent / "fixtures" / "targets"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsStr6Endgame"
AMULET = "Metadata/Items/Amulets/FourAmulet4"
FLASK = "Metadata/Items/Flasks/FourFlaskLife1"
RESISTANCES = ("FireResistance", "ColdResistance", "LightningResistance")


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def goal(data):
    return resolve_target(MOVEMENT_SPEED_BOOTS, data)


def boots(data, *mod_ids: str, rarity=Rarity.RARE, item_level=82, crafted=(), base=BOOTS):
    mods = [ExplicitMod(mod_id, crafted=mod_id in crafted) for mod_id in mod_ids]
    return Item.build(data, base, item_level, rarity, mods)


def target(*requirements: Requirement, base=BOOTS, item_level=82, rarity=Rarity.RARE, raised=LimitRaise()):  # noqa: B008
    return Target(base, item_level, rarity, requirements, raised)


# -- the reference target resolved -------------------------------------------------------------------------------------------------


def test_reference_target_resolves_to_hand_worked_tiers(goal):
    assert REFERENCE_TARGETS["poe2-r01-movement-speed-boots"] is MOVEMENT_SPEED_BOOTS
    speed, resistance, chaos = goal.accepted
    assert goal.base_id == BOOTS
    assert (speed.side, dict(speed.tiers)) == (Side.PREFIX, {"MovementVelocity6": 1})
    assert (resistance.side, dict(resistance.tiers)) == (Side.SUFFIX, {"FireResist8": 1, "ColdResist8": 1, "LightningResist8": 1})
    assert (chaos.side, dict(chaos.tiers)) == (Side.SUFFIX, {"ChaosResist6": 1, "ChaosResist5": 2, "ChaosResist4": 3})


# -- the goal check on hand-written items ------------------------------------------------------------------------------------------


def test_an_item_with_every_mod_meets_the_target(data, goal):
    item = boots(data, "MovementVelocity6", "ColdResist8", "ChaosResist4", crafted=("ChaosResist4",))
    verdict = goal.check(item, data)
    assert verdict.met and bool(verdict) and verdict.missing == () and verdict.differences == ()
    assert goal.met_by(item, data)


def test_other_mods_and_a_better_tier_still_meet(data, goal):
    item = boots(data, "MovementVelocity6", "IncreasedLife1", "LightningResist8", "ChaosResist6", "FireResist1")
    assert goal.met_by(item, data)


def test_a_missing_mod_is_named(data, goal):
    verdict = goal.check(boots(data, "MovementVelocity6", "FireResist8"), data)
    assert not verdict.met
    assert verdict.differences == ()
    assert verdict.missing == (Missing(MOVEMENT_SPEED_BOOTS.requirements[2]),)
    assert "the item has no mod of it" in str(verdict.missing[0])


def test_a_tier_too_low_is_named_with_the_mod_held(data, goal):
    verdict = goal.check(boots(data, "MovementVelocity5", "FireResist8", "ChaosResist3"), data)
    assert verdict.missing == (
        Missing(MOVEMENT_SPEED_BOOTS.requirements[0], "MovementVelocity5", 2),
        Missing(MOVEMENT_SPEED_BOOTS.requirements[2], "ChaosResist3", 4),
    )
    assert "MovementVelocity5 (tier 2), not good enough" in str(verdict.missing[0])


def test_a_magic_item_or_another_base_differs(data, goal):
    magic = goal.check(boots(data, "MovementVelocity6", "ColdResist8", rarity=Rarity.MAGIC), data)
    assert magic.differences == ("a magic item, the target asks a rare one",)
    assert magic.missing == (Missing(MOVEMENT_SPEED_BOOTS.requirements[2]),)
    amulet = goal.check(Item.build(data, AMULET, 82, Rarity.RARE, [ExplicitMod("ColdResist8"), ExplicitMod("ChaosResist4")]), data)
    assert amulet.differences == (f"base {AMULET}, the target asks {BOOTS}",)
    assert [missing.requirement for missing in amulet.missing] == [MOVEMENT_SPEED_BOOTS.requirements[0]]


def test_a_lower_item_level_differs(data, goal):
    verdict = goal.check(boots(data, "MovementVelocity5", "ColdResist7", "ChaosResist4", item_level=75), data)
    assert verdict.differences == ("item level 75, the target asks 82 or more",)


def test_one_mod_meets_one_requirement_and_the_matching_is_over_all(data):
    goal = resolve_target(target(Requirement(RESISTANCES), Requirement(("ColdResistance",))), data)
    assert goal.met_by(boots(data, "ColdResist8", "FireResist8"), data)
    verdict = goal.check(boots(data, "ColdResist8"), data)
    assert len(verdict.missing) == 1
    assert verdict.missing[0].held is None  # the one cold resistance is spent on a requirement; it is not shown as too low


def test_marks_do_not_matter(data, goal):
    item = Item.build(
        data, BOOTS, 82, Rarity.RARE,
        [ExplicitMod("MovementVelocity6", fractured=True), ExplicitMod("FireResist8", desecrated=True), ExplicitMod("ChaosResist4")],
    )
    assert goal.met_by(item, data)


def test_desecrated_ladders_are_read_only_when_named_or_alone(data):
    plain = resolve_target(target(Requirement("Strength")), data)
    assert dict(plain.accepted[0].tiers) == {"Strength8": 1}  # the top tier at item level 82 of the item ladder alone
    named = resolve_target(target(Requirement("Strength", ladder="StrengthAndDexterity")), data)
    exclusive = "AbyssModArmourJewelleryUlamanSuffixStrengthAndDexterity"
    assert dict(named.accepted[0].tiers) == {exclusive: 1}
    assert named.met_by(Item.build(data, BOOTS, 82, Rarity.RARE, [ExplicitMod(exclusive, desecrated=True)]), data)
    assert not plain.met_by(Item.build(data, BOOTS, 82, Rarity.RARE, [ExplicitMod(exclusive, desecrated=True)]), data)
    alone = resolve_target(target(Requirement("LightningAndChaosDamageResistance")), data)
    assert dict(alone.accepted[0].tiers) == {"AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance": 1}


def test_unstated_tier_is_the_top_tier_the_item_level_allows(data):
    goal = resolve_target(target(Requirement(("FireResistance",)), Requirement(("MovementVelocity",)), item_level=70), data)
    fire, speed = goal.accepted
    assert dict(fire.tiers) == {"FireResist8": 1, "FireResist7": 2, "FireResist6": 3}
    assert dict(speed.tiers) == {"MovementVelocity6": 1, "MovementVelocity5": 2}
    assert goal.met_by(boots(data, "FireResist6", "MovementVelocity5", item_level=70), data)


def test_a_stated_tier_accepts_it_and_every_better_one(data):
    goal = resolve_target(target(Requirement(("MovementVelocity",), worst_tier=4)), data)
    assert dict(goal.accepted[0].tiers) == {f"MovementVelocity{n}": 7 - n for n in range(3, 7)}


def test_a_named_ladder_picks_one_of_a_groups_ladders(data):
    goal = resolve_target(target(Requirement(("ReducedAilmentDuration",), ladder="ReducedFreezeDuration")), data)
    assert all(data.mods[mod_id].type == "ReducedFreezeDuration" for mod_id in goal.accepted[0].mods)


def test_a_base_is_found_by_its_name(data):
    assert find_base(data, "Tasalian Greaves") == BOOTS
    assert resolve_target(target(Requirement(("MovementVelocity",)), base="Tasalian Greaves"), data).base_id == BOOTS


# -- refusals, each with its reason ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("built", "reason"),
    [
        (lambda: target(Requirement(("MovementVelocity",)), base=AMULET), "group MovementVelocity cannot roll on"),
        (lambda: target(Requirement(("NoSuchGroup",))), "no mod of group NoSuchGroup is in the game data"),
        (lambda: target(Requirement(("MovementVelocity",)), Requirement(("IncreasedLife",)), rarity=Rarity.MAGIC),
         "2 prefixes asked"),
        (lambda: target(Requirement(("FireResistance",)), Requirement(("ColdResistance",)), rarity=Rarity.MAGIC),
         "that holds 1"),
        (lambda: target(*(Requirement((group,)) for group in (*RESISTANCES, "ChaosResistance"))), "4 suffixes asked"),
        (lambda: target(Requirement(("MovementVelocity",), worst_tier=1), item_level=70),
         "tier 1 of group MovementVelocity (MovementVelocity6) needs level 82; item level 70 rolls tier 2 at best"),
        (lambda: target(Requirement(("ChaosResistance",)), item_level=10), "no tier of group ChaosResistance rolls at item level 10"),
        (lambda: target(Requirement(("MovementVelocity",), worst_tier=7)), "tier 7 is worse than the last tier"),
        (lambda: target(Requirement(("ReducedAilmentDuration",))), "has 3 ladders on"),
        (lambda: target(Requirement(("ReducedAilmentDuration",))), "ReducedPoisonDuration (desecrated)"),
        (lambda: target(Requirement(("ReducedAilmentDuration",), ladder="Nope")), "has no ladder Nope"),
        (lambda: target(Requirement(("MovementVelocity", "FireResistance"))), "mix prefixes and suffixes"),
        (lambda: target(Requirement(("ChaosResistance",)), Requirement(("ChaosResistance",), worst_tier=6)),
         "can only be met by a group another requirement takes"),
        (lambda: target(Requirement(("FireResistance",)), Requirement(("FireResistance", "ColdResistance")),
                        Requirement(("ColdResistance",))), "can only be met by a group another requirement takes"),
        (lambda: target(Requirement(("IncreasedLife",)), base=FLASK), "is never rare"),
        (lambda: target(Requirement(("MovementVelocity",)), base="Nowhere Boots"), "neither a base id nor the name"),
    ],
)
def test_a_target_the_base_cannot_hold_is_refused_with_its_reason(data, built, reason):
    with pytest.raises(TargetError) as error:
        resolve_target(built(), data)
    assert reason in str(error.value)


def test_a_limit_raise_makes_room(data):
    two_suffixes = (Requirement(("FireResistance",)), Requirement(("ColdResistance",)))
    goal = resolve_target(target(*two_suffixes, rarity=Rarity.MAGIC, raised=LimitRaise(suffix=1)), data)
    assert [accepted.side for accepted in goal.accepted] == [Side.SUFFIX, Side.SUFFIX]


@pytest.mark.parametrize(
    ("built", "reason"),
    [
        (lambda: Requirement(()), "names no mod group"),
        (lambda: Requirement(("FireResistance", "FireResistance")), "a group is named twice"),
        (lambda: Requirement(("FireResistance",), worst_tier=0), "is not a whole number from 1 up"),
        (lambda: Requirement(("FireResistance",), worst_tier=True), "is not a whole number from 1 up"),
        (lambda: Target(BOOTS, True, Rarity.RARE, (Requirement(("FireResistance",)),)), "item level True is outside 1..100"),
        (lambda: Target(BOOTS, 0, Rarity.RARE, (Requirement(("FireResistance",)),)), "item level 0 is outside 1..100"),
        (lambda: Target(BOOTS, 82, "unique", (Requirement(("FireResistance",)),)), "rarity 'unique' is not one of"),
        (lambda: Target(BOOTS, 82, Rarity.RARE, ()), "names no requirement"),
    ],
)
def test_a_target_written_wrong_is_refused(built, reason):
    with pytest.raises(TargetError) as error:
        built()
    assert reason in str(error.value)


def test_a_bare_group_name_is_one_group():
    assert Requirement("FireResistance").groups == ("FireResistance",)
