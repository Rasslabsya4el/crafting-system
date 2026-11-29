"""A roll limit on the mod an essence forces, planned through the planner's entry (#993), on the fixture's Leather Belt.

The fixture's Whispering Essence of Hatred forces Cold Resistance 1 (`ColdResist1`, 6..11) on a belt, on a normal item only. The goal is that mod
at a least roll of 9: the forced mod rolls its value in its range like a drawn one (claim `affix_pool.values_uniform_integers`), so it passes at
9, 10 and 11, q = 1/2; its family is taken, so no drawn mod gives the goal. Before #993 the kernel refused the forced mod under the limit
(`_guard_roll`), the essence was a model gap, and the search had no plan at all.

* Essence and Orb of Scouring, at e and c a use: a use fails with 1 - q, and the rare item it leaves is scoured back to normal (c, cheaper than
  buying a new belt at S) and the essence used again. V = e + (1 - q)(c + V), so V = (e + (1 - q)c)/q: 3 at e = c = 1.
* The same and a Divine Orb at d: after a failed use the Divine Orb rolls the forced mod again (`divine_orb.rerolls_values_within_the_tier`: the
  forced mod is an explicit mod like any other), each time with q, so W = d/q = 1 at d = 1/2, cheaper than c + V. V = e + (1 - q)W: 1.5.
"""

import dataclasses
import datetime

import pytest
from test_cli_offers import with_currency_names
from items_support import DATA as FIXTURE

from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner import _envelope
from crafting_system.prices import PriceFile
from crafting_system.prices.price_file import PriceEntry
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import load_target

DATA = with_currency_names(FIXTURE)
S = 50.0
TARGET = """\
base: Leather Belt
item_level: 84
requirements:
  - family: ColdResistance
    mod: ColdResist1
    min_roll: [{least}]
start_item:
  rarity: normal
start: bought
"""


@pytest.fixture(autouse=True)
def every_shared_kernel_checked(monkeypatch):
    monkeypatch.setattr(_envelope, "CHECK_SHARED", True)  # the search builds every kernel it shares by key again and compares (#886)


def _prices(names: dict[str, float]) -> PriceFile:
    day = "2026-10-30"
    entries = {name: PriceEntry(value, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", day, 1e9)) for name, value in names.items()}
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 300.0, entries)


def _plan(tmp_path, least: int, methods: tuple[str, ...], names: dict[str, float], seen: list | None = None):
    path = tmp_path / "belt.yaml"
    path.write_text(TARGET.format(least=least), encoding="utf-8")
    target = dataclasses.replace(load_target(path, DATA), actions=methods)
    settings = PlanSettings(recipe_starts=False, start_price=S, solver="envelope", watch=None if seen is None else seen.append)
    return plan_target(DATA, target, _prices(names), settings)


ESSENCE_AND_SCOURING = {"Whispering Essence of Hatred": 1.0, "Orb of Scouring": 1.0, "Essence of Hysteria": 1000.0}


def test_an_essence_whose_forced_mod_passes_at_half_its_rolls_is_used_again_after_a_scouring(tmp_path):
    seen: list = []
    plan = _plan(tmp_path, 9, ("essence", "scouring-orb"), ESSENCE_AND_SCOURING, seen)
    assert plan.mean_remaining == pytest.approx(3.0, rel=1e-9)
    assert seen[-1].lower == pytest.approx(3.0, rel=1e-9)  # proved: the bound met the plan
    assert any(priced.label == "Whispering Essence of Hatred" for priced in plan.offers)


def test_a_divine_orb_rolls_the_forced_mod_again_when_it_is_cheaper_than_starting_over(tmp_path):
    names = {**ESSENCE_AND_SCOURING, "Divine Orb": 0.5}
    plan = _plan(tmp_path, 9, ("essence", "scouring-orb", "divine-orb"), names)
    assert plan.mean_remaining == pytest.approx(1.5, rel=1e-9)


def test_a_least_roll_every_roll_meets_is_one_use(tmp_path):
    plan = _plan(tmp_path, 6, ("essence", "scouring-orb"), ESSENCE_AND_SCOURING)
    assert plan.mean_remaining == pytest.approx(1.0, rel=1e-9)
