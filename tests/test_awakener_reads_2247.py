"""#2247: the Awakener's Orb declares what its outcomes read, the receiver's influence mods by mod and no family of its other mods.

On the small ring pool of `test_abstraction_awakener` (four plain mods, the Crusader and the Shaper mods):

* the orb's finished items, every mod by id, are the same on two receivers that differ only in an ordinary mod's family or in a crafted mod,
  and differ where the receiver's influence mods differ: so a state need not tell the ordinary families apart for it (`families` empty);
* its kernel at the state of each such receiver is those finished items compressed (layer 1), and the two receivers share one state;
* through the planner's entry, a Crusader ring that needs the orb gives the same plan and the same mean, to the last digit, whether the orb
  declares every family (`families=None`, before #2247) or none; from a bought listing too, whose first draw tells fewer families apart.
"""

import dataclasses
import datetime
from collections import Counter, defaultdict
from fractions import Fraction

import pytest
from abstraction_b2_support import check_layer_1, finished_at_tiers
from influence_support import INFLUENCE_DATA
from test_abstraction_awakener import CRUS_CURSE, CRUS_P1, CRUS_P2, DATA, LEVEL, ORBS, PLAIN_P1, PLAIN_P2, PLAIN_S1, PLAIN_S2, RING, SHAP_S1, ring
from test_awakener_search import PLANNER_PRICES, RESTART_PRICE, RING_METHODS, _ring_target

from crafting_system.abstraction import Abstraction, Goal, Wanted
from crafting_system.actions import AwakenersOrb, Reads
from crafting_system.items import ExplicitMod, Influence

CRUSADER, SHAPER = Influence.CRUSADER, Influence.SHAPER
SHAPER_S1_ORB = ORBS[0]  # a Crusader receiver, a Shaper donor of SHAP_S1
GOAL = Goal((Wanted(frozenset({CRUS_P1, CRUS_P2})), Wanted(frozenset({SHAP_S1}))))
CRAFTED = next(mod.id for mod in INFLUENCE_DATA.mods.values() if mod.domain == "crafted" and mod.generation_type == "suffix" and mod.stats)
WITH_CRAFTED = dataclasses.replace(DATA, mods={**DATA.mods, CRAFTED: INFLUENCE_DATA.mods[CRAFTED]})


def finished(data, item, orb=SHAPER_S1_ORB) -> dict:
    """The orb's finished items on `item`, each as its influences and the ids of its mods, with their chances."""
    found: dict = defaultdict(Fraction)
    for chance, result in finished_at_tiers(orb.outcomes(data, item), data):
        found[(result.influences, tuple(sorted(Counter(entry.mod_id for entry in result.mods).items())))] += chance
    return dict(found)


def with_crafted(item):
    values = tuple(min(stat.min, stat.max) for stat in WITH_CRAFTED.mods[CRAFTED].stats)
    return item.changed(WITH_CRAFTED, mods=(*item.mods, ExplicitMod(CRAFTED, values, crafted=True)))


def test_the_orb_declares_the_receivers_influence_mods_and_no_family():
    reads = SHAPER_S1_ORB.reads(DATA)
    assert reads.junk and reads.influenced and reads.families == frozenset()


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ((CRUS_P1, PLAIN_P1, PLAIN_S1), (CRUS_P1, PLAIN_P2, PLAIN_S2)),  # other ordinary families on both sides
        ((CRUS_CURSE, PLAIN_P1), (CRUS_CURSE, PLAIN_P2)),  # another ordinary prefix beside the influence suffix
        ((CRUS_P1, PLAIN_S1), (CRUS_P1, PLAIN_S1, PLAIN_P2)),  # one ordinary mod more
    ],
    ids=["two_families", "one_family", "one_more"],
)
def test_receivers_that_differ_only_in_ordinary_families_give_the_same_finished_items_and_share_a_state(first, second):
    one, other = ring(*first, influences={CRUSADER}), ring(*second, influences={CRUSADER})
    assert finished(DATA, one) == finished(DATA, other)
    found = Abstraction(DATA, GOAL, RING, LEVEL, ORBS, allow_inputs=True)
    assert check_layer_1(found, DATA, one, SHAPER_S1_ORB) and check_layer_1(found, DATA, other, SHAPER_S1_ORB)
    if len(first) == len(second):  # the same count per side: one state, whose kernel the two share
        assert found.compress(one) == found.compress(other)


def test_a_crafted_mod_changes_nothing_the_orb_gives():
    plain = ring(CRUS_P1, PLAIN_P1, influences={CRUSADER})
    assert finished(WITH_CRAFTED, plain) == finished(WITH_CRAFTED, with_crafted(plain))


def test_receivers_that_differ_in_an_influence_mod_give_other_finished_items_and_other_states():
    one, other = ring(CRUS_P1, PLAIN_S1, influences={CRUSADER}), ring(CRUS_P2, PLAIN_S1, influences={CRUSADER})
    assert finished(DATA, one) != finished(DATA, other)  # the orb keeps the tier 1 prefix of the one and the tier 2 of the other
    found = Abstraction(DATA, GOAL, RING, LEVEL, ORBS, allow_inputs=True)
    assert found.compress(one) != found.compress(other)
    two = ring(CRUS_P1, CRUS_CURSE, influences={CRUSADER})  # two influence mods: the orb keeps either, so not the items of `one`
    assert finished(DATA, two) != finished(DATA, ring(CRUS_P1, PLAIN_S1, influences={CRUSADER}))


# the same ring with its two plain prefixes of one weight: one family type, which an orb that declares every family splits in two
TWINS = dataclasses.replace(DATA, mods={**DATA.mods, PLAIN_P2: dataclasses.replace(DATA.mods[PLAIN_P2], spawn_weights=DATA.mods[PLAIN_P1].spawn_weights)})


def test_beside_an_adder_two_plain_families_of_one_type_share_a_state_and_the_orbs_kernel():
    from crafting_system.actions import RegalOrb

    actions = (*ORBS, RegalOrb())
    found = Abstraction(TWINS, GOAL, RING, LEVEL, actions, allow_inputs=True)
    one, other = ring(CRUS_P1, PLAIN_P1, influences={CRUSADER}), ring(CRUS_P1, PLAIN_P2, influences={CRUSADER})
    assert found.compress(one) == found.compress(other)  # one family type: the Regal Orb reads the weight, the orb no family
    assert finished(TWINS, one) == finished(TWINS, other)
    for item in (one, other):
        assert check_layer_1(found, TWINS, item, SHAPER_S1_ORB)


def _plan(monkeypatch, families, start, base=DATA):
    from crafting_system.cli import make_plan
    from crafting_system.prices.price_file import PriceEntry, PriceFile, Provenance
    from crafting_system.targets import parse_target

    reads = AwakenersOrb.reads
    if families is None:  # the declaration before #2247: every family of the junk
        monkeypatch.setattr(AwakenersOrb, "reads", lambda self, data: dataclasses.replace(reads(self, data), families=None))
    data = dataclasses.replace(base, mods={**base.mods, **{k: m for k, m in INFLUENCE_DATA.mods.items() if m.domain == "crafted"}})
    text = _ring_target(data)
    if start == "listing":  # a bought Rare that holds no mod: the market's item, whose mods are drawn first (ADR-0064)
        text = text[: text.index("start_item:")] + "start_item:\n  rarity: rare\nstart: bought\n"
    target = dataclasses.replace(parse_target(text, data, source="<ring>"), actions=RING_METHODS)
    entries = {
        name: PriceEntry(cost, "poe.ninja", None, None, Provenance("ninja-exchange", "Test", "2026-11-16", 1.0)) for name, (_, cost) in PLANNER_PRICES.items()
    }
    prices = PriceFile("Test", datetime.datetime(2026, 11, 16, tzinfo=datetime.UTC), 300.0, entries)
    plan = make_plan(data, target, prices, start_price=RESTART_PRICE, with_risk=False)
    monkeypatch.undo()
    return plan


@pytest.mark.parametrize("start", ["given", "listing"])
def test_the_planners_entry_gives_the_same_plan_and_mean_with_either_declaration(monkeypatch, start):
    every, narrow = _plan(monkeypatch, None, start), _plan(monkeypatch, frozenset(), start)
    assert every.packed.info["envelope"].exact and narrow.packed.info["envelope"].exact
    assert any(action.label.startswith("Awakener's Orb with a shaper donor") for action in narrow.solution.policy.values())  # the orb is used
    assert narrow.mean_remaining == every.mean_remaining  # to the last digit
    assert narrow.solution.values[narrow.start] == every.solution.values[every.start]
    assert sorted(action.label for action in narrow.solution.policy.values()) == sorted(action.label for action in every.solution.policy.values())
    # no more states (here the Regal Orb's family types tell the four plain families apart either way; on a real base they merge)
    assert len(narrow.solution.values) <= len(every.solution.values)
    assert every.abstraction._kinds._everything and not narrow.abstraction._kinds._everything  # the old declaration told every family apart


def test_with_two_plain_families_of_one_type_the_planners_entry_gives_the_same_mean_from_fewer_states(monkeypatch):
    every, narrow = _plan(monkeypatch, None, "listing", TWINS), _plan(monkeypatch, frozenset(), "listing", TWINS)
    assert every.packed.info["envelope"].exact and narrow.packed.info["envelope"].exact
    assert any(action.label.startswith("Awakener's Orb with a shaper donor") for action in narrow.solution.policy.values())
    assert narrow.mean_remaining == every.mean_remaining
    assert len(narrow.solution.values) < len(every.solution.values)  # the two prefixes are one kind now
