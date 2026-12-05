"""The growth's seed holds the offers that bring a wanted mod no offer of the table makes, with what they need (#2208, H108; OR-12, OR-37, OR-55).

A wanted mod of another influence than the item's (a Shaper suffix on a Crusader ring) is made by no offer the growth table reads: the pools
of every shape the offers reach hold the item's own influence only, and no craft names it. The one offer that brings it is an Awakener's Orb
whose donor holds it, and the table reads such an offer as no kind it ranks (it reads its input's mods), so no role named it, and with every
method on its group came last of the rounds. On the small ring of `test_awakener_search` (a Crusader prefix and the Shaper suffix wanted):

* a hand table: an offer that names a wanted mod in what it consumes is in the seed when no offer makes that mod, and not when one does or
  when the mod it names does not pass the wanted mod's tiers;
* through the planner (its own offers, no methods setting, every method its data offers): the seed round holds the orb and what its donor
  needs, and makes the plan, from a Rare start and from a Normal one; with the rule taken out the seed round makes none.
"""

import dataclasses
import datetime
from fractions import Fraction
from types import SimpleNamespace

import pytest
from influence_support import INFLUENCE_DATA
from test_awakener_search import DATA, PLANNER_PRICES, RESTART_PRICE, _ring_target
from test_growth import MAGIC, _entry, _names, _table

from crafting_system.budget import Budget
from crafting_system.planner import _growth
from crafting_system.planner._plan import make_plan
from crafting_system.prices.price_file import PriceEntry, PriceFile, Provenance
from crafting_system.targets import parse_target

# a time net on every planner run of this module (a stop, never a cut: each run takes about 2 s on Linux, exact, gap 0), so a run that cannot
# end fails at the net instead of holding a CI shard to its timeout
NET = Budget(aim_seconds=None, seconds=120.0, memory_mb=None, gap=0.0)
SEED = "the seed: the cheapest methods for each wanted mod, by cost over chance"


def test_an_offer_that_brings_a_wanted_mod_no_offer_makes_is_in_the_seed_and_none_is_when_an_offer_makes_it():
    """A and B wanted; Orb brings B in what it consumes (`brings`) and has no chance on anything; Chaos makes A only. B has no maker: Orb is
    in the seed beside Chaos. With Exalt making B at any chance, B has a maker, the roles rank it, and Orb is not brought."""
    orb = _entry("Orb", 3.0, kind="terminal", brings=frozenset({"B1"}))
    chaos = _entry("Chaos", 1.0, kind="reroll", chance={0: Fraction(1, 4)})
    table = _table(orb, chaos)
    assert _names(table, table.brought()) == {"Orb"}
    assert _names(table, table.seed()) == {"Orb", "Chaos"}

    exalt = _entry("Exalt", 100.0, chance={1: Fraction(1, 1000)}, at=MAGIC)
    table = _table(orb, chaos, exalt)
    assert table.brought() == set()
    assert "Orb" not in _names(table, table.seed())


def test_a_mod_brought_that_does_not_pass_the_wanted_mod_s_tiers_brings_nothing():
    """B asks the tier B2 only (`tier_ok`): an offer that brings B1 does not bring B, and one that brings B2 does."""
    low = _entry("Orb B1", 3.0, kind="terminal", brings=frozenset({"B1"}))
    high = _entry("Orb B2", 3.0, kind="terminal", brings=frozenset({"B2"}))
    table = _table(low, high)
    table.goal = SimpleNamespace(leaves=(table.goal.leaves[0], SimpleNamespace(mod_ids=frozenset({"B1", "B2"}), tier_ok=frozenset({"B2"}))))
    assert _names(table, table.brought()) == {"Orb B2"}


def _ring(start: str):
    """The ring target from `start` ("rare": the Crusader curse and a plain prefix given; "normal": a bare base), the ring's data with no
    essence or fossil (their mods are not in it), and the price file of the ring's orbs: no methods setting, so every kind the data offers
    on the ring is offered and grouped as on a site run."""
    data = dataclasses.replace(DATA, mods={**DATA.mods, **{k: m for k, m in INFLUENCE_DATA.mods.items() if m.domain == "crafted"}})
    data = dataclasses.replace(data, essences={}, fossils={})
    text = _ring_target(data)
    if start == "normal":
        text = text[: text.index("start_item:")] + "start_item:\n  rarity: normal\nstart: bought\n"
    target = parse_target(text, data, source="<ring>")
    assert target.actions is None
    entries = {
        name: PriceEntry(cost, "poe.ninja", None, None, Provenance("ninja-exchange", "Test", "2026-11-16", 1.0)) for name, (_, cost) in PLANNER_PRICES.items()
    }
    return data, target, PriceFile("Test", datetime.datetime(2026, 11, 16, tzinfo=datetime.UTC), 300.0, entries)


def _orb_in(policy) -> bool:
    return any(action.label.startswith("Awakener's Orb with a shaper donor") for action in policy.values())


@pytest.mark.parametrize("start", ["rare", "normal"])
def test_through_the_planner_the_seed_round_holds_the_orb_and_what_its_donor_needs_and_makes_the_plan(start, monkeypatch):
    """Every method the ring's data offers, in rounds: the seed round (the run's first) holds the Awakener's Orb (the one offer that brings the
    Shaper suffix) and the moves its donor, a Normal Shaper base, needs to be made (an Orb of Transmutation, then a Regal Orb); it closes with
    the plan, which uses the orb, and the rounds after it make it no cheaper. With the rule taken out (`brought` empty), the seed holds no orb
    and its round makes no plan: the plan came from the orb's own round, the last."""
    data, target, prices = _ring(start)
    plan = make_plan(data, target, prices, start_price=RESTART_PRICE, with_risk=False, budget=NET)
    seed = plan.search.widening[0]
    assert seed.growth == SEED and any(label.startswith("Awakener's Orb") for label in seed.kinds)  # (a growth round's record names its labels)
    assert {"Orb of Transmutation", "Regal Orb"} <= set(seed.kinds)  # the donor's moves: a Normal base, made magic, then rare
    assert seed.status in ("closed", "within") and seed.upper == pytest.approx(plan.mean_remaining, rel=1e-9)
    assert _orb_in(plan.solution.policy)

    monkeypatch.setattr(_growth.OfferTable, "brought", lambda self: set())
    without = make_plan(data, target, prices, start_price=RESTART_PRICE, with_risk=False, budget=NET)
    first = without.search.widening[0]
    assert first.growth == SEED and not any(label.startswith("Awakener's Orb") for label in first.kinds) and first.status == "no plan"
    assert without.mean_remaining == pytest.approx(plan.mean_remaining, rel=1e-9)  # the same plan, from the orb's round at the end


def test_a_bringer_held_back_for_the_later_group_waits_for_it_as_any_offer_held_back():
    """An offer the table holds back (a method that fans out, waiting for its later group) is not put in the seed by the rule either: it is
    named for the later group, as the roles' choices of such offers are (`Grower._named_later`)."""
    orb = _entry("Orb", 3.0, kind="terminal", brings=frozenset({"B1"}))
    chaos = _entry("Chaos", 1.0, kind="reroll", chance={0: Fraction(1, 4)})
    table = _table(orb, chaos)
    table.held_back = frozenset({0})
    assert _names(table, table.brought()) == {"Orb"} and _names(table, table.seed()) == {"Chaos"}
