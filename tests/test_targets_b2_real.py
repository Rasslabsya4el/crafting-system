"""R03 and R06 on the real 3.29.3.3 dump: implicits resolve to their grade ids, R06 is written as base rolls plus quality (ticket #141).

These tests need the cached dump (`<cache dir>/repoe-fork/3.29.3.3/`, set the folder with `CRAFTING_CACHE_DIR`).
They skip cleanly when it is not there; CI fetches it (ticket #165), so they run there.
"""

import pytest
from abstraction_support import real_game_data
from targets_support import EXAMPLES

from crafting_system.items import (
    CatalystType,
    ImplicitMod,
    Item,
    Quality,
    Rarity,
    VeilOfferError,
    spawn_weight,
    veiled_placeholder,
)
from crafting_system.targets import load_target

GRADES = {f"AvoidShockEldritchImplicit{grade}" for grade in range(1, 7)}
BELT = "Metadata/Items/Belts/Belt4"


@pytest.fixture(scope="module")
def real():
    return real_game_data()


@pytest.fixture(scope="module")
def r03(real):
    return load_target(EXAMPLES / "r03-avoid-shock-boots.yaml", real)


@pytest.fixture(scope="module")
def r06(real):
    return load_target(EXAMPLES / "r06-strength-heavy-belt.yaml", real)


def with_implicits(real, target, *entries: ImplicitMod, quality: Quality | None = None) -> Item:
    return Item.build(
        real,
        base_id=target.base_id,
        item_level=target.item_level,
        rarity=Rarity.RARE,
        influences=target.influences,
        implicits=entries,
        quality=quality,
    )


def test_r03_loads_and_its_implicit_is_exactly_the_six_exarch_grades(r03):
    (wanted,) = r03.implicits

    assert wanted.stat == "#% chance to Avoid being Shocked" and wanted.family is None
    assert wanted.mod_ids == GRADES  # no presence variant, no explicit suffix of the same text
    assert wanted.min_roll == (40,) and wanted.min_grade is None
    assert r03.quality is None
    assert r03.start_item.mods[0].mod_id == "ChanceToSuppressSpells5__" and r03.start_item.mods[0].fractured


def test_r03_is_met_by_an_implicit_of_40_or_more_on_any_grade(r03, real):
    def implicit_of(grade: int, value: int) -> Item:
        return with_implicits(real, r03, ImplicitMod(f"AvoidShockEldritchImplicit{grade}", grade, (value,)))

    wanted = r03.implicits[0]

    assert wanted.is_met_by(implicit_of(3, 40))
    assert not wanted.is_met_by(implicit_of(3, 39))
    assert wanted.is_met_by(implicit_of(3, 41))
    assert not wanted.is_met_by(implicit_of(2, 38))
    assert wanted.is_met_by(implicit_of(4, 42))
    assert not wanted.is_met_by(with_implicits(real, r03))


def test_r06_loads_as_base_rolls_plus_intrinsic_quality(r06):
    (wanted,) = r06.implicits

    assert wanted.family == "Strength" and wanted.mod_ids == {"StrengthImplicitBelt1"}
    assert wanted.min_roll == (35,)
    assert r06.quality.type is CatalystType.INTRINSIC and r06.quality.min_percent == 20
    assert r06.base_id == BELT and r06.item_level == 84


def test_r06_at_item_level_84_asks_the_finished_item_its_reading_at_75_asked(r06, real, tmp_path):
    """#1693 (OR-1, OR-43): R06 plans at item level 84, where the market sells the belt, and states the tiers OR-1 gives at the guide's 75,
    so the predicate on the finished item is the same: the file read at 75 with no `min_tier` (the reading before #1693) asks every mod alike. Worked by hand:
    Life tier 1 is IncreasedLife9 at both levels; Armour tier 3 or better is 6, 7 and 8_ (tiers 2 and 1 open at 83 and 86); each resistance
    tier 2 or better is 7 and 8 (tier 1, 84). At 84 with no `min_tier`, OR-1 would ask Armour tier 2 and the resistances tier 1 alone.
    The predicate is the same, not the pool: at 84 a better tier that cannot roll at 75 (Armour tier 2, a tier-1 resistance) rolls and
    meets it, a reading of OR-1 the PR names (#1693)."""
    text = (EXAMPLES / "r06-strength-heavy-belt.yaml").read_text(encoding="utf-8")
    text = text.replace("price_file: ../../", f"price_file: {(EXAMPLES / '..' / '..').resolve().as_posix()}/")

    def read(name, body):
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        return load_target(path, real)

    def tiers(target):
        return [(leaf.family, leaf.tier_ok) for leaf in target.requirements[0].of]

    unstated = "\n".join(line for line in text.splitlines() if not line.strip().startswith("min_tier:"))
    at_75 = read("at-75.yaml", unstated.replace("item_level: 84", "item_level: 75"))
    top_at_84 = read("top-at-84.yaml", unstated)
    assert tiers(r06) == tiers(at_75) == [
        ("IncreasedLife", {"IncreasedLife9"}),
        ("IncreasedPhysicalDamageReductionRating", {f"IncreasedPhysicalDamageReductionRating{tier}" for tier in ("6", "7", "8_")}),
        ("FireResistance", {"FireResist7", "FireResist8"}),
        ("ColdResistance", {"ColdResist7", "ColdResist8"}),
        ("LightningResistance", {"LightningResist7", "LightningResist8"}),
    ]
    assert r06.requirements[1:] == at_75.requirements[1:] and (r06.implicits, r06.quality) == (at_75.implicits, at_75.quality)
    assert tiers(top_at_84) != tiers(r06)  # the stricter item the stated tiers keep out


def test_r06_implicit_and_quality_are_met_only_at_35_and_20_percent_intrinsic(r06, real):
    strength = "StrengthImplicitBelt1"

    def belt(value: int, quality: Quality | None) -> Item:
        return with_implicits(real, r06, ImplicitMod(strength, 0, (value,)), quality=quality)

    best = Quality(CatalystType.INTRINSIC, 20)
    done = belt(35, best)

    assert r06.implicits[0].is_met_by(done) and r06.quality.is_met_by(done)
    assert not r06.implicits[0].is_met_by(belt(34, best))
    assert not r06.quality.is_met_by(belt(35, Quality(CatalystType.INTRINSIC, 19)))
    assert not r06.quality.is_met_by(belt(35, Quality(CatalystType.ABRASIVE, 20)))
    assert not r06.quality.is_met_by(belt(35, None))
    assert r06.unmet(done) == r06.requirements  # the explicit mods are still wanted


def test_real_unveiled_mods_valid_for_velour_boots_validate_and_others_are_refused(real, r03):
    boots = r03.base_id
    tags = real.base_items[boots].tags
    wanted = "JunMasterVeiledMovementVelocityAndMovementVelocityIfNotHitRecently"
    blocked = next(
        mod.id for mod in real.mods.values() if mod.domain == "unveiled" and mod.generation_type == "prefix" and spawn_weight(mod, tags) == 0
    )
    held = (veiled_placeholder(real, "VeiledPrefix"),)
    build = {"base_id": boots, "item_level": 100, "rarity": Rarity.RARE, "mods": held}

    assert Item.build(real, veil_offer=(wanted,), **build).veil_offer == (wanted,)
    with pytest.raises(VeilOfferError, match=f"{blocked} has spawn weight 0"):
        Item.build(real, veil_offer=(blocked,), **build)


def test_a_stat_tier_leaf_accepts_the_elevated_version_whose_text_has_a_line_more(real, tmp_path):
    """#1225 (ADR-0030): a tier leaf accepts the Elevated version of each mod it accepts. The Shaper helmet's top "Regenerate # Mana per second"
    (AddedManaRegenerationUber2) has an Elevated version with a second line, so the stat text does not select it: the parser adds it to the leaf.
    `mod:` names one mod (OR-2), with a tier too, and is never widened."""
    def leaf(lines: str):
        path = tmp_path / "helmet.yaml"
        path.write_text(
            "base: Eternal Burgonet\nitem_level: 86\ninfluence: [shaper]\nrequirements:\n" + lines
            + "start_item:\n  rarity: rare\n  mods: []\nstart: bought\n",
            encoding="utf-8",
        )
        (requirement,) = load_target(path, real).requirements
        return requirement

    stat = leaf('  - stat: "Regenerate # Mana per second"\n    min_tier: 1\n')
    assert "AddedManaRegenerationUberMaven_" not in leaf('  - stat: "Regenerate # Mana per second"\n    min_roll: 6\n').mod_ids
    assert {"AddedManaRegenerationUber2", "AddedManaRegenerationUberMaven_"} <= stat.tier_ok <= stat.mod_ids
    named = leaf('  - stat: "Regenerate # Mana per second"\n    mod: AddedManaRegenerationUber2\n    min_tier: 1\n')
    assert named.mod_ids == named.tier_ok == {"AddedManaRegenerationUber2"}
