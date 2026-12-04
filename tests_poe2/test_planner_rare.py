"""The PoE2 planner with the rare-item orbs (#1891): Regal, Exalted, Chaos (three tiers each), Orb of Alchemy and Orb of Annulment
offered, rare targets planned on real data (the planner's excerpt, Tasalian Greaves with its whole pool), plans checked against
hand equations.

Data: as `test_planner_entry.py`. The base's price: 1 Exalted Orb, stated (`BASE`, a `StatedPrice`, #1894's entry labels it so);
the snapshot's `bases` line (7.4 Exalted Orbs for item level 82, #1876) is taken out here, so the hand equations below stay the
simple ones they were worked for (at 7.4 a Regal on a magic item without movement speed would pay, and the plan branches). Prices:
the dated snapshot (#1838,
poe.ninja, Runes of Aldur) with the rare orbs in it: Regal Orb 2.483, Orb of Alchemy 2.28833, Orb of Transmutation 0.0056811
Exalted Orbs. A test that narrows what is offered keeps only the named lines of the snapshot (`only`), so its plan is the cheapest
over those actions and can be written by hand.

Each hand computation is written as in `test_planner_entry.py`: the value of each state the plan acts in as a constant plus a
multiple of "start again" (a new base and the start's value S), solved for S; the plan's mean cost is BASE + S.
"""

import dataclasses
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, PRICES, data, done, retry, value  # noqa: F401 (data: the fixture)

from crafting_system_poe2.abstraction import state_of
from crafting_system_poe2.actions import ActionRefused, Alchemy, Regal
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, pool
from crafting_system_poe2.planner import NOT_PROVED, StatedPrice, offers_for, plan_target
from crafting_system_poe2.planner.search import Meets
from crafting_system_poe2.prices.price_file import PriceFile, load_price_file
from crafting_system_poe2.targets import Requirement, Target, resolve_target

TRANSMUTATION = Fraction("0.0056811")
REGAL = Fraction("2.483")
ALCHEMY = Fraction("2.28833")
SPEED_82 = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))  # MovementVelocity6, the top tier at 82
SPEED_1 = Target(BOOTS, 1, Rarity.RARE, (Requirement(("MovementVelocity",)),))  # MovementVelocity1, the only tier at 1
RARE_ORBS = (
    *(f"{tier}{orb}" for orb in ("Regal Orb", "Exalted Orb", "Chaos Orb") for tier in ("", "Greater ", "Perfect ")),
    "Orb of Alchemy",
    "Orb of Annulment",
)


BASE = StatedPrice(1.0, "stated by the tests of #1891 for their hand equations; the snapshot's trade-site base is taken out here")


def mean_cost(start):
    """The plan's mean cost from the start's (constant, multiple): S = constant + multiple * (BASE + S), mean BASE + S."""
    constant, multiple = start
    base = Fraction(BASE.exalted)
    return base + (constant + multiple * base) / (1 - multiple)


@pytest.fixture(scope="module")
def snapshot() -> PriceFile:
    """The snapshot without its `bases` (see the module docstring)."""
    return dataclasses.replace(load_price_file(PRICES), bases={})


def only(prices: PriceFile, *names: str) -> PriceFile:
    """`prices` with only the lines `names` (each must be there)."""
    assert set(names) <= set(prices.prices)
    return dataclasses.replace(prices, prices={name: prices.prices[name] for name in names})


def greaves(data, rarity, *mod_ids, item_level=82, **states):
    return Item.build(data, BOOTS, item_level, rarity, [ExplicitMod(mod_id) for mod_id in mod_ids], **states)


def test_the_rare_orbs_are_offered_at_their_snapshot_prices(data, snapshot):
    offers = offers_for(data, BOOTS, snapshot)
    names = [offer.action.name for offer in offers.offered]
    assert names[:17] == [
        "Orb of Transmutation", "Greater Orb of Transmutation", "Perfect Orb of Transmutation",
        "Orb of Augmentation", "Greater Orb of Augmentation", "Perfect Orb of Augmentation",
        "Regal Orb", "Greater Regal Orb", "Perfect Regal Orb",
        "Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb",
        "Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb",
        "Orb of Alchemy", "Orb of Annulment",
    ]  # fmt: skip
    prices = {offer.action.name: offer.price for offer in offers.offered}
    assert all(prices[name] == snapshot.prices[name].exalted for name in RARE_ORBS)
    assert (Fraction(str(prices["Regal Orb"])), Fraction(str(prices["Orb of Alchemy"]))) == (REGAL, ALCHEMY)
    assert Fraction(str(prices["Orb of Transmutation"])) == TRANSMUTATION
    without = offers_for(data, BOOTS, dataclasses.replace(snapshot, prices={n: e for n, e in snapshot.prices.items() if n != "Chaos Orb"}))
    assert "Chaos Orb" in [item.name for item in without.unpriced]


def test_transmutation_then_a_regal_on_movement_speed(data, snapshot):
    """Rare boots with MovementVelocity6, only the Orb of Transmutation and the Regal Orb offered. A Transmutation draws
    MovementVelocity6 with 1000 of 113550; a Regal then makes the item rare and the target is met, whatever it adds. On any other
    magic item a Regal would give MovementVelocity6 with at most 1000 of 113550 - 9000 (the heaviest ladder held, the stun threshold's
    eleven tiers of 800 are 8800), worth less than its price against starting again (about 117 Exalted Orbs), so the plan starts
    again: S = 0.0056811 + 1000/113550 x 2.483 + 112550/113550 x (BASE + S)."""
    start = value(TRANSMUTATION, (Fraction(1000, 113550), done(REGAL)), (1, retry(112550, 113550)))

    plan = plan_target(SPEED_82, only(snapshot, "Orb of Transmutation", "Regal Orb"), data, base_price=BASE)
    assert plan.mean_cost == pytest.approx(float(mean_cost(start)), rel=1e-9)
    assert plan.label == NOT_PROVED
    assert {step.move.action for step in plan.steps if not step.move.restart} == {"Orb of Transmutation", "Regal Orb"}
    meets = _meets(plan.goal)
    regal = plan.step(state_of(greaves(data, Rarity.MAGIC, "MovementVelocity6"), data, meets))
    assert regal.move.action == "Regal Orb" and not regal.move.restart
    assert plan.step(state_of(greaves(data, Rarity.MAGIC, "StunThreshold1"), data, meets)).move.restart


def test_alchemy_on_each_base_at_item_level_1(data, snapshot):
    """Rare boots of item level 1 with MovementVelocity1, only the Orb of Alchemy and the Chaos Orb offered. At item level 1 the
    pool is one tier of each of eleven ladders: prefixes IncreasedLife1, IncreasedMana1, LocalIncreasedPhysicalDamageReductionRating1,
    MovementVelocity1 (1000 each); suffixes ArmourAppliesToElementalDamage1, ColdResist1, FireResist1, LifeRegeneration1,
    LightningResist1, Strength1 (1000 each), StunThreshold1 (800). An Orb of Alchemy draws four ladders one by one by weight, never a
    fourth prefix or suffix (`orb_of_alchemy.side_split`); p, the chance MovementVelocity1 is among them, is counted below over the orders of
    draws. A Chaos Orb (66.2) never pays against a new base and an Alchemy (3.29 a try), so the plan is an Alchemy on each base:
    S = 2.28833 + (1 - p) x (BASE + S)."""
    at_1 = pool(data, greaves(data, Rarity.RARE, item_level=1)).weights()
    weights = {
        "IncreasedLife1": 1000, "IncreasedMana1": 1000, "LocalIncreasedPhysicalDamageReductionRating1": 1000, "MovementVelocity1": 1000,
        "ArmourAppliesToElementalDamage1": 1000, "ColdResist1": 1000, "FireResist1": 1000, "LifeRegeneration1": 1000,
        "LightningResist1": 1000, "Strength1": 1000, "StunThreshold1": 800,
    }  # fmt: skip
    assert at_1 == weights
    prefixes = {"IncreasedLife1", "IncreasedMana1", "LocalIncreasedPhysicalDamageReductionRating1", "MovementVelocity1"}

    def chance_without(held: tuple[str, ...]) -> Fraction:
        """The chance the draws still to come after `held` never bring MovementVelocity1."""
        if len(held) == 4:
            return Fraction(1)
        full_prefixes = sum(1 for mod in held if mod in prefixes) == 3
        full_suffixes = sum(1 for mod in held if mod not in prefixes) == 3
        open_mods = {
            mod: weight for mod, weight in weights.items()
            if mod not in held and not (full_prefixes and mod in prefixes) and not (full_suffixes and mod not in prefixes)
        }  # fmt: skip
        total = sum(open_mods.values())
        return sum(
            (Fraction(weight, total) * chance_without((*held, mod)) for mod, weight in open_mods.items() if mod != "MovementVelocity1"),
            Fraction(0),
        )

    p = 1 - chance_without(())
    start = value(ALCHEMY, (1, retry(1 - p, 1)))

    plan = plan_target(SPEED_1, only(snapshot, "Orb of Alchemy", "Chaos Orb"), data, base_price=BASE)
    assert plan.mean_cost == pytest.approx(float(mean_cost(start)), rel=1e-9)
    assert plan.steps[0].move.action == "Orb of Alchemy"
    assert plan.steps[1:] and all(step.move.restart for step in plan.steps[1:])
    assert 0 < p < 1


def test_every_rare_orb_on_a_small_rare_target(data, snapshot):
    """Rare boots of item level 1 with MovementVelocity1 and FireResist1, every action of the snapshot offered: the plan exists, is
    labelled, and reaches the target; its mean cost is at most the Alchemy-only plan's (the search sees more actions)."""
    target = Target(BOOTS, 1, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("FireResistance",))))
    plan = plan_target(target, snapshot, data, base_price=BASE)
    alchemy_only = plan_target(target, only(snapshot, "Orb of Alchemy"), data, base_price=BASE)
    assert plan.label == NOT_PROVED
    assert plan.mean_cost <= alchemy_only.mean_cost * (1 + 1e-9)
    assert set(RARE_ORBS) <= {name for name, _ in plan.considered} | {item.name for item in plan.dearer}  # dearer than the plan: not searched (#2047)


def test_two_rare_items_of_one_state_have_the_same_outcomes_by_state(data, snapshot):
    """The state stays exact with the removing orbs (`abstraction/state.py`): two rares that differ only in tiers the goal does not
    tell apart give every offered action the same distribution over states, lumped or not."""
    goal = resolve_target(SPEED_82, data)
    meets = _meets(goal)

    def by_state(item, lump):
        found = {}
        for offer in offers_for(data, BOOTS, snapshot).offered:
            try:
                outcomes = offer.action.outcomes(data, item, lump)
            except ActionRefused:
                found[offer.action] = None
                continue
            grouped = {}
            for outcome in outcomes:
                key = state_of(outcome.item, data, meets)
                grouped[key] = grouped.get(key, 0) + outcome.probability
            found[offer.action] = grouped
        return found

    first = greaves(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife1", "StunThreshold1", "FireResist1")
    second = greaves(data, Rarity.RARE, "MovementVelocity6", "IncreasedLife9", "StunThreshold11", "FireResist8")
    assert state_of(first, data, meets) == state_of(second, data, meets)
    lumped = by_state(first, meets)
    assert lumped == by_state(second, meets) == by_state(first, None)
    on_a_rare = {*RARE_ORBS[3:9], "Orb of Annulment"}  # Exalted and Chaos in three tiers, Annulment
    assert {offer.action.name for offer in offers_for(data, BOOTS, snapshot).offered if lumped[offer.action] is not None} >= on_a_rare


def _meets(goal):
    return lambda mod_id: tuple(index for index, accepted in enumerate(goal.accepted) if mod_id in accepted.tiers)


def test_lumped_alchemy_and_regal_give_the_unlumped_distribution_over_states(data):
    """Item level 16 (a pool small enough to list every set of four mods unlumped): an Orb of Alchemy on a normal item and a Regal
    Orb on a magic one give the same distribution over the states of a movement speed and fire resistance goal, lumped by the
    search's key (`planner.search.Meets`) or not; and the Alchemy's refusal, which lumps by side and groups alone, says it is legal."""
    target = Target(BOOTS, 16, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("FireResistance",))))
    goal = resolve_target(target, data)
    lump = Meets(tuple(frozenset(accepted.tiers) for accepted in goal.accepted))

    def by_state(outcomes):
        found = {}
        for outcome in outcomes:
            key = state_of(outcome.item, data, lump)
            found[key] = found.get(key, 0) + outcome.probability
        return found

    normal, magic = greaves(data, Rarity.NORMAL, item_level=16), greaves(data, Rarity.MAGIC, "MovementVelocity2", item_level=16)
    lumped = Alchemy().outcomes(data, normal, lump)
    unlumped = Alchemy().outcomes(data, normal)
    assert len(lumped) < len(unlumped) and by_state(lumped) == by_state(unlumped)
    assert by_state(Regal().outcomes(data, magic, lump)) == by_state(Regal().outcomes(data, magic))
    assert Alchemy().refusal(data, normal) is None
    assert Alchemy().refusal(data, greaves(data, Rarity.NORMAL)) is None  # the whole pool of item level 82: quick, lumped
