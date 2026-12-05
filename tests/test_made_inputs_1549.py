"""A start item made by an Awakener's Orb opens with the orb's own outcome, and its inputs may be made to hold wanted mods (ticket #1549).

On the small ring pool of `test_abstraction_awakener` (four plain mods; Crusader prefixes P1 and P2 of one family and a Crusader curse; a Shaper
suffix S1, a Shaper prefix P1 and a Shaper curse of weight 0), a Crusader/Shaper ring bought Rare that wants the top Crusader prefix
(ContractRingCrusP2) and the Shaper suffix. No line prices the ring: it is made by an Awakener's Orb from a Rare Crusader ring and a Rare
Shaper ring, each holding an influenced mod (`_made_start`), at hand prices 4 + 6 + 100 = 110 Chaos.

* The orb keeps one influenced mod of each input: of a bought input, one of the mods an Orb of Alchemy's roll gave it, uniformly, given it holds
  one (`kept_law`); the hand formula `(only m + half of both) / (any)` over the roll's exact chances.
* An input made to hold the wanted mod alone is kept for certain: the opening of two such inputs gives the target at once.
* Through the planner's entry the plan opens with that choice, and its cost is the free draw's share plus each made input's mean, worked by hand:
  an input starts from the bought Rare (the free draw of its listing, a tenth of a Chaos Orb) and takes Chaos Orbs until its influenced mods are
  the wanted one alone, `0.1 + (1 - q) / q` for `q` the chance of one roll (an Orb of Alchemy's roll on the listing is the same law).
"""

import pytest
from test_abstraction_awakener import CRUS_CURSE, CRUS_P1, CRUS_P2, DATA, LEVEL, RING, SHAP_P1, SHAP_S1

import datetime
from fractions import Fraction

from crafting_system.actions import AwakenedListing, ChaosOrb, kept_law
from crafting_system.actions.pool import influence_spawn_test
from crafting_system.items import Influence, Item, Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._made_inputs import MADE_INPUT_SOURCE, kept_mods_last, made_openings, wanted_mods
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.targets import parse_target

CRUSADER, SHAPER = Influence.CRUSADER, Influence.SHAPER
TARGET = f"""\
base: Contract Ring
item_level: {LEVEL}
influence: [crusader, shaper]
requirements:
  - family: ContractRingCrusP
    mod: {CRUS_P2}
  - family: ContractRingShapS
    mod: {SHAP_S1}
start_item:
  rarity: rare
start: bought
"""
CRUSADER_RING = f"Contract Ring (ilvl {LEVEL}, Crusader), Rare with a Crusader mod"
SHAPER_RING = f"Contract Ring (ilvl {LEVEL}, Shaper), Rare with a Shaper mod"
PRICES = {CRUSADER_RING: 4.0, SHAPER_RING: 6.0, "Awakener's Orb": 100.0, "Chaos Orb": 1.0}
DRAW = 0.1  # the free draw of a bought listing: a tenth of the cheapest paid offer, the Chaos Orb (`_offers.DRAW_COST_SHARE`)


def price_file() -> PriceFile:
    entries = {name: PriceEntry(chaos, "hand", None, None) for name, chaos in PRICES.items()}
    return PriceFile("Test", datetime.datetime(2026, 10, 30, tzinfo=datetime.UTC), 200.0, entries)


@pytest.fixture(scope="module")
def target():
    return parse_target(TARGET, DATA)


def influenced(influence: Influence, rarity: Rarity = Rarity.RARE) -> Item:
    return Item.build(DATA, base_id=RING, item_level=LEVEL, rarity=rarity, influences=frozenset({influence}))


def held_sets(influence: Influence) -> dict[frozenset[str], Fraction]:
    """The exact chance of each set of influenced mods one Chaos Orb (the law of an Orb of Alchemy's roll too) leaves on a Rare ring of `influence`."""
    item = influenced(influence)
    test = influence_spawn_test(DATA, item)
    found: dict[frozenset[str], Fraction] = {}
    for outcome, chance in ChaosOrb().outcomes(DATA, item).distribution(lambda mod: mod.id if test(mod) else None).items():
        key = frozenset(label for label, _ in outcome if label is not None)
        found[key] = found.get(key, Fraction(0)) + chance
    return found


def made_input_mean(influence: Influence, mod_id: str) -> float:
    q = held_sets(influence).get(frozenset({mod_id}), Fraction(0))
    return DRAW + float((1 - q) / q)


def test_a_bought_input_keeps_each_of_its_influenced_mods_by_the_hand_formula():
    sets = held_sets(SHAPER)
    only_s1, only_p1, both = sets.get(frozenset({SHAP_S1}), 0), sets.get(frozenset({SHAP_P1}), 0), sets.get(frozenset({SHAP_S1, SHAP_P1}), 0)
    any_ = only_s1 + only_p1 + both  # the Shaper curse has weight 0, so a roll holds S1, P1, both or neither
    law = dict(kept_law(DATA, RING, LEVEL, SHAPER, frozenset({"ContractRingShapS", "ContractRingShapP"})))
    assert law == {SHAP_S1: (only_s1 + both / 2) / any_, SHAP_P1: (only_p1 + both / 2) / any_}
    crusader = dict(kept_law(DATA, RING, LEVEL, CRUSADER))
    assert sum(crusader.values()) == 1 and set(crusader) <= {CRUS_P1, CRUS_P2, CRUS_CURSE}
    # outside the lens the two Crusader prefixes are one family: one entry, named by its first mod, with their summed chance
    lensed = dict(kept_law(DATA, RING, LEVEL, CRUSADER, frozenset({"ContractRingCrusP"})))
    assert crusader[CRUS_P1] == lensed[CRUS_P1] + lensed[CRUS_P2] and CRUS_P2 not in crusader


def test_the_opening_is_the_orbs_outcome_and_made_inputs_keep_their_mods(target):
    made = parse_target(TARGET, DATA).start_item.changed(DATA, rarity=Rarity.NORMAL, unopened=True)
    both = AwakenedListing(CRUSADER, SHAPER, CRUS_P2, SHAP_S1).outcomes(DATA, made)
    assert both.chance_all([CRUS_P2, SHAP_S1]) == 1  # each input holds its wanted mod alone: the orb keeps both
    lens = frozenset({"ContractRingCrusP", "ContractRingShapS"})
    plain = AwakenedListing(CRUSADER, SHAPER, lens=lens).outcomes(DATA, made)
    crusader, shaper = dict(kept_law(DATA, RING, LEVEL, CRUSADER, lens)), dict(kept_law(DATA, RING, LEVEL, SHAPER, lens))
    # every outcome holds one kept mod of each input, so the two wanted mods are kept together with at least the product of their laws
    assert plain.chance_all([CRUS_P2, SHAP_S1]) >= crusader[CRUS_P2] * shaper[SHAP_S1] > 0
    assert sum(p for p, _ in plain.components) == 1


def test_the_openings_offered(target):
    assert kept_mods_last(DATA, target)
    assert wanted_mods(DATA, target, CRUSADER) == (CRUS_P2,) and wanted_mods(DATA, target, SHAPER) == (SHAP_S1,)


@pytest.fixture(scope="module")
def plan(target):
    return plan_target(DATA, target, price_file(), PlanSettings(methods=("chaos-orb",), recipe_starts=False))


def test_the_plan_makes_both_inputs_and_costs_their_means(plan):
    assert plan.start_price.chaos == pytest.approx(110.0)  # 4 + 6 + 100, the goods of the recipe
    opening = next(p for p in plan.offers if isinstance(p.offer.action, AwakenedListing) and p.offer.action.receiver_mod and p.offer.action.donor_mod)
    crusader, shaper = made_input_mean(CRUSADER, CRUS_P2), made_input_mean(SHAPER, SHAP_S1)
    assert opening.cost == pytest.approx(DRAW + crusader + shaper, rel=1e-9)
    sources = {source for _, _, _, source in opening.parts}
    assert sources == {MADE_INPUT_SOURCE}  # the made inputs are said made from a hand-priced Rare (OR-59), with no listed price
    assert sorted(chaos for _, _, chaos, _ in opening.parts) == pytest.approx(sorted([crusader, shaper]), rel=1e-9)
    # the target is in hand right after that opening, and no other choice is cheaper: the plan is that opening
    assert plan.mean_remaining == pytest.approx(opening.cost, rel=1e-9)
    assert any(limit.what == "An Awakener's Orb input made to hold a wanted mod" for limit in plan.limits)


def test_the_bought_inputs_opening_is_first_and_named_as_the_draw(target):
    from crafting_system.actions import DRAW_LABEL
    from crafting_system.planner._made_start import made_start

    made = made_start(DATA, target, price_file(), "trade")
    openings = made_openings(DATA, target, made)
    assert openings[0].label(DATA) == DRAW_LABEL and openings[0].receiver_mod is None and openings[0].donor_mod is None
    assert made.influences == (SHAPER, CRUSADER)  # the game's order of influences: the Shaper ring receives
    assert {(o.receiver_mod, o.donor_mod) for o in openings[1:]} == {(SHAP_S1, None), (None, CRUS_P2), (SHAP_S1, CRUS_P2)}
