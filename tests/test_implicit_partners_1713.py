"""An Eldritch implicit wish is a goal of every round: its currencies enter with their partners (#1713; OR-12, OR-13, OR-37 B3).

The owner's Lich's Circlet (#1713) wants two Eldritch implicits: the Exarch's `ManaCostEfficiencyEldritchImplicit4` (grade 4) and the Eater's
`ManaReservationEfficiencyEldritchImplicit6` (grade 6, Perfect). Before, the growth's seed and every role read the explicit mods alone, so no round
held an Orb of Conflict with the Embers and Ichors: each round failed the exact check `_offers.eldritch_unreachable` (`_make_plan`), and two
refusals in a row set each group aside for good. 37 rounds, nothing searched, refused in 18 s.

Worked by hand on the real data, with the prices below (each Ember and Ichor at its grade in Chaos, the Orb of Conflict at 5):
* the Exarch wish is made directly by the Exceptional Eldritch Ember (grade 4): the cheapest direct maker, so it enters;
* no Ichor gives grade 6, so the check still refuses: the cheapest Orb of Conflict enters, and since a Conflict acts only where both sides hold an
  implicit, the cheapest currency of the side no chosen one holds (the Eater's) whose implicit shares a family with a wish: the Lesser Eldritch
  Ichor (1 Chaos; it can give the Mana Reservation Efficiency line at grade 1);
* with those three the check passes: nothing else enters.
"""

import datetime

import pytest
from abstraction_support import real_game_data

from crafting_system.abstraction import Goal
from crafting_system.planner import PlanSettings, _plan, plan_target
from crafting_system.planner._offers import eldritch_unreachable, implicit_partners, offers_for, price_offers
from crafting_system.prices import PriceFile
from crafting_system.prices.price_file import PriceEntry
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import parse_target

TARGET = """\
base: Lich's Circlet
item_level: 85
requirements:
  - family: BaseLocalDefences
    min_tier: 3
implicits:
  - family: CostEfficiency
    mod: ManaCostEfficiencyEldritchImplicit4
  - family: ReducedManaReservationsCost
    mod: ManaReservationEfficiencyEldritchImplicit6
start_item:
  rarity: normal
start: given
"""
GRADES = {"Lesser": 1, "Greater": 2, "Grand": 3, "Exceptional": 4}
PRICES = {
    **{f"{grade} Eldritch {kind}": float(value) for grade, value in GRADES.items() for kind in ("Ember", "Ichor")},
    "Orb of Conflict": 5.0, "Orb of Transmutation": 0.1, "Orb of Augmentation": 0.1, "Orb of Alchemy": 0.3, "Regal Orb": 0.5,
}


def _prices() -> PriceFile:
    entry = lambda value: PriceEntry(value, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", "2026-11-28", 1e9))  # noqa: E731
    return PriceFile("Test", datetime.datetime(2026, 11, 28, tzinfo=datetime.UTC), 300.0, {name: entry(value) for name, value in PRICES.items()})


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module")
def target(data):
    return parse_target(TARGET, data, source="lich-1713.yaml")


def _priced(data, target):
    goal = Goal.from_target(target)
    chosen = offers_for(data, goal, target.base_id, target.start_item, target.actions)
    return goal, price_offers(chosen.offers, _prices())[0]


def test_the_partners_are_the_direct_maker_the_conflict_and_the_other_side(data, target):
    goal, priced = _priced(data, target)
    assert eldritch_unreachable(data, goal, target.start_item, [(p.offer.action, p.offer.kind) for p in priced]) is None  # all offers: reachable
    partners = implicit_partners(data, goal, target.start_item, priced)
    assert partners == ("Exceptional Eldritch Ember", "Orb of Conflict", "Lesser Eldritch Ichor")
    chosen = [p for p in priced if p.label in partners]
    assert eldritch_unreachable(data, goal, target.start_item, [(p.offer.action, p.offer.kind) for p in chosen]) is None
    for left_out in partners:  # none of the three can be spared: each is a partner the check needs
        rest = [p for p in chosen if p.label != left_out]
        assert eldritch_unreachable(data, goal, target.start_item, [(p.offer.action, p.offer.kind) for p in rest]) is not None


def test_a_wish_one_currency_makes_brings_that_currency_alone(data):
    target = parse_target(TARGET.replace("  - family: ReducedManaReservationsCost\n    mod: ManaReservationEfficiencyEldritchImplicit6\n", ""), data, source="t.yaml")
    goal, priced = _priced(data, target)
    assert implicit_partners(data, goal, target.start_item, priced) == ("Exceptional Eldritch Ember",)


@pytest.mark.parametrize(("grade", "expected"), [
    (3, ("Grand Eldritch Ember",)),  # a family wish at grade 3: the Grand Ember gives grade 3 (the Lesser and Greater give 1 and 2)
    (4, ("Exceptional Eldritch Ember",)),
    (5, ("Orb of Conflict", "Lesser Eldritch Ichor", "Lesser Eldritch Ember")),  # no currency gives grade 5: the Conflict and the cheapest of each side (Eater, then Exarch)
])
def test_a_family_wish_reads_its_least_grade(data, grade, expected):
    text = TARGET.replace("  - family: ReducedManaReservationsCost\n    mod: ManaReservationEfficiencyEldritchImplicit6\n", "").replace(
        "    mod: ManaCostEfficiencyEldritchImplicit4\n", f"    min_grade: {grade}\n")
    target = parse_target(text, data, source="t.yaml")
    goal, priced = _priced(data, target)
    assert implicit_partners(data, goal, target.start_item, priced) == expected


def test_no_wish_no_partner(data):
    target = parse_target(TARGET.split("implicits:")[0] + "start_item:\n  rarity: normal\nstart: given\n", data, source="t.yaml")
    goal, priced = _priced(data, target)
    assert implicit_partners(data, goal, target.start_item, priced) == ()


class _Rounds(BaseException):
    """Raised by the stand-in of `widened_plan`: the rounds were reached, with what they hold."""


def test_the_planner_entry_names_the_partners_in_every_round(data, target, monkeypatch):
    seen = {}

    def widened(data_, target_, prices, groups, grouped, limits, *, grower=None, **kwargs):
        seen.update(groups=groups, grouped=grouped, grower=grower)
        raise _Rounds()

    monkeypatch.setattr(_plan, "widened_plan", widened)
    with pytest.raises(_Rounds):
        plan_target(data, target, _prices(), PlanSettings(today=datetime.date(2026, 11, 28)))
    first = {seen["grouped"][i].label for i in seen["groups"][0].positions}
    partners = {"Exceptional Eldritch Ember", "Orb of Conflict", "Lesser Eldritch Ichor"}
    assert len(seen["groups"]) > 1  # searched in rounds
    assert partners <= first  # the first round, which every widening round holds (its base), holds them
    grower = seen["grower"]
    assert grower is not None
    asked = {grower.table.entries[i].label for i in grower.asked}
    assert partners <= asked  # and so does every round of the growth (its named offers are in each)
