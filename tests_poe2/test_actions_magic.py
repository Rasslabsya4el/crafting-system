"""The magic orbs (#1863): Transmutation and Augmentation in their three tiers, on the committed excerpt `fixtures/actions/` (made by
its `make_excerpt.py`, Rawhide Boots of repoe-fork 0.5.5.10 with Craft of Exile 0.5.5.5 weights).

Hand-worked from the excerpt's records (required level, Craft of Exile weight on the boots):
- prefixes: MovementVelocity1..6 (levels 1, 16, 33, 46, 65, 82; 1000 each), IncreasedLife1..9 (1, 6, 16, 24, 33, 38, 46, 54, 60; 1000);
- suffixes: ChaosResist1..6 (16, 30, 44, 56, 68, 81; 250 each), ItemFoundRarityIncrease1..3 (3, 24, 40; 1000), Dexterity6 (55; 1000);
  Strength6 and Intelligence6 do not roll on dex boots.
- floors (claim `currency_tier.floors`): Transmutation and Augmentation 44 (Greater), 70 (Perfect).
"""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.actions import ActionRefused, Augmentation, OrbTier, Transmutation, floor_of, floored
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, LimitRaise, Quality, Rarity, pool
from crafting_system_poe2.rules import get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "actions"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"


def load_fixture():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def data():
    return load_fixture()


def boots(data, rarity, *mod_ids, item_level=82, **states):
    return Item.build(data, BOOTS, item_level, rarity, [ExplicitMod(mod_id) for mod_id in mod_ids], **states)


def added(outcomes, before: Item) -> dict[str, Fraction]:
    """The mod each outcome adds to `before`, to its probability; checks that the probabilities sum to exactly 1."""
    assert sum(outcome.probability for outcome in outcomes) == 1
    found = {}
    for outcome in outcomes:
        (new,) = set(outcome.item.mods) - set(before.mods)
        found[new.mod_id] = outcome.probability
    assert len(found) == len(outcomes)
    return found


def test_the_floors_are_read_from_the_claims():
    floors = get_rule("currency_tier.floors").value
    assert floor_of("orb_of_transmutation", OrbTier.GREATER) == floors["orb_of_transmutation"]["greater"] == 44
    assert floor_of("orb_of_augmentation", OrbTier.PERFECT) == floors["orb_of_augmentation"]["perfect"] == 70
    assert floor_of("orb_of_transmutation", OrbTier.PLAIN) is None
    assert [Transmutation(tier).name for tier in OrbTier] == [
        "Orb of Transmutation",
        "Greater Orb of Transmutation",
        "Perfect Orb of Transmutation",
    ]


def test_a_plain_transmutation_on_normal_boots_draws_the_whole_pool(data):
    """Item level 82: every mod of the excerpt that rolls on the boots. Total 6000 + 9000 (prefixes) + 1500 + 3000 + 1000 = 20500,
    so a mod of weight 1000 comes 1000/20500 = 2/41 and a ChaosResist 250/20500 = 1/82."""
    normal = boots(data, Rarity.NORMAL)
    outcomes = Transmutation().outcomes(data, normal)
    found = added(outcomes, normal)
    assert len(found) == 25
    assert found["MovementVelocity6"] == found["IncreasedLife1"] == found["Dexterity6"] == Fraction(2, 41)
    assert found["ChaosResist1"] == found["ChaosResist6"] == Fraction(1, 82)
    assert "Strength6" not in found and "Intelligence6" not in found
    assert all(outcome.item.rarity is Rarity.MAGIC for outcome in outcomes)


def test_a_greater_transmutation_keeps_the_mods_at_44_and_up_and_the_best_tier_below(data):
    """Floor 44: MovementVelocity4, 5, 6 (46, 65, 82), IncreasedLife7, 8, 9 (46, 54, 60), ChaosResist3..6 (44 counts: at least the
    floor), Dexterity6 (55); every ItemFoundRarityIncrease is below 44, so its best tier ItemFoundRarityIncrease3 (40) stays
    (`currency_tier.best_tier_stays`). Total 3000 + 3000 + 1000 + 1000 + 1000 = 9000: a 1000 mod 1/9, a ChaosResist 1/36."""
    found = added(Transmutation(OrbTier.GREATER).outcomes(data, boots(data, Rarity.NORMAL)), boots(data, Rarity.NORMAL))
    assert found == {
        **{mod: Fraction(1, 9) for mod in ("MovementVelocity4", "MovementVelocity5", "MovementVelocity6")},
        **{mod: Fraction(1, 9) for mod in ("IncreasedLife7", "IncreasedLife8", "IncreasedLife9")},
        **{f"ChaosResist{n}": Fraction(1, 36) for n in (3, 4, 5, 6)},
        "ItemFoundRarityIncrease3": Fraction(1, 9),
        "Dexterity6": Fraction(1, 9),
    }


def test_a_perfect_transmutation_at_item_level_82(data):
    """Floor 70: MovementVelocity6 (82) and ChaosResist6 (81) reach it; IncreasedLife, ItemFoundRarityIncrease and Dexterity do not,
    so their best tiers stay: IncreasedLife9 (60), ItemFoundRarityIncrease3 (40), Dexterity6 (55). Total 4 * 1000 + 250 = 4250."""
    normal = boots(data, Rarity.NORMAL)
    assert added(Transmutation(OrbTier.PERFECT).outcomes(data, normal), normal) == {
        "MovementVelocity6": Fraction(4, 17),
        "IncreasedLife9": Fraction(4, 17),
        "ItemFoundRarityIncrease3": Fraction(4, 17),
        "Dexterity6": Fraction(4, 17),
        "ChaosResist6": Fraction(1, 17),
    }


def test_a_perfect_transmutation_at_item_level_50_keeps_the_best_tier_the_level_allows(data):
    """Item level 50: no mod reaches 70, so each ladder keeps its best tier of level 50 or less: MovementVelocity4 (46),
    IncreasedLife7 (46), ChaosResist3 (44), ItemFoundRarityIncrease3 (40); Dexterity6 (55) is above the item level. Total 3250."""
    normal = boots(data, Rarity.NORMAL, item_level=50)
    assert added(Transmutation(OrbTier.PERFECT).outcomes(data, normal), normal) == {
        "MovementVelocity4": Fraction(4, 13),
        "IncreasedLife7": Fraction(4, 13),
        "ItemFoundRarityIncrease3": Fraction(4, 13),
        "ChaosResist3": Fraction(1, 13),
    }


def test_a_transmutation_keeps_the_rest_of_the_item(data):
    normal = boots(data, Rarity.NORMAL, quality=Quality(20))
    for outcome in Transmutation(OrbTier.PERFECT).outcomes(data, normal):
        assert (outcome.item.base_id, outcome.item.item_level, outcome.item.implicits, outcome.item.quality) == (
            BOOTS, 82, normal.implicits, Quality(20)
        )
        outcome.item.validate(data)


def test_augmentation_on_a_one_prefix_magic_item_draws_a_suffix(data):
    """Magic boots, item level 82, MovementVelocity5: the prefix side is full (1 of 1), so only suffixes.
    Plain: ChaosResist1..6 (1500), ItemFoundRarityIncrease1..3 (3000), Dexterity6 (1000) = 5500: 1/22 a ChaosResist, 2/11 the rest.
    Greater: ChaosResist3..6 (1000), ItemFoundRarityIncrease3 (best below 44), Dexterity6 = 3000.
    Perfect: ChaosResist6 (250), ItemFoundRarityIncrease3, Dexterity6 = 2250: 1/9, 4/9, 4/9."""
    magic = boots(data, Rarity.MAGIC, "MovementVelocity5")
    plain = added(Augmentation().outcomes(data, magic), magic)
    assert plain == {
        **{f"ChaosResist{n}": Fraction(1, 22) for n in range(1, 7)},
        **{f"ItemFoundRarityIncrease{n}": Fraction(2, 11) for n in range(1, 4)},
        "Dexterity6": Fraction(2, 11),
    }
    greater = added(Augmentation(OrbTier.GREATER).outcomes(data, magic), magic)
    assert greater == {
        **{f"ChaosResist{n}": Fraction(1, 12) for n in range(3, 7)},
        "ItemFoundRarityIncrease3": Fraction(1, 3),
        "Dexterity6": Fraction(1, 3),
    }
    perfect = Augmentation(OrbTier.PERFECT).outcomes(data, magic)
    assert added(perfect, magic) == {
        "ChaosResist6": Fraction(1, 9),
        "ItemFoundRarityIncrease3": Fraction(4, 9),
        "Dexterity6": Fraction(4, 9),
    }
    chaos = next(outcome.item for outcome in perfect if ExplicitMod("ChaosResist6") in outcome.item.mods)
    assert chaos == boots(data, Rarity.MAGIC, "MovementVelocity5", "ChaosResist6")


def test_augmentation_on_a_one_suffix_magic_item_draws_a_prefix(data):
    """Magic boots with ItemFoundRarityIncrease2: Perfect leaves MovementVelocity6 (82) and IncreasedLife9 (best, 60): 1/2 each."""
    magic = boots(data, Rarity.MAGIC, "ItemFoundRarityIncrease2")
    assert added(Augmentation(OrbTier.PERFECT).outcomes(data, magic), magic) == {
        "MovementVelocity6": Fraction(1, 2),
        "IncreasedLife9": Fraction(1, 2),
    }


@pytest.mark.parametrize(
    ("action", "rarity", "mods", "item_level", "words"),
    [
        (Transmutation(), Rarity.MAGIC, ("MovementVelocity5",), 82,
         "needs a normal item, this one is magic (orb_of_transmutation.normal_to_magic)"),
        (Transmutation(OrbTier.PERFECT), Rarity.RARE, (), 82, "needs a normal item, this one is rare"),
        (Augmentation(), Rarity.NORMAL, (), 82, "needs a magic item, this one is normal (orb_of_augmentation.adds_to_magic)"),
        (Augmentation(OrbTier.GREATER), Rarity.RARE, ("MovementVelocity5",), 82, "needs a magic item, this one is rare"),
        (Augmentation(), Rarity.MAGIC, ("MovementVelocity5", "ChaosResist1"), 82, "no free prefix or suffix"),
        # item level 2, prefix taken: no suffix of the excerpt has a required level of 2 or less
        (Augmentation(OrbTier.PERFECT), Rarity.MAGIC, ("MovementVelocity1",), 2, "no mod can roll on this magic item (item level 2)"),
    ],
)
def test_refusals(data, action, rarity, mods, item_level, words):
    item = boots(data, rarity, *mods, item_level=item_level)
    reason = action.refusal(data, item)
    assert reason is not None and words in reason
    with pytest.raises(ActionRefused, match=words.replace("(", r"\(").replace(")", r"\)")):
        action.outcomes(data, item)


def test_legal_actions_give_no_refusal(data):
    assert Transmutation(OrbTier.PERFECT).refusal(data, boots(data, Rarity.NORMAL)) is None
    assert Augmentation().refusal(data, boots(data, Rarity.MAGIC, "ChaosResist1")) is None


def test_the_floor_cut_alone(data):
    """No floor is the pool unchanged; a floor above every mod keeps the best tier of each ladder."""
    found = pool(data, boots(data, Rarity.MAGIC))
    assert floored(data, found, None) is found
    assert {entry.mod_id for entry in floored(data, found, 100).entries} == {
        "MovementVelocity6",
        "IncreasedLife9",
        "ChaosResist6",
        "ItemFoundRarityIncrease3",
        "Dexterity6",
    }


def test_a_raised_suffix_limit_opens_the_side_and_a_taken_group_stays_out_of_the_floor_cut(data):
    """Magic boots with MovementVelocity5 and ChaosResist2 and an augment's +1 suffix (`LimitRaise.suffix`): one suffix is free.
    The ChaosResist group is on the item, so no ChaosResist is drawn, and the floor brings none back: Perfect leaves
    ItemFoundRarityIncrease3 (best, 40) and Dexterity6 (best, 55), 1/2 each; plain leaves ItemFoundRarityIncrease1..3, Dexterity6."""
    magic = boots(data, Rarity.MAGIC, "MovementVelocity5", "ChaosResist2", raised=LimitRaise(suffix=1))
    assert added(Augmentation(OrbTier.PERFECT).outcomes(data, magic), magic) == {
        "ItemFoundRarityIncrease3": Fraction(1, 2),
        "Dexterity6": Fraction(1, 2),
    }
    assert added(Augmentation().outcomes(data, magic), magic) == {
        **{f"ItemFoundRarityIncrease{n}": Fraction(1, 4) for n in range(1, 4)},
        "Dexterity6": Fraction(1, 4),
    }


def test_an_invalid_item_is_the_callers_bug_not_a_refusal(data):
    """A normal item holding a mod is no item (`CapacityError`): both calls raise it, neither returns a reason."""
    bad = Item(BOOTS, 82, Rarity.NORMAL, (ExplicitMod("MovementVelocity5"),))
    with pytest.raises(ItemError):
        Transmutation().refusal(data, bad)
    with pytest.raises(ItemError):
        Augmentation().outcomes(data, bad)


def test_the_claims_still_add_one_mod():
    """The orbs and the essence draw or add exactly one mod (`ADDS`); a claim saying otherwise must fail here, not in a plan."""
    from crafting_system_poe2.actions import essence, magic

    assert get_rule("orb_of_transmutation.normal_to_magic").value["adds"] == magic.ADDS
    assert get_rule("orb_of_augmentation.adds_to_magic").value["adds"] == magic.ADDS
    assert get_rule("essence.lower_tiers_magic_to_rare").value["adds"] == essence.ADDS
