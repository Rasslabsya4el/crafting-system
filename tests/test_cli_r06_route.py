"""R06's given route on the real 3.29.3.3 dump, read against its target with nothing solved (ticket #901).

R06's target asks for the Heavy Belt's Strength implicit at its top roll and 20% Intrinsic Catalyst quality: the quality is planned since
#159 and the implicit since #1231, both as finishes after the mods (the Blessed Orb: `+(25-35) to Strength` at 35, a chance of 1/11 a use, so
11 orbs on average). Its start belt has no market line in any price file (#483, #515), so its own price file, the references file, holds a
hand-set, marked price since #1267 (OR-44); the week-one file alone still refuses it. Its route file holds the guide's steps 2 and 3 and step 4's
Divine Orb (#1830); the rest of step 4 (catalysts, Blessed Orb, a bench craft) is the plan's finishes, and as rules it waits for route
conditions on quality and the implicit roll (#1232). These check that the week-one file refuses R06 for its start price alone, that its own
file prices it, marked, that both finishes are planned, that the written rules read against the target's explicit mods and the offers, and
the guide's cost by hand (#1830). Nothing is solved (R06's plan takes minutes: the heavy benchmark plans it; the guide's route alone is
priced on the guide's own plan in about 35 seconds). They skip without the cached dump.
"""

import dataclasses
from fractions import Fraction
from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.cli import load_route, make_plan
from crafting_system.cli._price_marks import expected_uses
from crafting_system.cli._route import evaluate_route, route_actions
from crafting_system.cli._route_flow import chain_of_policy
from crafting_system.planner import PlanError, guide_plan
from crafting_system.prices import load_price_file, price_marks
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "examples" / "targets" / "r06-strength-heavy-belt.yaml"
ROUTE = ROOT / "examples" / "routes" / "r06-strength-heavy-belt.yaml"
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"  # the week-one file (OR-44)
ROUTE_ACTIONS = {"Deafening Essence of Rage", "Exalted Orb", "Orb of Annulment", "Divine Orb"}


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module")
def target(data):
    return load_target(TARGET, data)


def test_r06_is_refused_only_for_its_start_price(data, target):
    assert target.implicits and target.quality is not None
    with pytest.raises(PlanError, match="no price for the start item"):  # #483, #515: the implicit and the quality are planned (#159, #1231)
        make_plan(data, target, load_price_file(PRICES), solve_it=False)


def test_its_own_price_file_prices_the_start_belt_by_hand_and_says_so(data, target):
    # #1267: no file has a line for an influenced Heavy Belt; the references file holds the hand-set 5 Chaos of OR-44, marked, and nothing is solved
    assert target.price_file is not None and target.price_file.name == "references-allflame-2026-07-31.json"
    named = ("catalyst", "blessed-orb", "exalted-orb")  # named: the classic offers of a module's tests hold neither finish's method
    plan = make_plan(data, dataclasses.replace(target, actions=named), load_price_file(target.price_file), solve_it=False)
    assert plan.start_price.name == "Heavy Belt, normal, item level 84, Hunter influence" and plan.start_price.bought and not plan.start_price.given and plan.start_price.chaos == 5.0
    prices = load_price_file(target.price_file)
    entry = prices.prices["Heavy Belt, normal, item level 84, Hunter influence"]
    assert entry.chaos == 5.0 and entry.source == "hand-set" and "#1267" in entry.note and "OR-44" in entry.note
    # #1673: the stand-in is marked (never printed as the plain number of a user's own hand price, the OVERRIDE kind)
    assert [mark.reason for mark in price_marks(entry, prices, None)] == ["a price set by hand"]


def test_with_a_start_price_r06_finishes_its_implicit_with_eleven_blessed_orbs_and_its_quality_with_catalysts(data, target):
    named = ("catalyst", "blessed-orb", "exalted-orb")  # named: the classic offers of a module's tests hold neither finish's method
    plan = make_plan(data, dataclasses.replace(target, actions=named), load_price_file(PRICES), solve_it=False, start_price=1.0)
    implicit = plan.implicit_finish
    assert implicit is not None and implicit.orb.label == "Blessed Orb" and implicit.chance == Fraction(1, 11) and implicit.uses == 11
    assert plan.quality_finish is not None and plan.quality_finish.catalyst.label == "Intrinsic Catalyst"
    assert not any(priced.label in ("Blessed Orb", "Intrinsic Catalyst") for priced in plan.offers)  # the mods are planned without either
    (said,) = [limit for limit in plan.limits if limit.kind == "implicit-finish"]
    assert "+(25-35) to Strength rolls 35 (a chance" in said.why


def test_without_its_implicit_r06_finishes_its_quality_with_the_intrinsic_catalyst_alone_of_the_catalysts(data, target):
    # the target asks for 20% Intrinsic quality: it is finished after the mods with the Intrinsic Catalyst, and no catalyst of another type, which
    # would restart it, is offered (#159)
    named = ("catalyst", "exalted-orb")  # named: the classic offers of a module's tests hold no catalyst
    plan = make_plan(data, dataclasses.replace(target, implicits=(), actions=named), load_price_file(PRICES), solve_it=False, start_price=1.0)
    assert plan.quality_finish is not None and plan.quality_finish.catalyst.label == "Intrinsic Catalyst"
    assert not any(priced.label.endswith("Catalyst") for priced in plan.offers)  # the mods are planned without the quality
    (other,) = [limit for limit in plan.limits if limit.kind == "quality-type"]
    assert "Intrinsic Catalyst" not in other.labels and "Tempering Catalyst" in other.labels


def test_the_route_reads_against_the_explicit_mods_and_the_offers(data, target):
    # named: the classic offers of a module's tests hold no Divine Orb, which step 4 of the route uses (#1830)
    explicit = dataclasses.replace(target, implicits=(), quality=None, actions=("essence", "exalted-orb", "annulment-orb", "divine-orb"))
    plan = make_plan(data, explicit, load_price_file(PRICES), solve_it=False, start_price=1.0)
    route = load_route(ROUTE, plan, data)
    assert route.skip_refused
    assert ROUTE_ACTIONS <= {rule.do for rule in route.rules}
    assert ROUTE_ACTIONS <= {priced.label for priced in plan.offers}


def test_the_guide_divines_the_roll_and_costs_1192_58_chaos(data, target):
    # #1830: the guide's step 2 essences "until Tier 1", at any roll, and step 4 divines the (10-12)% roll to 12. By hand: the essence
    # gives the tier at any of its three rolls three times as often as at 12, so the 672.61 essences of the file that rerolled a roll of 10
    # or 11 become 672.61 / 3 = 224.20; 2/3 of belts arrive rolled 10 or 11 and a Divine Orb rolls 12 with 1/3, so 2/3 x 3 = 2 Divine
    # Orbs. At the references file: 224.20 x 3.22 + 2 x 176.6 + Annulment and Exalted 86.5 + finishes 25.94 = 1,187.58, and the 5 c belt
    # gives 1,192.58 c (the recorded file gave 2,283.24 c with no Divine Orb).
    prices = load_price_file(target.price_file)
    plan = guide_plan(data, target, prices, route_actions(ROUTE))
    result = evaluate_route(plan, load_route(ROUTE, plan, data), data, divergences=False)
    assert not result.gaps
    chain = result.chain if result.chain is not None else chain_of_policy(plan.start, result.policy, plan.is_goal)
    uses = expected_uses(chain, [priced.label for priced in plan.offers])
    assert uses["Divine Orb"] == pytest.approx(2.0, abs=0.005)
    assert uses["Deafening Essence of Rage"] == pytest.approx(224.20, abs=0.01)
    assert plan.start_price.chaos == 5.0
    assert result.risk.mean.value + plan.start_price.chaos == pytest.approx(1192.58, abs=0.01)
