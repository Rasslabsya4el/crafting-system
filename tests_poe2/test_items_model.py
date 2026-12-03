"""The PoE2 item model (#1852) on a committed excerpt of the pinned data (`fixtures/items/`, made by its `make_excerpt.py`):
building and validating items, capacity from the claims, the limit raises of socket-bound augments, and tier ladders.

Hand-worked numbers (from the excerpt's records, repoe-fork 0.5.5.10):
- capacity (claims `affix_count.*`): magic 1 + 1, rare 3 + 3, rare jewel (class Jewel) 2 + 2, normal 0 + 0.
- the IncreasedLife ladder on Rawhide Boots: IncreasedLife1..9 roll there (required levels 1, 6, 16, 24, 33, 38, 46, 54, 60;
  IncreasedLife10..13 are body armour, shield, helmet and belt only), so 9 tiers: IncreasedLife9 is tier 1, IncreasedLife1 tier 9.
- the FireResist ladder: FireResist1..8 (levels 1, 12, 24, 36, 48, 60, 71, 82), FireResist2 is tier 7.
"""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import (
    Capacity,
    CapacityError,
    CraftedLimitError,
    DesecratedLimitError,
    ExplicitMod,
    GroupConflictError,
    Item,
    ItemLevelError,
    LimitRaise,
    ModSlotError,
    Quality,
    Rarity,
    RarityError,
    Side,
    StateError,
    TierError,
    UnknownBaseError,
    UnknownModError,
    capacity,
    crafted_limit,
    desecrated_limit,
    ladder,
    limit_raise,
    mod_tier,
    top_tier,
)
from crafting_system_poe2.items.tiers import ladder_key
from crafting_system_poe2.rules import Confidence, get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "items"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"
AMULET = "Metadata/Items/Amulets/FourAmulet4"
JEWEL = "Metadata/Items/Jewels/JewelDex"
FLASK = "Metadata/Items/Flasks/FourFlaskLife1"
DESECRATED = "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance"


def load_fixture():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def data():
    return load_fixture()


@pytest.fixture
def jewel_data(monkeypatch):
    """The excerpt with the jewel affixes (domain misc) kept, which the data module drops today (#1858)."""
    monkeypatch.setattr(normalize_module, "KEPT_DOMAINS", normalize_module.KEPT_DOMAINS | {"misc"})
    return load_fixture()


def mods(*ids: str, **marks: bool) -> list[ExplicitMod]:
    return [ExplicitMod(mod_id, **marks) for mod_id in ids]


# -- capacity from the claims ------------------------------------------------------------------------------------------------------


def test_capacity_by_rarity_and_class_matches_the_claims(data, jewel_data):
    assert capacity(data, BOOTS, Rarity.NORMAL) == Capacity(0, 0)
    assert capacity(data, BOOTS, Rarity.MAGIC) == Capacity(1, 1)
    assert capacity(data, BOOTS, Rarity.RARE) == Capacity(3, 3)
    assert capacity(data, AMULET, Rarity.RARE) == Capacity(3, 3)
    assert capacity(jewel_data, JEWEL, Rarity.MAGIC) == Capacity(1, 1)
    assert capacity(jewel_data, JEWEL, Rarity.RARE) == Capacity(2, 2)
    assert crafted_limit() == 1
    assert desecrated_limit() == 1


def test_limit_raises_add_to_magic_and_rare_but_never_to_normal(data):
    raised = LimitRaise(suffix=1, crafted=1)
    assert capacity(data, BOOTS, Rarity.RARE, raised) == Capacity(3, 4)
    assert capacity(data, BOOTS, Rarity.MAGIC, raised) == Capacity(1, 2)
    assert capacity(data, BOOTS, Rarity.NORMAL, raised) == Capacity(0, 0)
    assert crafted_limit(raised) == 2
    with pytest.raises(StateError, match="negative"):
        LimitRaise(suffix=-1)


SUFFIX_RUNE = "Metadata/Items/SoulCores/RuneWarpingAdditionalSuffix"  # Serle's Triumph
CRAFTED_RUNE = "Metadata/Items/SoulCores/RuneWarpingAdditionalCraftedMod"  # Astrid's Creativity


def test_the_raising_augments_map_to_their_raise_from_the_claims(data):
    """#1857: `augment.raises_suffix` and `augment.raises_crafted` name each rune and what it adds; `limit_raise` reads them."""
    assert dict(get_rule("augment.raises_suffix").value) == {"augment": SUFFIX_RUNE, "suffix": 1}
    assert dict(get_rule("augment.raises_crafted").value) == {"augment": CRAFTED_RUNE, "crafted": 1}
    assert limit_raise(data, ()) == LimitRaise()
    assert limit_raise(data, [SUFFIX_RUNE]) == LimitRaise(suffix=1)
    assert limit_raise(data, [CRAFTED_RUNE]) == LimitRaise(crafted=1)
    assert limit_raise(data, [CRAFTED_RUNE, SUFFIX_RUNE]) == LimitRaise(suffix=1, crafted=1)
    four_suffixes = mods("FireResist1", "Dexterity1", "Strength1", "ChaosResist1")
    Item.build(data, AMULET, 30, Rarity.RARE, four_suffixes, raised=limit_raise(data, [SUFFIX_RUNE]))


def test_limit_raise_refuses_an_unknown_augment_and_one_over_its_limit(data):
    with pytest.raises(StateError, match="augment Metadata/Items/SoulCores/NoSuchRune is not in the game data"):
        limit_raise(data, ["Metadata/Items/SoulCores/NoSuchRune"])
    with pytest.raises(StateError, match="socketed 2 times; an item takes at most 1 of it"):
        limit_raise(data, [SUFFIX_RUNE, SUFFIX_RUNE])


def test_the_raise_counts_on_the_rarities_its_claim_names():
    """`augment.raise_on_magic` (assumed, #1848): magic and rare; `capacity` reads it (normal holds no mod anyway)."""
    rule = get_rule("augment.raise_on_magic")
    assert rule.confidence is Confidence.ASSUMED
    assert set(rule.value["rarities"]) == {"magic", "rare"}


def test_the_tier_ladder_scope_is_read_from_its_claim(data):
    """`mod_tier.ladder_scope` (assumed, #1848) names the fields of a ladder; the IncreasedLife ladder on boots is 9 rungs by it."""
    rule = get_rule("mod_tier.ladder_scope")
    assert rule.confidence is Confidence.ASSUMED
    assert tuple(rule.value["fields"]) == ("type", "generation_type", "domain")
    mod = data.mods["IncreasedLife3"]
    assert ladder_key(mod) == (mod.type, mod.generation_type, mod.domain)
    assert len(ladder(data, BOOTS, "IncreasedLife3")) == 9


# -- refusals, each with its reason --------------------------------------------------------------------------------------------------


def test_an_item_over_capacity_is_refused(data, jewel_data):
    with pytest.raises(CapacityError, match="2 prefixes on a magic Boots that holds 1"):
        Item.build(data, BOOTS, 30, Rarity.MAGIC, mods("IncreasedLife2", "MovementVelocity1"))
    with pytest.raises(CapacityError, match="4 suffixes on a rare Amulet that holds 3"):
        Item.build(data, AMULET, 30, Rarity.RARE, mods("FireResist1", "Dexterity1", "Strength1", "ChaosResist1"))
    with pytest.raises(CapacityError, match="3 prefixes on a rare Jewel that holds 2"):
        Item.build(jewel_data, JEWEL, 30, Rarity.RARE, mods("JewelAttackDamage", "JewelElementalDamage", "JewelEvasion"))
    with pytest.raises(CapacityError, match="1 prefixes on a normal Boots that holds 0"):
        Item.build(data, BOOTS, 30, Rarity.NORMAL, mods("IncreasedLife2"))


def test_an_unrevealed_desecrated_slot_takes_a_slot_of_its_side(data):
    full = mods("IncreasedLife2", "IncreasedMana1", "SpellDamage1")
    Item.build(data, AMULET, 30, Rarity.RARE, full, unrevealed=(Side.SUFFIX,))
    with pytest.raises(CapacityError, match="4 prefixes on a rare Amulet that holds 3"):
        Item.build(data, AMULET, 30, Rarity.RARE, full, unrevealed=(Side.PREFIX,))


def test_two_mods_of_one_group_are_refused(data):
    with pytest.raises(GroupConflictError, match="IncreasedLife2 and IncreasedLife3 share the mod group IncreasedLife"):
        Item.build(data, BOOTS, 30, Rarity.RARE, mods("IncreasedLife3", "IncreasedLife2"))
    with pytest.raises(GroupConflictError, match="share the mod group SpellDamage"):
        Item.build(data, AMULET, 30, Rarity.RARE, mods("SpellDamage1", "SpellDamageRing1"))
    with pytest.raises(GroupConflictError, match="FireResist1 is on the item twice"):
        Item(BOOTS, 30, Rarity.RARE, mods("FireResist1", "FireResist1"))


def test_two_crafted_mods_are_refused(data):
    two = [ExplicitMod("IncreasedLife2", crafted=True), ExplicitMod("FireResist1", crafted=True)]
    with pytest.raises(CraftedLimitError, match=r"2 crafted mods \(FireResist1, IncreasedLife2\); the item holds 1"):
        Item.build(data, BOOTS, 30, Rarity.RARE, two)
    Item.build(data, BOOTS, 30, Rarity.RARE, two[:1])


def test_two_desecrated_mods_are_refused_revealed_or_not(data):
    revealed = ExplicitMod(DESECRATED, desecrated=True)
    with pytest.raises(DesecratedLimitError, match="2 desecrated mods"):
        Item.build(data, BOOTS, 70, Rarity.RARE, [revealed], unrevealed=(Side.PREFIX,))
    with pytest.raises(DesecratedLimitError, match="2 desecrated mods"):
        Item.build(data, BOOTS, 70, Rarity.RARE, (), unrevealed=(Side.PREFIX, Side.SUFFIX))
    with pytest.raises(DesecratedLimitError, match="2 desecrated mods"):
        Item.build(data, BOOTS, 70, Rarity.RARE, [revealed, ExplicitMod("IncreasedLife2", desecrated=True)])
    # one desecrated and one crafted mod together are fine (mod_limits.desecrated_not_crafted)
    Item.build(data, BOOTS, 70, Rarity.RARE, [revealed, ExplicitMod("IncreasedLife2", crafted=True)])


def test_the_plus_one_suffix_and_plus_one_crafted_raises_change_what_is_refused(data):
    four_suffixes = mods("FireResist1", "Dexterity1", "Strength1", "ChaosResist1")
    with pytest.raises(CapacityError):
        Item.build(data, AMULET, 30, Rarity.RARE, four_suffixes)
    Item.build(data, AMULET, 30, Rarity.RARE, four_suffixes, raised=LimitRaise(suffix=1))
    with pytest.raises(CapacityError, match="5 suffixes on a rare Amulet that holds 4"):
        Item.build(data, AMULET, 30, Rarity.RARE, [*four_suffixes, ExplicitMod("CriticalStrikeChance1")], raised=LimitRaise(suffix=1))
    with pytest.raises(CapacityError, match="4 prefixes"):  # the suffix raise gives no prefix
        Item.build(data, AMULET, 30, Rarity.RARE, mods("IncreasedLife1", "IncreasedMana1", "SpellDamage1", "IncreasedLife2"), raised=LimitRaise(suffix=1))

    two_crafted = [ExplicitMod("IncreasedLife2", crafted=True), ExplicitMod("FireResist1", crafted=True)]
    with pytest.raises(CraftedLimitError):
        Item.build(data, BOOTS, 30, Rarity.RARE, two_crafted)
    Item.build(data, BOOTS, 30, Rarity.RARE, two_crafted, raised=LimitRaise(crafted=1))
    with pytest.raises(CraftedLimitError, match="3 crafted mods.*holds 2"):
        Item.build(data, BOOTS, 30, Rarity.RARE, [*two_crafted, ExplicitMod("Dexterity1", crafted=True)], raised=LimitRaise(crafted=1))


def test_other_refusals(data, jewel_data):
    with pytest.raises(RarityError, match="LifeFlask.*never rare"):
        Item.build(data, FLASK, 30, Rarity.RARE)
    Item.build(data, FLASK, 30, Rarity.MAGIC)
    with pytest.raises(UnknownBaseError):
        Item.build(data, "Metadata/Items/Nothing", 30, Rarity.RARE)
    with pytest.raises(UnknownModError):
        Item.build(data, BOOTS, 30, Rarity.RARE, mods("NoSuchMod"))
    with pytest.raises(ItemLevelError):
        Item(BOOTS, 0, Rarity.RARE)
    with pytest.raises(ModSlotError, match="domain desecrated and must be marked desecrated"):
        Item.build(data, BOOTS, 70, Rarity.RARE, mods(DESECRATED))
    with pytest.raises(ModSlotError, match="domain misc; a base of domain item does not take it"):
        Item.build(jewel_data, BOOTS, 30, Rarity.RARE, mods("JewelAttackSpeed"))
    with pytest.raises(StateError, match="fractured and desecrated"):
        Item(BOOTS, 70, Rarity.RARE, [ExplicitMod(DESECRATED, fractured=True, desecrated=True)])
    with pytest.raises(StateError, match="crafted and desecrated"):
        Item(BOOTS, 70, Rarity.RARE, [ExplicitMod(DESECRATED, crafted=True, desecrated=True)])
    with pytest.raises(StateError, match="magic item cannot be sanctified"):
        Item(BOOTS, 70, Rarity.MAGIC, sanctified=True)
    with pytest.raises(StateError, match="not an implicit of base"):
        Item.build(data, AMULET, 30, Rarity.RARE, implicits=("AmuletImplicitStrength1",))
    with pytest.raises(StateError, match="negative"):
        Item(AMULET, 30, Rarity.RARE, quality=Quality(-1))
    with pytest.raises(StateError, match="rarity 'Rare' is not one of"):
        Item(BOOTS, 30, "Rare")
    with pytest.raises(StateError, match="2 fractured mods.*at most one"):
        Item(BOOTS, 30, Rarity.RARE, [ExplicitMod("FireResist1", fractured=True), ExplicitMod("IncreasedLife2", fractured=True)])
    with pytest.raises(ModSlotError, match="domain crafted, a bench craft PoE2 does not have"):
        Item.build(data, BOOTS, 30, Rarity.RARE, mods("StrIntMasterItemGenerationCanHaveMultipleCraftedMods", crafted=True))


def test_an_item_is_a_value_with_its_states(data):
    a = Item.build(
        data,
        AMULET,
        80,
        Rarity.RARE,
        [ExplicitMod("FireResist2", fractured=True), ExplicitMod("IncreasedLife2", crafted=True), ExplicitMod(DESECRATED, desecrated=True)],
        quality=Quality(20, "attack"),
        corrupted=True,
        sanctified=True,
        mirrored=True,
    )
    b = Item.build(
        data,
        AMULET,
        80,
        Rarity.RARE,
        [ExplicitMod(DESECRATED, desecrated=True), ExplicitMod("IncreasedLife2", crafted=True), ExplicitMod("FireResist2", fractured=True)],
        quality=Quality(20, "attack"),
        corrupted=True,
        sanctified=True,
        mirrored=True,
    )
    assert a == b and hash(a) == hash(b)
    assert a.implicits == ("AmuletImplicitDexterity1",)
    assert a.on_side(data, Side.PREFIX) == 1 and a.on_side(data, Side.SUFFIX) == 2
    assert a != Item.build(data, AMULET, 80, Rarity.RARE, a.mods, quality=Quality(20, "attack"), corrupted=True, sanctified=True)


# -- tiers from the data ---------------------------------------------------------------------------------------------------------------


def test_the_tier_ladder_of_a_mod_family_matches_the_hand_count(data):
    assert ladder(data, BOOTS, "IncreasedLife5") == (
        ("IncreasedLife9", 1, 60),
        ("IncreasedLife8", 2, 54),
        ("IncreasedLife7", 3, 46),
        ("IncreasedLife6", 4, 38),
        ("IncreasedLife5", 5, 33),
        ("IncreasedLife4", 6, 24),
        ("IncreasedLife3", 7, 16),
        ("IncreasedLife2", 8, 6),
        ("IncreasedLife1", 9, 1),
    )
    assert [rung[1] for rung in ladder(data, BOOTS, "FireResist1")] == list(range(1, 9))
    assert mod_tier(data, BOOTS, "FireResist2") == 7
    assert mod_tier(data, BOOTS, "MovementVelocity6") == 1
    assert top_tier(data, BOOTS, "IncreasedLife1", 40) == 4  # IncreasedLife6, level 38
    assert top_tier(data, BOOTS, "ChaosResist1", 10) is None  # ChaosResist1 needs 16


def test_an_item_reads_its_tiers_and_a_mod_its_tags_refuse_has_none(data, jewel_data):
    item = Item.build(data, AMULET, 30, Rarity.RARE, [ExplicitMod("IncreasedLife3", fractured=True), ExplicitMod("FireResist2")])
    assert dict(item.tiers(data)) == {"FireResist2": 7, "IncreasedLife3": 7}
    with pytest.raises(TierError, match="tags do not let it roll"):
        mod_tier(data, BOOTS, "TimeInfluenceMovementSpeed1")  # chronomancy: Craft of Exile weighs it on boots (#1846)
    jewel = Item.build(jewel_data, JEWEL, 30, Rarity.RARE, mods("JewelAttackDamage", "JewelAttackSpeed"))
    assert dict(jewel.tiers(jewel_data)) == {"JewelAttackDamage": 1, "JewelAttackSpeed": 1}  # regular jewels have no ladders
