"""Where Craft of Exile's weights and the game's spawn tags disagree on whether a mod can roll (#1846), and where Craft of Exile has
no row (#1847): the tags decide whether a mod can roll, read on the item's tags (`mod_weight.can_roll_by_item_tags`), Craft of
Exile's figure is its weight as it is (`mod_weight.craft_of_exile_absolute`, `mod_weight.desecrated_as_given`), and a pair with no
figure is never drawn (`mod_weight.no_weight_not_drawn`).

One hand-worked pair of each kind on the committed excerpt `fixtures/weights_pairs/` (made by its `make_excerpt.py` from the pinned
data, so CI runs them), and the counts of the claims on the pinned export itself where the cache holds it (skipped elsewhere: the
excerpt carries the cases on CI). Weights read from the excerpt's `classmods`:

- Rawhide Boots (class 9): TimeInfluenceMovementSpeed1 1000, spawn tags chronomancy 1, default 0; the boots' tags have no
  chronomancy, Uhtred's Sidereus (`RuneWarpingTimeInfluence`, "Can roll Chronomancy modifiers") adds it.
- Grasping Mail (class 105): tags str_dex_int_armour, body_armour, armour, default; its implicit ItemCanAlsoRollRingMods adds ring,
  genesis_tree_caster, genesis_tree_minion. AllAttributes1 400 (spawn amulet 1, ring 1), SpellDamageRing1 1 (genesis_tree_caster
  1), MinionDamage1 1 (genesis_tree_minion 1), Strength1 1000 (str_dex_int_armour 1).
- Jade Amulet (class 34): tags amulet, default. SpellDamageRing1 1 and MinionDamage1 1 (genesis_tree tags only),
  ChaosNonAilmentDamageOverTimeMultiplierUber1 1 (gloves_elder, amulet_elder only): no tag of the export admits them there. The
  desecrated AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance 1 (spawn amulet 1) and GenesisTreeAmuletAnaemiaOnHit 1000
  (spawn ring 0, belt 0, breach_desecration 1, default 0).
- Clay Trap: in no class of the file; TrapDamageOnWeapon1 (trap 1) and FireDamagePrefixOnWeapon1 (trap 1) roll on it by its tags.
- [DNT] Halfsword and Random One Handed Sword (HiddenItem): placeholders, in no class; Strength1 rolls on both by their tags.
"""

import json
from collections import Counter
from pathlib import Path

import pytest

from crafting_system_poe2.actions.draw import draws
from crafting_system_poe2.data import MissingDataError, load_game_data
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.coverage import is_placeholder, weight_coverage
from crafting_system_poe2.data.errors import RawFormatError
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import (
    ExplicitMod,
    Item,
    LimitRaise,
    Rarity,
    Side,
    StateError,
    TierError,
    item_tags,
    limit_raise,
    mod_tier,
    pool,
    weighted_but_refused,
)
from crafting_system_poe2.rules import Confidence, get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "weights_pairs"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"
MAIL = "Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt3"
AMULET = "Metadata/Items/Amulets/FourAmulet4"
TRAP = "Metadata/Items/Weapons/TwoHandWeapons/Traps/FourTrap1"
DNT = "Metadata/Items/Weapons/OneHandWeapons/OneHandSwords/FourOneHandSword1Endgame"
HIDDEN = "Metadata/Items/Weapons/OneHandWeapons/OneHandSwords/FourOneHandSwordGamble"
UHTRED = "Metadata/Items/SoulCores/RuneWarpingTimeInfluence"
SERLE = "Metadata/Items/SoulCores/RuneWarpingAdditionalSuffix"
CHRONO = "TimeInfluenceMovementSpeed1"
ABYSS = "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance"
GENESIS_DESECRATED = "GenesisTreeAmuletAnaemiaOnHit"
ELDER = "ChaosNonAilmentDamageOverTimeMultiplierUber1"
P, S = Side.PREFIX, Side.SUFFIX


def raw_fixture() -> dict:
    return {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}


def normalize(raw: dict):
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def data():
    return normalize(raw_fixture())


def entries(found) -> list[tuple[str, Side, int]]:
    return [(entry.mod_id, entry.side, entry.weight) for entry in found.entries]


def every_tag(data) -> frozenset[str]:
    """Every tag an item of the data can have: any base's tags with its implicits' tags, and every warping rune's tag."""
    return frozenset().union(*(item_tags(data, base) for base in data.base_items), get_rule("augment.warping_adds_tag").value.values())


def test_the_claims_are_registered_with_their_confidence():
    assert get_rule("mod_weight.can_roll_by_item_tags").confidence is Confidence.STATED
    assert get_rule("augment.warping_adds_tag").confidence is Confidence.STATED
    assert get_rule("mod_weight.no_weight_not_drawn").confidence is Confidence.OWNER
    assert get_rule("mod_weight.desecrated_as_given").value == {"exclusive_abyss": 1, "genesis_tree": 1000}
    assert get_rule("augment.warping_adds_tag").value[UHTRED] == "chronomancy"


# -- #1846, a warping rune's tag: Craft of Exile weighs the pair, the base's tags refuse it, the rune admits it ----------------------


def test_a_chronomancy_mod_rolls_on_boots_only_with_uhtreds_sidereus(data):
    """Rare Rawhide Boots of item level 70, MovementVelocity1 not on it. Without the rune the boots' tags refuse the chronomancy mod
    (Craft of Exile's 1000 is not a draw); with Uhtred's Sidereus socketed its tag admits it at Craft of Exile's 1000."""
    assert data.weights.weight(CHRONO, BOOTS) == 1000
    plain = Item.build(data, BOOTS, 70, Rarity.RARE, [ExplicitMod(ABYSS, desecrated=True)])
    assert entries(pool(data, plain)) == [("MovementVelocity1", P, 1000)]
    assert weighted_but_refused(data, BOOTS) == (CHRONO,)
    with pytest.raises(TierError):
        mod_tier(data, BOOTS, CHRONO)

    raised = limit_raise(data, [UHTRED, SERLE])
    assert raised == LimitRaise(suffix=1, tags=frozenset({"chronomancy"}))
    runed = Item.build(data, BOOTS, 70, Rarity.RARE, plain.mods, raised=raised)
    assert entries(pool(data, runed)) == [("MovementVelocity1", P, 1000), (CHRONO, P, 1000)]
    assert weighted_but_refused(data, BOOTS, raised) == ()
    # a ladder of its own (type MovementVelocitySlowPotencyHybrid, not MovementVelocity), so each mod is tier 1 of its ladder
    assert mod_tier(data, BOOTS, CHRONO, raised.tags) == 1 and mod_tier(data, BOOTS, "MovementVelocity1", raised.tags) == 1
    assert Item.build(data, BOOTS, 70, Rarity.RARE, [ExplicitMod(CHRONO)], raised=raised).tiers(data) == {CHRONO: 1}


def test_the_kept_pool_of_the_draws_tells_boots_with_the_rune_from_boots_without(data):
    """`draws` keeps pools per item shape across calls; the warping tags are part of that shape, in either order."""
    raised = limit_raise(data, [UHTRED])
    plain, runed = (Item.build(data, BOOTS, 82, Rarity.RARE, raised=lift) for lift in (LimitRaise(), raised))
    assert dict(draws(data, plain, None)) == {"MovementVelocity1": 1000}
    assert dict(draws(data, runed, None)) == {"MovementVelocity1": 1000, CHRONO: 1000}
    assert dict(draws(data, plain, None)) == {"MovementVelocity1": 1000}


def test_a_tag_no_warping_rune_adds_is_refused():
    with pytest.raises(StateError, match="no warping rune"):
        LimitRaise(tags=frozenset({"genesis_tree_caster"}))


# -- #1846, the third kind of the issue: an implicit's tag (Grasping Mail rolls ring mods) -----------------------------------------


def test_grasping_mail_rolls_ring_and_genesis_tree_mods_by_its_implicit(data):
    """The ring, amulet and belt pairs the issue counted (ring 890, gloves 120, ...) are all on Grasping Mail, whose implicit "Can roll
    Ring Modifiers" adds ring, genesis_tree_caster and genesis_tree_minion: the tags and Craft of Exile agree there."""
    assert data.base_items[MAIL].implicit_tags == ("ring", "genesis_tree_caster", "genesis_tree_minion")
    assert item_tags(data, MAIL) == {"str_dex_int_armour", "body_armour", "armour", "default", *data.base_items[MAIL].implicit_tags}
    item = Item.build(data, MAIL, 80, Rarity.RARE)
    assert entries(pool(data, item)) == [
        ("MinionDamage1", P, 1),
        ("SpellDamageRing1", P, 1),
        ("AllAttributes1", S, 400),
        ("Strength1", S, 1000),
    ]
    assert weighted_but_refused(data, MAIL) == ()


def test_an_implicit_missing_from_the_mods_file_is_refused():
    raw = raw_fixture()
    del raw["mods.json"]["ItemCanAlsoRollRingMods"]
    with pytest.raises(RawFormatError, match="implicit 'ItemCanAlsoRollRingMods'"):
        normalize(raw)


# -- #1846, tags no base, implicit or rune of the export adds: Genesis Tree and Shaper/Elder -------------------------------------


def test_genesis_tree_and_elder_mods_never_roll_on_the_amulet(data):
    """Craft of Exile weighs SpellDamageRing1, MinionDamage1 and the Elder mod 1 on Jade Amulets; their only admitting tags
    (genesis_tree_caster, genesis_tree_minion, amulet_elder) are on no base, implicit or rune, so the pool never draws them."""
    refused = (ELDER, "MinionDamage1", "SpellDamageRing1")
    assert [data.weights.weight(mod, AMULET) for mod in refused] == [1, 1, 1]
    assert weighted_but_refused(data, AMULET) == refused
    assert entries(pool(data, Item.build(data, AMULET, 80, Rarity.RARE))) == [("AllAttributes1", S, 800), ("Strength1", S, 1000)]


# -- #1846, second kind: desecrated weights 1 and 1000 ---------------------------------------------------------------------------


def test_desecrated_weights_are_taken_as_given_and_the_tags_still_decide(data):
    """The exclusive Abyss mod weighs 1 and rolls on the amulet by its tags; the Genesis Tree desecrated mod weighs 1000 and no tag
    of any base, implicit or rune admits it (breach_desecration), so it never rolls."""
    value = get_rule("mod_weight.desecrated_as_given").value
    mods = data.mods
    assert data.weights.weight(ABYSS, AMULET) == value["exclusive_abyss"] and mods[ABYSS].can_roll_on(item_tags(data, AMULET))
    assert data.weights.weight(GENESIS_DESECRATED, AMULET) == value["genesis_tree"]
    assert not mods[GENESIS_DESECRATED].can_roll_on(every_tag(data))


# -- #1847: no row in Craft of Exile --------------------------------------------------------------------------------------------


def test_a_trap_has_no_weight_so_no_add_is_drawn_and_the_refusal_names_the_mods(data):
    """Clay Trap is in no class of Craft of Exile's file: every mod its tags admit is unweighted, none is drawn, and an add on it is
    refused with the reason naming them (an essence that names its mod needs no weight; none gives a trap mod)."""
    assert TRAP not in data.weights.class_of_base
    item = Item.build(data, TRAP, 50, Rarity.MAGIC)
    found = pool(data, item)
    assert found.entries == () and found.unweighted == ("FireDamagePrefixOnWeapon1", "TrapDamageOnWeapon1")
    reason = draws(data, item, None)
    assert isinstance(reason, str) and reason.endswith("admitted but not weighed: FireDamagePrefixOnWeapon1, TrapDamageOnWeapon1")


def test_the_coverage_counts_no_placeholder_base(data):
    """Strength1 rolls on the [DNT] sword and on the "Random" HiddenItem sword by their tags, with no weight on either; neither base is
    counted, so the unweighted pairs are the trap's alone. Grasping Mail's ring and genesis pairs count as rollable and weighted."""
    assert [is_placeholder(data.base_items[base]) for base in (DNT, HIDDEN, TRAP)] == [True, True, False]
    coverage = weight_coverage(data)
    assert sorted(coverage.unweighted) == [("FireDamagePrefixOnWeapon1", TRAP), ("TrapDamageOnWeapon1", TRAP)]
    assert sorted(pair for pair in coverage.weighted_not_rollable if pair[1] == MAIL) == []
    assert sorted(coverage.weighted_not_rollable) == sorted(
        [(CHRONO, BOOTS)] + [(mod, AMULET) for mod in (ELDER, "MinionDamage1", "SpellDamageRing1")]
    )


# -- the pinned export itself ---------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pinned():
    try:
        return load_game_data()
    except MissingDataError as error:
        pytest.skip(f"the pinned PoE2 export is not cached here ({error}); the excerpt tests above carry the cases")


def needed_tag(data, mod_id: str, base_id: str) -> str:
    """What a refused weighted pair waits for: the warping rune's tag, or 'genesis_tree' / 'shaper_elder' / 'other'."""
    admitting = {spawn.tag for spawn in data.mods[mod_id].spawn_tags if spawn.can_roll}
    warping = admitting & set(get_rule("augment.warping_adds_tag").value.values())
    if warping:
        return "warping"
    if any(tag.startswith("genesis_tree") for tag in admitting):
        return "genesis_tree"
    if any(tag.endswith(("_shaper", "_elder")) for tag in admitting):
        return "shaper_elder"
    return "other"


def test_the_counts_of_the_claims_on_the_pinned_export(pinned):
    """mod_weight.can_roll_by_item_tags: of the 39,590 weighted released pairs the bases' own tags refuse, 2,040 are Grasping Mail's
    (now admitted) and 37,550 stay refused - 28,969 wait for a warping rune, 6,765 for a genesis_tree tag, 1,816 for a Shaper or
    Elder tag. mod_weight.no_weight_not_drawn: 2,093 unweighted pairs on 15 real bases (13 traps, the Fishing Rod, the Runemastered
    Venerable Defender), 46 mods with no weight anywhere. mod_weight.desecrated_as_given: 1,210 rows of 1, 52 of 1000."""
    coverage = weight_coverage(pinned)
    assert Counter(needed_tag(pinned, mod, base) for mod, base in coverage.weighted_not_rollable) == {
        "warping": 28969,
        "genesis_tree": 6765,
        "shaper_elder": 1816,
    }
    mails = [base for base in pinned.base_items.values() if "ring" in base.implicit_tags]
    assert len(mails) == 10 and all(base.name.endswith("Grasping Mail") for base in mails)
    released_mails = [base.id for base in mails if base.release_state == "released"]
    # what stays refused on them waits for Medved's Tending (soul), the body armours' warping rune: 21 mods on each
    assert {needed_tag(pinned, mod, base) for base in released_mails for mod in weighted_but_refused(pinned, base)} == {"warping"}
    admitted_by_implicit = [
        (mod, base)
        for base in released_mails
        for mod in pinned.weights.classes[pinned.weights.class_of_base[base]].weights
        if pinned.mods[mod].domain == "item"
        and not pinned.mods[mod].can_roll_on(pinned.base_items[base].tags)
        and pinned.mods[mod].can_roll_on(item_tags(pinned, base))
    ]
    assert len(admitted_by_implicit) == 2040

    assert len(coverage.unweighted) == 2093 and coverage.unweighted_on_classed_bases(pinned) == ()
    unweighted_bases = {base for _, base in coverage.unweighted}
    assert Counter(pinned.base_items[base].item_class for base in unweighted_bases) == {"TrapTool": 13, "FishingRod": 1, "Buckler": 1}
    assert len(coverage.mods_with_no_weight_anywhere(pinned)) == 46

    rows = Counter(weight for weight_class in pinned.weights.classes.values() for mod, weight in weight_class.weights.items()
                   if pinned.mods[mod].domain == "desecrated")
    assert rows == {1: 1210, 1000: 52}
    genesis = {mod for weight_class in pinned.weights.classes.values() for mod, weight in weight_class.weights.items()
               if pinned.mods[mod].domain == "desecrated" and weight == 1000}
    assert len(genesis) == 36 and all(mod.startswith("GenesisTree") for mod in genesis)
    assert not any(pinned.mods[mod].can_roll_on(every_tag(pinned)) for mod in genesis)


def test_every_warping_rune_of_the_claim_says_its_tag_in_the_export(pinned):
    """augment.warping_adds_tag against the export: each named rune is a one-per-item augment whose text is "Can roll <Tag>
    modifiers" (Chronomancy for Uhtred's Sidereus)."""
    for rune, tag in get_rule("augment.warping_adds_tag").value.items():
        augment = pinned.augments[rune]
        assert augment.limit == "1"
        assert [text for effect in augment.effects for text in effect.stat_text] == [f"Can roll {tag.capitalize()} modifiers"]
