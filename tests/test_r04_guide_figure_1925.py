"""R04's completed guide route crafts the metamod only on a quiver that step 8 can finish (#1925, OR-16, OR-46, OR-58, OR-59).

The guide's step 8 is "Use two Exalted Orbs to guarantee Maximum Life and Increased Damage with Bow Skills as your remaining prefix
modifiers": "Cannot roll Attack Modifiers" (step 7, 176.6 c) is crafted for a quiver whose two prefixes besides the fractured Pierce will be
the target's Life and Bow damage. Until #1925 the completed route's rule (b) crafted it with one prefix free whatever the other prefix held;
with a junk prefix there (or a Life or Bow damage below the top tier) one Exalted Orb fills the prefixes, rule (a) takes the craft off and
step 5's essence rerolls: 34.93 crafts a run wasted, and the guide figure was 96,329.85 c. A player crafts it with two prefixes free, or one
free and the other already the target's top-tier Life or Bow damage. The guide's own words are kept; only that completion changed.

Priced as the benchmark prices a guide: the guide's own plan (`guide_plan`) at the week-one price file (OR-44), the completed route evaluated
exactly on it. Nothing is solved: about 40 s. Skips without the cached dump.
"""

from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.cli import load_route
from crafting_system.cli._benchmark import BENCHMARKS, _route_labels
from crafting_system.cli._price_marks import expected_uses
from crafting_system.cli._route import evaluate_route
from crafting_system.cli._route_flow import chain_of_policy
from crafting_system.planner import guide_plan
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"  # the week-one file (OR-44)
BENCH = next(bench for bench in BENCHMARKS if bench.id == "R04")
METAMOD = "Bench craft Cannot roll Attack Modifiers"

# The file before #1925, priced the same way (`.claude/scratch/hints/guide-column.md`, 2026-12-03): 96,329.85 c with 64.269 metamods,
# 90.666 Exalted Orbs and 64.269 removals; the Rage, Annulment, Fracturing and Insanity counts are the ones below.
BEFORE = {"total": 96_329.85, METAMOD: 64.269, "Exalted Orb": 90.666, "Remove Crafted Mods": 64.269}


@pytest.fixture(scope="module")
def priced():
    data = real_game_data()
    target = load_target(ROOT / BENCH.target, data)
    plan = guide_plan(data, target, load_price_file(PRICES), _route_labels(ROOT, BENCH))
    route = load_route(ROOT / BENCH.completed, plan, data)
    result = evaluate_route(plan, route, data, divergences=False)
    chain = result.chain if result.chain is not None else chain_of_policy(plan.start, result.policy, plan.is_goal)
    uses = expected_uses(chain, [offer.label for offer in plan.offers])
    return plan, result, uses


def test_the_completed_guide_costs_90102_08_chaos(priced):
    plan, result, uses = priced
    assert not result.gaps
    assert plan.start_price.chaos == pytest.approx(3.20)
    assert result.risk.mean.value + plan.start_price.chaos == pytest.approx(90_102.08, abs=0.01)
    assert uses[METAMOD] == pytest.approx(29.342, abs=1e-3)


def test_only_the_wasted_metamods_and_what_follows_them_went(priced):
    # By hand from the issue: the essences, Annulments and Fracturing Orbs do not change; each wasted metamod took one Exalted Orb (the one that
    # filled the prefixes) and one removal with it, so 34.927 of each go, and nothing else: 34.927 x (176.6 + 1.36 + 0.3463) = 6,227.77 c.
    plan, result, uses = priced
    price = {offer.label: offer.cost for offer in plan.offers}
    assert uses["Deafening Essence of Rage"] == pytest.approx(25_342.847, abs=1e-3)
    assert uses["Orb of Annulment"] == pytest.approx(144.832, abs=1e-3)
    assert uses["Fracturing Orb"] == pytest.approx(4.0, abs=1e-9)
    assert uses["Remove Crafted Mods"] == pytest.approx(uses[METAMOD], rel=1e-9)  # every craft comes off, at step 9 or by rule (a)
    gone = BEFORE[METAMOD] - uses[METAMOD]
    assert gone == pytest.approx(34.927, abs=2e-3)
    assert BEFORE["Exalted Orb"] - uses["Exalted Orb"] == pytest.approx(gone, abs=2e-3)
    saved = gone * (price[METAMOD] + price["Exalted Orb"] + price["Remove Crafted Mods"])
    assert BEFORE["total"] - (result.risk.mean.value + plan.start_price.chaos) == pytest.approx(saved, abs=0.5)
