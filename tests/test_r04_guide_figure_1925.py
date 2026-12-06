"""R04's completed guide route crafts the metamod only on a quiver that step 8 can finish (#1925, OR-16, OR-46, OR-58, OR-59).

The guide's step 8 is "Use two Exalted Orbs to guarantee Maximum Life and Increased Damage with Bow Skills as your remaining prefix
modifiers": "Cannot roll Attack Modifiers" (step 7, 176.6 c) is crafted for a quiver whose two prefixes besides the fractured Pierce will be
the target's Life and Bow damage. Until #1925 the completed route's rule (b) crafted it with one prefix free whatever the other prefix held;
with a junk prefix there (or a Life or Bow damage below the top tier) one Exalted Orb fills the prefixes, rule (a) takes the craft off and
step 5's essence rerolls: 34.93 crafts a run wasted, and the guide figure was 96,329.85 c. A player crafts it with two prefixes free, or one
free and the other already the target's top-tier Life or Bow damage. The guide's own words are kept; only that completion changed.

Since #1928 the completed route's step 8 also gives its second Exalted Orb only where the first one landed the target's top-tier Life or Bow
damage: after a first one below the top tier the quiver can no longer become the target by adding mods, and rule (a) takes the craft off for
step 5's reroll at once. 22.88 Exalted Orbs a run went, and nothing else: the guide figure went from 90,102.08 c to 90,070.97 c.

Since #2262 the quiver's price read on 2026-11-10 (3.20 c) enters on the week-one scale, by the Divine Orb (176.6 c on 2026-07-31,
516.2 c on 2026-11-10): 1.0948 c. The route buys 4 quivers a finished one (the first and 3 restarts), so the guide figure went from
90,070.97 c to 90,062.55 c (4 x 2.1052 c = 8.42 c less) and nothing else moved.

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
from crafting_system.cli._route_completion import walked_waste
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
# The file after #1925 and before #1928, priced the same way (`.claude/scratch/t1928/price-r04.log`, 2026-12-04): 90,102.08 c with 55.739
# Exalted Orbs; every other count is the one below.
BEFORE_1928 = {"total": 90_102.0845, "Exalted Orb": 55.7387}
# The quiver: 3.20 c read on 2026-11-10, on the week-one scale since #2262 (the two figures above were priced at 3.20 c a quiver).
QUIVER = 3.20 * 176.6 / 516.2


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


def test_the_completed_guide_costs_90062_55_chaos(priced):
    plan, result, uses = priced
    assert not result.gaps
    assert plan.start_price.chaos == pytest.approx(QUIVER)
    assert uses["restart"] == pytest.approx(3.0, abs=1e-9)  # 4 quivers bought a finished one
    assert result.risk.mean.value + plan.start_price.chaos == pytest.approx(90_070.97 - 4 * (3.20 - QUIVER), abs=0.01)
    assert result.risk.mean.value + plan.start_price.chaos == pytest.approx(90_062.55, abs=0.01)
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
    assert BEFORE["Exalted Orb"] - BEFORE_1928["Exalted Orb"] == pytest.approx(gone, abs=2e-3)
    saved = gone * (price[METAMOD] + price["Exalted Orb"] + price["Remove Crafted Mods"])
    assert BEFORE["total"] - BEFORE_1928["total"] == pytest.approx(saved, abs=0.5)


def test_only_the_second_exalted_orbs_on_a_ruined_quiver_went(priced):
    # #1928: the metamods, removals, essences, Annulments and Fracturing Orbs are those of before (the test above); only the Exalted Orbs
    # spent after a first one below the top tier went, at 1.36 c each: 22.877 x 1.36 = 31.11 c.
    plan, result, uses = priced
    price = {offer.label: offer.cost for offer in plan.offers}
    gone = BEFORE_1928["Exalted Orb"] - uses["Exalted Orb"]
    assert gone == pytest.approx(22.877, abs=2e-3)
    quivers = 1 + uses["restart"]  # BEFORE_1928 paid 3.20 c for each (#2262)
    before = BEFORE_1928["total"] - quivers * (3.20 - plan.start_price.chaos)
    assert before - (result.risk.mean.value + plan.start_price.chaos) == pytest.approx(gone * price["Exalted Orb"], abs=0.01)
    # every metamod gets its first Exalted Orb, and the second only after a first that landed the target's top tier
    assert uses[METAMOD] <= uses["Exalted Orb"] <= 2 * uses[METAMOD]


def test_no_state_the_completed_route_reaches_spends_an_exalted_orb_on_a_quiver_adding_cannot_finish(priced):
    """The completion's rule (#1928) on every state the route itself reaches (its own walk; about 20 s). The file before #1928 had two such states,
    the quiver after a first Exalted Orb that landed Life or Bow damage below the top tier."""
    plan, _, _ = priced
    data = real_game_data()
    assert walked_waste(plan, load_route(ROOT / BENCH.completed, plan, data), data) == ()
