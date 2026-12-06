"""R05 at 137 crafts answered approximately, and at 32 crafts exactly (ticket #127, ADR-0023). Needs the cached dump; skips without it, as CI does.

The ring is the one of ADR-0023 (Iron Ring, item level 86, a fractured All Attributes, goal Life and the forced Strength of
the Deafening Essence of Rage) with Remove Crafted Mods and either the 32 crafts that touch the goal's families or all the
ring crafts but the four that add a lock or an Attack/Caster metamod (137 of the 141; since ticket #69 such a craft makes the
state model metamods, which the coarse level does not pool). Prices are the committed fixture `routes-allflame-2026-07-31.json`; the start ring costs what the R05 entry says there (read from the file, given as the run's own start price: this Iron Ring is not the R05 item, so no entry carries its key). The
rates are injected (4e-5 s per kernel outcome, 7e-6 s per solved edge, the values of ADR-0023), so the decision does not
depend on the machine; no time is asserted (ADR-0014).
"""

from pathlib import Path

import pytest
from abstraction_support import real_game_data
from limits_support import notes, of_kind

from crafting_system.actions import BLOCKING, ApplyEssence, RemoveCraftedMods
from crafting_system.actions.bench import bench_crafts
from crafting_system.cli import make_plan
from crafting_system.planner._decide import Rates
from crafting_system.planner._offers import offer_of
from crafting_system.prices import load_price_file
from crafting_system.targets import parse_target

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
BASE = "Metadata/Items/Rings/Ring1"
RATES = Rates(4e-5, 7e-6)
START_PRICE = load_price_file(PRICES).prices["Amethyst Ring, item level 75, fractured +(13-16) to all Attributes"].chaos  # the committed price of R05's start ring
TOUCHING = {
    "IncreasedLife", "FireResistance", "ColdResistance", "LightningResistance", "ChaosResistance",
    "AllAttributes", "Strength", "Dexterity", "Intelligence",
}  # fmt: skip


@pytest.fixture(scope="module")
def ring():
    data = real_game_data()
    low = [min(stat.min, stat.max) for stat in data.mods["AllAttributes4"].stats]
    target = parse_target(
        f"""base: Iron Ring
item_level: 86
requirements:
  - family: IncreasedLife
  - family: Strength
    mod: StrengthEssence7_
start_item:
  rarity: rare
  mods:
    - mod: AllAttributes4
      values: {low}
      fractured: true
start: bought
""",
        data,
        source="r05.yaml",
    )
    item_class = data.base_items[BASE].item_class
    names = {metamod.value for metamod in BLOCKING}
    crafts = [
        craft
        for craft in bench_crafts(data)
        if item_class in craft.option(data).item_classes
        and not any(names & set(data.mods[mod_id].families) for mod_id in craft.adds(data).named)
    ]
    return data, target, crafts


def offers(data, target, crafts):
    start = target.start_item
    return [
        offer_of(ApplyEssence("Deafening Essence of Rage"), "Deafening Essence of Rage", data, start),
        offer_of(RemoveCraftedMods(), "Remove Crafted Mods", data, start),
        *(offer_of(craft, f"{craft.label(data)} [{craft.mod_id}]", data, start) for craft in crafts),
    ]


@pytest.fixture(scope="module")
def exact_32(ring):
    data, target, crafts = ring
    touching = [craft for craft in crafts if set(data.mods[craft.mod_id].families) & TOUCHING]
    plan = make_plan(data, target, load_price_file(PRICES), offers=offers(data, target, touching), budget=60.0, rates=RATES, start_price=START_PRICE, solver="object")
    return touching, plan


# The retired approximate ladder (direction of 2026-11-13; deleted by #928) answers no start whose draw is a bought listing's: since #656 this
# ring, a bought Rare whose every mod is fractured, is a listing whose other mods are drawn first (OR-43), and the ladder refuses that draw.
RETIRED_LADDER = pytest.mark.skip(reason="#928: the retired approximate ladder refuses the draw of a bought fractured listing (#656, OR-43)")


@pytest.fixture(scope="module")
def approximate_141(ring):
    data, target, crafts = ring
    return crafts, make_plan(data, target, load_price_file(PRICES), offers=offers(data, target, crafts), budget=60.0, rates=RATES, start_price=START_PRICE, solver="object")


def test_32_crafts_stay_exact(exact_32):
    touching, plan = exact_32

    assert len(touching) == 32
    assert plan.approximation is None and plan.risk is not None and notes(plan.limits) == []
    assert plan.risk.success_probability.value == pytest.approx(1.0)
    assert of_kind(plan.limits, "unpriced") == []


@RETIRED_LADDER
def test_141_crafts_are_answered_approximately_within_one_percent_around_the_exact_optimum_of_the_32_craft_model(ring, exact_32, approximate_141):
    crafts, plan = approximate_141
    _, exact = exact_32

    found = plan.approximation

    assert len(crafts) == 137 and of_kind(plan.limits, "unpriced") == []
    assert found is not None and plan.risk is None
    assert found.lower <= exact.mean_remaining <= found.upper  # the 105 other crafts never enter the best policy
    assert found.gap <= 0.01 and found.within_tolerance
    assert found.blocks < 13_172


@RETIRED_LADDER
def test_the_pilot_counts_the_exact_graphs_of_the_adr(ring, exact_32, approximate_141):
    data, target, crafts = ring
    _, plan = exact_32
    actions = [offer.action for offer in offers(data, target, crafts)]
    touching, _ = exact_32

    small = plan.abstraction.estimate([plan.start], [offer.action for offer in offers(data, target, touching)])
    large = approximate_141[1].abstraction.estimate([approximate_141[1].abstraction.compress(target.start_item)], actions)

    # 13,172 in the ADR, before ticket #68 lifted the multimod's dead end; 14,350 with the four metamod crafts, which ticket #69 leaves out
    # (76, 13,392) until ticket #457: the one judgement reads R05's Life and resistance lines as the top tier of the ring, so more statuses tell states apart
    assert (small.states, large.states) == (108, 17_064)
    assert small.complete and large.complete
    assert large.transitions > 20_000_000
