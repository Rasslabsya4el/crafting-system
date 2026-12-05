"""#2256: a start item mod the game data puts on no item like the start item is refused with its name and why; a mod that comes from
one source only is noted, and the target is read and planned as before.

The game data's spawn weights list the items a mod rolls on, by tag: the base's tags and one `<class>_<influence>` tag per influence
(`actions.item_tags`). A mod reaches an item otherwise only by a source of its own (`targets.start_mods`): its domain (the bench, a
veiled mod, a fossil), an essence that forces it on the item class, the Orb of Dominance (Elevated mods), a Harvest swap of its row.

Hand-written targets on the real 3.29.3.3 data, read by `parse_target` and planned by the planner's entry (`plan_target`):

* `LocalAddedFireDamage11` on a Sceptre: its one positive weight is on `deepwater_sword`, which no base carries, and no source above
  gives it; the target is refused on the mod's line, naming the mod and the tag (the case of the sweep of 5 Dec, found in #2222).
* `PhysicalDamageAddedAsRandomElementUber1` (a Shaper mod) on a Sceptre with no influence is refused, naming the influence; with
  `influence: [shaper]` the same item is read with no word.
* `ImpaleEffectEssence1` (essence-only) on a Sceptre is read, with a note that names Screaming Essence of Dread; the target is planned
  as one without the mod would be (one certain damage swap) and its route page shows the note.
* A rolling mod under the item level that it rolls from is noted too, naming the sources that give it there.

These skip cleanly when the dump is not cached (CI has it). Rules: OR-13 (say why), OR-23 (all known evidence), OR-39, OR-55.
"""

import datetime

import pytest
from abstraction_support import real_game_data

import crafting_system.cli  # noqa: F401  (names the presenter a finished plan needs, #882)
from crafting_system.cli._route_view import build_section, route_input
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.targets import TargetError, parse_target, start_mod_notes

SCEPTRE = "Metadata/Items/Weapons/OneHandWeapons/OneHandMaces/Sceptre9"
VIVID, RANCOUR, START = 0.02, 10.0, 5.0  # Chaos: one use of the Fire to Cold damage swap is 500 Vivid and one Rancour, 20 c here

TARGET = """base: {base}
item_level: {item_level}
influence: [{influence}]
requirements:
  - family: ColdDamage
    not_crafted: true
start_item:
  rarity: rare
  mods:
    - mod: {mod}
      values: {values}{fire}
start: bought
"""


@pytest.fixture(scope="module")
def data():
    return real_game_data()


FIRE = """
    - mod: LocalAddedFireDamage10_
      values: [100, 200]"""  # local added Fire tier 10, which the Fire to Cold damage swap turns into the Cold of the goal


def _read(data, mod: str, values: str, *, influence: str = "", item_level: int = 83, fire: bool = True):
    text = TARGET.format(base=SCEPTRE, item_level=item_level, influence=influence, mod=mod, values=values, fire=FIRE if fire else "")
    return parse_target(text, data, source="sceptre.yaml")


def _prices() -> PriceFile:
    prices = {"Vivid Crystallised Lifeforce": PriceEntry(VIVID, "test"), "Crystallised Rancour": PriceEntry(RANCOUR, "test")}
    return PriceFile("Test", datetime.datetime(2026, 12, 5, tzinfo=datetime.UTC), 300.0, prices)


def test_a_mod_that_rolls_only_on_a_tag_no_base_carries_is_refused_on_its_line_with_its_name_and_tag(data):
    with pytest.raises(TargetError) as refused:
        _read(data, "LocalAddedFireDamage11", "[120, 225]", fire=False)
    words = str(refused.value)
    assert words.startswith("sceptre.yaml:10: start_item.mods[0]: LocalAddedFireDamage11 cannot be on this item")
    assert "only on items tagged deepwater_sword" in words
    assert "no essence, Orb of Dominance or Harvest swap gives it to a Sceptre" in words


def test_the_target_text_of_2222_s_eleventh_fire_tier_is_now_refused_at_its_mod_s_line(data):
    """The target text `tests/test_damage_swap_top_tier_2222.py` planned before #2256: the planner refused it there for want of a swap
    row; now the target itself is refused, naming the mod and its tag (that test builds the item directly to keep its refusal tested)."""
    from test_damage_swap_top_tier_2222 import TARGET as SWAP_TARGET

    with pytest.raises(TargetError) as refused:
        parse_target(SWAP_TARGET.format(mod="LocalAddedFireDamage11", values="[120, 225]"), data, source="sceptre.yaml")
    words = str(refused.value)
    assert words.startswith("sceptre.yaml:10: start_item.mods[0]: LocalAddedFireDamage11 cannot be on this item")
    assert "only on items tagged deepwater_sword" in words


def test_an_influence_mod_without_its_influence_is_refused_and_with_it_is_read_with_no_word(data):
    with pytest.raises(TargetError) as refused:
        _read(data, "PhysicalDamageAddedAsRandomElementUber1", "[8]")
    words = str(refused.value)
    assert "start_item.mods[0]: PhysicalDamageAddedAsRandomElementUber1 rolls on this base only with the shaper influence" in words
    assert "`influence:` has none" in words

    target = _read(data, "PhysicalDamageAddedAsRandomElementUber1", "[8]", influence="shaper")
    assert start_mod_notes(data, target.start_item) == ()


def test_an_essence_only_mod_is_noted_with_its_essence_and_the_target_is_planned_as_before(data):
    target = _read(data, "ImpaleEffectEssence1", "[14]")
    assert start_mod_notes(data, target.start_item) == (
        "ImpaleEffectEssence1 rolls on no item like the start item; it comes only from Screaming Essence of Dread",
    )
    settings = PlanSettings(methods=("harvest-damage-swap",), start_price=START, recipe_starts=False)
    plan = plan_target(data, target, _prices(), settings)
    assert plan.mean_remaining == pytest.approx(500 * VIVID + RANCOUR, rel=1e-12)  # one swap, certain: the essence mod changes nothing
    section = build_section(route_input(plan), data)
    (field,) = (field for field in section.goal.fields if field.label == "Start item mods")
    assert [line.text for line in field.lines] == list(start_mod_notes(data, target.start_item))


def test_a_mod_over_the_item_level_is_noted_with_the_sources_that_give_it_there(data):
    target = _read(data, "PhysicalDamageAddedAsRandomElementUber3", "[14]", influence="shaper", item_level=75, fire=False)
    (note,) = start_mod_notes(data, target.start_item)
    assert note.startswith("PhysicalDamageAddedAsRandomElementUber3 rolls on this base from item level 80, above the start item's 75:")


def test_a_rolling_mod_gets_no_word(data):
    assert start_mod_notes(data, _read(data, "LocalIncreasedAttackSpeed3", "[12]").start_item) == ()


BOOTS = """base: Metadata/Items/Armours/Boots/BootsDex11
item_level: 84
requirements:
  - family: IncreasedLife
start_item:
  rarity: rare
  mods:
    - mod: NecropolisCraftingIncreasedStunThreshold
      values: [100]
start: bought
"""


def test_a_mod_of_a_league_s_own_craft_is_noted_on_the_item_its_tag_names_and_refused_elsewhere(data):
    """`NecropolisCraftingIncreasedStunThreshold` rolls only on `necropolis_boots`, a tag no base carries: the Necropolis altar put it on
    boots. A pair of boots holding it can exist (a note); a Sceptre, which has no `boots` tag, cannot hold it (refused)."""
    target = parse_target(BOOTS, data, source="boots.yaml")
    (note,) = start_mod_notes(data, target.start_item)
    assert note.startswith("NecropolisCraftingIncreasedStunThreshold rolls only on items tagged necropolis_boots, a tag no base carries")

    with pytest.raises(TargetError, match=r"sceptre\.yaml:10: start_item\.mods\[0\]: NecropolisCraftingIncreasedStunThreshold cannot be on this item: .*necropolis_boots"):
        _read(data, "NecropolisCraftingIncreasedStunThreshold", "[100]", fire=False)


def test_a_mod_its_weights_bar_on_the_base_names_the_weight_that_bars_it_and_the_first_bad_line_is_said(data):
    """`IncreasedLife3` has the weights `fishing_rod 0, weapon 0, default 1000`: a Sceptre is tagged `default`, but `weapon` decides first.
    The refusal names `weapon`, not `default`, and with two refused mods the first in the file is the one said."""
    text = TARGET.format(base=SCEPTRE, item_level=83, influence="", mod="IncreasedLife3", values="[45]", fire="""
    - mod: LocalAddedFireDamage11
      values: [120, 225]""")
    with pytest.raises(TargetError) as refused:
        parse_target(text, data, source="sceptre.yaml")
    words = str(refused.value)
    assert words.startswith("sceptre.yaml:10: start_item.mods[0]: IncreasedLife3 cannot be on this item: its spawn weights bar it here")
    assert "`weapon` with weight 0" in words
