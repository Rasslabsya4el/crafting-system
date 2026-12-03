"""The rare-item orbs (#1891): Regal, Exalted and Chaos in their three tiers, the Orb of Alchemy and the Orb of Annulment, on the
committed excerpt `fixtures/actions/` (Rawhide Boots of repoe-fork 0.5.5.10 with Craft of Exile 0.5.5.5 weights, a small pool on
purpose: `make_excerpt.py`).

Hand-worked from the excerpt's records (required level, Craft of Exile weight on the boots):
- prefixes: MovementVelocity1..6 (levels 1, 16, 33, 46, 65, 82; 1000 each), IncreasedLife1..9 (1, 6, 16, 24, 33, 38, 46, 54, 60;
  1000 each): at item level 82 the prefix side weighs 6000 + 9000 = 15000;
- suffixes: ChaosResist1..6 (16, 30, 44, 56, 68, 81; 250 each), ItemFoundRarityIncrease1..3 (3, 24, 40; 1000 each), Dexterity6
  (55; 1000): at item level 82 the suffix side weighs 1500 + 3000 + 1000 = 5500;
- floors (claim `currency_tier.floors`): Regal, Exalted and Chaos 35 (Greater) and 50 (Perfect); the best tier of a ladder wholly
  below the floor stays (`currency_tier.best_tier_stays`): ItemFoundRarityIncrease3 (40) under the Perfect floor.

A full rare (3 prefixes, 3 suffixes) cannot be made from this excerpt's two prefix ladders, so the full-item refusal uses the planner's
excerpt (`fixtures/planner/`, Tasalian Greaves with its whole pool).
"""

import itertools
import json
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.actions import (
    ActionRefused,
    Alchemy,
    Annulment,
    Chaos,
    Exalted,
    OrbTier,
    Regal,
    Transmutation,
    floor_of,
    removable,
)
from crafting_system_poe2.actions import rare as rare_module
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.rules import get_rule

HERE = Path(__file__).parent
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"  # Rawhide Boots
GREAVES = "Metadata/Items/Armours/Boots/FourBootsStr6Endgame"  # Tasalian Greaves, in the planner's excerpt


def load(folder: str):
    fixtures = HERE / "fixtures" / folder
    raw = {name: json.loads((fixtures / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((fixtures / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def data():
    return load("actions")


@pytest.fixture(scope="module")
def greaves_data():
    return load("planner")


def mod(mod_id: str, **marks) -> ExplicitMod:
    return ExplicitMod(mod_id, **marks)


def boots(data, rarity, *mods, item_level=82, **states):
    return Item.build(data, BOOTS, item_level, rarity, [m if isinstance(m, ExplicitMod) else ExplicitMod(m) for m in mods], **states)


def by_mods(outcomes) -> dict[frozenset[str], Fraction]:
    """Each outcome by the set of its mod ids; checks the probabilities sum to exactly 1 and the items are distinct."""
    assert sum(outcome.probability for outcome in outcomes) == 1
    found = {frozenset(m.mod_id for m in outcome.item.mods): outcome.probability for outcome in outcomes}
    assert len(found) == len(outcomes)
    return found


def added(outcomes, before: Item) -> dict[str, Fraction]:
    """The mod each outcome adds to `before`, to its probability."""
    found = {}
    for mods, probability in by_mods(outcomes).items():
        (new,) = mods - {m.mod_id for m in before.mods}
        found[new] = probability
    return found


# --- the claims the code reads ------------------------------------------------------------------------------------------------


def test_names_floors_and_claim_values():
    assert [Regal(tier).name for tier in OrbTier] == ["Regal Orb", "Greater Regal Orb", "Perfect Regal Orb"]
    assert [Exalted(tier).name for tier in OrbTier] == ["Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb"]
    assert [Chaos(tier).name for tier in OrbTier] == ["Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb"]
    assert (Alchemy().name, Annulment().name) == ("Orb of Alchemy", "Orb of Annulment")
    for orb in ("regal_orb", "exalted_orb", "chaos_orb"):
        assert (floor_of(orb, OrbTier.GREATER), floor_of(orb, OrbTier.PERFECT)) == (35, 50)
    assert get_rule("regal_orb.magic_to_rare").value["adds"] == rare_module.ADDS
    assert get_rule("regal_orb.magic_to_rare").value["keeps_mods"] is True
    assert get_rule("exalted_orb.adds_to_rare").value["adds"] == rare_module.ADDS
    chaos = get_rule("chaos_orb.swaps_one_mod").value
    assert (chaos["removes"], chaos["adds"]) == (rare_module.ADDS, rare_module.ADDS)
    assert get_rule("orb_of_annulment.removes_one").value["removes"] == rare_module.ADDS
    alchemy = get_rule("orb_of_alchemy.to_rare_with_four").value
    assert alchemy["mods"] == 4 and alchemy["keeps_mods"] is False
    assert get_rule("orb_of_alchemy.side_split").value["split"] == rare_module.SPLIT_DRAWN


# --- Regal ----------------------------------------------------------------------------------------------------------------------


def test_a_regal_makes_a_magic_item_rare_keeping_its_mod_and_adding_one(data):
    """Magic boots with MovementVelocity6: the rare it becomes draws from Life 9000 and the suffixes 5500, total 14500: a Life tier
    1000/14500 = 2/29, a ChaosResist 250/14500 = 1/58; no movement speed (its group is held)."""
    magic = boots(data, Rarity.MAGIC, "MovementVelocity6")
    outcomes = Regal().outcomes(data, magic)
    found = added(outcomes, magic)
    assert len(found) == 9 + 6 + 3 + 1
    assert found["IncreasedLife1"] == found["Dexterity6"] == found["ItemFoundRarityIncrease2"] == Fraction(2, 29)
    assert found["ChaosResist6"] == Fraction(1, 58)
    assert all(outcome.item.rarity is Rarity.RARE and mod("MovementVelocity6") in outcome.item.mods for outcome in outcomes)


def test_greater_and_perfect_regals_cut_the_added_mod_at_35_and_50(data):
    """Greater (35): IncreasedLife6..9 (38..60) 4000, ChaosResist3..6 1000, ItemFoundRarityIncrease3 (40) 1000, Dexterity6 1000: 7000.
    Perfect (50): IncreasedLife8, 9 2000, ChaosResist4..6 750, ItemFoundRarityIncrease3 (best tier, kept) 1000, Dexterity6 1000: 4750."""
    magic = boots(data, Rarity.MAGIC, "MovementVelocity6")
    greater = added(Regal(OrbTier.GREATER).outcomes(data, magic), magic)
    assert greater == {
        **{f"IncreasedLife{n}": Fraction(1, 7) for n in (6, 7, 8, 9)},
        **{f"ChaosResist{n}": Fraction(1, 28) for n in (3, 4, 5, 6)},
        "ItemFoundRarityIncrease3": Fraction(1, 7),
        "Dexterity6": Fraction(1, 7),
    }
    perfect = added(Regal(OrbTier.PERFECT).outcomes(data, magic), magic)
    assert perfect == {
        "IncreasedLife8": Fraction(4, 19),
        "IncreasedLife9": Fraction(4, 19),
        **{f"ChaosResist{n}": Fraction(1, 19) for n in (4, 5, 6)},
        "ItemFoundRarityIncrease3": Fraction(4, 19),
        "Dexterity6": Fraction(4, 19),
    }


@pytest.mark.parametrize("rarity", [Rarity.NORMAL, Rarity.RARE])
def test_a_regal_needs_a_magic_item(data, rarity):
    item = boots(data, rarity)
    reason = f"Regal Orb needs a magic item, this one is {rarity} (regal_orb.magic_to_rare)"
    assert Regal().refusal(data, item) == reason
    with pytest.raises(ActionRefused, match="needs a magic item"):
        Regal().outcomes(data, item)


# --- Exalted --------------------------------------------------------------------------------------------------------------------


def test_an_exalted_adds_one_mod_to_a_rare_with_room(data):
    """Rare MovementVelocity6, IncreasedLife9, Dexterity6: no prefix ladder is left, so the add is a suffix from ChaosResist 1500 and
    ItemFoundRarityIncrease 3000, total 4500: a ChaosResist 1/18, an ItemFoundRarityIncrease 2/9."""
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6")
    found = added(Exalted().outcomes(data, rare), rare)
    assert found == {**{f"ChaosResist{n}": Fraction(1, 18) for n in range(1, 7)}, **{f"ItemFoundRarityIncrease{n}": Fraction(2, 9) for n in (1, 2, 3)}}


def test_a_perfect_exalted_keeps_the_best_tier_of_a_ladder_under_its_floor(data):
    """Floor 50: ChaosResist4..6 750 and ItemFoundRarityIncrease3 (40, the best tier) 1000, total 1750."""
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6")
    found = added(Exalted(OrbTier.PERFECT).outcomes(data, rare), rare)
    assert found == {"ChaosResist4": Fraction(1, 7), "ChaosResist5": Fraction(1, 7), "ChaosResist6": Fraction(1, 7), "ItemFoundRarityIncrease3": Fraction(4, 7)}


def test_exalted_refusals(data, greaves_data):
    assert Exalted().refusal(data, boots(data, Rarity.MAGIC, "MovementVelocity6")) == (
        "Exalted Orb needs a rare item, this one is magic (exalted_orb.adds_to_rare)"
    )
    # Every ladder of the excerpt is on the item: room for a prefix, but nothing can roll.
    held = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "Dexterity6", "ChaosResist1", "ItemFoundRarityIncrease1")
    assert Exalted().refusal(data, held).startswith("no mod can roll on this rare item (item level 82)")
    full = Item.build(
        greaves_data, GREAVES, 82, Rarity.RARE,
        [mod(m) for m in ("MovementVelocity6", "IncreasedLife9", "IncreasedMana9", "FireResist8", "ColdResist8", "LightningResist8")],
    )  # fmt: skip
    assert Exalted(OrbTier.GREATER).refusal(greaves_data, full) == "the rare item has no free prefix or suffix (exalted_orb.adds_to_rare)"


# --- Chaos ----------------------------------------------------------------------------------------------------------------------

RARE_THREE = ("MovementVelocity6", "IncreasedLife9", "Dexterity6")


def test_a_chaos_removes_one_of_three_uniformly_then_adds_from_the_pool_left(data):
    """Each of the three leaves with 1/3. Without MovementVelocity6 the pool is MovementVelocity 6000 + the suffixes ChaosResist 1500
    and ItemFoundRarityIncrease 3000 = 10500; without IncreasedLife9, Life 9000 + 4500 = 13500; without Dexterity6, the suffixes
    1500 + 3000 + 1000 = 5500. The item comes back unchanged when the removed mod is drawn again:
    1/3 (1000/10500 + 1000/13500 + 1000/5500)."""
    rare = boots(data, Rarity.RARE, *RARE_THREE)
    found = by_mods(Chaos().outcomes(data, rare))
    same = Fraction(1, 3) * (Fraction(1000, 10500) + Fraction(1000, 13500) + Fraction(1000, 5500))
    assert found[frozenset(RARE_THREE)] == same
    assert found[frozenset({"IncreasedLife9", "Dexterity6", "ChaosResist1"})] == Fraction(1, 3) * Fraction(250, 10500)
    # Only the removal of Dexterity6 leaves both prefixes.
    assert found[frozenset({"MovementVelocity6", "IncreasedLife9", "ItemFoundRarityIncrease1"})] == Fraction(1, 3) * Fraction(1000, 5500)
    # Removing a prefix may bring a suffix (the add takes either side with room, `chaos_orb.added_side`).
    assert found[frozenset({"IncreasedLife9", "Dexterity6", "ItemFoundRarityIncrease3"})] == Fraction(1, 3) * Fraction(1000, 10500)
    assert all(outcome.item.rarity is Rarity.RARE and len(outcome.item.mods) == 3 for outcome in Chaos().outcomes(data, rare))


def test_a_chaos_never_removes_a_fractured_mod_but_removes_a_crafted_one(data):
    """MovementVelocity6 fractured: the removal is 1/2 each between IncreasedLife9 and the crafted ChaosResist4."""
    rare = boots(data, Rarity.RARE, mod("MovementVelocity6", fractured=True), "IncreasedLife9", mod("ChaosResist4", crafted=True))
    outcomes = Chaos().outcomes(data, rare)
    assert all(mod("MovementVelocity6", fractured=True) in outcome.item.mods for outcome in outcomes)
    assert sum(outcome.probability for outcome in outcomes) == 1
    found = {outcome.item.mods: outcome.probability for outcome in outcomes}
    assert len(found) == len(outcomes)
    fractured, crafted = mod("MovementVelocity6", fractured=True), mod("ChaosResist4", crafted=True)
    # Without IncreasedLife9: Life 9000 + suffixes IIR 3000 + Dex 1000 = 13000; without ChaosResist4: Life is held, suffixes 5500,
    # and ChaosResist4 drawn back is no longer crafted.
    assert found[Item(BOOTS, 82, Rarity.RARE, (fractured, crafted, mod("IncreasedLife1"))).mods] == Fraction(1, 2) * Fraction(1000, 13000)
    assert found[Item(BOOTS, 82, Rarity.RARE, (fractured, mod("IncreasedLife9"), mod("ChaosResist1"))).mods] == Fraction(1, 2) * Fraction(250, 5500)
    assert found[Item(BOOTS, 82, Rarity.RARE, (fractured, mod("IncreasedLife9"), mod("ChaosResist4"))).mods] == Fraction(1, 2) * Fraction(250, 5500)
    assert removable(rare) == (mod("ChaosResist4", crafted=True), mod("IncreasedLife9"))


def test_a_chaos_may_remove_an_unrevealed_desecrated_slot(data):
    """MovementVelocity6, IncreasedLife9 and an unrevealed suffix: 1/3 each; without the unrevealed slot the add is a suffix of 5500."""
    rare = boots(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", unrevealed=(Side.SUFFIX,))
    outcomes = Chaos().outcomes(data, rare)
    revealed_gone = {frozenset(m.mod_id for m in o.item.mods): o.probability for o in outcomes if not o.item.unrevealed}
    assert revealed_gone[frozenset({"MovementVelocity6", "IncreasedLife9", "Dexterity6"})] == Fraction(1, 3) * Fraction(1000, 5500)
    assert sum(revealed_gone.values()) == Fraction(1, 3)


def test_a_greater_chaos_floors_only_the_added_mod(data):
    """MovementVelocity1, IncreasedLife1, Dexterity6: the low mods leave as often as Dexterity6 (1/3 each, `floor_on_added_only`).
    Without MovementVelocity1 the floored pool is MovementVelocity4..6 3000, ChaosResist3..6 1000, ItemFoundRarityIncrease3 1000 =
    5000, so MovementVelocity6 replaces MovementVelocity1 with 1/3 x 1000/5000 = 1/15."""
    rare = boots(data, Rarity.RARE, "MovementVelocity1", "IncreasedLife1", "Dexterity6")
    found = by_mods(Chaos(OrbTier.GREATER).outcomes(data, rare))
    assert found[frozenset({"MovementVelocity6", "IncreasedLife1", "Dexterity6"})] == Fraction(1, 15)
    kept_low = {mods: p for mods, p in found.items() if {"MovementVelocity1", "IncreasedLife1"} <= mods}
    assert sum(kept_low.values()) == Fraction(1, 3)  # Dexterity6 left: 1/3, whatever is added


def test_chaos_refusals(data):
    assert Chaos().refusal(data, boots(data, Rarity.MAGIC, "MovementVelocity6")) == (
        "Chaos Orb needs a rare item, this one is magic (chaos_orb.swaps_one_mod)"
    )
    only_fractured = boots(data, Rarity.RARE, mod("MovementVelocity6", fractured=True))
    assert Chaos(OrbTier.PERFECT).refusal(data, only_fractured) == (
        "the item has no mod a Perfect Chaos Orb can remove: fractured mods stay (chaos_orb.swaps_one_mod, fracturing_orb.locks_mod)"
    )


# --- Alchemy --------------------------------------------------------------------------------------------------------------------


def test_an_alchemy_at_item_level_16_gives_one_mod_of_each_of_the_four_ladders(data):
    """Item level 16: MovementVelocity1, 2; IncreasedLife1..3; ChaosResist1; ItemFoundRarityIncrease1. Four ladders, four draws: each
    ladder comes once, its tier by its weights within the ladder (all equal), so 2 x 3 items of 1/6 each, two prefixes and two
    suffixes."""
    normal = boots(data, Rarity.NORMAL, item_level=16)
    found = by_mods(Alchemy().outcomes(data, normal))
    assert found == {
        frozenset({f"MovementVelocity{m}", f"IncreasedLife{life}", "ChaosResist1", "ItemFoundRarityIncrease1"}): Fraction(1, 6)
        for m in (1, 2)
        for life in (1, 2, 3)
    }
    assert all(outcome.item.rarity is Rarity.RARE for outcome in Alchemy().outcomes(data, normal))


def test_an_alchemy_on_a_magic_item_does_not_keep_its_mods(data):
    magic = boots(data, Rarity.MAGIC, "MovementVelocity2", "ItemFoundRarityIncrease1", item_level=16)
    assert Alchemy().outcomes(data, magic) == Alchemy().outcomes(data, boots(data, Rarity.NORMAL, item_level=16))


def test_an_alchemy_draws_the_side_split(data):
    """Item level 55: MovementVelocity1..4 (4000), IncreasedLife1..8 (8000), ChaosResist1..3 (750), ItemFoundRarityIncrease1..3
    (3000), Dexterity6 (1000). Five ladders, four draws, so exactly one ladder is missing: it is the last of a random order drawn by
    weight without replacement (no side fills, two prefix ladders and three suffix ladders). Hand-counted over the 120 orders: the
    split is 1 prefix + 3 suffixes when a prefix ladder is missing, else 2 + 2."""
    weights = {"MovementVelocity": 4000, "IncreasedLife": 8000, "ChaosResistance": 750, "ItemFoundRarityIncrease": 3000, "Dexterity": 1000}
    missing = dict.fromkeys(weights, Fraction(0))
    for order in itertools.permutations(weights):
        probability, left = Fraction(1), sum(weights.values())
        for ladder in order[:-1]:
            probability *= Fraction(weights[ladder], left)
            left -= weights[ladder]
        missing[order[-1]] += probability
    one_prefix = missing["MovementVelocity"] + missing["IncreasedLife"]

    outcomes = Alchemy().outcomes(data, boots(data, Rarity.NORMAL, item_level=55))
    assert sum(outcome.probability for outcome in outcomes) == 1
    splits: dict[int, Fraction] = {}
    for outcome in outcomes:
        prefixes = sum(1 for m in outcome.item.mods if data.mods[m.mod_id].generation_type == "prefix")
        splits[prefixes] = splits.get(prefixes, Fraction(0)) + outcome.probability
    assert splits == {1: one_prefix, 2: 1 - one_prefix}
    assert 0 < one_prefix < 1


def test_alchemy_refusals(data):
    assert Alchemy().refusal(data, boots(data, Rarity.RARE, "MovementVelocity6")) == (
        "Orb of Alchemy needs a magic or normal item, this one is rare (orb_of_alchemy.to_rare_with_four)"
    )
    # Item level 3: MovementVelocity1, IncreasedLife1, ItemFoundRarityIncrease1: three ladders cannot give four mods.
    assert Alchemy().refusal(data, boots(data, Rarity.NORMAL, item_level=3)) == (
        "Orb of Alchemy adds 4 mods, and after 3 of them no mod can roll on this rare item (item level 3) "
        "(orb_of_alchemy.to_rare_with_four)"
    )


# --- Annulment ------------------------------------------------------------------------------------------------------------------


def test_an_annulment_removes_one_mod_uniformly_and_keeps_the_rarity(data):
    magic = boots(data, Rarity.MAGIC, "MovementVelocity6", "Dexterity6")
    found = by_mods(Annulment().outcomes(data, magic))
    assert found == {frozenset({"MovementVelocity6"}): Fraction(1, 2), frozenset({"Dexterity6"}): Fraction(1, 2)}
    assert all(outcome.item.rarity is Rarity.MAGIC for outcome in Annulment().outcomes(data, magic))
    rare = boots(data, Rarity.RARE, mod("MovementVelocity6", fractured=True), "IncreasedLife9", "Dexterity6", unrevealed=(Side.SUFFIX,))
    outcomes = Annulment().outcomes(data, rare)
    assert [outcome.probability for outcome in outcomes] == [Fraction(1, 3)] * 3
    assert all(mod("MovementVelocity6", fractured=True) in outcome.item.mods for outcome in outcomes)
    assert sum(1 for outcome in outcomes if not outcome.item.unrevealed) == 1


def test_annulment_refusals(data):
    assert Annulment().refusal(data, boots(data, Rarity.NORMAL)) == (
        "Orb of Annulment needs a magic or rare item, this one is normal (orb_of_annulment.removes_one)"
    )
    assert Annulment().refusal(data, boots(data, Rarity.RARE, mod("MovementVelocity6", fractured=True))) == (
        "the item has no mod an Orb of Annulment can remove: fractured mods stay (orb_of_annulment.removes_one, fracturing_orb.locks_mod)"
    )


# --- lumping (what the planner asks for) ---------------------------------------------------------------------------------------


def test_lumped_draws_add_up_the_mods_of_one_side_groups_and_key(data):
    """Keyed by "is it MovementVelocity6": a plain Transmutation at item level 82 gives MovementVelocity6 (1000/20500), the other
    movement speeds as one draw (5000), one draw per other ladder: 6 outcomes."""
    key = lambda mod_id: mod_id == "MovementVelocity6"  # noqa: E731
    outcomes = Transmutation().outcomes(data, boots(data, Rarity.NORMAL), key)
    found = {outcome.item.mods[0].mod_id: outcome.probability for outcome in outcomes}
    assert found == {
        "MovementVelocity1": Fraction(5000, 20500),  # the first of MovementVelocity1..5, the pool's order
        "MovementVelocity6": Fraction(1000, 20500),
        "IncreasedLife1": Fraction(9000, 20500),
        "ChaosResist1": Fraction(1500, 20500),
        "Dexterity6": Fraction(1000, 20500),
        "ItemFoundRarityIncrease1": Fraction(3000, 20500),
    }
    lumped = Chaos().outcomes(data, boots(data, Rarity.RARE, *RARE_THREE), key)
    unlumped = Chaos().outcomes(data, boots(data, Rarity.RARE, *RARE_THREE))
    assert sum(o.probability for o in lumped) == 1 and len(lumped) < len(unlumped)
