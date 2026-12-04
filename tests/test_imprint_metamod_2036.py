"""An imprint of an item that holds a crafted metamod narrowing the next draws (#2036, board H97; `Abstraction.imprint_offer_pruned`, OR-12, OR-13).

The imprint restores the crafted mods with the others (`imprint.restores_state`), so a `Cannot roll Attack Modifiers` crafted once inside the
imprint filters every Exalted Orb of the slam loop and is not paid again at each restore. The rule of #1567 left out every imprint of an item
holding a crafted mod; it now keeps out only a crafted mod that is not a lock or a tag filter (and the multimod, unless it holds two of them).

The toy, through the planner's entry: the fixture's Paua Amulet made a Talisman (its tags plus "talisman", the only bases the Fenumal Plagued
Arachnid imprints at rare), item level 84, bought at `S` = 1,000 holding +1 to all Skill Gems and Energy Shield (prefixes), Fire and Cold
Resistance (suffixes); the goal adds `IncreasedLife3`. The methods are the Exalted Orb `e` = 1, the imprint `b` = 5 + 3 rare beasts at 1 = 8,
its restore (the free-action epsilon `r`), and the bench craft `Cannot roll Attack Modifiers` (a suffix) at one Divine Orb `d` = 2.

* With the filter on, the suffixes are full and the Exalted Orb adds a prefix out of the open prefix pool without its attack mods: Life
  3,000 (1,000 of it `IncreasedLife3`), Item Rarity 4,000 and the damage-type gems 1,000, so it hits with 1,000 / 8,000 = 1/8; a miss fills
  the last prefix and only a restore undoes it.
* Filter, then imprint (allowed now): `V = d + 8(b + e) + 7r = 2 + 72 = 74`.
* Imprint, then filter (all the rule of #1567 allowed: the restore takes the filter off, so it is crafted again each try):
  `V = 8(b + d + e) + 7r = 88`. Slamming without the filter is dearer still (the prefix pool holds the attack mods, 4,250 more: one prefix hit in 12.25 slams).
"""

import dataclasses
import datetime
from pathlib import Path

import pytest
from abstraction_support import real_game_data
from test_cli_offers import PRICED_DATA

from crafting_system.abstraction import Abstraction, Goal
from crafting_system.abstraction import _kernel
from crafting_system.actions import ExaltedOrb, Imprint, imprint_actions
from crafting_system.data.model import BenchActions, BenchOption, CostEntry
from crafting_system.items import ExplicitMod, Item, Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._limits import IMPRINTS
from crafting_system.prices import PriceFile, load_price_file
from crafting_system.prices.price_file import PriceEntry
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
AMULET = "Metadata/Items/Amulets/Amulet1"
TALISMAN = "Metadata/Items/Amulets/ToyTalisman"
NO_ATTACK, SUFFIX_LOCK, MULTIMOD = "IntMasterItemGenerationCannotRollAttackAffixes", "DexMasterItemGenerationCannotChangeSuffixes", "StrIntMasterItemGenerationCanHaveMultipleCraftedMods"  # fmt: skip
STAT_CRAFT = "JunMaster2AllDamage2_"  # a crafted prefix that is no metamod
DIVINE, EXALT, BEAST, RARE_BEASTS, START_PRICE = 2.0, 1.0, 5.0, 3.0, 1000.0
B = BEAST + RARE_BEASTS
METHODS = frozenset({"Exalted Orb", "Imprint with the Fenumal Plagued Arachnid", "Restore imprint 1", "Bench craft Cannot roll Attack Modifiers"})
EPS = 1e-6
TARGET = """\
base: Toy Talisman
item_level: 84
influence: []
requirements:
  - family: GlobalSkillGemLevel
  - family: IncreasedEnergyShield
  - family: FireResistance
  - family: ColdResistance
  - family: IncreasedLife
    mod: IncreasedLife3
start_item:
  rarity: rare
  mods:
    - mod: GlobalSkillGemLevel1
      values: [1]
    - mod: IncreasedEnergyShield1
      values: [3]
    - mod: FireResist1
      values: [6]
    - mod: ColdResist1
      values: [6]
start: bought
"""


@pytest.fixture(scope="module")
def data():
    paua = PRICED_DATA.base_items[AMULET]
    talisman = dataclasses.replace(paua, id=TALISMAN, name="Toy Talisman", tags=frozenset(paua.tags) | {"talisman"})
    no_attack = BenchOption(
        "Zana, Master Cartographer", 0, (paua.item_class,), (CostEntry("Metadata/Items/Currency/CurrencyModValues", 1),),
        BenchActions(NO_ATTACK, None, None, None, None, None, None, None, None),
    )  # fmt: skip
    return dataclasses.replace(PRICED_DATA, base_items={**PRICED_DATA.base_items, TALISMAN: talisman}, bench_options=(*PRICED_DATA.bench_options, no_attack))


@pytest.fixture(scope="module")
def target(data, tmp_path_factory):
    path = tmp_path_factory.mktemp("t2036") / "talisman.yaml"
    path.write_text(TARGET, encoding="utf-8")
    return load_target(path, data)


def _plan(data, target):
    entry = lambda chaos: PriceEntry(chaos, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", "2026-10-30", 1e9))  # noqa: E731
    names = {"Divine Orb": DIVINE, "Exalted Orb": EXALT, "Fenumal Plagued Arachnid": BEAST}
    prices = PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, {name: entry(price) for name, price in names.items()})
    settings = PlanSettings(recipe_starts=False, start_price=START_PRICE, solver="envelope", methods=METHODS)
    return plan_target(data, target, prices, settings)


def test_through_the_entry_the_filter_is_crafted_once_inside_the_imprint(data, target):
    plan = _plan(data, target)
    assert {offer.label: offer.cost for offer in plan.offers}["Imprint with the Fenumal Plagued Arachnid"] == pytest.approx(B)
    assert plan.mean_remaining == pytest.approx(DIVINE + 8 * (B + EXALT) + 7 * EPS, abs=1e-9)  # 74
    (limit,) = [limit for limit in plan.limits if limit.kind == IMPRINTS]
    assert "other than a lock or a Cannot roll Attack or Caster Modifiers metamod" in limit.why


def test_with_the_rule_of_1567_the_filter_is_crafted_again_after_each_restore(data, target, monkeypatch):
    # every crafted mod keeps the imprint out, as before #2036: the best plan imprints first and pays the filter each try
    monkeypatch.setattr(_kernel.Abstraction, "_crafted_role", lambda self, mod_id: None)
    plan = _plan(data, target)
    assert plan.mean_remaining == pytest.approx(8 * (B + DIVINE + EXALT) + 7 * EPS, abs=1e-9)  # 88


def _item(data, *mods: tuple[str, bool]) -> Item:
    built = tuple(ExplicitMod(mod_id, tuple(min(stat.min, stat.max) for stat in data.mods[mod_id].stats), crafted=crafted) for mod_id, crafted in mods)
    return Item.build(data, base_id=TALISMAN, item_level=84, rarity=Rarity.RARE, mods=built)


WANTED = (("GlobalSkillGemLevel1", False), ("IncreasedEnergyShield1", False), ("FireResist1", False))


def test_the_gate_admits_only_the_locks_and_the_tag_filters_and_the_multimod_beside_two_of_them(data, target):
    ab = Abstraction(data, Goal.from_target(target), TALISMAN, 84, (ExaltedOrb(),), metamods=True)
    ab.imprints_worth_saving = True
    imprint = next(action for action in imprint_actions(data, _item(data, *WANTED), max_imprints=1) if isinstance(action, Imprint))
    pruned = lambda *mods: ab.imprint_offer_pruned(ab.compress(_item(data, *mods)), imprint)  # noqa: E731
    assert ab.rarest_leaves() == ({0}, {0})  # +1 to all Skill Gems (50) is the rarest and the one rare wanted mod: the others weigh 1,000
    cold = ("ColdResist1", False)
    assert not pruned(*WANTED, cold)
    assert not pruned(*WANTED, cold, (NO_ATTACK, True))  # the tag filter: kept in the imprint
    assert not pruned(*WANTED, cold, (SUFFIX_LOCK, True))  # a lock of a side
    assert not pruned(*WANTED, cold, ("StrDexMasterItemGenerationCannotRollCasterAffixes", True))  # the other tag filter
    assert pruned(*WANTED, cold, (STAT_CRAFT, True))  # a bench mod of a stat: comes off and goes back on at its price
    assert pruned(*WANTED, (NO_ATTACK, True), (MULTIMOD, True))  # the multimod beside one filter holds nothing it needs
    assert not pruned(*WANTED, (SUFFIX_LOCK, True), (NO_ATTACK, True), (MULTIMOD, True))  # beside a lock and a filter it is what lets them sit together
    # the metamods are not counted among the mods held: a junk mod beside them still keeps the imprint out
    assert pruned(*WANTED, ("LifeLeechPermyriadSuffix1", False), (NO_ATTACK, True))
    # nor do they stand for a mod: an item of the filter alone has nothing to come back to
    assert pruned((NO_ATTACK, True))


def test_on_r17_a_talisman_holding_the_two_gem_prefixes_and_the_attack_filter_is_imprinted():
    from crafting_system.cli import make_plan

    data = real_game_data()
    target = load_target(ROOT / "examples" / "targets" / "r17-lightning-talisman.yaml", data)
    prices = load_price_file(ROOT / "tests" / "fixtures" / "prices" / "references-allflame-2026-07-31.json")
    ab = make_plan(data, target, prices, solve_it=False).abstraction
    assert ab.imprints_worth_saving

    def item(crafted: str) -> Item:
        mods = [ExplicitMod(mod_id, tuple(stat.max for stat in data.mods[mod_id].stats)) for mod_id in ("GlobalSkillGemLevel1", "GlobalLightningGemLevel1")]
        mods.append(ExplicitMod(crafted, tuple(min(stat.min, stat.max) for stat in data.mods[crafted].stats), crafted=True))
        return Item.build(data, base_id=target.base_id, item_level=target.item_level, rarity=Rarity.RARE, mods=tuple(mods))

    held = item(NO_ATTACK)
    imprint = next(action for action in imprint_actions(data, held, max_imprints=1) if isinstance(action, Imprint))
    assert not ab.imprint_offer_pruned(ab.compress(held), imprint)
    assert ab.imprint_offer_pruned(ab.compress(item("JunMaster2FireAndChaosDamageResistance1_")), imprint)  # a crafted non-metamod
