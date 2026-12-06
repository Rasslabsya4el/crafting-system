"""The growth's seed holds the offers the table reads as terminal that alone make a wanted mod no offer is ranked on (#2287, H113; OR-39, OR-55,
OR-59).

An offer that reads the item's state (an influenced Exalted Orb reads the item's influence) is read by the growth table as TERMINAL, and the
table gives a chance only to finishing, adding and rerolling kinds: no role ranks it, and #2208's bringers are offers that consume an item.
So where such an offer alone can make a wanted mod (a mod of an influence the item does not have), the seed was empty, the growth never ran,
and with every method on the offer's group came last of the rounds (on a real belt, after 600 s, no plan). The rule: for a wanted mod no
offer of the table has a figure on, the seed also holds every offer read as terminal at some shape whose exact outcomes at that shape's item
hold a passing mod of it (`OfferTable.terminal_makers`), whatever its price, with what it needs.

On the hand-typed Contract Helmet of `influence_support.py` (a bought rare helmet holding the Plain prefix, no influence), every method its
data offers (no methods setting), through the planner's entry:

* the target asks the top Shaper prefix, which only the Shaper's Exalted Orb makes (the helmet's own pool holds no Shaper mod): the seed round
  (the run's first) holds the Shaper's Exalted Orb and no other influenced orb (none of them can make a Shaper mod), its words name it, and
  it closes with the plan; with the rule taken out, the seed is empty, the rounds run in their no-plan order, each makes no plan until the
  influenced orbs' own round, the last, and the plan is the same;
* the start is already a Shaper helmet, so the Chaos Orb draws the Shaper prefix and has a figure: the rule is not read at all, and the seed's
  words are the usual ones.
"""

import dataclasses

import pytest
from influence_support import P3
from test_planner_influenced_exalts import DATA, TARGET, S, _prices

from crafting_system.budget import Budget
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner import _growth
from crafting_system.targets import load_target

# a time net on every planner run of this module (a stop, never a cut: each run ends in under a second, exact, gap 0)
NET = Budget(aim_seconds=None, seconds=120.0, memory_mb=None, gap=0.0)
SEED = "the seed: the cheapest methods for each wanted mod, by cost over chance"
ORBS = ("Shaper's", "Elder's", "Crusader's", "Hunter's", "Redeemer's", "Warlord's")


def _target(tmp_path, influence: str | None = None):
    text = TARGET.format(family="ContractHelmetShaperP", mod=P3, level=84)
    if influence is not None:
        text = text.replace("start: bought", f"influence: [{influence}]\nstart: bought")
    path = tmp_path / "helmet.yaml"
    path.write_text(text, encoding="utf-8")
    target = load_target(path, DATA)
    assert target.actions is None  # every method the data offers, as on a site run
    return target


def _plan(target):
    return plan_target(DATA, target, _prices(shaper=10.0), PlanSettings(recipe_starts=False, start_price=S, budget=NET))


def _orbs(labels) -> set[str]:
    return {label for label in labels if label.endswith("Exalted Orb") and label.startswith(ORBS)}


def test_the_seed_holds_the_terminal_offer_that_alone_makes_the_wanted_mod_and_makes_the_plan(tmp_path):
    plan = _plan(_target(tmp_path))
    seed = plan.search.widening[0]
    assert seed.growth == f"{SEED}; and the methods that alone make a wanted mod no method is ranked on: Shaper's Exalted Orb"
    assert _orbs(seed.kinds) == {"Shaper's Exalted Orb"}  # the other five orbs cannot make a Shaper mod: not seeded
    assert seed.status in ("closed", "within") and seed.upper == pytest.approx(plan.mean_remaining, rel=1e-9)
    assert any(action.label == "Shaper's Exalted Orb" for action in plan.solution.policy.values())
    assert plan.mean_remaining <= 9 * 10.0 + 8 * S  # at most the orb alone with a rebuy on a miss (`test_planner_influenced_exalts`: 490)


def test_without_the_rule_the_seed_is_empty_and_the_plan_comes_from_the_last_round(tmp_path, monkeypatch):
    target = _target(tmp_path)
    plan = _plan(target)
    monkeypatch.setattr(_growth.OfferTable, "terminal_makers", lambda self, leaf, wanted: frozenset())
    without = _plan(target)
    rounds = without.search.widening
    assert all(each.growth is None for each in rounds)  # no seed: the growth never ran
    assert [each.status for each in rounds[:-1]] == ["no plan"] * (len(rounds) - 1) and rounds[-1].kinds == ("influenced-exalted-orb",)
    assert without.mean_remaining == pytest.approx(plan.mean_remaining, rel=1e-9)  # the same plan, from the influenced orbs' round, the last


def test_the_rule_is_not_read_where_an_offer_the_table_ranks_makes_the_wanted_mod(tmp_path, monkeypatch):
    """A Shaper start: the Chaos Orb draws the Shaper prefix (a figure), and the influenced orbs are refused on an influenced item anyway."""
    asked: list = []
    real = _growth.OfferTable.terminal_makers
    monkeypatch.setattr(_growth.OfferTable, "terminal_makers", lambda self, leaf, wanted: asked.append(leaf) or real(self, leaf, wanted))
    plan = _plan(_target(tmp_path, "shaper"))
    seed = plan.search.widening[0]
    assert asked == [] and seed.growth == SEED and not _orbs(seed.kinds)
    assert "Chaos Orb" in seed.kinds and plan.mean_remaining > 0
