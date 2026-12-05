"""The PoE2 planner (#1874): `plan_target(target, prices, data, base_price=...)` on reference craft 1, its boots narrowed to what the
first actions (#1863) reach, checked against hand computations; the refusals; and the state's exactness.

Data: the committed excerpt `fixtures/planner/` (its `make_excerpt.py`: Tasalian Greaves with every mod its tags let roll, so the
pool here is the full data's pool, and every essence's boots list). Prices: the dated snapshot `fixtures/prices/prices-2026-12-03.json`
(#1838, poe.ninja, Runes of Aldur) with its one normal base (#1876), unchanged unless a test says what it adds, except that the
rare-item orbs of #1891 (Regal, Exalted, Chaos, Alchemy, Annulment: `RARE_ORBS`) are taken out of it here, so these plans stay the
plans over #1863's actions they were hand-worked for; the plans with those orbs are `test_planner_rare.py`'s.

The base: the snapshot's `bases` price a normal Tasalian Greaves of item level 82 at 7.4 Exalted Orbs (`BASE`), the mean of the
cheapest five of 186 instant-buyout listings on the trade site, Runes of Aldur, 2026-12-03 (hand-worked in
`test_prices_trade_bases.py`). The planner never counts the base at 0 (audit 124 on #1874) and pays it again on every retry.

One price the snapshot does not have, an explicit input here with its source:
- Greater Essence of Ruin, absent from the snapshot: `RUIN` is poe2scout's figure of 2026-12-03, 144 Exalted Orbs ("CurrentPrice" 144,
  quantity 1, league Forbidden Rites, poe2scout's current one; file `second-sources/scout-currency-ess.json` of that folder). It is
  another league than the snapshot's (Runes of Aldur) and a thin line (one listing; 56 to 150 over the six days before), a test input
  only, not a price the planner would take. The trade site of Runes of Aldur had no instant-buyout listing of it on 2026-12-03, so
  reference craft 1 on one league's prices is `test_with_the_snapshot_alone_...` (the essence left out).

Hand-worked from the excerpt (Craft of Exile 0.5.5.5 weights on these boots, item level 82; floors from `currency_tier.floors`:
Greater 44, Perfect 70):
- a plain Orb of Transmutation draws from 113550 (prefixes 44000, suffixes 69550): MovementVelocity6 (35%, the top tier) 1000;
  ChaosResist1..6 250 each, of which ChaosResist4, 5, 6 (tier 3 or better of six) meet the target; the suffixes of other groups 68050;
- a Greater Orb of Transmutation draws from 50000 (prefixes 18000, suffixes 32000): MovementVelocity6 1000, ChaosResist3 250,
  ChaosResist4-6 750, the top resistances (FireResist8, ColdResist8, LightningResist8) 3000;
- a Perfect Orb of Transmutation draws from 20100: MovementVelocity6 1000, the top resistances 3000;
- a Greater Orb of Augmentation on a magic item with MovementVelocity6 draws a suffix from 32000 (ChaosResist3..6 250 each,
  the top resistances 3000); on a magic item with one suffix it draws a prefix from 18000, MovementVelocity6 1000 of it;
- a Perfect Orb of Augmentation on MovementVelocity6 draws a suffix from 14100 (the top resistances 3000); on one suffix a prefix
  from 6000, MovementVelocity6 1000 of it;
- Greater Essence of Ruin gives ChaosResist4 (crafted) on boots, refused on an item holding a chaos resistance; Greater Essence of
  the Mind gives IncreasedMana7 (a prefix);
- prices (Exalted Orbs): Orb of Transmutation 0.0056811, Greater Orb of Transmutation 0.500076, Perfect Orb of Transmutation
  11.4417, Greater Orb of Augmentation 0.100015, Perfect Orb of Augmentation 29.8407, Greater Essence of the Mind 0.0952479.

Each hand computation writes the value of each state the plan acts in as a constant plus a multiple of "start again" (a new base
and the start's value S), and solves the start's equation for S; the plan's mean cost is BASE + S.
"""

import dataclasses
import json
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.abstraction import state_of
from crafting_system_poe2.actions import ActionRefused, OrbTier, floor_of, floored
from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side, pool
from crafting_system_poe2.planner import NOT_PROVED, PlanRefused, StatedPrice, offers_for, plan_target
from crafting_system_poe2.prices.price_file import PriceEntry, PriceFile, load_price_file
from crafting_system_poe2.targets import MOVEMENT_SPEED_BOOTS, Requirement, Target, resolve_target

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures" / "planner"
PRICES = HERE / "fixtures" / "prices" / "prices-2026-12-03.json"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
BOOTS = "Metadata/Items/Armours/Boots/FourBootsStr6Endgame"  # Tasalian Greaves
RUIN_NAME = "Greater Essence of Ruin"

BASE = Fraction("7.4")  # the snapshot's normal Tasalian Greaves of item level 82 (see the module docstring)
STATED = StatedPrice(1.0, "a figure the caller states, for the tests of a price file with no base")
RUIN = Fraction(144)  # poe2scout, 2026-12-03, Forbidden Rites, quantity 1 (see the module docstring)
TRANSMUTATION = Fraction("0.0056811")
GREATER_TRANSMUTATION = Fraction("0.500076")
PERFECT_TRANSMUTATION = Fraction("11.4417")
GREATER_AUGMENTATION = Fraction("0.100015")
PERFECT_AUGMENTATION = Fraction("29.8407")
GREATER_MIND = Fraction("0.0952479")

# Reference craft 1 (`targets.MOVEMENT_SPEED_BOOTS`) narrowed for the first proof: movement speed at the top tier and the chaos
# resistance of Greater Essence of Ruin (tier 3 or better), the resistance requirement dropped.
MOVEMENT_SPEED_AND_RUIN = dataclasses.replace(
    MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)), Requirement(("ChaosResistance",), worst_tier=3))
)


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


RARE_ORBS = frozenset(
    {f"{tier}{orb}" for tier in ("", "Greater ", "Perfect ") for orb in ("Regal Orb", "Exalted Orb", "Chaos Orb")}
    | {"Orb of Alchemy", "Orb of Annulment"}
)


@pytest.fixture(scope="module")
def snapshot() -> PriceFile:
    """The snapshot without `RARE_ORBS` (see the module docstring)."""
    prices = load_price_file(PRICES)
    assert RARE_ORBS <= set(prices.prices)
    return dataclasses.replace(prices, prices={name: entry for name, entry in prices.prices.items() if name not in RARE_ORBS})


def with_prices(prices: PriceFile, added: dict[str, float]) -> PriceFile:
    """The snapshot with `added` priced, taken out of `absent`."""
    return dataclasses.replace(
        prices,
        prices={**prices.prices, **{name: PriceEntry(price, "test") for name, price in added.items()}},
        absent={name: good for name, good in prices.absent.items() if name not in added},
    )


@pytest.fixture(scope="module")
def ruin_priced(snapshot) -> PriceFile:
    return with_prices(snapshot, {RUIN_NAME: float(RUIN)})


def boots(data, rarity, *mod_ids):
    return Item.build(data, BOOTS, 82, rarity, [ExplicitMod(mod_id) for mod_id in mod_ids])


def retry(weight, total):
    """A state's value as (constant, multiple of a new start): `weight` of `total` goes back to a new base."""
    return Fraction(0), Fraction(weight, total)


def value(cost, *parts):
    """`cost` plus each (probability, (constant, multiple)) part: a value as (constant, multiple of a new start)."""
    constant, multiple = Fraction(cost), Fraction(0)
    for probability, (part_constant, part_multiple) in parts:
        constant += probability * part_constant
        multiple += probability * part_multiple
    return constant, multiple


def done(cost):
    return Fraction(cost), Fraction(0)


def mean_cost(start):
    """The plan's mean cost from the start's (constant, multiple): S = constant + multiple * (BASE + S), mean BASE + S."""
    constant, multiple = start
    return BASE + (constant + multiple * BASE) / (1 - multiple)


def test_the_hand_numbers_are_the_pools_and_prices_of_the_fixtures(data, snapshot):
    """The literals the hand computations use, read back from the pools and the price file."""
    plain = pool(data, boots(data, Rarity.MAGIC))
    weights = plain.weights()
    assert (plain.total(), plain.total(Side.PREFIX), plain.total(Side.SUFFIX)) == (113550, 44000, 69550)
    assert weights["MovementVelocity6"] == 1000
    assert [weights[f"ChaosResist{n}"] for n in range(1, 7)] == [250] * 6
    assert plain.total(Side.SUFFIX) - 6 * 250 == 68050

    def floored_pool(tier, orb, *mods):
        return floored(data, pool(data, boots(data, Rarity.MAGIC, *mods)), floor_of(orb, tier))

    greater = floored_pool(OrbTier.GREATER, "orb_of_transmutation")
    assert greater.total() == 50000 and greater.weights()["MovementVelocity6"] == 1000
    assert sum(greater.weights()[f"ChaosResist{n}"] for n in (4, 5, 6)) == 750
    assert sum(greater.weights()[f"{kind}Resist8"] for kind in ("Fire", "Cold", "Lightning")) == 3000
    perfect = floored_pool(OrbTier.PERFECT, "orb_of_transmutation")
    assert perfect.total() == 20100 and perfect.weights()["MovementVelocity6"] == 1000
    assert sum(perfect.weights()[f"{kind}Resist8"] for kind in ("Fire", "Cold", "Lightning")) == 3000
    on_speed = floored_pool(OrbTier.GREATER, "orb_of_augmentation", "MovementVelocity6")
    assert on_speed.total() == on_speed.total(Side.SUFFIX) == 32000
    assert [on_speed.weights()[f"ChaosResist{n}"] for n in (3, 4, 5, 6)] == [250] * 4 and "ChaosResist2" not in on_speed.weights()
    perfect_on_speed = floored_pool(OrbTier.PERFECT, "orb_of_augmentation", "MovementVelocity6")
    assert perfect_on_speed.total() == 14100
    assert sum(perfect_on_speed.weights()[f"{kind}Resist8"] for kind in ("Fire", "Cold", "Lightning")) == 3000
    for suffix in ("ChaosResist4", "FireResist8", "StunThreshold1", "ColdResist1", "Strength1"):
        on_suffix = floored_pool(OrbTier.GREATER, "orb_of_augmentation", suffix)
        assert on_suffix.total() == on_suffix.total(Side.PREFIX) == 18000 and on_suffix.weights()["MovementVelocity6"] == 1000
        perfect_on_suffix = floored_pool(OrbTier.PERFECT, "orb_of_augmentation", suffix)
        assert perfect_on_suffix.total() == 6000 and perfect_on_suffix.weights()["MovementVelocity6"] == 1000
    assert data.essence_mods("Metadata/Items/Currency/CurrencyGreaterEssenceChaos", BOOTS) == ("ChaosResist4",)
    assert data.essence_mods("Metadata/Items/Currency/CurrencyGreaterEssenceMana", BOOTS) == ("IncreasedMana7",)
    prices = {name: Fraction(str(entry.exalted)) for name, entry in snapshot.prices.items()}
    assert prices["Orb of Transmutation"] == TRANSMUTATION and prices["Greater Orb of Transmutation"] == GREATER_TRANSMUTATION
    assert prices["Perfect Orb of Transmutation"] == PERFECT_TRANSMUTATION
    assert prices["Greater Orb of Augmentation"] == GREATER_AUGMENTATION and prices["Perfect Orb of Augmentation"] == PERFECT_AUGMENTATION
    assert prices["Greater Essence of the Mind"] == GREATER_MIND
    assert RUIN_NAME in snapshot.absent and "Tasalian Greaves" not in snapshot.prices
    assert Fraction(str(snapshot.bases[("Tasalian Greaves", 82)].exalted)) == BASE


def test_first_proof_movement_speed_and_the_essence_mod(data, ruin_priced):
    """The board's first proof (#1434, #1874), every base paid at the trade site's 7.4 Exalted Orbs. A dearer base than the 1 the
    tests of #1874 assumed makes a retry dearer, so the plan starts with a Greater Orb of Transmutation (50000: prefixes 18000,
    suffixes 32000) on each new base:
    - MovementVelocity6 (1000): a Greater Augmentation: ChaosResist4-6 (750 of 32000) then Greater Essence of the Mind;
      ChaosResist3 (250, the essence would be refused) a new base; any other suffix (31000) then Greater Essence of Ruin.
    - ChaosResist4-6 (750): a Perfect Augmentation for MovementVelocity6 (1000 of 6000) then Greater Essence of the Mind, else a new base.
    - a suffix of another group (31000): a Greater Augmentation for MovementVelocity6 (1000 of 18000) then Greater Essence of Ruin.
    - anything else (another prefix 17000, ChaosResist3 250): a new base."""
    speed = value(GREATER_AUGMENTATION, (Fraction(750, 32000), done(GREATER_MIND)), (Fraction(31000, 32000), done(RUIN)),
                  (1, retry(250, 32000)))  # fmt: skip
    chaos = value(PERFECT_AUGMENTATION, (Fraction(1000, 6000), done(GREATER_MIND)), (1, retry(5000, 6000)))
    other_suffix = value(GREATER_AUGMENTATION, (Fraction(1000, 18000), done(RUIN)), (1, retry(17000, 18000)))
    start = value(GREATER_TRANSMUTATION, (Fraction(1000, 50000), speed), (Fraction(750, 50000), chaos),
                  (Fraction(31000, 50000), other_suffix), (1, retry(17250, 50000)))  # fmt: skip

    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, desecration=False)
    assert plan.mean_cost == pytest.approx(float(mean_cost(start)), rel=1e-9)
    assert plan.label == NOT_PROVED
    assert plan.start_price == float(BASE) and plan.start_fact == (
        "the mean of the cheapest 5 of 186 instant-buyout listings of a normal Tasalian Greaves of item level 82 "
        "(pathofexile.com/trade2, Runes of Aldur, read 2026-12-03T13:30:38Z)"
    )
    assert f"Buy a normal Tasalian Greaves, item level 82: 7.4 Exalted Orbs ({plan.start_fact})." in plan.lines()

    first = plan.steps[0]
    assert first.state == plan.start and first.move.action == "Greater Orb of Transmutation" and not first.move.restart

    def step_of(*mods):
        state = state_of(boots(data, Rarity.MAGIC, *mods), data, lambda mod: tuple(
            index for index, accepted in enumerate(plan.goal.accepted) if mod in accepted.tiers))  # fmt: skip
        return plan.step(state)

    assert dict(first.outcomes)[step_of("MovementVelocity6").state] == Fraction(1000, 50000)
    assert step_of("MovementVelocity6").move.action == "Greater Orb of Augmentation"
    assert step_of("MovementVelocity6", "StunThreshold1").move.action == RUIN_NAME
    assert step_of("MovementVelocity6", "ChaosResist5").move.action == "Greater Essence of the Mind"
    assert step_of("StunThreshold1").move.action == "Greater Orb of Augmentation"
    assert step_of("ChaosResist5").move.action == "Perfect Orb of Augmentation"
    assert step_of("IncreasedLife9").move.restart and step_of("ChaosResist2").move.restart
    restarts = [step for step in plan.steps if step.move.restart]
    assert restarts and all(step.price == float(BASE) for step in restarts)  # each retry pays the base again


def test_with_the_snapshot_alone_the_essence_is_left_out_and_the_orbs_bring_the_chaos_resistance(data, snapshot):
    """Reference craft 1 on one league's prices (Runes of Aldur, 2026-12-03: poe.ninja and the trade site's base): 2812.62 Exalted
    Orbs. Greater Essence of Ruin has no price, so it is not offered and the plan says so. A Greater Transmutation
    on each base; on MovementVelocity6 (1000 of 50000) a Greater Augmentation for ChaosResist4-6 (750 of 32000), on ChaosResist4-6
    (750) a Perfect Augmentation for MovementVelocity6 (1000 of 6000); then Greater Essence of the Mind; anything else a new base."""
    speed = value(GREATER_AUGMENTATION, (Fraction(750, 32000), done(GREATER_MIND)), (1, retry(31250, 32000)))
    chaos = value(PERFECT_AUGMENTATION, (Fraction(1000, 6000), done(GREATER_MIND)), (1, retry(5000, 6000)))
    start = value(GREATER_TRANSMUTATION, (Fraction(1000, 50000), speed), (Fraction(750, 50000), chaos), (1, retry(48250, 50000)))

    plan = plan_target(MOVEMENT_SPEED_AND_RUIN, snapshot, data, desecration=False)
    assert RUIN_NAME in [item.name for item in plan.unpriced] and RUIN_NAME not in [name for name, _ in plan.considered]
    assert plan.mean_cost == pytest.approx(float(mean_cost(start)), rel=1e-9)
    assert {step.move.action for step in plan.steps if not step.move.restart} == {
        "Greater Orb of Transmutation", "Greater Orb of Augmentation", "Perfect Orb of Augmentation", "Greater Essence of the Mind",
    }  # fmt: skip


def test_the_whole_reference_target(data, ruin_priced):
    """`MOVEMENT_SPEED_BOOTS` itself (movement speed, a top resistance, chaos resistance tier 3). At the trade site's base price a
    Perfect Transmutation (11.4 Exalted Orbs, 20100) beats a Greater one: on MovementVelocity6 (1000 of 20100) a Perfect
    Augmentation for a top resistance (3000 of 14100), on a top resistance (3000) one for MovementVelocity6 (1000 of 6000); then
    Greater Essence of Ruin; anything else a new base."""
    speed = value(PERFECT_AUGMENTATION, (Fraction(3000, 14100), done(RUIN)), (1, retry(11100, 14100)))
    resistance = value(PERFECT_AUGMENTATION, (Fraction(1000, 6000), done(RUIN)), (1, retry(5000, 6000)))
    start = value(PERFECT_TRANSMUTATION, (Fraction(1000, 20100), speed), (Fraction(3000, 20100), resistance), (1, retry(16100, 20100)))

    plan = plan_target(MOVEMENT_SPEED_BOOTS, ruin_priced, data, desecration=False)
    assert plan.mean_cost == pytest.approx(float(mean_cost(start)), rel=1e-9)
    assert {step.move.action for step in plan.steps if not step.move.restart} == {
        "Perfect Orb of Transmutation", "Perfect Orb of Augmentation", RUIN_NAME,
    }  # fmt: skip


def _meets(goal):
    return lambda mod_id: tuple(index for index, accepted in enumerate(goal.accepted) if mod_id in accepted.tiers)


def test_the_reference_resistance_is_the_top_tier_and_a_tier_two_starts_again(data, ruin_priced):
    """#1870, point 1: the guide's "great Resistance Suffix" states no tier, so the target asks the top tier at item level 82
    (OR-1, OR-45), not what the guide's Perfect Augmentation (floor 70) may give: on the boots it gives tier 1 (level 82, 41-45%) or
    tier 2 (level 71, 36-40%). The plan takes Greater Essence of Ruin only on a tier 1 resistance; on a tier 2 one it starts again."""
    plan = plan_target(MOVEMENT_SPEED_BOOTS, ruin_priced, data, desecration=False)
    resistance = plan.goal.accepted[1]
    assert dict(resistance.tiers) == {"FireResist8": 1, "ColdResist8": 1, "LightningResist8": 1}
    assert floor_of("orb_of_augmentation", OrbTier.PERFECT) == 70
    for tier, level, low, high in ((8, 82, 41, 45), (7, 71, 36, 40)):
        for element in ("Fire", "Cold", "Lightning"):
            mod = data.mods[f"{element}Resist{tier}"]
            assert (mod.required_level, [(stat.min, stat.max) for stat in mod.stats]) == (level, [(low, high)])

    by_state = {step.state: step for step in plan.steps}
    meets = _meets(plan.goal)
    for element in ("Fire", "Cold", "Lightning"):
        top = by_state[state_of(boots(data, Rarity.MAGIC, "MovementVelocity6", f"{element}Resist8"), data, meets)]
        assert top.move.action == RUIN_NAME and top.expected == pytest.approx(float(RUIN))
        second = by_state[state_of(boots(data, Rarity.MAGIC, "MovementVelocity6", f"{element}Resist7"), data, meets)]
        assert second.move.restart


def test_the_reference_chaos_resistance_is_the_essence_mod_at_any_roll(data, ruin_priced):
    """#1870 point 2, read by the owner on 2026-12-04 (#2091): the guide's "18%" is the example roll of Greater Essence of Ruin's
    mod, not a minimum, so the target asks the mod that essence gives on the boots at the tier it guarantees: ChaosResist4
    (16-19%, tier 3 of six), or a better tier, at any roll. The target's worst tier is checked against the essence's mod on the
    data, not against the 18%, and the essence step ends the plan at its own price whatever it rolls. The goal reads no
    rolled values, so the loop over the rolls pins that no minimum roll is asked: it would fail on a minimum above 16%, the
    lowest roll."""
    (essence_mod,) = data.essence_mods("Metadata/Items/Currency/CurrencyGreaterEssenceChaos", BOOTS)
    assert essence_mod == "ChaosResist4"
    assert [(stat.min, stat.max) for stat in data.mods[essence_mod].stats] == [(16, 19)]
    chaos = MOVEMENT_SPEED_BOOTS.requirements[2]
    assert chaos.groups == ("ChaosResistance",)
    plan = plan_target(MOVEMENT_SPEED_BOOTS, ruin_priced, data, desecration=False)
    assert plan.goal.accepted[2].requirement == chaos
    assert plan.goal.accepted[2].tiers[essence_mod] == chaos.worst_tier  # the essence's tier is the worst the target accepts
    assert dict(plan.goal.accepted[2].tiers) == {"ChaosResist6": 1, "ChaosResist5": 2, "ChaosResist4": 3}
    for roll in (16, 17, 18, 19):
        item = Item.build(data, BOOTS, 82, Rarity.RARE, [
            ExplicitMod("MovementVelocity6"), ExplicitMod("ColdResist8"), ExplicitMod("ChaosResist4", crafted=True, values=(roll,)),
        ])  # fmt: skip
        assert plan.goal.met_by(item, data)
    essence_steps = [step for step in plan.steps if step.move.action == RUIN_NAME]
    assert len(essence_steps) == 3
    for step in essence_steps:
        assert step.expected == pytest.approx(float(RUIN)) and [probability for _, probability in step.outcomes] == [1]


def test_the_whole_reference_target_without_a_price_for_its_essence_is_refused(data, snapshot):
    """Three mods on a magic-made rare: the orbs give two, so the third must be an essence's; the only one giving chaos resistance
    of tier 3 has no price in the snapshot."""
    with pytest.raises(PlanRefused, match="the most requirements one item met at once was 2 of 3") as refused:
        plan_target(MOVEMENT_SPEED_BOOTS, snapshot, data, desecration=False)
    assert "left out for want of a price: " in str(refused.value) and RUIN_NAME in str(refused.value)


def test_a_base_with_no_price_and_none_stated_is_refused_not_counted_at_zero(data, ruin_priced):
    """No base of the target's item level in the file (a base of item level 82 does not price one of 83) and none stated."""
    for prices, item_level in ((dataclasses.replace(ruin_priced, bases={}), 82), (ruin_priced, 83)):
        target = dataclasses.replace(MOVEMENT_SPEED_AND_RUIN, item_level=item_level)
        with pytest.raises(PlanRefused, match=(
            r"Tasalian Greaves is not in the price file .* no price was stated .* never counts the base at 0.*"
            rf"A normal base of item level {item_level} is priced only from the trade site: .* --trade-bases FILE.*#1892"
        )):  # fmt: skip
            plan_target(target, prices, data, desecration=False)


def test_the_price_files_base_wins_and_a_stated_price_stands_in_only_without_one(data, ruin_priced):
    from_file = plan_target(MOVEMENT_SPEED_AND_RUIN, ruin_priced, data, base_price=STATED, desecration=False)
    assert from_file.start_price == float(BASE) and "pathofexile.com/trade2" in from_file.start_fact
    assert from_file.mean_cost == pytest.approx(from_file.start_price + from_file.steps[0].expected)
    stated = plan_target(MOVEMENT_SPEED_AND_RUIN, dataclasses.replace(ruin_priced, bases={}), data, base_price=STATED, desecration=False)
    assert stated.start_price == STATED.exalted and STATED.source in stated.start_fact and "stated by the caller" in stated.start_fact
    assert stated.mean_cost < from_file.mean_cost  # the base is bought again on every retry: a cheaper base, a cheaper plan


def test_a_stated_base_price_names_its_source_and_is_above_zero():
    with pytest.raises(ValueError, match="above zero"):
        StatedPrice(0.0, "free")
    with pytest.raises(ValueError, match="names its source"):
        StatedPrice(1.0, " ")


def test_an_unreachable_target_is_refused_with_the_reason(data, ruin_priced):
    """Three prefixes on a rare: a magic item holds one prefix and an essence adds one more, so no offered action reaches it."""
    three_prefixes = Target(
        BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("IncreasedLife",)), Requirement(("IncreasedMana",)))
    )
    resolve_target(three_prefixes, data)  # the base can hold it: a rare holds three prefixes
    with pytest.raises(PlanRefused, match="no sequence of the offered actions reaches the target") as refused:
        plan_target(three_prefixes, ruin_priced, data, desecration=False)
    reason = str(refused.value)
    assert "from a normal Tasalian Greaves of item level 82" in reason
    assert "the most requirements one item met at once was 1 of 3" in reason
    assert "absent_methods.no_reroll_orbs" in reason and "Offered: Orb of Transmutation" in reason


def test_a_target_the_base_cannot_hold_is_refused_with_the_reason(data, snapshot):
    four_suffixes = Target(
        BOOTS, 82, Rarity.RARE,
        tuple(Requirement((group,)) for group in ("FireResistance", "ColdResistance", "LightningResistance", "ChaosResistance")),
    )  # fmt: skip
    with pytest.raises(PlanRefused, match="the target cannot be held: 4 suffixes asked"):
        plan_target(four_suffixes, snapshot, data, desecration=False)


def test_with_no_priced_action_the_target_is_refused_naming_what_was_left_out(data, snapshot):
    empty = dataclasses.replace(snapshot, prices={}, absent={})
    with pytest.raises(PlanRefused, match="Offered: none; left out for want of a price: Orb of Transmutation"):
        plan_target(MOVEMENT_SPEED_AND_RUIN, empty, data, desecration=False)


def test_offers_are_the_priced_actions_and_the_essences_of_the_base(data, snapshot):
    offers = offers_for(data, BOOTS, snapshot, desecration=False)
    names = [offer.action.name for offer in offers.offered]
    assert names[:6] == [
        "Orb of Transmutation", "Greater Orb of Transmutation", "Perfect Orb of Transmutation",
        "Orb of Augmentation", "Greater Orb of Augmentation", "Perfect Orb of Augmentation",
    ]  # fmt: skip
    unpriced = {item.name: item.reason for item in offers.unpriced}
    assert "not listed by poe.ninja" in unpriced[RUIN_NAME]
    assert "Greater Essence of Flames" not in unpriced and all("Flames" not in name for name in names)  # no mod on boots


def test_two_items_of_one_state_have_the_same_outcomes_by_state(data, ruin_priced):
    """The state's exactness (`abstraction/state.py`): items that differ only in a ladder's tier the goal does not ask (life 1 and
    life 9), or in tiers that meet the same requirement (chaos resistance 5 and 6), give every offered action the same distribution
    over states."""
    goal = resolve_target(MOVEMENT_SPEED_AND_RUIN, data)

    def meets(mod_id):
        return tuple(index for index, accepted in enumerate(goal.accepted) if mod_id in accepted.tiers)

    def by_state(item):
        found = {}
        for offer in offers_for(data, BOOTS, ruin_priced, desecration=False).offered:
            try:
                outcomes = offer.action.outcomes(data, item)
            except ActionRefused:
                found[offer.action] = None
                continue
            grouped = {}
            for outcome in outcomes:
                key = state_of(outcome.item, data, meets)
                grouped[key] = grouped.get(key, 0) + outcome.probability
            found[offer.action] = grouped
        return found

    pairs = [
        (boots(data, Rarity.MAGIC, "IncreasedLife1"), boots(data, Rarity.MAGIC, "IncreasedLife9")),
        (boots(data, Rarity.MAGIC, "StunThreshold10"), boots(data, Rarity.MAGIC, "StunThreshold11")),
        (boots(data, Rarity.MAGIC, "MovementVelocity6", "ChaosResist5"), boots(data, Rarity.MAGIC, "MovementVelocity6", "ChaosResist6")),
    ]
    for first, second in pairs:
        assert state_of(first, data, meets) == state_of(second, data, meets)
        assert by_state(first) == by_state(second)
    assert state_of(boots(data, Rarity.MAGIC, "MovementVelocity5"), data, meets) != state_of(
        boots(data, Rarity.MAGIC, "MovementVelocity6"), data, meets
    )  # tier 2 does not meet the top-tier requirement


def test_a_target_whose_rarity_no_action_reaches_says_so(data, snapshot):
    """Only movement speed on a rare, with no essence priced: every requirement is met on a magic item, but nothing makes it rare."""
    no_essences = dataclasses.replace(snapshot, prices={name: entry for name, entry in snapshot.prices.items() if "Essence" not in name})
    speed_only = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))
    with pytest.raises(PlanRefused, match="was 1 of 1; no reached item is rare"):
        plan_target(speed_only, no_essences, data, desecration=False)
