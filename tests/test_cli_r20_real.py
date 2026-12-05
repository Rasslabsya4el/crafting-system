"""R20 on the real 3.29.3.3 dump, at the week-one prices of OR-44, with nothing solved (tickets #150, #901).

R20 is the Shaper/Elder Eternal Burgonet of a Righteous Fire Trap and Mine build: the Essence of Horror's 30% more Elemental Damage,
the Trap and Mine Damage and Burning Damage supports and the Concentrated Effect support, from a bought dual-influenced helmet (its
Awakener's Orb is batch B3). These check the target, the start price, the offers, the given route, and the chance of the guide's two
Harvest steps beside the guide's own 16% and 15%. The policy and the solver's mean against the given route's are the benchmark's
(`benchmark --heavy`, R20 is a reference craft since #901). These skip without the cached dump.
"""

from fractions import Fraction
from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.actions import DRAW_LABEL
from crafting_system.actions.harvest import HarvestReforge
from crafting_system.actions.harvest_influence import HarvestReforgeInfluence
from crafting_system.cli import load_route, make_plan
from crafting_system.items import ExplicitMod, Influence, Item, Rarity
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "examples" / "targets" / "r20-rf-helmet.yaml"
ROUTE = ROOT / "examples" / "routes" / "r20-rf-helmet.yaml"
PRICES = ROOT / "tests" / "fixtures" / "prices" / "references-allflame-2026-07-31.json"  # the week-one file and the hand-set starts (#901)
START = "Eternal Burgonet, item level 86-100, Shaper/Elder influence"
HELMET = "Metadata/Items/Armours/Helmets/HelmetStr11"
ROUTE_ACTIONS = {
    "Essence of Horror", "Orb of Annulment", "Bench craft Suffixes Cannot Be Changed", "Harvest Reforge Fire",
    "Beastcraft Wild Bristle Matron (add a metamod)", "Harvest Reforge Influence",
}
ESSENCE = "SocketedGemsDealMoreElementalDamageEssence1"
TRAP_MINE = "MineDamageTrapUber3"
BURNING = "IncreasedBurningDamageSupportedUber3"
CONCENTRATED = "AreaDamageSupportedUber3"
LOCK = "DexMasterItemGenerationCannotChangeSuffixes"  # "Suffixes Cannot Be Changed", a crafted prefix
# the guide's own odds (docs/research/2026-10-30-5-reference-routes.md, R20): step 4 "about 16% for any tier and 5% for the top tier",
# step 5 "about 15%" for Concentrated Effect (no tier)
MATRON = 235.0 + 3  # the Wild Bristle Matron of the week-one file and three rare beasts of any kind at 1 Chaos each
GUIDE = {"step 4, Burning Damage": (0.16, 0.05), "step 5, Concentrated Effect": (0.15, None)}


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module")
def target(data):
    return load_target(TARGET, data)


@pytest.fixture(scope="module")
def plan(data, target):
    return make_plan(data, target, load_price_file(target.price_file), solve_it=False)


def test_the_target_reads_its_committed_price_file_and_asks_the_four_mods(target):
    assert target.price_file.resolve() == PRICES.resolve()
    assert target.item_level == 86 and target.influences == frozenset({Influence.SHAPER, Influence.ELDER})
    asked = {leaf.mod_ids for leaf in target.requirements}
    assert asked == {frozenset({mod}) for mod in (ESSENCE, TRAP_MINE, BURNING, CONCENTRATED)}


def test_the_start_helmet_is_made_by_an_awakeners_orb_from_two_priced_helmets(plan):
    # no line prices the dual-influenced helmet: the guide's step 1 makes it from two single-influence helmets (#1523)
    prices = load_price_file(PRICES).prices
    assert START not in prices
    assert plan.start_price.name == START and plan.start_price.made is not None
    goods = {name: chaos for name, _, chaos, _ in plan.start_price.made.goods}
    assert goods == {
        "Eternal Burgonet (ilvl 86, Shaper), Rare with a Shaper mod": 5.0, "Eternal Burgonet (ilvl 86, Elder), Rare with an Elder mod": 5.0,
        "Awakener's Orb": 171.5,
    }
    assert prices["Awakener's Orb"].source == "poe.ninja-history"  # the week-one file's (OR-44); the two helmets are hand stand-ins of #150
    assert plan.start_price.chaos == pytest.approx(181.5)  # 5 + 5 + 171.5, the start the plan had before #1523
    # the two helmets are priced as Rare, so the made helmet is a Rare and no orb makes it one (OR-43, #1537): the free draw, nothing paid
    opening = next(p for p in plan.offers if p.offer.action.opens_listing)
    assert opening.label == DRAW_LABEL and opening.offer.resources == {}


def test_the_made_helmet_opens_as_before_since_the_essence_removes_what_the_orb_keeps(plan, data, target):
    # #1549: the Essence of Horror's mod comes only from the essence, whose reforge removes every mod an Awakener's Orb kept, so no kept mod
    # reaches the finished helmet; the plan keeps the Orb of Alchemy's roll (the same plan and cost) and makes no input to hold a wanted mod
    from crafting_system.actions import AwakenedListing, OpenListing
    from crafting_system.planner import kept_mods_last

    assert not kept_mods_last(data, target)
    openings = [p.offer.action for p in plan.offers if p.offer.action.opens_listing]
    assert len(openings) == 1 and isinstance(openings[0], OpenListing) and not openings[0].paid
    assert not any(isinstance(p.offer.action, AwakenedListing) for p in plan.offers)


def test_the_plan_offers_the_route_actions_all_priced(plan):
    costs = {priced.label: priced.cost for priced in plan.offers}
    assert ROUTE_ACTIONS <= set(costs)
    assert not [limit for limit in plan.limits if limit.kind == "unpriced"]
    # the Matron (MATRON above)
    assert costs["Beastcraft Wild Bristle Matron (add a metamod)"] == pytest.approx(MATRON)
    # the bench lock costs two Divine Orbs, which is why the guide's step 5 takes the beast
    assert costs["Bench craft Suffixes Cannot Be Changed"] > costs["Beastcraft Wild Bristle Matron (add a metamod)"]


def test_the_given_route_reads_against_the_offers(plan, data):
    route = load_route(ROUTE, plan, data)
    assert route.skip_refused
    assert ROUTE_ACTIONS <= {rule.do for rule in route.rules}


# --- the guide's 16% and 15% beside ours --------------------------------------------------------------------------------------------


def roll(data, mod_id: str, **flags) -> ExplicitMod:
    return ExplicitMod(mod_id, tuple(min(s.min, s.max) for s in data.mods[mod_id].stats), **flags)


def helmet(data, *mod_ids: str) -> Item:
    mods = tuple(roll(data, mod_id, crafted=mod_id == LOCK) for mod_id in mod_ids)
    return Item.build(data, base_id=HELMET, item_level=86, rarity=Rarity.RARE, influences=frozenset({Influence.SHAPER, Influence.ELDER}), mods=mods)


# The rollable tiers of each support, listed by id (#814): a stem match on the last digit missed `AreaDamageSupportedUber2_`, whose id ends
# in an underscore, and counted two tiers of Concentrated Effect out of three; the family of Burning Damage, `HelmetAilmentUber`, also
# holds the other ailment supports, which are not the guide's mod, so the tiers cannot be counted by group either.
TIERS = {
    BURNING: ("IncreasedBurningDamageSupportedUber1", "IncreasedBurningDamageSupportedUber2", "IncreasedBurningDamageSupportedUber3"),
    CONCENTRATED: ("AreaDamageSupportedUber1", "AreaDamageSupportedUber2_", "AreaDamageSupportedUber3"),
}


def chance_of(outcomes, top: str) -> tuple[float, float]:
    """The chance the outcome adds a tier of the support of `top` (any tier, the ids of `TIERS[top]`) and the chance it adds `top`."""
    tiers = TIERS[top]
    shown = outcomes.distribution(lambda mod: mod.id if mod.id in tiers else None)
    any_tier = sum((chance for outcome, chance in shown.items() if any(label is not None for label, _ in outcome)), Fraction(0))
    top_tier = sum((chance for outcome, chance in shown.items() if any(label == top for label, _ in outcome)), Fraction(0))
    return float(any_tier), float(top_tier)


def test_the_guides_two_harvest_steps_beside_ours(data):
    """Step 4 on the guide's item (the two suffixes and the lock), step 5 on the three suffixes and the lock.

    Ours agrees with the guide on both: step 4 is 17.3% and 5.8% against 16% and 5%; step 5 is 14.9% (5.0% a tier) against the guide's
    15%, and Craft of Exile's emulator gave 147 of 1000 on the same item (#814).
    """
    for top, tiers in TIERS.items():
        assert top in tiers and all(tier in data.mods for tier in tiers)
    step_4 = HarvestReforge("fire").outcomes(data, helmet(data, ESSENCE, TRAP_MINE, LOCK))
    step_5 = HarvestReforgeInfluence().outcomes(data, helmet(data, ESSENCE, TRAP_MINE, BURNING, LOCK))
    ours = {
        "step 4, Burning Damage": chance_of(step_4, BURNING),
        "step 5, Concentrated Effect": chance_of(step_5, CONCENTRATED),
    }
    for step, (any_tier, top_tier) in ours.items():
        guide_any, guide_top = GUIDE[step]
        print(f"R20 {step}: guide {guide_any:.0%} any tier{'' if guide_top is None else f', {guide_top:.0%} top tier'}; ours {any_tier:.1%} any tier, {top_tier:.1%} top tier")

    assert ours["step 4, Burning Damage"] == pytest.approx((0.1730, 0.0577), abs=5e-4)
    assert ours["step 5, Concentrated Effect"] == pytest.approx((0.1492, 0.0497), abs=5e-4)
    assert ours["step 4, Burning Damage"] == pytest.approx(GUIDE["step 4, Burning Damage"], abs=0.015)
    assert ours["step 5, Concentrated Effect"][0] == pytest.approx(GUIDE["step 5, Concentrated Effect"][0], abs=0.015)
