"""R13's guide route alters and augments, as "Alt spam for T1 Life and a resist" is played (#1803, OR-16, OR-58, OR-59).

Until #1803 the route file had one rule for a magic belt, the Orb of Alteration, so a belt that rolled tier-1 life alone (or a tier-1
resistance alone) was altered away, and the guide figure was 21,864.20 c. A player augments such a belt, and the research note lists R13's
methods as "alteration, augmentation/regal" (docs/research/2026-10-30-5-reference-routes.md, the summary table). The guide's cost is checked
here against a count by hand from the belt's mod weights, on the guide's own plan (`guide_plan`) at the week-one price file (OR-44), as
the benchmark prices a guide. Nothing is solved: the route is priced in a few seconds. Skips without the cached dump.
"""

from pathlib import Path

import pytest
from abstraction_support import real_game_data

from crafting_system.cli import load_route
from crafting_system.cli._price_marks import expected_uses
from crafting_system.cli._route import evaluate_route, route_actions
from crafting_system.cli._route_flow import chain_of_policy
from crafting_system.planner import guide_plan
from crafting_system.prices import load_price_file
from crafting_system.targets import load_target

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "examples" / "targets" / "r13-life-resist-belt.yaml"
ROUTE = ROOT / "examples" / "routes" / "r13-life-resist-belt.yaml"
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"  # the week-one file (OR-44)

# By hand, from the mods a Leather Belt of item level 86 rolls (every tier weighs 1000): the prefixes weigh P = 51,550 (IncreasedLife 10,000
# of it, tier 1 alone 1,000), the suffixes S = 67,000 (each of the three resistances 8,000, its tier 1 alone 1,000); all, T = 118,550.
P, S, T = 51_550, 67_000, 118_550
LIFE_T1, RESIST_T1 = 1_000, 3_000  # tier-1 life; tier 1 of any of the three resistances
# An Alteration leaves one mod or two, with equal chance; the first is drawn from all mods, the second from the other side.
# Two mods, tier-1 life and a tier-1 resistance: 1/2 x (LIFE/T x RESIST/S + RESIST/T x LIFE/P).
BOTH = 0.5 * (LIFE_T1 / T * RESIST_T1 / S + RESIST_T1 / T * LIFE_T1 / P)
# One mod, tier-1 life alone (1/2 x LIFE/T), then the Augmentation adds a suffix: a tier-1 resistance with RESIST/S; tier-1 resistance
# alone (1/2 x RESIST/T), then a prefix: tier-1 life with LIFE/P. The same sum as BOTH: the Augmentation doubles the chance of a roll.
AUGMENTED = 0.5 * (LIFE_T1 / T * RESIST_T1 / S + RESIST_T1 / T * LIFE_T1 / P)
AUGMENT_SHARE = 0.5 * (LIFE_T1 + RESIST_T1) / T  # the rolls that leave one wanted mod alone: an Augmentation each
# The Regal adds one mod from all but the two families on the belt (T - 10,000 - 8,000): one of the two other tier-1 resistances, 2,000.
REGAL_HITS = 2_000 / (T - 10_000 - 8_000)
# The bought belt: 17.40 c read on 2026-11-10, brought to the week-one scale by the Divine Orb (176.6 c then 516.2 c) since #2262.
BELT = 17.40 * 176.6 / 516.2


def by_hand(prices) -> tuple[float, float, float]:
    """(Alterations, Augmentations, guide cost) a finished belt, start included. A belt bought (17.40 c read on 2026-11-10, 5.9528 c on the week-one scale since #2262) is a magic belt whose own mods are
    a free roll (priced at a tenth of the cheapest orb, the planner's stand-in for a draw); then Alterations until a hit: 1/q rolls a
    belt, of which 1/q - 1 Alterations. Each belt has one Regal; a miss is a restart (another belt). Then the three bench crafts, and the
    16% Abrasive quality the target asks (the guide's picture): no step of the route makes it, so it is the planner's finish after the mods,
    one Abrasive Catalyst a percent at the dearest level of the bought belt's window (item level 95, #1301), 16 catalysts."""
    price = {name: prices.prices[name].chaos for name in ("Orb of Alteration", "Orb of Augmentation", "Regal Orb")}
    catalysts = 16 * prices.prices["Abrasive Catalyst"].chaos  # 16 x 1.42 = 22.72 c at the week-one prices
    belts = 1 / REGAL_HITS  # 50.275
    hit = BOTH + AUGMENTED
    alterations = belts * (1 / hit - 1)
    augmentations = belts * AUGMENT_SHARE / hit
    start = BELT
    draw = 0.1 * min(price.values())  # the Augmentation's tenth, 0.005186 c
    benches = 353.2 + 5.44 + 0.494  # the multimod and the two damage crafts at the bench
    cost = (
        alterations * price["Orb of Alteration"]
        + augmentations * price["Orb of Augmentation"]
        + belts * (price["Regal Orb"] + draw)
        + (belts - 1) * start
        + benches
        + start
        + catalysts
    )
    return alterations, augmentations, cost


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def test_the_guide_augments_a_lone_wanted_mod_and_costs_11047_07_chaos(data):
    # 50.275 belts; 1/(2 x 4.343e-4) = 1,151.28 rolls a belt: 57,830.49 Alterations and 976.48 Augmentations (the file before #1803:
    # 115,711.26 Alterations, none augmented, 21,864.20 c). At the week-one prices: 57,830.49 x 0.1782 + 976.48 x 0.05186 + 50.275 x
    # (0.1918 + 0.005186) + 49.275 x 17.40 + 359.134 + 17.40 = 11,599.86 c, plus the quality finish, 16 Abrasive Catalysts x 1.42 = 22.72 c
    # (asked since #1301 made it plannable): 11,622.58 c. Since #2262 the belt is 5.9528 c (17.40 c of 2026-11-10 on the week-one scale): the
    # 50.275 belts cost 50.275 x 11.4472 = 575.51 c less, 11,047.07 c, and nothing else moved.
    target = load_target(TARGET, data)
    prices = load_price_file(PRICES)
    plan = guide_plan(data, target, prices, route_actions(ROUTE))
    route = load_route(ROUTE, plan, data)
    assert route.skip_refused  # a belt of two mods refuses the Augmentation and is altered
    result = evaluate_route(plan, route, data, divergences=False)
    assert not result.gaps
    chain = result.chain if result.chain is not None else chain_of_policy(plan.start, result.policy, plan.is_goal)
    uses = expected_uses(chain, [priced.label for priced in plan.offers])

    alterations, augmentations, cost = by_hand(prices)
    assert plan.start_price.chaos == pytest.approx(BELT)
    assert uses["Orb of Alteration"] == pytest.approx(alterations, rel=1e-6) and alterations == pytest.approx(57_830.49, abs=0.01)
    assert uses["Orb of Augmentation"] == pytest.approx(augmentations, rel=1e-6) and augmentations == pytest.approx(976.48, abs=0.01)
    assert uses["Regal Orb"] == pytest.approx(1 / REGAL_HITS, rel=1e-6)
    assert result.risk.mean.value + plan.start_price.chaos == pytest.approx(cost, rel=1e-6)
    assert cost == pytest.approx(11_047.07, abs=0.01)
