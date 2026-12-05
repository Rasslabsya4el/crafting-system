"""#2210: the note "already had it from the Unveil" said only where the plan has an Unveil, and where the step changes whether items hold it.

The rule, with no craft named: at a step that is not an Unveil, the note on a wanted mod that exists only unveiled says where the items
that hold it got it, as the plan has it (the Unveil step of the plan, the item the route starts from, or both), and says nothing where
neither applies, or where every item comes to the step and leaves it holding the mod (the step neither adds nor removes it). Before, a plan
with no Unveil step whose given item held the unveiled mod said on every Ember step "already had it from the Unveil".

The case, through the planner's entry: invented boots given holding the unveiled Movement Speed hybrid and Fire Resistance, asking the
Searing Exarch implicit "#% chance to Avoid being Shocked" at 40 or more, planned with the Embers, Ichors and the Orb of Conflict (a few
seconds). Rules: OR-15, OR-46.
"""

from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.cli._report import build_report
from crafting_system.cli._route_view import route_page
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
TARGET = f"""
base: Velour Boots
item_level: 100
influence: []
requirements:
  - family: MovementVelocity
    mod: JunMasterVeiledMovementVelocityAndMovementVelocityIfNotHitRecently
  - family: FireResistance
    min_tier: 2
implicits:
  - stat: "#% chance to Avoid being Shocked"
    min_roll: 40
start_item:
  rarity: rare
  mods:
    - mod: JunMasterVeiledMovementVelocityAndMovementVelocityIfNotHitRecently
      values: [30, 10]
    - mod: FireResist7
      values: [43]
start: given
price_file: {PRICES.as_posix()}
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    data = real_game_data()
    path = tmp_path_factory.mktemp("t2210") / "boots.yaml"
    path.write_text(TARGET, encoding="utf-8")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("eldritch-implicit-currency", "orb-of-conflict"))
    plan = plan_target(data, load_target(path, data), load_price_file(PRICES), settings)
    return route_page(build_report(plan, data), data)


def test_a_plan_with_no_unveil_never_says_the_item_had_the_mod_from_the_unveil(page):
    assert "Eldritch Ember" in page and "Orb of Conflict" in page
    assert "already had it from" not in page  # every item comes to each step holding the mod, and no step takes it off
