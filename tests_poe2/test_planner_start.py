"""The PoE2 planner from a bought start (#2016): `plan_target(..., start=BoughtStart(...))` begins at an item the player buys with
mods on it, at the price the caller states, and every "start again" buys another such item at that price.

Data: the planner's excerpt (`fixtures/planner/`, Tasalian Greaves `BOOTS` with their whole pool), as `test_planner_entry.py`.
Prices: the dated snapshot (#1838, poe.ninja, Runes of Aldur) without its `bases`, narrowed with `only(...)` as in
`test_planner_rare.py`: Regal Orb 2.483, Exalted Orb 1.0 Exalted Orbs. The bought items' prices are figures the tests state
(`StatedPrice`), as a caller states what it read on a trade listing.

Hand-worked from the excerpt (Craft of Exile 0.5.5.5 weights on these boots, item level 82):
- a Regal Orb on a magic item with MovementVelocity6 makes it rare and adds one mod: the item keeps MovementVelocity6 (the top tier
  at 82), so every outcome meets "rare boots with movement speed at the top tier";
- the suffixes of a rare at item level 82 weigh 69550 in all: ArmourAppliesToElementalDamage 5000, ChaosResist 1500, ColdResist
  8000, FireResist 8000 (FireResist8, the top tier, 1000), ItemFoundRarityIncrease 3000, LifeRegeneration 8000, LightningResist
  8000, ReducedChillDuration 2500, ReducedFreezeDuration 2500, ReducedLocalAttributeRequirements 3750, ReducedShockDuration 2500,
  Strength 8000, StunThreshold 8800. On an item holding ColdResist8 and LightningResist8 the open suffixes weigh
  69550 - 8000 - 8000 = 53550, FireResist8 1000 of them.
"""

import dataclasses
from fractions import Fraction
from types import MappingProxyType

import pytest
from test_planner_entry import BOOTS, PRICES, data  # noqa: F401 (data: the fixture)

from crafting_system_poe2.items import ExplicitMod, LimitRaise, Rarity
from crafting_system_poe2.planner import NOT_PROVED, BoughtStart, PlanRefused, StatedPrice, plan_target
from crafting_system_poe2.prices.price_file import PriceFile, load_price_file
from crafting_system_poe2.targets import Requirement, Target

REGAL = Fraction("2.483")
EXALTED = Fraction(1)
SPEED = Requirement(("MovementVelocity",))  # MovementVelocity6, the top tier at 82
RARE_SPEED = Target(BOOTS, 82, Rarity.RARE, (SPEED,))
OTHER = "Metadata/Items/Armours/Boots/TestOtherBoots"  # a second base, added by the test that needs it
MAGIC_SPEED = Target(BOOTS, 82, Rarity.MAGIC, (SPEED,))
SPEED_AND_FIRE = Target(BOOTS, 82, Rarity.RARE, (SPEED, Requirement(("FireResistance",))))  # FireResist8, the top tier at 82

MAGIC_PRICE = StatedPrice(3.0, "a trade listing the test states: magic Tasalian Greaves, item level 82, MovementVelocity6")
MAGIC_START = BoughtStart(BOOTS, 82, Rarity.MAGIC, ("MovementVelocity6",), MAGIC_PRICE)


@pytest.fixture(scope="module")
def snapshot() -> PriceFile:
    return dataclasses.replace(load_price_file(PRICES), bases={})


def only(prices: PriceFile, *names: str) -> PriceFile:
    assert set(names) <= set(prices.prices)
    return dataclasses.replace(prices, prices={name: prices.prices[name] for name in names})


def test_a_regal_on_a_bought_magic_item(data, snapshot):
    """A magic item with MovementVelocity6 bought at a stated 3 Exalted Orbs; one Regal Orb makes it rare and meets the target:
    mean cost 3 + 2.483 = 5.483."""
    plan = plan_target(RARE_SPEED, only(snapshot, "Regal Orb"), data, start=MAGIC_START, desecration=False)
    assert plan.mean_cost == pytest.approx(float(3 + REGAL), rel=1e-9, abs=1e-9)
    assert plan.label == NOT_PROVED
    assert plan.bought == MAGIC_START and plan.start_price == 3.0
    assert [step.move.action for step in plan.steps] == ["Regal Orb"]
    assert plan.start_fact == f"stated by the caller: {MAGIC_PRICE.source}"
    lines = plan.lines()
    assert lines[1] == (
        f"Buy a magic Tasalian Greaves of item level 82 with MovementVelocity6: 3 Exalted Orbs (stated by the caller: {MAGIC_PRICE.source})."
    )
    assert lines[0].startswith(NOT_PROVED)


def test_a_bought_item_that_meets_the_target_is_a_plan_of_no_step(data, snapshot):
    """The same start, the target a magic item with movement speed: it is met as bought, mean cost its price, 3."""
    plan = plan_target(MAGIC_SPEED, only(snapshot, "Regal Orb"), data, start=MAGIC_START, desecration=False)
    assert plan.steps == ()
    assert plan.mean_cost == 3.0
    assert plan.label == NOT_PROVED
    assert "It meets the target as bought: no step." in plan.lines()


@pytest.mark.parametrize(
    ("start", "words"),
    [
        (dataclasses.replace(MAGIC_START, base=OTHER), f"its base is Other Greaves ({OTHER}), the target's is Tasalian Greaves ({BOOTS})"),
        (dataclasses.replace(MAGIC_START, item_level=81), "its item level is 81, the target's is 82"),
        (dataclasses.replace(MAGIC_START, raised=LimitRaise(prefix=1)), "its limit raise is LimitRaise(prefix=1"),
        (dataclasses.replace(MAGIC_START, corrupted=True), "it is corrupted"),
        (dataclasses.replace(MAGIC_START, mirrored=True), "it is mirrored"),
        (dataclasses.replace(MAGIC_START, rarity=Rarity.RARE, sanctified=True), "it is sanctified"),
    ],
)
def test_a_start_that_differs_from_the_target_is_refused(data, snapshot, start, words):
    """The excerpt holds one base, so a second one (`OTHER`, a copy of Tasalian Greaves under another id and name) is added here."""
    other = dataclasses.replace(data.base_items[BOOTS], id=OTHER, name="Other Greaves")
    with_other = dataclasses.replace(data, base_items=MappingProxyType({**data.base_items, OTHER: other}))
    with pytest.raises(PlanRefused, match="the bought start differs from the target") as refused:
        plan_target(RARE_SPEED, only(snapshot, "Regal Orb"), with_other, start=start, desecration=False)
    assert words in str(refused.value)


def test_an_invalid_start_is_refused_with_the_item_models_reason(data, snapshot):
    """A rare with two mods of one group (MovementVelocity5 and MovementVelocity6): `Item.validate`'s reason."""
    start = dataclasses.replace(MAGIC_START, rarity=Rarity.RARE, mods=("MovementVelocity5", "MovementVelocity6"))
    with pytest.raises(PlanRefused, match="not an item the game holds: mods MovementVelocity5 and MovementVelocity6 share the mod group"):
        plan_target(RARE_SPEED, only(snapshot, "Regal Orb"), data, start=start, desecration=False)


def test_a_start_no_action_takes_to_the_target_is_refused_naming_it(data, snapshot):
    """A rare start cannot become magic: today's "not reached" reason, naming the bought start."""
    start = BoughtStart(BOOTS, 82, Rarity.RARE, ("MovementVelocity6",), MAGIC_PRICE)
    with pytest.raises(PlanRefused, match="no sequence of the offered actions reaches the target from the bought start, a rare "
                       "Tasalian Greaves of item level 82 with MovementVelocity6") as refused:
        plan_target(MAGIC_SPEED, only(snapshot, "Regal Orb"), data, start=start, desecration=False)
    assert "restarts on another such bought item" in str(refused.value)


@pytest.mark.parametrize("price", [Fraction(20), Fraction(7, 2)])
def test_every_retry_buys_the_bought_rare_again(data, snapshot, price):
    """A rare with MovementVelocity6, IncreasedLife9 and IncreasedMana9 (its prefixes full) and two suffixes, ColdResist8 and
    LightningResist8, bought at a stated P; target: movement speed and fire resistance at the top tier (FireResist8); only the
    Exalted Orb (1) offered. An Exalted Orb can add only a suffix: FireResist8 with 1000 of 53550 (module docstring) meets the
    target; any other suffix fills the item, and from a full item the only move is to buy another such item at P:

        S = 1 + 52550/53550 x (P + S),  so  S = 53550/1000 x (1 + 52550/53550 x P),  mean = P + S = 53.55 x (1 + P).

    At P = 20: 1124.55; at P = 3.5: 240.975. The restart goes to the bought item, not to a normal base (which would need many more
    actions and a price the snapshot without `bases` does not have)."""
    stated = StatedPrice(float(price), "a trade listing the test states: rare Tasalian Greaves with five mods")
    start = BoughtStart(
        BOOTS, 82, Rarity.RARE, ("MovementVelocity6", "IncreasedLife9", "IncreasedMana9", "ColdResist8", "LightningResist8"), stated
    )
    hit, total = Fraction(1000), Fraction(53550)
    s = (EXALTED + (total - hit) / total * price) / (hit / total)
    plan = plan_target(SPEED_AND_FIRE, only(snapshot, "Exalted Orb"), data, start=start, desecration=False)
    assert plan.mean_cost == pytest.approx(float(price + s), rel=1e-9)
    assert float(price + s) == pytest.approx(53.55 * (1 + float(price)), rel=1e-12)
    assert plan.steps[0].move.action == "Exalted Orb" and plan.steps[0].state == plan.start
    assert len(plan.steps[0].outcomes) > 1
    restarts = [step for step in plan.steps if step.move.restart]
    assert restarts and len(restarts) == len(plan.steps) - 1  # every state the Exalted Orb leads to but the goal starts again
    assert all(step.price == float(price) and step.outcomes == ((plan.start, 1),) for step in restarts)
    assert all(len(step.item.mods) == 6 for step in restarts)
    assert any(line.startswith("buy another such item and start again") for line in plan.lines())


def test_the_start_in_words_names_its_marks():
    start = BoughtStart(BOOTS, 82, Rarity.RARE, (ExplicitMod("MovementVelocity6", fractured=True),), MAGIC_PRICE, unrevealed=("suffix",))
    assert start.words("Tasalian Greaves") == (
        "a rare Tasalian Greaves of item level 82 with MovementVelocity6 (fractured), an unrevealed desecrated suffix"
    )
