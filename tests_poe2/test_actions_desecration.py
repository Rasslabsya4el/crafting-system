"""Desecration (#2017): `Desecrate` with a bone and the Necromancy omens, and the reveal's options (`reveal_options`, `with_echoes`),
on the committed excerpt `fixtures/desecration/` (Rawhide Boots and Iron Ring of repoe-fork 0.5.5.10 with Craft of Exile 0.5.5.5
weights, a few ordinary ladders and every desecrated mod Craft of Exile weighs on them: `make_excerpt.py`).

Hand-worked from the excerpt's records (required level, Craft of Exile weight):
- boots prefixes: IncreasedLife1..9 and IncreasedMana1..9 (levels up to 60), LocalIncreasedEvasionRating1..6 (1, 8, 16, 25, 33, 46),
  MovementVelocity1..6 (1, 16, 33, 46, 65, 82), 1000 each: at item level 82 the four ladders weigh 9000, 9000, 6000, 6000; the boots
  have no exclusive desecrated prefix and 15 exclusive suffixes (level 65, weight 1 each);
- ring suffixes: AllAttributes1..4 (1, 11, 22, 33; 400 each: a ladder wholly below 40), ChaosResist, Dexterity, FireResist,
  ItemFoundRarityIncrease, Strength; 15 exclusive suffixes and 7 exclusive prefixes (level 65, weight 1 each), three of the prefixes
  sharing the group ElementalAilmentEffect; the Genesis Tree's desecrated mods are weighed (1000) but no tag of the ring admits them.
"""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.actions import ActionRefused
from crafting_system_poe2.actions.desecration import (
    EXCLUSIVE_COUNTS,
    Candidate,
    Desecrate,
    bone_floor,
    drawn_sets,
    reveal_options,
    with_echoes,
)
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

HERE = Path(__file__).parent
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"  # Rawhide Boots
RING = "Metadata/Items/Rings/FourRing1"  # Iron Ring
PREFIXES = ("MovementVelocity6", "IncreasedLife9", "LocalIncreasedEvasionRating6")
SUFFIXES = ("ChaosResist6", "ItemFoundRarityIncrease3", "Dexterity8")
SINISTRAL = "Omen of Sinistral Necromancy"
DEXTRAL = "Omen of Dextral Necromancy"


@pytest.fixture(scope="module")
def data():
    fixtures = HERE / "fixtures" / "desecration"
    raw = {name: json.loads((fixtures / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    coe = parse_coe((fixtures / "coe" / "data.json").read_bytes())
    return normalize_game_data(raw, coe, version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def rare(data, base=BOOTS, level=82, mods=(), **states):
    return Item.build(data, base, level, Rarity.RARE, [m if isinstance(m, ExplicitMod) else ExplicitMod(m) for m in mods], **states)


def exclusive(data, options):
    return sum(1 for mod_id in options if data.mods[mod_id].domain == "desecrated")


def by_count(data, sets):
    counts = {}
    for found in sets:
        n = exclusive(data, found.options)
        counts[n] = counts.get(n, Fraction(0)) + found.probability
    return counts


# --- Desecrate -------------------------------------------------------------------------------------------------------------


def test_a_rib_on_a_full_rare_removes_one_of_six_and_the_slot_takes_its_side(data):
    """3 prefixes and 3 suffixes, none fractured: no side is free, so one of the six removable mods goes with chance 1/6
    (`desecration.full_item_removal`) and the slot takes its side: six items, each 1/6, each five mods and one unrevealed slot on the
    side the removed mod was."""
    item = rare(data, mods=(*PREFIXES, *SUFFIXES))
    outcomes = Desecrate("Preserved Rib").outcomes(data, item)
    assert len(outcomes) == 6
    assert all(outcome.probability == Fraction(1, 6) for outcome in outcomes)
    removed = set()
    for outcome in outcomes:
        (gone,) = {mod.mod_id for mod in item.mods} - {mod.mod_id for mod in outcome.item.mods}
        removed.add(gone)
        assert len(outcome.item.mods) == 5
        assert outcome.item.unrevealed == (Side(data.mods[gone].generation_type),)
        outcome.item.validate(data)
    assert removed == {*PREFIXES, *SUFFIXES}


def test_sinistral_necromancy_on_a_full_rare_removes_a_prefix(data):
    """With Omen of Sinistral Necromancy the slot is a prefix; the prefixes are full, so one of the three is removed, 1/3 each."""
    item = rare(data, mods=(*PREFIXES, *SUFFIXES))
    outcomes = Desecrate("Preserved Rib", SINISTRAL).outcomes(data, item)
    assert sorted(outcome.probability for outcome in outcomes) == [Fraction(1, 3)] * 3
    for outcome in outcomes:
        assert outcome.item.unrevealed == (Side.PREFIX,)
        assert {mod.mod_id for mod in outcome.item.mods} >= set(SUFFIXES)
        assert len([mod for mod in outcome.item.mods if mod.mod_id in PREFIXES]) == 2


def test_sinistral_necromancy_with_a_fractured_prefix_removes_one_of_the_other_two(data):
    """A fractured prefix stays (`fracturing_orb.locks_mod`): two prefixes removable, 1/2 each."""
    item = rare(data, mods=(ExplicitMod(PREFIXES[0], fractured=True), *PREFIXES[1:], *SUFFIXES))
    outcomes = Desecrate("Preserved Rib", SINISTRAL).outcomes(data, item)
    assert sorted(outcome.probability for outcome in outcomes) == [Fraction(1, 2)] * 2
    for outcome in outcomes:
        assert ExplicitMod(PREFIXES[0], fractured=True) in outcome.item.mods
        assert outcome.item.unrevealed == (Side.PREFIX,)


def test_dextral_necromancy_removes_a_suffix_and_an_omen_side_with_room_removes_nothing(data):
    """Dextral Necromancy on the full rare: one of the three suffixes goes, 1/3 each. Sinistral Necromancy with two prefixes free:
    the slot is a prefix and nothing is removed, sure."""
    item = rare(data, mods=(*PREFIXES, *SUFFIXES))
    assert len(Desecrate("Preserved Rib", DEXTRAL).outcomes(data, item)) == 3
    one_prefix = rare(data, mods=(PREFIXES[0], *SUFFIXES))
    (outcome,) = Desecrate("Preserved Rib", SINISTRAL).outcomes(data, one_prefix)
    assert outcome.probability == 1 and outcome.item.unrevealed == (Side.PREFIX,) and outcome.item.mods == one_prefix.mods


def test_both_sides_free_and_no_omen_the_slot_takes_either_side_with_half(data):
    """`desecration.free_side_even` (Craft of Exile's emulator): a free prefix and a free suffix, no omen: 1/2 each; one side full:
    the other side, sure."""
    item = rare(data, mods=(PREFIXES[0], SUFFIXES[0]))
    outcomes = Desecrate("Preserved Rib").outcomes(data, item)
    assert {outcome.item.unrevealed: outcome.probability for outcome in outcomes} == {
        (Side.PREFIX,): Fraction(1, 2),
        (Side.SUFFIX,): Fraction(1, 2),
    }
    prefixes_full = rare(data, mods=(*PREFIXES, SUFFIXES[0]))
    (outcome,) = Desecrate("Preserved Rib").outcomes(data, prefixes_full)
    assert outcome.item.unrevealed == (Side.SUFFIX,) and outcome.probability == 1


def test_the_mark_of_the_abyssal_lord_is_replaced_not_a_random_mod(data):
    """`desecration.mark_of_abyssal_lord_replaced`: the full item loses the mark (a suffix here), always, and the slot is a suffix."""
    mark = ExplicitMod("EssenceAbyssSuffix", crafted=True)
    item = rare(data, mods=(*PREFIXES, SUFFIXES[0], SUFFIXES[1], mark))
    (outcome,) = Desecrate("Preserved Rib").outcomes(data, item)
    assert outcome.probability == 1
    assert mark not in outcome.item.mods and len(outcome.item.mods) == 5
    assert outcome.item.unrevealed == (Side.SUFFIX,)
    with pytest.raises(ActionRefused, match="mark_of_abyssal_lord_replaced"):
        Desecrate("Preserved Rib", SINISTRAL).outcomes(data, item)  # the prefixes are full; no claim says a second mod goes
    two_prefixes = rare(data, mods=(*PREFIXES[:2], SUFFIXES[0], mark))
    (outcome,) = Desecrate("Preserved Rib", SINISTRAL).outcomes(data, two_prefixes)
    assert mark not in outcome.item.mods and outcome.item.unrevealed == (Side.PREFIX,) and outcome.probability == 1
    (outcome,) = Desecrate("Preserved Rib").outcomes(data, two_prefixes)  # no omen: the mark's side, though a prefix is free
    assert outcome.item.unrevealed == (Side.SUFFIX,) and outcome.probability == 1


@pytest.mark.parametrize(
    ("bone", "item_args", "reason"),
    [
        ("Gnawed Rib", {"level": 65}, "item level 64 or below"),
        ("Preserved Rib", {"base": RING}, "not a Ring"),
        ("Preserved Collarbone", {}, "not a Boots"),
        ("Preserved Rib", {"unrevealed": (Side.PREFIX,)}, "unrevealed desecrated slot already"),
        ("Preserved Rib", {"mods": (ExplicitMod("AbyssModBootsUlamanSuffixLifeRegenMoving", desecrated=True),)}, "a desecrated mod"),
        ("Preserved Rib", {"corrupted": True}, "corrupted item"),
        ("Preserved Rib", {"mirrored": True}, "mirrored item"),
        ("Preserved Rib", {"sanctified": True}, "sanctified item"),
    ],
)
def test_refusals_name_their_reason(data, bone, item_args, reason):
    item = rare(data, **item_args)
    refusal = Desecrate(bone).refusal(data, item)
    assert refusal is not None and reason in refusal
    with pytest.raises(ActionRefused, match=reason):
        Desecrate(bone).outcomes(data, item)


def test_a_bone_on_a_magic_item_is_refused_and_a_gnawed_bone_at_64_is_legal(data):
    magic = Item.build(data, BOOTS, 82, Rarity.MAGIC, [ExplicitMod(PREFIXES[0])])
    assert "needs a rare item, this one is magic" in Desecrate("Preserved Rib").refusal(data, magic)
    assert Desecrate("Gnawed Rib").refusal(data, rare(data, level=64)) is None
    assert Desecrate("Preserved Collarbone").refusal(data, rare(data, base=RING)) is None


def test_bone_names_and_floors():
    assert bone_floor("Ancient Rib") == get_rule("desecration.ancient_mod_level_min").value["mod_level_min"] == 40
    assert bone_floor("Preserved Rib") is None and bone_floor("Gnawed Jawbone") is None
    for name in ("Preserved Vertebrae", "Altered Collarbone", "Ancient Cranium", "Rib"):
        with pytest.raises(ValueError, match="not a bone"):
            Desecrate(name)
    with pytest.raises(ValueError, match="Necromancy"):
        Desecrate("Preserved Rib", "Omen of Light")


# --- reveal ----------------------------------------------------------------------------------------------------------------


def test_the_draw_of_three_from_four_by_hand():
    """Four mods of four groups weighing 1000, 500, 250, 250 (A, B, C, D), three drawn by weight without replacement:
    P({A,B,C}) = sum over the six orders: ABC 1/2*1/2*1/2 = 1/8, ACB 1/2*1/4*2/3 = 1/12, BAC 1/4*2/3*1/2 = 1/12,
    BCA 1/4*1/6*4/5 = 1/30, CAB 1/8*4/7*2/3 = 1/21, CBA 1/8*2/7*4/5 = 1/35; total 337/840, and {A,B,D} the same by symmetry;
    P({A,C,D}) = 13/84, P({B,C,D}) = 3/70; the four sum to 1."""
    candidates = [Candidate(name, frozenset({name}), weight) for name, weight in (("A", 1000), ("B", 500), ("C", 250), ("D", 250))]
    sets = drawn_sets(candidates, 3)
    assert sets == {
        frozenset("ABC"): Fraction(337, 840),
        frozenset("ABD"): Fraction(337, 840),
        frozenset("ACD"): Fraction(13, 84),
        frozenset("BCD"): Fraction(3, 70),
    }
    assert sum(sets.values()) == 1


def test_a_drawn_group_excludes_the_other_mods_of_it():
    """A and A2 share a group: once one is drawn the other cannot be; with B the two draws are {A or A2} and B."""
    candidates = [Candidate("A", frozenset({"g"}), 1), Candidate("A2", frozenset({"g"}), 1), Candidate("B", frozenset({"h"}), 2)]
    assert drawn_sets(candidates, 2) == {frozenset({"A", "B"}): Fraction(1, 2), frozenset({"A2", "B"}): Fraction(1, 2)}
    assert drawn_sets(candidates, 3) == drawn_sets(candidates, 2)  # the pool runs out: two options


def test_boots_prefix_reveal_is_three_ordinary_mods_by_hand(data):
    """Boots, item level 82, an unrevealed prefix and nothing else: no exclusive prefix (`desecration.no_exclusive_prefixes`), so
    three ordinary prefixes from four ladders weighing 9000, 9000, 6000, 6000 (Life, Mana, Evasion, Movement; 3:3:2:2). The set of
    ladders lacks Movement with chance: L,M,E orders 2*(3/10*3/7*2/4) + 2*(3/10*2/7*3/5) + 2*(2/10*3/8*3/5) = 9/28; lacking Evasion
    9/28 too, lacking Life or Mana 5/28 each. A ladder's tier is drawn by its weight within it (1000 each): {Life1, Mana1, Evasion1}
    has 9/28 * 1/9 * 1/9 * 1/6 = 1/1512. Sets: 9*9*6 + 9*9*6 + 9*6*6 + 9*6*6 = 1620."""
    item = rare(data, unrevealed=(Side.PREFIX,))
    sets = reveal_options(data, item, Side.PREFIX)
    assert len(sets) == 1620 and sum(found.probability for found in sets) == 1
    assert all(exclusive(data, found.options) == 0 and len(found.options) == 3 for found in sets)
    table = {found.options: found.probability for found in sets}
    assert table[frozenset({"IncreasedLife1", "IncreasedMana1", "LocalIncreasedEvasionRating1"})] == Fraction(1, 1512)
    lumped = reveal_options(data, item, Side.PREFIX, lump=lambda mod_id: None)
    assert sorted(found.probability for found in lumped) == [Fraction(5, 28)] * 2 + [Fraction(9, 28)] * 2


def test_ring_reveal_at_65_holds_at_least_one_exclusive_mod_one_to_three_by_the_emulators_chances(data):
    """Ring of item level 65, an unrevealed suffix: 15 exclusive suffixes can roll (no group held), so one, two or three options are
    exclusive with chances 4/5, 3/20, 1/20 (`desecration.reveal_exclusive_count`); every set holds at least one, and three options."""
    item = rare(data, base=RING, level=65, unrevealed=(Side.SUFFIX,))
    sets = reveal_options(data, item, Side.SUFFIX, lump=lambda mod_id: None)
    assert sum(found.probability for found in sets) == 1
    assert all(len(found.options) == 3 and exclusive(data, found.options) >= 1 for found in sets)
    assert by_count(data, sets) == {1: Fraction(4, 5), 2: Fraction(3, 20), 3: Fraction(1, 20)} == EXCLUSIVE_COUNTS
    assert not any(option.startswith("GenesisTree") for found in sets for option in found.options)
    for found in reveal_options(data, item, Side.SUFFIX, lump=lambda mod_id: mod_id):  # no two options share a mod group
        groups = [group for mod_id in found.options for group in data.mods[mod_id].groups]
        assert len(groups) == len(set(groups))


def test_one_ring_prefix_set_by_hand_through_both_stages(data):
    """Ring of item level 82, an unrevealed prefix, nothing else: 7 exclusive prefixes of weight 1 and two ordinary ladders,
    IncreasedLife1..8 and IncreasedMana1..12 (1000 each). The set {AttackDamageWhileLowLife, Life1, Mana1} comes only with one
    exclusive option (4/5), that one drawn first among 7 (1/7), then the two ordinary draws take both ladders whatever their order,
    the tiers 1/8 and 1/12: 4/5 * 1/7 * 1/8 * 1/12 = 1/840."""
    item = rare(data, base=RING, level=82, unrevealed=(Side.PREFIX,))
    table = {found.options: found.probability for found in reveal_options(data, item, Side.PREFIX)}
    attack = "AbyssModRingAmuletUlamanPrefixAttackDamageWhileLowLife"
    assert table[frozenset({attack, "IncreasedLife1", "IncreasedMana1"})] == Fraction(1, 840)
    assert sum(table.values()) == 1


def test_ring_prefix_exclusive_mods_of_one_group_never_come_together(data):
    """Three exclusive ring prefixes share ElementalAilmentEffect: no set holds two of them."""
    item = rare(data, base=RING, level=82, unrevealed=(Side.PREFIX,))
    sets = reveal_options(data, item, Side.PREFIX, lump=lambda mod_id: mod_id if data.mods[mod_id].domain == "desecrated" else None)
    for found in sets:
        assert sum("ElementalAilmentEffect" in data.mods[mod_id].groups for mod_id in found.options) <= 1


def test_below_item_level_65_no_exclusive_option_and_boots_prefixes_never(data):
    """`desecration.exclusive_mod_level`: the exclusive mods need level 65, so at 64 the ring's reveal is three ordinary mods."""
    ring = rare(data, base=RING, level=64, unrevealed=(Side.SUFFIX,))
    assert by_count(data, reveal_options(data, ring, Side.SUFFIX, lump=lambda mod_id: None)) == {0: 1}
    boots = rare(data, level=82, unrevealed=(Side.PREFIX,))
    assert by_count(data, reveal_options(data, boots, Side.PREFIX, lump=lambda mod_id: None)) == {0: 1}
    boots_suffix = rare(data, level=82, unrevealed=(Side.SUFFIX,))
    assert min(by_count(data, reveal_options(data, boots_suffix, Side.SUFFIX, lump=lambda mod_id: None))) == 1


def test_held_groups_are_cut_from_both_stages(data):
    """A ring holding Strength8: no Strength tier and no exclusive mod of group Strength (StrengthAndDexterity,
    StrengthAndIntelligence) is offered."""
    item = rare(data, base=RING, level=82, mods=("Strength8",), unrevealed=(Side.SUFFIX,))
    sets = reveal_options(data, item, Side.SUFFIX, lump=lambda mod_id: mod_id)
    offered = {mod_id for found in sets for mod_id in found.options}
    assert not any("Strength" in data.mods[mod_id].groups for mod_id in offered)
    assert "AbyssModArmourJewelleryKurgalSuffixDexterityAndIntelligence" in offered


def test_an_ancient_bones_reveal_offers_nothing_below_40_but_a_ladders_best_tier_wholly_below_it(data):
    """Floor 40 (`desecration.ancient_floor_on_reveal`) on the ring's suffix: every ordinary option is level 40 or more, except
    AllAttributes4 (33), the best tier of a ladder wholly below 40, which stays; AllAttributes1..3 never come. The exclusive options
    (level 65) are not cut."""
    item = rare(data, base=RING, level=82, unrevealed=(Side.SUFFIX,))
    floor = bone_floor("Ancient Collarbone")
    sets = reveal_options(data, item, Side.SUFFIX, floor=floor, lump=lambda mod_id: mod_id)
    offered = {mod_id for found in sets for mod_id in found.options}
    below = {mod_id for mod_id in offered if data.mods[mod_id].required_level < 40}
    assert below == {"AllAttributes4"}
    assert by_count(data, sets) == EXCLUSIVE_COUNTS


def test_echoes_give_two_independent_draws_by_the_same_rule(data):
    item = rare(data, base=RING, level=82, unrevealed=(Side.SUFFIX,))
    options = reveal_options(data, item, Side.SUFFIX, lump=lambda mod_id: None)
    first, second = with_echoes(options)
    assert first == second == options


def test_a_reveal_needs_an_unrevealed_slot_on_its_side(data):
    item = rare(data, unrevealed=(Side.PREFIX,))
    with pytest.raises(ActionRefused, match="no unrevealed suffix"):
        reveal_options(data, item, Side.SUFFIX)
