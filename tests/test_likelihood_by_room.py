"""The missing mods' table's law for the Harvest likelihood reforges depends on the room (#1812, OR-39, OR-40, OR-55, OR-59).

Before #1812 the table read one chance per shape, the most over every item of the shape: it multiplied the wanted family by 10 as if a mod of
it were held, at every room, the empty room included, where the item holds no mod but its fractured ones and nothing can be boosted. On R12
at the prices of 2026-11-30 that chance was 0.0914 where the bare item's exact chance is 0.00345, and the table's figure at the start was
50.42 c under a plan of 56.67 c, so the round holding every method could not prove its plan. Now the empty room has the exact law (the
kernel of the bare item) and a room holding n mods a chance bounded for n held mods (`likelihood_bound`, whose text is the proof).

What is checked here, on the small amulet pool of `test_missing_mods` (its crafted prefix and its Attack metamod included):

* the chance bound of every room is at least the exact chance (the kernel of the item) at EVERY item of that room, for both reforges, on a
  shape with no fractured mod and on one with a fractured suffix, for a leaf whose family a held mod of another tier can boost (the gem level:
  Lightning, Fire and Cold gems are one family), a resistance tier, Life and a two-family leaf;
* an adversarial item built to break it: the wanted family held (x10) and the other held mods taken where they dilute nothing (the other side,
  the crafted mod no pool mod shares a family with), with five mods held so the reforge draws five; for Less Likely the heaviest families of
  the wanted mod's side held (each divided by 10);
* the table, through the planner's entry, is never above the exact cost at any state, proves the plan of the hand-worked toys of
  `test_planner_harvest_likelihood`, and its figure at the start is the exact one where the empty room is the start.
"""

import itertools
from fractions import Fraction

import pytest
from abstraction_pool import COLD_GEM, COLD_RESIST, DAMAGE_1, FIRE_GEM, FIRE_RESIST, GEM, LEVEL, LIFE_1, MANA_1, RESIST_1, RESIST_3, roll
from items_support import AMULET
from pattern_support import exact_values
from test_missing_mods import CRAFTED_DAMAGE, NO_ATTACKS, TOY

from crafting_system.abstraction import Abstraction, Goal, Status, Wanted
from crafting_system.abstraction._bound import holdable
from crafting_system.abstraction._pattern import PatternOffer
from crafting_system.actions import NotApplicableError, OutOfScopeError
from crafting_system.actions.harvest_likelihood import HarvestReforgeLikelihood
from crafting_system.cli import Offer
from crafting_system.items import Item, Rarity, Side
from crafting_system.planner import _missing_mods, _pattern_bound, _plan
from crafting_system.planner._missing_mods import likelihood_bound, missing_mods_table
from crafting_system.planner._offer_floor import OfferFloors
from crafting_system.planner._offers import RESTART, BuyStartItem, PricedOffer

P, S = Side.PREFIX, Side.SUFFIX
MORE, LESS = HarvestReforgeLikelihood(more=True), HarvestReforgeLikelihood(more=False)
LEAVES = (
    Wanted(frozenset({GEM})),  # Lightning gems: Fire and Cold gems held boost its family by 10
    Wanted(frozenset({RESIST_3})),  # one tier of Lightning Resistance
    Wanted(frozenset({LIFE_1})),
    Wanted(frozenset({COLD_RESIST, FIRE_RESIST})),  # two families
)
PREFIXES = (GEM, FIRE_GEM, COLD_GEM, DAMAGE_1, LIFE_1, CRAFTED_DAMAGE)  # what a held prefix may be (one mod of each family; the crafted one)
SUFFIXES = (RESIST_1, RESIST_3, COLD_RESIST, FIRE_RESIST, MANA_1, NO_ATTACKS)
CRAFTED = {CRAFTED_DAMAGE, NO_ATTACKS}


def _mod(mod_id, data=TOY, fractured=False):
    mod = data.mods[mod_id]
    from crafting_system.items import ExplicitMod

    return ExplicitMod(mod_id, tuple(min(stat.min, stat.max) for stat in mod.stats), fractured=fractured, crafted=mod_id in CRAFTED)


def _items(fractured, n_p, n_s, data=TOY):
    """Every rare amulet of `data` holding the `fractured` mods and n_p prefixes, n_s suffixes of the lists above (the item model refuses the
    sets it cannot hold: two of one family, a crafted mod past the bench's count)."""
    for prefixes in itertools.combinations(PREFIXES, n_p):
        for suffixes in itertools.combinations([m for m in SUFFIXES if m not in fractured], n_s):
            mods = (*(_mod(m, data, True) for m in fractured), *(_mod(m, data) for m in (*prefixes, *suffixes)))
            try:
                yield Item.build(data, base_id=AMULET, item_level=LEVEL, rarity=Rarity.RARE, mods=mods)
            except (ValueError, NotApplicableError, OutOfScopeError):
                continue


def _exact(ab, item, action) -> list[Fraction]:
    """The chance that each leaf PASSES after one use of `action` on `item` (its kernel)."""
    kernel = ab.kernel(ab.compress(item), action)
    return [sum((p for after, p in kernel.items() if after.status[leaf] is Status.PASSING), Fraction(0)) for leaf in range(len(LEAVES))]


def _shape(fractured, data=TOY):
    return Item.build(data, base_id=AMULET, item_level=LEVEL, rarity=Rarity.RARE, mods=tuple(_mod(m, data, True) for m in fractured))


@pytest.mark.parametrize("action", [MORE, LESS], ids=["more", "less"])
@pytest.mark.parametrize("fractured", [(), (MANA_1,)], ids=["no fractured mod", "a fractured suffix"])
def test_the_chance_of_each_room_is_at_least_the_exact_chance_of_every_item_of_the_room(action, fractured):
    ab = Abstraction(TOY, Goal(LEAVES), AMULET, LEVEL, (action,), metamods=True)
    shape = _shape(fractured)
    held = holdable(TOY, AMULET)
    free = {P: 3, S: 3 - len(fractured)}
    checked = 0
    for n_p in range(free[P] + 1):
        for n_s in range(free[S] + 1):
            if n_p == n_s == 0:
                continue  # the empty room has the exact law (below)
            u = likelihood_bound(ab, action, shape, range(len(LEAVES)), held, {P: n_p, S: n_s})
            for item in _items(fractured, n_p, n_s):
                exact = _exact(ab, item, action)
                for leaf in range(len(LEAVES)):
                    assert exact[leaf] <= u[leaf], (n_p, n_s, leaf, [m.mod_id for m in item.mods], float(exact[leaf]), float(u[leaf]))
                checked += 1
    assert checked > 100


def test_an_adversarial_item_does_not_break_the_bound():
    """Built to break it. More Likely, Lightning gems wanted, a fractured Mana Leech suffix: the item holds Fire gems (the wanted family x10), the
    crafted prefix (whose family no pool mod has: it dilutes nothing) and three suffixes (the other side), five mods, so the reforge draws five,
    the most it ever draws here. Less Likely, Life wanted: the item holds the gem level and Lightning damage, the two other prefix families,
    so each is divided by 10, the most Life can gain. Each exact chance is under its room's bound, and the bound is not far above it (within 2.5 times)."""
    held = holdable(TOY, AMULET)
    shape = _shape((MANA_1,))
    worst = Item.build(
        TOY, base_id=AMULET, item_level=LEVEL, rarity=Rarity.RARE,
        mods=(_mod(MANA_1, fractured=True), _mod(FIRE_GEM), _mod(CRAFTED_DAMAGE), _mod(RESIST_1), _mod(COLD_RESIST)),
    )  # fmt: skip
    ab = Abstraction(TOY, Goal(LEAVES), AMULET, LEVEL, (MORE,), metamods=True)
    exact = _exact(ab, worst, MORE)[0]
    u = likelihood_bound(ab, MORE, shape, (0,), held, {P: 2, S: 2})[0]
    bare = _exact(ab, shape, MORE)[0]
    assert bare < exact <= u < Fraction(5, 2) * exact
    lean = Item.build(TOY, base_id=AMULET, item_level=LEVEL, rarity=Rarity.RARE, mods=(_mod(MANA_1, fractured=True), _mod(GEM), _mod(DAMAGE_1)))
    ab = Abstraction(TOY, Goal(LEAVES), AMULET, LEVEL, (LESS,), metamods=True)
    exact = _exact(ab, lean, LESS)[2]
    u = likelihood_bound(ab, LESS, shape, (2,), held, {P: 2, S: 0})[2]
    assert exact <= u < Fraction(5, 2) * exact


# ---- the table, through the planner's entry -------------------------------------------------------------------------------------------------

import test_planner_harvest_likelihood as hand  # noqa: E402


@pytest.fixture
def table_on(monkeypatch):
    """The offers' floors, and so the table, for a round of a few offers (the planner builds them from `MIN_OFFERS` offers); every table the
    planner builds is kept."""
    monkeypatch.setattr(_pattern_bound, "MIN_OFFERS", 1)
    monkeypatch.setattr(_plan, "MIN_OFFERS", 1)
    tables = []
    real = _pattern_bound.missing_mods_table
    monkeypatch.setattr(_pattern_bound, "missing_mods_table", lambda *a, **k: tables.append((a[0], real(*a, **k))) or tables[-1][1])
    return tables


def test_less_likely_through_the_entry_the_table_is_under_the_exact_cost_and_the_plan_proved(tmp_path, table_on):
    held = (GEM, DAMAGE_1, RESIST_1, COLD_RESIST)
    target = hand._target(tmp_path, (LIFE_1,), held)
    seen: list = []
    plan = hand._plan(target, seen)
    expected = hand.C / (1 - float(hand.Q_LIFE_OUT))
    assert plan.mean_remaining == pytest.approx(expected, rel=1e-9)
    assert seen[-1].lower == pytest.approx(expected, rel=1e-9)
    on = [(floors, table) for floors, table in table_on if table.off is None]
    assert on, [table.off for _f, table in table_on]
    for floors, table in on:
        assert table.start <= expected * (1 + 1e-9)


def test_more_likely_through_the_entry_the_table_is_under_the_exact_cost_and_the_plan_proved(tmp_path, table_on):
    held = (GEM, DAMAGE_1, RESIST_1, COLD_RESIST)
    wanted = (GEM, DAMAGE_1, LIFE_1)
    expected, _ = hand._best_value(frozenset(held), frozenset(wanted), hand.SEVEN)
    seen: list = []
    plan = hand._plan(hand._target(tmp_path, wanted, held, hand.TOY7), seen, hand.TOY7)
    assert plan.mean_remaining == pytest.approx(expected, rel=1e-9)
    assert seen[-1].lower == pytest.approx(expected, rel=1e-9)
    on = [(floors, table) for floors, table in table_on if table.off is None]
    assert on and all(table.start <= expected * (1 + 1e-9) for _floors, table in on)


# ---- the table on its own: the empty room's exact law and every state under the exact cost --------------------------------------------------


def _toy_floors(action_costs, leaves, fractured=(MANA_1,), restart=4.0):
    start = Item.build(TOY, base_id=AMULET, item_level=LEVEL, rarity=Rarity.RARE, mods=tuple(roll(m, fractured=True) for m in fractured))
    ab = Abstraction(TOY, Goal(leaves), AMULET, LEVEL, tuple(action for action, _ in action_costs))
    offers = [PricedOffer(Offer(action.label(), action, {action.label(): 1}), cost, ()) for action, cost in action_costs]
    offers.append(PricedOffer(Offer(RESTART, BuyStartItem(start), {}), restart, ()))
    patterns = [PatternOffer(action.label(), action, cost) for action, cost in action_costs] + [PatternOffer(RESTART, None, restart)]
    first = ab.compress(start)
    return ab, first, OfferFloors(ab, first, offers, start), patterns


@pytest.mark.parametrize(
    "leaves", [(Wanted(frozenset({GEM})),), (Wanted(frozenset({GEM})), Wanted(frozenset({RESIST_3})))], ids=["gems", "gems and resistance"]
)
def test_the_table_at_the_empty_start_is_the_exact_cost_with_the_reforges_alone_and_under_it_everywhere(leaves):
    """The two reforges and the restart from a rare amulet holding a fractured Mana Leech: the start is the empty room, where the law is exact,
    so the table's figure there is the exact cost when the best plan reforges from the empty room; at every state it is under the exact cost."""
    ab, first, floors, patterns = _toy_floors(((MORE, 2.5), (LESS, 2.5)), leaves)
    table = missing_mods_table(floors)
    exact = exact_values(ab, first, patterns)
    assert table.off is None
    assert all(table.lower(state) <= value * (1 + 1e-9) for state, value in exact.items())
    build = _missing_mods._Build(floors, None)
    build.prepare()
    assert len(build.bounded) == 2 and all(isinstance(d["law"], dict) and d["law"] for d in build.bounded)
    bare = sum(p for x, p in build.bounded[0]["law"].items() if x[1])  # the chance the More Likely passes some leaf at the empty room
    kernel = ab.kernel(first, MORE)
    assert bare == pytest.approx(float(sum(p for after, p in kernel.items() if any(st is Status.PASSING for st in after.status))), rel=1e-12)
    if len(leaves) == 1:
        assert table.start >= 0.7 * exact[first]  # 9.31 of 12.60; one u for every room gave 7.50 (three reforges' prices) before #1812
