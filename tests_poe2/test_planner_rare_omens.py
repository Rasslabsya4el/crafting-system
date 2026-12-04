"""The planner with the side omens of the rare orbs (#2015): what `offers_for` offers, and one plan whose cheapest form uses an
Exalted Orb with Omen of Sinistral Exaltation, against a hand equation.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves with its whole pool; the dated snapshot without
its `bases`). Prices of the snapshot (Exalted Orbs): Exalted Orb 1, Greater Exalted Orb 50.0573, Perfect Exalted Orb 1246.47, Chaos
Orb 66.1968, Orb of Annulment 201.421, Omen of Sinistral Exaltation 82.7832, Omen of Dextral Exaltation 29.9996 (a thin line: one
trade), Omen of Greater Exaltation 33.9972, Omen of Sinistral Erasure 14773.9, Omen of Dextral Erasure 8005.19, Omen of Sinistral
Annulment 13691.3, Omen of Dextral Annulment 5696.
"""

import dataclasses
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, data  # noqa: F401 (data: the fixture)
from test_planner_rare import SPEED_1, only, snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system_poe2.actions import Annulment, Chaos, Exalted, OrbTier
from crafting_system_poe2.items import Side
from crafting_system_poe2.planner import NOT_PROVED, StatedPrice, offers_for, plan_target
from crafting_system_poe2.planner.offers import action_name

SINISTRAL_EXALTATION, DEXTRAL_EXALTATION = "Omen of Sinistral Exaltation", "Omen of Dextral Exaltation"
GREATER_EXALTATION = "Omen of Greater Exaltation"
OMENS = {
    SINISTRAL_EXALTATION, DEXTRAL_EXALTATION, GREATER_EXALTATION, "Omen of Sinistral Erasure", "Omen of Dextral Erasure",
    "Omen of Sinistral Annulment", "Omen of Dextral Annulment",
}  # fmt: skip


def side_offers(offers) -> dict[str, object]:
    return {offer.action.name: offer for offer in offers.offered if " with Omen of " in offer.action.name and not hasattr(offer.action, "essence_id")}


def test_each_orb_is_offered_with_each_priced_omen_at_the_sum_of_the_prices(data, snapshot):
    offers = offers_for(data, BOOTS, snapshot, desecration=False)
    found = side_offers(offers)
    price = {name: snapshot.prices[name].exalted for name in snapshot.prices}
    expected = {}
    for tier in OrbTier:
        exalted = Exalted(tier).name
        for side, omen in ((Side.PREFIX, SINISTRAL_EXALTATION), (Side.SUFFIX, DEXTRAL_EXALTATION)):
            expected[Exalted(tier, side)] = price[exalted] + price[omen]
            expected[Exalted(tier, side, True)] = price[exalted] + price[GREATER_EXALTATION] + price[omen]
        expected[Exalted(tier, None, True)] = price[exalted] + price[GREATER_EXALTATION]
        for side, omen in ((Side.PREFIX, "Omen of Sinistral Erasure"), (Side.SUFFIX, "Omen of Dextral Erasure")):
            expected[Chaos(tier, side)] = price[Chaos(tier).name] + price[omen]
    for side, omen in ((Side.PREFIX, "Omen of Sinistral Annulment"), (Side.SUFFIX, "Omen of Dextral Annulment")):
        expected[Annulment(side)] = price["Orb of Annulment"] + price[omen]
    assert {offer.action: offer.price for offer in found.values()} == pytest.approx(expected, rel=1e-12)
    assert len(found) == 15 + 6 + 2
    assert found["Exalted Orb with Omen of Sinistral Exaltation"].price == pytest.approx(1 + 82.7832)
    assert found["Orb of Annulment with Omen of Dextral Annulment"].price == pytest.approx(201.421 + 5696)
    assert found["Exalted Orb with Omen of Sinistral Exaltation"].marked is None  # both market prices
    thin = snapshot.prices[DEXTRAL_EXALTATION]
    assert found["Exalted Orb with Omen of Dextral Exaltation"].marked == f"{DEXTRAL_EXALTATION}: {thin.words(snapshot)}"
    assert action_name(data, Exalted(OrbTier.PLAIN, Side.PREFIX)) == "Exalted Orb with Omen of Sinistral Exaltation"
    assert not any(item.name in OMENS for item in offers.unpriced)


def test_an_omen_with_no_price_stands_once_in_unpriced_and_no_offer_names_it(data, snapshot):
    for omen in sorted(OMENS):
        prices = dataclasses.replace(snapshot, prices={name: entry for name, entry in snapshot.prices.items() if name != omen})
        offers = offers_for(data, BOOTS, prices, desecration=False)
        assert [item.name for item in offers.unpriced].count(omen) == 1
        assert not any(omen in offer.action.name for offer in offers.offered)
    assert len(side_offers(offers_for(data, BOOTS, dataclasses.replace(snapshot, prices={
        name: entry for name, entry in snapshot.prices.items() if name != GREATER_EXALTATION
    }), desecration=False))) == 23 - 9  # fmt: skip


ALCHEMY = Fraction("2.28833")
PERFECT_EXALTED = Fraction("1246.47")
SINISTRAL_PRICE = Fraction("82.7832")
DEAR = StatedPrice(
    5000.0,
    "stated by #2015's test: a base dear enough (a bought base with a fractured mod, say) that a Perfect Exalted Orb pays before a "
    "new one; the snapshot has no base of item level 1",
)
# At item level 1 the pool of the Greaves is one tier of each of eleven ladders (`test_planner_rare.test_alchemy_on_each_base_at_item_level_1`).
WEIGHTS = {
    "IncreasedLife1": 1000, "IncreasedMana1": 1000, "LocalIncreasedPhysicalDamageReductionRating1": 1000, "MovementVelocity1": 1000,
    "ArmourAppliesToElementalDamage1": 1000, "ColdResist1": 1000, "FireResist1": 1000, "LifeRegeneration1": 1000,
    "LightningResist1": 1000, "Strength1": 1000, "StunThreshold1": 800,
}  # fmt: skip
PREFIXES = {"IncreasedLife1", "IncreasedMana1", "LocalIncreasedPhysicalDamageReductionRating1", "MovementVelocity1"}


def alchemy_classes() -> dict[object, Fraction]:
    """The chance of each class of an Orb of Alchemy's outcome at item level 1: "met" (MovementVelocity1 among the four), else the
    number of prefixes (1, 2 or 3, none of them movement speed), counted over the orders of draws as in `test_planner_rare`."""
    found: dict[object, Fraction] = {}

    def walk(held: tuple[str, ...], probability: Fraction) -> None:
        prefixes = sum(1 for mod in held if mod in PREFIXES)
        if len(held) == 4:
            key = "met" if "MovementVelocity1" in held else prefixes
            found[key] = found.get(key, Fraction(0)) + probability
            return
        open_mods = {
            mod: weight for mod, weight in WEIGHTS.items()
            if mod not in held and not (prefixes == 3 and mod in PREFIXES) and not (len(held) - prefixes == 3 and mod not in PREFIXES)
        }  # fmt: skip
        total = sum(open_mods.values())
        for mod, weight in open_mods.items():
            walk((*held, mod), probability * Fraction(weight, total))

    walk((), Fraction(1))
    return found


def test_the_cheapest_plan_uses_an_exalted_orb_with_omen_of_sinistral_exaltation(data, snapshot):
    """Rare Greaves of item level 1 with MovementVelocity1 (`SPEED_1`), only the Orb of Alchemy, the Perfect Exalted Orb and Omen of
    Sinistral Exaltation priced, the base stated at 5,000 (`DEAR`). An Orb of Alchemy (2.28833) gives four mods (`alchemy_classes`):
    movement speed among them (met), or k prefixes of the other three, none of them movement speed:

    - k = 1 (three suffixes, the suffix side full): a Perfect Exalted Orb (1246.47; its floor 50 keeps each ladder's one tier at
      item level 1, `currency_tier.best_tier_stays`) draws a prefix of three, movement speed 1/3; else, of two, 1/2; else start again.
      The omen would add nothing there. Value 1246.47 x (1 + 2/3) + 1/3 x (BASE + S);
    - k = 2 (two prefixes, two suffixes): the Perfect Exalted Orb with Omen of Sinistral Exaltation (1246.47 + 82.7832) draws a
      prefix of two, movement speed 1/2, else the prefixes are full: start again. Value 1329.2532 + 1/2 x (BASE + S). Without the
      omen the orb draws a suffix 4,800 or 5,000 of 6,800 or 7,000 times and is paid again: 1246.47 x (1 + 0.71) more or less;
    - k = 3: start again.

    S = 2.28833 + p1 (1246.47 x 5/3 + (BASE + S)/3) + p2 (1329.2532 + (BASE + S)/2) + p3 (BASE + S); the mean cost is BASE + S.
    Without the omen's line the plan is dearer."""
    classes = alchemy_classes()
    p1, p2, p3 = classes[1], classes[2], classes[3]
    base = Fraction(DEAR.exalted)
    constant = ALCHEMY + p1 * PERFECT_EXALTED * Fraction(5, 3) + p2 * (PERFECT_EXALTED + SINISTRAL_PRICE)
    multiple = p1 / 3 + p2 / 2 + p3
    hand = base + (constant + multiple * base) / (1 - multiple)

    priced = only(snapshot, "Orb of Alchemy", "Perfect Exalted Orb", SINISTRAL_EXALTATION)
    plan = plan_target(SPEED_1, priced, data, base_price=DEAR, desecration=False)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9)
    assert plan.label == NOT_PROVED
    assert "Perfect Exalted Orb with Omen of Sinistral Exaltation" in {step.move.action for step in plan.steps}
    without = plan_target(SPEED_1, only(snapshot, "Orb of Alchemy", "Perfect Exalted Orb"), data, base_price=DEAR, desecration=False)
    assert plan.mean_cost < without.mean_cost
    assert "Omen" not in " ".join(step.move.action for step in without.steps)
