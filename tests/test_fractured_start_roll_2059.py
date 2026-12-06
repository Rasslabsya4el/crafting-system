"""A start option bought with a wanted mod fractured, where the requirement limits the mod's roll (#2059 point 2; OR-3, OR-4, OR-7, OR-8).

On the toy boots of `vendor_starts_support` the Life tiers are +(10-24), +(25-39) and +(40-54) (IncreasedLife1 to 3). A requirement of at least
30 Life is met by a +(25-39) listing rolled 30 or more: the option is that tier made at 30, and its buy spec asks a fractured Life of at
least 30 and says so in its key, so the price read is never a lower-rolled listing's. Before, the mod was made at its tier's lowest roll
(25), which fails the limit, so the option moved to the +(40-54) tier, or was refused where the requirement names the one mod. The
+(40-54) option stays beside it under its plain key (the key a price reading writes), so a priced option is never lost.
"""

import dataclasses

from vendor_starts_support import TOY, prices, toy_target

from crafting_system.items import ExplicitMod, Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._fractured_starts import fractured_mod_starts
from crafting_system.planner._start_options import StartContext
from crafting_system.planner._start_types import CANNOT_BE_FRACTURED
from crafting_system.prices import PriceEntry
from crafting_system.prices.provenance import HAND_SET, Provenance
from crafting_system.targets import buy_spec_of, start_price_key

SPEED = "MovementVelocity5"
STATED_ON = Provenance(HAND_SET, "Test", "2026-12-05")


def target(life: str, item_level: int = 86):
    return toy_target(
        f"""\
base: Toy Boots
item_level: {item_level}
start_item:
  rarity: rare
  mods: []
start: bought
requirements:
  - family: MovementVelocity
    mod: {SPEED}
  - family: IncreasedLife
{life}""",
        methods=None,
    )


AT_LEAST_30 = "    min_roll: 30\n"


def options(life: str, item_level: int = 86):
    found = fractured_mod_starts(StartContext(TOY, target(life, item_level), prices()))
    return {each.key: each for each in found.candidates}, found.refused


def test_a_roll_limit_inside_a_lower_tier_gives_that_tier_made_at_the_limit_and_its_buy_spec_asks_it():
    found, _ = options(AT_LEAST_30)

    life = found["fractured:IncreasedLife2:30"]  # +(25-39) rolled 30 or more, and +(40-54) at its plain key beside it
    assert sorted(found) == ["fractured:IncreasedLife2:30", "fractured:IncreasedLife3", "fractured:MovementVelocity5"]
    assert "rolled" not in found["fractured:IncreasedLife3"].price_name
    (mod,) = [each for each in life.item.mods if each.fractured]
    assert mod == ExplicitMod("IncreasedLife2", (30,), fractured=True)
    plain = buy_spec_of(TOY, dataclasses.replace(target(AT_LEAST_30), start_item=life.item)).name  # the key at the tier's lowest roll
    assert life.price_name == f"{plain} (rolled 30 or more)" and life.price_name.endswith("fractured +(25-39) to maximum Life (rolled 30 or more)")
    assert "(rolled 30 or more)" in life.label


def test_a_requirement_naming_one_mod_with_a_roll_above_its_lowest_is_an_option_not_a_refusal():
    found, refused = options("    mod: IncreasedLife2\n    min_roll: 35\n")

    (mod,) = [each for each in found["fractured:IncreasedLife2:35"].item.mods if each.fractured]
    assert mod.values == (35,) and not [each for each in refused if "Life" in each.name]


def test_a_roll_limit_above_the_range_of_every_tier_the_item_level_rolls_is_refused_with_its_reason():
    """At item level 15 the +(40-54) tier (required level 18) does not roll, and no lower tier reaches 45."""
    _, refused = options("    min_roll: 45\n", item_level=15)

    (refusal,) = [each for each in refused if "Life" in each.name]
    assert refusal.reason == CANNOT_BE_FRACTURED and "roll limit" in refusal.detail


def test_no_roll_limit_keeps_the_tier_s_lowest_roll_and_the_plain_key():
    found, _ = options("    mod: IncreasedLife2\n")

    life = found["fractured:IncreasedLife2"]
    (mod,) = [each for each in life.item.mods if each.fractured]
    assert mod.values == (25,) and "rolled" not in life.price_name
    assert life.price_name == buy_spec_of(TOY, dataclasses.replace(target("    mod: IncreasedLife2\n"), start_item=life.item)).name


def test_the_plan_buys_the_option_at_the_price_of_its_rolled_key():
    """Through the planner's entry: a stated price under the key that asks the roll makes the option the plan; a price under the plain key (a
    listing rolled 25) is not read for it."""
    goal = target(AT_LEAST_30)
    life, _ = options(AT_LEAST_30)
    key = life["fractured:IncreasedLife2:30"].price_name
    base = prices()
    plain_key = key.removesuffix(" (rolled 30 or more)")
    entries = {**base.prices, start_price_key(TOY, goal): PriceEntry(2.0, "fixture", None, None, STATED_ON)}
    settings = PlanSettings(methods=("chaos-orb",))

    cheap_low_roll = plan_target(TOY, goal, dataclasses.replace(base, prices={**entries, plain_key: PriceEntry(0.01, "hand-set", None, None, STATED_ON)}), settings)
    assert cheap_low_roll.starts.chosen.key != "fractured:IncreasedLife2:30"

    bought = plan_target(TOY, goal, dataclasses.replace(base, prices={**entries, key: PriceEntry(0.01, "hand-set", None, None, STATED_ON)}), settings)
    chosen = bought.starts.chosen
    assert chosen.key == "fractured:IncreasedLife2:30" and bought.start_price.name == key and bought.start_price.chaos == 0.01
    assert chosen.item.rarity is Rarity.RARE and goal.requirements[1].is_met_by(chosen.item)


def test_two_leaves_on_one_family_with_different_roll_limits_each_keep_their_option():
    """Checker F3: a k-of-n of Life 30 and Life 38 gives Life2 at 30, Life2 at 38 and Life3 at its lowest roll (which meets both)."""
    found, _ = options(
        "    min_roll: 30\n  - at_least: 1\n    of:\n      - family: IncreasedLife\n        min_roll: 38\n      - family: ChaosResistance\n        mod: ChaosResist1\n"
    )

    assert {"fractured:IncreasedLife2:30", "fractured:IncreasedLife2:38", "fractured:IncreasedLife3"} <= set(found)


def test_a_leaf_with_no_roll_limit_is_never_refused_for_a_roll_limit():
    """Checker F4: the refusal names the roll limit only where the leaf has one."""
    _, refused = options("    mod: IncreasedLife3\n", item_level=15)

    (refusal,) = [each for each in refused if "Life" in each.name]
    assert "roll limit" not in refusal.detail
