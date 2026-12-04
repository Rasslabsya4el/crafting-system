"""The exact price bound (#2047, `planner/bound.py`): `plan_target` leaves out every offer dearer a use than a whole plan already found,
by a ladder of ceilings, and the plan's mean is the same as with every offer searched at once (`price_bound=False`).

The argument (`bound.py`'s docstring): every state but the start can start again at the start's price `p`, so no state is worth more
than the plan's mean `M = p + V(start)`; an action used anywhere costs at most the value of the state it is used in; so an offer priced
above an upper figure `U >= M` is in no cheapest plan. These tests check it through the entry on small targets, with hand figures
where the plan is the one of a hand equation in another test file, and each case where it would not hold.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves; the dated snapshot without its `bases`).
"""

import dataclasses
import math
from fractions import Fraction

import pytest
from test_planner_desecration import ECHOES_NAME, REVEAL, SINISTRAL_NAME, THREE_SUFFIXES
from test_planner_entry import BOOTS, MOVEMENT_SPEED_AND_RUIN, PRICES, RUIN, RUIN_NAME, data, with_prices  # noqa: F401 (data: the fixture)
from test_planner_entry import RARE_ORBS as ENTRY_RARE_ORBS
from test_planner_rare import BASE, SPEED_1, only, snapshot  # noqa: F401 (snapshot: the fixture)
from test_planner_rare_omens import ALCHEMY, DEAR, PERFECT_EXALTED, SINISTRAL_EXALTATION, SINISTRAL_PRICE, alchemy_classes
from test_planner_start import MAGIC_SPEED, MAGIC_START

from crafting_system.budget import Budget
from crafting_system_poe2.items import Rarity
from crafting_system_poe2.planner import StatedPrice, offers_for, plan_target
from crafting_system_poe2.planner.bound import applies, upper_figure, within
from crafting_system_poe2.planner.choice import FREE_SHARE
from crafting_system_poe2.planner.offers import Offer
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import Requirement, Target

SMALL_RARE = Target(BOOTS, 1, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("FireResistance",))))


def both(target, prices, data, **kwargs):
    """The plan with the bound and the plan with every offer searched at once."""
    return plan_target(target, prices, data, **kwargs), plan_target(target, prices, data, price_bound=False, **kwargs)


def bounded_well(plan) -> None:
    """What the bound left out is each priced above the plan's upper figure, and nothing it kept is."""
    assert plan.dearer and not plan.untried
    assert plan.ceiling >= upper_figure(plan.mean_cost, plan.start_price, plan.error_bound) * (1 - 1e-12)
    assert all(price > plan.ceiling for _, price in plan.dearer)
    assert not {name for name, _ in plan.dearer} & {name for name, _ in plan.considered}


@pytest.mark.parametrize(
    "target, names",
    [
        (SPEED_1, None),  # every priced action of the snapshot
        (SMALL_RARE, None),
        (SPEED_1, ("Orb of Alchemy", "Chaos Orb")),
    ],
)
def test_the_same_mean_with_and_without_the_bound(data, snapshot, target, names):
    prices = snapshot if names is None else only(snapshot, *names)
    plan, every = both(target, prices, data, base_price=BASE)
    assert plan.mean_cost == pytest.approx(every.mean_cost, rel=1e-9)
    assert plan.states <= every.states
    assert {step.move for step in plan.steps} == {step.move for step in every.steps}
    if names is None:
        bounded_well(plan)
        assert plan.states < every.states
        assert any(line.startswith("Left out, each dearer a use than a whole plan (") for line in plan.lines())


def test_a_dear_action_in_the_cheapest_plan_is_kept(data, snapshot):
    """`test_planner_rare_omens`'s hand plan: a base of 5,000 (`DEAR`), the Perfect Exalted Orb (1,246.47) with Omen of Sinistral
    Exaltation (82.7832) used on two prefixes: the same mean with and without the bound."""
    classes = alchemy_classes()
    p1, p2, p3 = classes[1], classes[2], classes[3]
    base = Fraction(DEAR.exalted)
    constant = ALCHEMY + p1 * PERFECT_EXALTED * Fraction(5, 3) + p2 * (PERFECT_EXALTED + SINISTRAL_PRICE)
    multiple = p1 / 3 + p2 / 2 + p3
    hand = base + (constant + multiple * base) / (1 - multiple)
    priced = only(snapshot, "Orb of Alchemy", "Perfect Exalted Orb", SINISTRAL_EXALTATION)

    plan, every = both(SPEED_1, priced, data, base_price=DEAR)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9) and every.mean_cost == pytest.approx(float(hand), rel=1e-9)
    assert "Perfect Exalted Orb with Omen of Sinistral Exaltation" in {step.move.action for step in plan.steps}
    assert not plan.dearer and not plan.untried


def test_an_action_dearer_than_the_base_is_found_by_the_second_ceiling(data, snapshot):
    """The base stated at 1,000, only the Orb of Alchemy and a Perfect Exalted Orb priced 1,010 (above the base). The first ceiling
    (the base's price) leaves the orb out; that plan (an Alchemy on each base) costs more than 1,010, so the second ceiling holds the
    orb and the plan uses it, as `test_planner_rare_omens`'s hand plan without the omen: after an Alchemy with one prefix (three
    suffixes, k = 1) the orb draws a prefix of three, movement speed 1/3, else of two, 1/2, else start again; k = 2 and k = 3 start
    again. S = 2.28833 + p1 (1010 x 5/3 + (1000 + S)/3) + (p2 + p3)(1000 + S); the mean is 1,000 + S.

    A state where the plan starts again is worth the whole mean (1,000 + S), more than S: so the bound compares a price with the
    whole mean, the base included, never with S (a cut at S could drop an action used at such a state)."""
    classes = alchemy_classes()
    p1, p2, p3 = classes[1], classes[2], classes[3]
    base, orb = Fraction(1000), Fraction(1010)
    constant = ALCHEMY + p1 * orb * Fraction(5, 3)
    multiple = p1 / 3 + p2 + p3
    hand = base + (constant + multiple * base) / (1 - multiple)
    priced = only(snapshot, "Orb of Alchemy", "Perfect Exalted Orb")
    priced = dataclasses.replace(
        priced, prices={**priced.prices, "Perfect Exalted Orb": dataclasses.replace(priced.prices["Perfect Exalted Orb"], exalted=1010.0)}
    )
    stated = StatedPrice(1000.0, "stated by #2047's test")

    plan, every = both(SPEED_1, priced, data, base_price=stated)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-9) and every.mean_cost == pytest.approx(float(hand), rel=1e-9)
    assert plan.solves == 2 and "Perfect Exalted Orb" in {step.move.action for step in plan.steps}
    assert not plan.dearer and not plan.untried
    restarting = [step for step in plan.steps if step.move.restart]
    assert restarting and restarting[0].expected == pytest.approx(plan.mean_cost, rel=1e-9)
    assert restarting[0].expected > plan.mean_cost - plan.start_price


def test_the_ladder_tightens_the_ceiling_to_a_plans_upper_figure(data, snapshot):
    """The base at 1: the first ceiling is the base's price, then four times it, until a plan's upper figure is at most the ceiling
    searched (that search held every offer the bound keeps) or the ceiling becomes that figure. On the small rare target the ladder
    takes more than one search, and the plan names the ceiling it left the dearer offers out at."""
    plan = plan_target(SMALL_RARE, snapshot, data, base_price=BASE)
    assert plan.solves >= 2
    bounded_well(plan)
    assert max(price for _, price in plan.considered) <= plan.ceiling


@pytest.fixture(scope="module")
def ruin_priced():
    """`test_planner_entry`'s prices: the snapshot with its base of item level 82 (7.4), without the rare orbs, and Greater Essence
    of Ruin at 144."""
    prices = load_price_file(PRICES)
    without = dataclasses.replace(prices, prices={name: entry for name, entry in prices.prices.items() if name not in ENTRY_RARE_ORBS})
    return with_prices(without, {RUIN_NAME: float(RUIN)})


def test_a_states_net_stopped_plan_gives_a_valid_ceiling_and_the_ladder_ends(data, ruin_priced):
    """`test_planner_limits`'s target: the whole search knows 135 states, and a net of 100 stops it with a plan dearer than the whole
    search's. That stopped plan is one the player can follow: its upper figure is at least the cheapest mean, a valid ceiling. With
    the bound under the same net the ladder ends (the essence, 144, is needed, so the ceilings under it find no plan and the last
    search holds every offer) and gives a plan no dearer than the one search's."""
    every = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited(), price_bound=False)
    stopped = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100), price_bound=False)
    assert every.stopped is None and stopped.stopped is not None and stopped.mean_cost > every.mean_cost
    assert upper_figure(stopped.mean_cost, stopped.start_price, stopped.error_bound) >= every.mean_cost
    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.in_states(100))
    assert plan.mean_cost <= stopped.mean_cost * (1 + 1e-9) and 1 < plan.solves <= 6
    bounded = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, budget=Budget.unlimited())
    assert bounded.stopped is None and bounded.mean_cost == pytest.approx(every.mean_cost, rel=1e-9)


def test_the_ceiling_is_the_upper_end_of_the_certified_range():
    """`U` is the start's price plus the value after it at the upper end of its certified error, never the mean alone."""
    assert upper_figure(100.0, 10.0, 0.01) == pytest.approx(10.0 + 90.0 * 1.01)
    assert upper_figure(100.0, 10.0, 0.0) == 100.0
    assert math.isinf(upper_figure(math.inf, 10.0, 0.0)) and math.isinf(upper_figure(100.0, 10.0, math.inf))
    offers = (Offer(None, 1.0), Offer(None, 100.5), Offer(None, 101.0))  # type: ignore[arg-type]
    kept, dropped = within(offers, upper_figure(100.0, 10.0, 0.01))
    assert [o.price for o in kept] == [1.0, 100.5] and [o.price for o in dropped] == [101.0]  # 100.5 lies inside the error: kept
    assert within(offers, 100.5)[0] == offers[:2]  # a tie is kept
    assert within(offers, math.inf) == (offers, ())  # no plan yet: nothing is left out


def test_no_bound_where_a_state_cannot_restart(data, snapshot, monkeypatch):
    """The premise: every state but the start can start again (`Search.restarts_everywhere`). A search without it (an item the player
    cannot buy again) is not bounded: one search over every offer."""
    assert applies(True, 1.0) and not applies(False, 1.0) and not applies(True, 0.0) and not applies(True, math.inf)
    monkeypatch.setattr(Search, "restarts_everywhere", False)
    plan = plan_target(SPEED_1, snapshot, data, base_price=BASE)
    assert plan.solves == 1 and not plan.dearer and not plan.untried
    assert len(plan.considered) == len(offers_for(data, BOOTS, snapshot).offered)


def test_an_orb_with_its_omen_is_judged_by_the_sum(data, snapshot):
    """An offer of two goods is paid both a use, so it is judged by the sum: here the Greater Exalted Orb and Omen of Greater Exaltation
    are each priced at 0.6 of the plan's upper figure, so each alone is under it, and the two together are left out; the mean is
    the same."""
    first = plan_target(SPEED_1, snapshot, data, base_price=BASE)
    figure = 0.6 * first.ceiling
    goods = {"Greater Exalted Orb": figure, "Omen of Greater Exaltation": figure}
    prices = dataclasses.replace(
        snapshot, prices={**snapshot.prices, **{n: dataclasses.replace(snapshot.prices[n], exalted=p) for n, p in goods.items()}}
    )
    plan, every = both(SPEED_1, prices, data, base_price=BASE)
    assert plan.mean_cost == pytest.approx(every.mean_cost, rel=1e-9) == pytest.approx(first.mean_cost, rel=1e-9)
    dearer = dict(plan.dearer)
    assert dearer["Greater Exalted Orb with Omen of Greater Exaltation"] == pytest.approx(2 * figure)
    assert "Greater Exalted Orb" in dict(plan.considered)


def test_a_bought_start_restarts_at_its_price_and_keeps_the_mean(data, snapshot):
    """A bought start (#2016): "start again" buys another such item at its stated price, so the bound holds with that price."""
    plan, every = both(MAGIC_SPEED, snapshot, data, start=MAGIC_START)
    assert plan.mean_cost == pytest.approx(every.mean_cost, rel=1e-9)
    assert plan.start_price == MAGIC_START.price.exalted


def test_the_free_reveal_keeps_its_token_price_and_the_mean(data, snapshot):
    """Desecration from `test_planner_desecration`'s bought start with three suffixes (1,000): the free reveal is priced at
    `FREE_SHARE` of the cheapest of every offer, not of the offers a ceiling kept, so the bounded plan's mean carries the same token."""
    priced = only(snapshot, "Preserved Rib", ECHOES_NAME, SINISTRAL_NAME, "Orb of Alchemy", "Chaos Orb", "Exalted Orb")
    plan, every = both(SPEED_1, priced, data, start=THREE_SUFFIXES, desecration=True)
    assert plan.mean_cost == pytest.approx(every.mean_cost, rel=1e-12)
    offered = offers_for(data, BOOTS, priced, desecration=True).offered
    token = next(offer.price for offer in offered if offer.marked and offer.price < 1e-3)
    assert token == pytest.approx(FREE_SHARE * 1.0)  # the cheapest of every offer: the Exalted Orb at 1.0
    assert dict(plan.considered)[REVEAL] == token == dict(every.considered)[REVEAL]
