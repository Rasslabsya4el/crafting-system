"""The walk's cost per state (#2080): the key kept per mod, the integer sums of the outcomes' weights, the kept hash of a state and the
one item per reveal option give the same states and the same integer weights as the code before them, which these tests rebuild
(`old_key`, `old_weights`) and compare over every state of a whole search with desecration, and on hand figures.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves; the dated snapshot without its `bases`).
"""

import dataclasses
import pickle
from dataclasses import replace
from fractions import Fraction

import pytest
from test_planner_entry import data  # noqa: F401 (data: the fixture)
from test_planner_price_bound import SMALL_RARE
from test_planner_rare import BASE, SPEED_1, snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system_poe2.abstraction import Junk, State, state_of
from crafting_system_poe2.actions import ActionRefused, Chaos, Reveal, floor_of
from crafting_system_poe2.actions.draw import draws
from crafting_system_poe2.actions.rare import removable, removal_side, without
from crafting_system_poe2.items import ExplicitMod, GroupConflictError, Item, LimitRaise, Quality, Rarity, Side
from crafting_system_poe2.planner import offers_for
from crafting_system_poe2.planner.search import Search, _reduced, _weights
from crafting_system_poe2.targets import resolve_target


def old_key(keying, item):
    """The key as `Keying.__call__` made it before #2080: `state_of`'s state, then on a rare each slot kept or made `Junk`, sorted."""
    state = state_of(item, keying.data, keying.meets)
    if keying.reader is not None or item.rarity is not Rarity.RARE:
        return state
    slots, junk = [], []
    for slot in state.slots:
        weights = keying.junk.get(slot.groups)
        if weights is not None and slot.groups in keying.read and not (slot.crafted and slot.groups in keying.read_free):
            weights = None
        if weights is None:
            slots.append(slot if keying.crafted else replace(slot, crafted=False))
        else:
            junk.append(Junk(slot.side, weights, keying.crafted and slot.crafted, desecrated=slot.desecrated, fractured=slot.fractured))
    return replace(state, slots=tuple(sorted(slots)), junk=tuple(sorted(junk)))


def old_weights(search, item, action):
    """An action's integer weights as before #2080: each outcome's `Fraction` summed per state, then `_weights`; a reveal's, the
    player keeping one of the distinct results a set shows at random (`choice.Choice.at_random`)."""
    if isinstance(action, Reveal):
        found = {}
        for shown, probability in action.choices(search.data, item, search.lump):
            keys = dict.fromkeys(old_key(search.key, option) for option in shown)  # two options of one key are one result
            for key in keys:
                found[key] = found.get(key, Fraction(0)) + probability / len(keys)
        return _weights(found)
    grouped = {}
    for outcome in action.outcomes(search.data, item, search.lump):
        key = old_key(search.key, outcome.item)
        grouped[key] = grouped.get(key, Fraction(0)) + outcome.probability
    return _weights(grouped)


@pytest.mark.parametrize("target", [SMALL_RARE, SPEED_1])
def test_every_state_and_every_weight_of_a_whole_search_are_the_old_ones(data, snapshot, target):
    """Every state the whole search with desecration builds: its key is `old_key`'s, and each action's weights (states and integers,
    in order) are `old_weights`'s."""
    goal = resolve_target(target, data)
    offers = offers_for(data, goal.base_id, snapshot, desecration=True).offered
    start = Item.build(data, goal.base_id, target.item_level, Rarity.NORMAL)
    search = Search(data, goal, offers, start, BASE.exalted)
    frontier, seen, compared = [search.start], {search.start}, 0
    while frontier:
        state = frontier.pop()
        if search.is_goal(state):
            continue
        item = search.item_of[state]
        assert search.key(item) == old_key(search.key, item)
        moves = search.moves(state)
        legal = []
        for offer in offers:
            try:
                legal.append((offer, old_weights(search, item, offer.action)))
            except ActionRefused:
                continue
        assert [weights for _, _, weights in moves] == [weights for _, weights in legal]
        compared += len(moves)
        for _, _, weights in moves:
            for following, _ in weights:
                if following not in seen:
                    seen.add(following)
                    frontier.append(following)
    assert compared > 1000 and len(seen) > 100


def test_integer_sums_over_one_denominator_reduce_to_the_least_one():
    """1/6, 1/3 and 1/2 over 12 are 2, 4 and 6, reduced by 2 to 1, 2 and 3: `_weights` of the fractions (least denominator 6).
    1/4 twice on one state and 1/2 on another, over 8: 2 + 2 and 4, reduced to 1 and 1, as `_weights` of 1/2 and 1/2."""
    a, b, c = (State(rarity, ()) for rarity in (Rarity.NORMAL, Rarity.MAGIC, Rarity.RARE))  # three distinct keys
    assert _reduced({a: 2, b: 4, c: 6}) == ((a, 1), (b, 2), (c, 3)) == _weights({a: Fraction(1, 6), b: Fraction(1, 3), c: Fraction(1, 2)})
    assert _reduced({a: 2 + 2, b: 4}) == ((a, 1), (b, 1)) == _weights({a: Fraction(1, 2), b: Fraction(1, 2)})


def test_a_states_kept_hash_is_its_fields_and_is_not_pickled():
    """Two equal states hash alike whichever was hashed first; a pickled state comes back equal, with no hash kept (a string's
    hash differs from one process to another)."""
    first, second = State(Rarity.RARE, (), ("prefix",)), State(Rarity.RARE, (), ("prefix",))
    assert hash(first) == hash(second) and first == second
    back = pickle.loads(pickle.dumps(first))
    assert back == first and back._hash is None and hash(back) == hash(first)


def test_a_repeated_mod_is_named_the_least_first():
    """Mods Z, Y, Z, Y: the item is refused naming Y, the least repeated id, as the count of each id named it before #2080."""
    with pytest.raises(GroupConflictError, match="mod Y is on the item twice"):
        Item("any base", 1, Rarity.RARE, tuple(ExplicitMod(mod_id) for mod_id in "ZYZY"))


def old_chaos(data, item, action, lump):
    """A Chaos Orb's outcomes as before #2080: a `Fraction` a draw, summed per item."""
    removals = removable(item)
    if action.omen is not None:
        removals = tuple(removed for removed in removals if removal_side(data, removed) is action.omen)
    parts = {}
    for removed in removals:
        left = without(item, removed)
        found = draws(data, left, floor_of("chaos_orb", action.tier), lump)
        total = sum(weight for _, weight in found)
        for mod_id, weight in found:
            made = replace(left, mods=(*left.mods, ExplicitMod(mod_id)))
            parts[made] = parts.get(made, Fraction(0)) + Fraction(weight, total * len(removals))
    return [(made, probability) for made, probability in parts.items()]


def test_a_chaos_orbs_outcomes_are_the_old_fraction_sums(data, snapshot):
    """On every rare item of the whole search of `SPEED_1` with desecration, each offered Chaos Orb's outcomes (items, in order, and
    exact probabilities) are the old per-draw `Fraction` sums."""
    goal = resolve_target(SPEED_1, data)
    offers = offers_for(data, goal.base_id, snapshot, desecration=True).offered
    chaos = [offer.action for offer in offers if isinstance(offer.action, Chaos)]
    search = Search(data, goal, offers, Item.build(data, goal.base_id, SPEED_1.item_level, Rarity.NORMAL), BASE.exalted)
    frontier, seen, compared = [search.start], {search.start}, 0
    while frontier:
        state = frontier.pop()
        if search.is_goal(state):
            continue
        item = search.item_of[state]
        for action in chaos:
            try:
                found = action.outcomes(data, item, search.lump)
            except ActionRefused:
                continue
            assert [(outcome.item, outcome.probability) for outcome in found] == old_chaos(data, item, action, search.lump)
            compared += 1
        for _, _, weights in search.moves(state):
            for following, _ in weights:
                if following not in seen:
                    seen.add(following)
                    frontier.append(following)
    assert compared > 50


def test_with_mods_is_replace_on_every_field():
    """`Item.with_mods` passes every field of `Item` (a field added later fails here) and gives `replace(item, mods=...)`."""
    assert [field.name for field in dataclasses.fields(Item)] == [
        "base_id", "item_level", "rarity", "mods", "implicits", "quality", "unrevealed", "corrupted", "sanctified", "mirrored",
        "raised", "unrevealed_floor",
    ]  # fmt: skip
    item = Item("any base", 70, Rarity.RARE, (ExplicitMod("A"),), ("I",), Quality(20), (Side.SUFFIX,), True, True, True,
                LimitRaise(prefix=1), 40)  # fmt: skip
    mods = (ExplicitMod("B", crafted=True), ExplicitMod("A"))
    assert item.with_mods(mods) == replace(item, mods=mods)
