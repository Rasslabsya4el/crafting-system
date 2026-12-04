"""The planner with the Fracturing Orb (#2034): what `offers_for` offers, and one plan whose cheapest form fractures a wanted mod and
then removes and adds freely, against a hand equation.

Offers: the planner's excerpt and the dated snapshot without its `bases` (as `test_planner_rare.py`); the Fracturing Orb is
3640.08 Exalted Orbs there.

The plan: Rawhide Boots of the actions' excerpt (`fixtures/actions/`, see `test_actions_rare.py`) at item level 16, where the pool
is four mod groups, so an Orb of Alchemy always gives one tier of each: MovementVelocity1..2 (prefix, 1000 each), IncreasedLife1..3
(prefix, 1000 each), ChaosResist1 (suffix, 250), ItemFoundRarityIncrease1 (suffix, 1000).
"""

import dataclasses
from fractions import Fraction

import pytest
from test_actions_rare import load
from test_planner_entry import BOOTS, data  # noqa: F401 (data: the fixture)
from test_planner_rare import only, snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system_poe2.actions import Fracture
from crafting_system_poe2.items import Rarity
from crafting_system_poe2.planner import NOT_PROVED, StatedPrice, offers_for, plan_target
from crafting_system_poe2.targets import Requirement, Target

FRACTURING = "Fracturing Orb"
RAWHIDE = "Metadata/Items/Armours/Boots/FourBootsDex1"
TARGET = Target(RAWHIDE, 16, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("IncreasedLife",))))
ALCHEMY = Fraction("2.28833")
PERFECT_CHAOS = Fraction("2815.72")
FRACTURE_STATED = Fraction(1000)
BASE = StatedPrice(3000.0, "stated by #2034's test: a bought base dear enough that a Fracturing Orb pays before a new one")


@pytest.fixture(scope="module")
def rawhide():
    return load("actions")


def test_the_fracturing_orb_is_offered_once_at_its_price_when_asked(data, snapshot):
    offers = offers_for(data, BOOTS, snapshot, fracturing=True)
    found = [offer for offer in offers.offered if isinstance(offer.action, Fracture)]
    assert len(found) == 1
    assert found[0].action.name == FRACTURING and found[0].price == pytest.approx(3640.08) and found[0].marked is None
    assert FRACTURING not in {item.name for item in offers.unpriced} | {item.name for item in offers.not_offered}


def test_not_asked_the_fracturing_orb_stands_once_among_the_goods_offered_only_when_asked(data, snapshot):
    """Offered, it grows the search 4 to 6 times with no change of plan on the reference boots (#2042), so it is off by default."""
    offers = offers_for(data, BOOTS, snapshot)
    assert not any(isinstance(offer.action, Fracture) for offer in offers.offered)
    (left,) = [item for item in offers.not_offered if item.name == FRACTURING]
    assert left.issue == "#2042" and left.reason == f"{FRACTURING} grows the search 4 to 6 times and is offered only when asked (#2042)"


def test_without_a_price_the_fracturing_orb_stands_in_unpriced(data, snapshot):
    prices = dataclasses.replace(snapshot, prices={name: entry for name, entry in snapshot.prices.items() if name != FRACTURING})
    offers = offers_for(data, BOOTS, prices, fracturing=True)
    assert not any(isinstance(offer.action, Fracture) for offer in offers.offered)
    assert FRACTURING not in {item.name for item in offers.not_offered}
    assert [item.name for item in offers.unpriced].count(FRACTURING) == 1
    (unpriced,) = [item for item in offers.unpriced if item.name == FRACTURING]
    assert unpriced.reason.startswith(f"{FRACTURING} ")


def test_the_cheapest_plan_fractures_a_wanted_mod_then_chaos_freely(rawhide, snapshot):
    """Rare Rawhide Boots of item level 16 with movement speed and life at the top tier (MovementVelocity2, IncreasedLife3); only
    the Orb of Alchemy (a = 2.28833), the Perfect Chaos Orb (p = 2815.72) and the Fracturing Orb priced, the latter stated at
    f = 1000 (at the snapshot's 3640.08 it never pays on a pool this small: a Perfect Chaos Orb is cheaper than the risk), the base
    stated at B = 3000.

    An Orb of Alchemy gives each group one tier: movement speed at the top 1/2, life 1/3; both (the goal) 1/6, one of them 1/2
    ("one bad"), neither 1/3. A Perfect Chaos Orb's floor 50 leaves each ladder its best tier only (`currency_tier.best_tier_stays`),
    and the removed group is the only one the item can take again, so it removes one of the removable mods with equal chance and puts
    that group's top tier back: removing the bad mod reaches the goal. The plan:

    - one bad: a Fracturing Orb. It fractures the good wanted mod or one of the two junk suffixes (3/4): then a Perfect Chaos Orb
      removes one of three, the bad one with 1/3, so 3p on average. It fractures the bad mod (1/4): the goal is out of reach, start
      again. V1 = f + 3/4 x 3p + 1/4 x R. Without it, Perfect Chaos Orbs on four removable mods: 4p;
    - neither: start again (R);
    - R, the mean cost: R = B + a + 1/2 x V1 + 1/3 x R, so R = (B + a + f/2 + 9p/8) x 24/13.

    Without the orb's line, one bad takes 4p and the mean cost is (B + a + 2p) x 3/2, more."""
    base = Fraction(BASE.exalted)
    hand = (base + ALCHEMY + FRACTURE_STATED / 2 + 9 * PERFECT_CHAOS / 8) * Fraction(24, 13)
    hand_without = (base + ALCHEMY + 2 * PERFECT_CHAOS) * Fraction(3, 2)
    one_bad = FRACTURE_STATED + Fraction(9, 4) * PERFECT_CHAOS + hand / 4
    assert one_bad < 4 * PERFECT_CHAOS and one_bad < hand  # the orb pays in the one-bad states (hand check of the choice)

    narrowed = only(snapshot, "Orb of Alchemy", "Perfect Chaos Orb", FRACTURING)
    stated = dataclasses.replace(narrowed.prices[FRACTURING], exalted=float(FRACTURE_STATED))
    prices = dataclasses.replace(narrowed, prices={**narrowed.prices, FRACTURING: stated})
    plan = plan_target(TARGET, prices, rawhide, base_price=BASE, fracturing=True)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9)
    assert plan.label == NOT_PROVED
    by_action = {}
    for step in plan.steps:
        by_action.setdefault(step.move.action, []).append(step)
    assert len(by_action[FRACTURING]) == 2  # one bad: movement speed, or life
    for step in by_action[FRACTURING]:
        assert not any(slot.fractured for slot in step.state.slots) and step.expected == pytest.approx(float(one_bad), rel=1e-9)
    chaos = by_action["Perfect Chaos Orb"]
    assert chaos and all(
        any(slot.fractured for slot in step.state.slots) or any(junk.fractured for junk in step.state.junk) for step in chaos
    )  # Perfect Chaos Orbs only once a mod is fractured
    assert all(step.expected == pytest.approx(float(3 * PERFECT_CHAOS), rel=1e-9) for step in chaos)

    fractured_lines = [line for line in plan.lines() if line.startswith("Perfect Chaos Orb")]
    assert fractured_lines and all("(fractured)" in line for line in fractured_lines)  # OR-47: the fractured mod is named so
    without = plan_target(TARGET, only(snapshot, "Orb of Alchemy", "Perfect Chaos Orb"), rawhide, base_price=BASE, fracturing=True)
    assert plan_target(TARGET, prices, rawhide, base_price=BASE).mean_cost == pytest.approx(float(hand_without), rel=1e-9)  # not asked
    assert without.mean_cost == pytest.approx(float(hand_without), rel=1e-9)
    assert plan.mean_cost < without.mean_cost
