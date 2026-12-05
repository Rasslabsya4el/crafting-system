"""A lock metamod and the offers' floors (#1243, OR-12, OR-13): a floor is never above the exact cost at a state that holds a lock or can craft one.

The world, on the fixture belt: a bought Rare belt, the goal IncreasedLife3 (a prefix) and LightningResist8 (a suffix), neither crafted; the
methods Chaos Orb (1 Chaos) and bench craft, whose only craft here is the lock Prefixes Cannot Be Changed (a suffix, 2 Divine Orbs at 0.1 Chaos
each: 0.2 Chaos). A Chaos Orb at a state with no lock lands in E (both leaves PASSING) with the exact chance p, the bare item's; under the
lock it keeps the Life prefix and lands in E with the chance q that LightningResist8 is among the suffixes drawn (p = 0.0369, q = 0.1206, from
the kernels).

* At the state s = {IncreasedLife3, the lock}, one Chaos Orb and then Chaos Orbs alone from the unlocked item it leaves (each mean c / p, the
  chance the same at every state with no lock) cost on average c + (1 - q) c / p = 24.86 Chaos: Q*(s, chaos) is at most that. Before #1243
  the floors read every state of the belt's shape outside E as the bare item, and the Chaos Orb's floor at s was c / p = 27.13.
* The floors' claim at the states with no lock failed with it: crafting the lock and rerolling the suffixes escapes the Wald argument, and
  the search, led by those floors, planned 26.15 Chaos where the planner with no floors finds 20.93 (the lock line).

Now a state that holds a lock is of class OTHER (every offer's floor its price), and the lock craft is TERMINAL to the floors (rho at most its
price): `_offer_kinds`, THE LOCKS. Both only where an offer erases the junk, as the Chaos Orb does here: with none (the bench alone,
`tests/test_unreachable_floors.py`) a lock changes nothing an offer does, and the lock stays a craft of pbar 0.
"""

import dataclasses
import datetime
from fractions import Fraction

import pytest
from test_cli_offers import BELT, PRICED_DATA

from crafting_system.abstraction import Goal
from crafting_system.actions import ChaosOrb
from crafting_system.items import ExplicitMod, Item, Rarity
from crafting_system.planner import PlanSettings, _pattern_bound, plan_target
from crafting_system.planner import _plan as planner_plan
from crafting_system.planner._offer_floor import OTHER, OUTSIDE, OfferFloors
from crafting_system.planner._offer_kinds import TERMINAL
from crafting_system.prices import PriceFile
from crafting_system.prices.price_file import PriceEntry
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import load_target

LOCK = "StrMasterItemGenerationCannotChangePrefixes"  # Prefixes Cannot Be Changed, a crafted suffix
DIVINE = 0.1  # the lock costs two: 0.2 Chaos, cheap enough that the lock line is the plan
START = 50.0
TARGET = """\
base: Leather Belt
item_level: 84
influence: []
requirements:
  - family: IncreasedLife
    mod: IncreasedLife3
    not_crafted: true
  - family: LightningResistance
    mod: LightningResist8
    not_crafted: true
start_item:
  rarity: rare
start: bought
"""


def _prices() -> PriceFile:
    day = "2026-10-30"
    entry = PriceEntry(DIVINE, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", day, 1e9))
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), DIVINE, {"Divine Orb": entry})


@pytest.fixture
def target(tmp_path):
    path = tmp_path / "belt.yaml"
    path.write_text(TARGET, encoding="utf-8")
    return dataclasses.replace(load_target(path, PRICED_DATA), actions=("chaos-orb", "bench-craft"))


def _plan(target):
    return plan_target(PRICED_DATA, target, _prices(), PlanSettings(recipe_starts=False, start_price=START, solver="envelope"))


@pytest.fixture
def floors_on(monkeypatch):
    """The offers' floors on from one offer (the product turns them on from `MIN_OFFERS` = 40), recorded as they are made."""
    made: list[OfferFloors] = []
    built = OfferFloors.__init__

    def init(self, *args, **kwargs):
        built(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(_pattern_bound, "MIN_OFFERS", 1)
    monkeypatch.setattr(planner_plan, "MIN_OFFERS", 1)
    monkeypatch.setattr(OfferFloors, "__init__", init)
    return made


def _goal_chance(ab, item) -> Fraction:
    """The exact chance that one Chaos Orb on `item` lands in E (here, the goal: both leaves PASSING), from its kernel."""
    return sum((chance for state, chance in ab.kernel(ab.compress(item), ChaosOrb()).items() if ab.is_goal(state)), Fraction(0))


def test_at_a_locked_state_no_floor_is_above_the_chaos_orbs_exact_cost(target, floors_on):
    _plan(target)
    floors = next(f for f in floors_on if any("Cannot Be Changed" in entry.priced.label for entry in f.entries))
    ab = floors.ab
    chaos = next(position for position, entry in enumerate(floors.entries) if isinstance(entry.priced.offer.action, ChaosOrb))
    c = floors.entries[chaos].cost
    plain = Item(base_id=BELT, item_level=84, rarity=Rarity.RARE, mods=())
    life = ExplicitMod("IncreasedLife3", (47,))
    locked = Item(base_id=BELT, item_level=84, rarity=Rarity.RARE, mods=(life, ExplicitMod(LOCK, (1,), crafted=True)))
    p, q = _goal_chance(ab, plain), _goal_chance(ab, locked)
    assert float(p) == pytest.approx(0.0369, abs=1e-4) and float(q) == pytest.approx(0.1206, abs=1e-4)
    upper = c + (1 - float(q)) * c / float(p)  # one Chaos Orb at s, then Chaos Orbs alone: a plan's mean, so at least Q*(s, chaos)
    assert upper == pytest.approx(24.86, abs=0.01)
    state = ab.compress(locked)
    klass = floors.klass(state.flags, state.fractured, state.status, state.imprints, state.slots)
    assert klass == OTHER  # a lock: no shape the floors are stated for (it was OUTSIDE, the floor c / p = 27.13)
    assert floors.lower(chaos, klass) <= upper
    assert all(floors.lower(position, klass) == entry.cost for position, entry in enumerate(floors.entries))  # OTHER: each offer at its price
    # the same item with no lock is of the belt's shape outside E, and the lock craft that leads to s is cut there at its price
    unlocked = ab.compress(Item(base_id=BELT, item_level=84, rarity=Rarity.RARE, mods=(life,)))
    assert floors.klass(unlocked.flags, unlocked.fractured, unlocked.status, unlocked.imprints, unlocked.slots) == OUTSIDE
    lock = next(entry for entry in floors.entries if "Cannot Be Changed" in entry.priced.label)
    assert lock.kind == TERMINAL and lock.cost == pytest.approx(2 * DIVINE)
    assert floors.rho <= lock.cost * (1 + 1e-9)  # the Wald argument is cut at the lock: rho is at most its price


def test_through_the_entry_the_floors_keep_the_lock_line(target, floors_on, monkeypatch):
    """With the floors on, the plan is the one the planner finds with none: the lock line, not the Chaos Orbs alone (26.15 before #1243)."""
    with_floors = _plan(target).mean_remaining
    monkeypatch.setattr(_pattern_bound, "MIN_OFFERS", 40)
    monkeypatch.setattr(planner_plan, "MIN_OFFERS", 40)
    without = _plan(target).mean_remaining
    assert without == pytest.approx(20.93, abs=0.01)
    assert with_floors == pytest.approx(without, rel=1e-6)


def test_with_no_offer_that_erases_the_junk_the_lock_stays_a_craft_and_a_locked_state_keeps_its_class(target, floors_on):
    """The bench alone: no offer keeps of the item what a lock keeps (`_offer_kinds.erases`), so the lock changes nothing an offer does. It
    stays a craft of pbar 0, and a state that holds it is of the belt's shape outside E as any other (the plan buys listings until one opens
    into the goal)."""
    _plan(dataclasses.replace(target, actions=("bench-craft",)))
    floors = next(f for f in floors_on if any("Cannot Be Changed" in entry.priced.label for entry in f.entries))
    assert not floors.erasing
    lock = next(entry for entry in floors.entries if "Cannot Be Changed" in entry.priced.label)
    assert lock.kind != TERMINAL and lock.pbar == 0
    ab = floors.ab
    life = ExplicitMod("IncreasedLife3", (47,))
    state = ab.compress(Item(base_id=BELT, item_level=84, rarity=Rarity.RARE, mods=(life, ExplicitMod(LOCK, (1,), crafted=True))))
    assert not floors.locked(state.fractured, state.slots)
    assert floors.klass(state.flags, state.fractured, state.status, state.imprints, state.slots) == OUTSIDE
