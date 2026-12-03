"""Rolled values scaled past their range by sanctification (#1923): what `Item.validate` accepts on a sanctified item, and
`Item.sanctify`, the step the sanctifying action will use. On the committed excerpt `fixtures/quality/` (see
`test_items_quality_values.py`).

Hand-worked from the excerpt's ranges, with x0.78 to x1.22 rounded to the nearest, a half up (`divine_orb.sanctify_rounding`):
IncreasedLife3 30..39 sanctified holds 23 (30 x 0.78 = 23.4) to 48 (39 x 1.22 = 47.58); AddedPhysicalDamage4 4..6 holds 3..7 and
8..11 holds 6..13, but (7, 6) needs a factor of at least 1.09 for its first value (6 x 1.08 = 6.48 rounds to 6) and at most 0.81 for
its second (8 x 0.82 = 6.56 rounds to 7), so no one factor makes it.
"""

import json
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.model import StatRange
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import (
    ExplicitMod,
    Item,
    Rarity,
    StateError,
    ValueRangeError,
    quality_limit,
    sanctified_factors,
    sanctified_range,
    sanctified_value,
)
from crafting_system_poe2.rules import Confidence, get_rule

FIXTURES = Path(__file__).parent / "fixtures" / "quality"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
RING = "Metadata/Items/Rings/FourRing1"


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


def ring(data, *mods, sanctified=True, rarity=Rarity.RARE, **states):
    return Item.build(data, RING, 82, rarity, mods, sanctified=sanctified, **states)


def life(*values, **marks):
    return ExplicitMod("IncreasedLife3", values=values or None, **marks)


def physical(*values, **marks):
    return ExplicitMod("AddedPhysicalDamage4", values=values or None, **marks)


def with_range(data, low, high):
    """The excerpt's one-stat mod EssenceBreach with its range replaced: a mod of any range for the arithmetic."""
    mod = data.mods["EssenceBreach"]
    return replace(mod, stats=(StatRange(mod.stats[0].id, low, high),))


# -- the claims --------------------------------------------------------------------------------------------------------------------


def test_the_sanctification_claims():
    assert dict(get_rule("divine_orb.sanctify_multiplier").value) == {"factor_min": 0.78, "factor_max": 1.22}
    assert dict(get_rule("divine_orb.sanctify_factor_per_mod").value) == {"step": 0.01, "per": "mod"}
    assert get_rule("divine_orb.sanctify_keeps_fractured").confidence is Confidence.STATED
    rounding = get_rule("divine_orb.sanctify_rounding")
    assert rounding.confidence is Confidence.ASSUMED  # the wiki's Sanctified page says "rounds up": on the in-game list
    assert rounding.value["rounding"] == "half_up"


# -- the arithmetic ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "factor", "held"),
    [
        (39, 122, 48),  # 47.58
        (30, 78, 23),  # 23.4
        (25, 122, 31),  # 30.5: a half rounds up
        (-25, 122, -30),  # -30.5: a half rounds towards the higher number, as Math.round does
        (-15, 122, -18),  # -18.3
        (1, 122, 1),  # 1.22: a +1 stays +1 at any factor (rounding up would make it +2)
        (1, 78, 1),
        (20, 100, 20),
    ],
)
def test_a_sanctified_value_is_the_product_rounded_half_up(value, factor, held):
    assert sanctified_value(value, factor) == held


def test_the_range_a_sanctified_stat_holds():
    assert sanctified_range(30, 39) == (23, 48)
    assert sanctified_range(4, 6) == (3, 7)
    assert sanctified_range(-40, -36) == (-49, -28)  # -40 x 1.22 = -48.8, -36 x 0.78 = -28.08


def test_the_factors_match_a_brute_force_over_every_roll(data):
    """`sanctified_factors` solves for the roll; a brute force over every roll and every factor gives the same, negatives included."""
    for low in range(-7, 8):
        for high in range(low, low + 5):
            mod = with_range(data, low, high)
            reach: dict[int, set[int]] = {}
            for factor in range(78, 123):
                for roll in range(low, high + 1):
                    exact = Fraction(roll * factor, 100) + Fraction(1, 2)
                    reach.setdefault(exact.numerator // exact.denominator, set()).add(factor)
            for value in range(sanctified_range(low, high)[0] - 2, sanctified_range(low, high)[1] + 3):
                assert set(sanctified_factors(mod, (value,))) == reach.get(value, set()), (low, high, value)


def test_a_fixed_large_value_leaves_gaps(data):
    """A stat fixed at 1000 holds only 780, 790 ... 1220 once sanctified: 785 is inside the range and still refused."""
    mod = with_range(data, 1000, 1000)
    assert sanctified_factors(mod, (790,)) == (79,)
    assert sanctified_factors(mod, (785,)) == ()


# -- what the item model accepts ---------------------------------------------------------------------------------------------------


def test_a_sanctified_item_holds_values_past_their_range(data):
    item = ring(data, life(48), physical(7, 13))  # 6 x 1.22 = 7.32, 11 x 1.22 = 13.42
    assert ring(data, physical(3, 6)).mods[0].values == (3, 6)  # 4 x 0.78 = 3.12, 8 x 0.78 = 6.24
    assert item.mods[1].values == (48,)
    assert ring(data, life(23)).sanctified
    assert ring(data, life(35)).mods[0].values == (35,)  # factor 1.00 is one of the factors


@pytest.mark.parametrize(
    ("mod", "words"),
    [
        (life(49), "base_maximum_life holds 49, outside 23..48, what sanctifying its range 30..39 makes"),
        (life(22), "holds 22, outside 23..48"),
        (physical(7, 6), "no one sanctification factor from 78% to 122% makes (7, 6)"),
    ],
)
def test_a_sanctified_item_refuses_what_no_factor_makes(data, mod, words):
    with pytest.raises(ValueRangeError) as raised:
        ring(data, mod)
    assert words in str(raised.value)


def test_a_fractured_mod_keeps_its_range_on_a_sanctified_item(data):
    assert ring(data, life(39, fractured=True)).mods[0].fractured
    with pytest.raises(ValueRangeError, match="a fractured mod keeps its values when sanctified"):
        ring(data, life(48, fractured=True))


@pytest.mark.parametrize("states", [{}, {"corrupted": True}, {"mirrored": True}])
def test_only_a_sanctified_item_holds_scaled_values(data, states):
    """No corruption outcome of a non-unique item scales values, so a corrupted (or mirrored) rare keeps the data's ranges."""
    with pytest.raises(ValueRangeError, match="rolled 48, outside its range 30..39"):
        ring(data, life(48), sanctified=False, **states)


# -- sanctifying -------------------------------------------------------------------------------------------------------------------


def test_sanctify_multiplies_each_mod_by_its_own_factor(data):
    before = ring(data, life(39), physical(6, 8), ExplicitMod("EssenceBreach", values=(20,), crafted=True), sanctified=False)
    after = before.sanctify(data, {"IncreasedLife3": 122, "AddedPhysicalDamage4": 109, "EssenceBreach": 78})

    assert after.sanctified
    assert {mod.mod_id: mod.values for mod in after.mods} == {
        "IncreasedLife3": (48,),  # 47.58
        "AddedPhysicalDamage4": (7, 9),  # 6.54, 8.72: one factor for both stats
        "EssenceBreach": (16,),  # 15.6
    }
    assert after.mods[1].crafted
    assert quality_limit(data, after) == 20 + 16  # the scaled maximum-quality value is what the limit reads


def test_sanctify_keeps_fractured_and_untracked_mods(data):
    before = ring(data, life(39, fractured=True), physical(), sanctified=False)
    after = before.sanctify(data, {})
    assert after.mods == before.mods and after.sanctified


@pytest.mark.parametrize(
    ("factors", "words"),
    [
        ({}, "needs a factor for each mod with tracked values that is not fractured (IncreasedLife3), got none"),
        ({"IncreasedLife3": 100, "AddedPhysicalDamage4": 100}, "got AddedPhysicalDamage4, IncreasedLife3"),
        ({"IncreasedLife3": 123}, "a whole percent from 78 to 122 (divine_orb.sanctify_multiplier), got IncreasedLife3: 123"),
        ({"IncreasedLife3": 77}, "got IncreasedLife3: 77"),
    ],
)
def test_sanctify_refuses_a_factor_it_cannot_use(data, factors, words):
    item = ring(data, life(39), physical(), sanctified=False)
    with pytest.raises(StateError) as raised:
        item.sanctify(data, factors)
    assert words in str(raised.value)


def test_only_a_rare_is_sanctified(data):
    magic = ring(data, life(39), sanctified=False, rarity=Rarity.MAGIC)
    with pytest.raises(StateError, match=r"a magic item cannot be sanctified; only a rare is \(omen.sanctification\)"):
        magic.sanctify(data, {"IncreasedLife3": 100})


def test_a_sanctified_item_is_not_sanctified_again(data):
    once = ring(data, life(39), sanctified=False).sanctify(data, {"IncreasedLife3": 100})
    with pytest.raises(StateError, match="sanctified already; sanctifying it again would scale its values twice"):
        once.sanctify(data, {"IncreasedLife3": 122})
