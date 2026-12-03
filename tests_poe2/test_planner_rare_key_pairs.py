"""The rare key's differential check (#1915): on many pairs of rares of one key, every action that acts on a rare and that the key
lets keep the smaller key (`POOL_ONLY_ON_A_RARE`: Exalted and Chaos in three tiers, Annulment; `READS_CRAFTED_AND_ITS_GROUPS`: the
Perfect and Corrupted essences, #1920) gives the same distribution over keys, or the same refusal.

The pairs are drawn, seeded (and in a sorted order, so the same in every process), at item level 82 on Tasalian Greaves
(`test_planner_entry.BOOTS`) for two goals: T1 (movement speed at the top tier) and reference craft 1 (`MOVEMENT_SPEED_BOOTS`), each
with and without the replacing essences of the dated snapshot offered. An item X is 1 to 6 mods, each drawn from the pool of the
item as it stands (a random tier of a random pool mod), one of them crafted half the time. Its partner Y holds, in place of each junk
mod of X, a mod of another junk group set of the same weights (a random tier of it), and half the time its crafted mark moved to a
random mod or taken off; a pair counts when the key says X and Y are one (a moved mark is one key only where the key drops the
mark, no replacing essence offered). #1896's checker ran such a check by hand (~1,440 pairs, no difference); this keeps it, at
1,440 pairs.
"""

import dataclasses
import random
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, PRICES, RUIN, RUIN_NAME, data, with_prices  # noqa: F401 (data: the fixture)
from test_planner_rare import BASE

from crafting_system_poe2.actions import Annulment, Chaos, Exalted, OrbTier, ReplaceWithEssence
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, Rarity, pool
from crafting_system_poe2.planner import offers_for
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import MOVEMENT_SPEED_BOOTS, Requirement, resolve_target

PAIRS = 360  # per goal and offer set: 4 x 360 = 1,440 pairs
T1 = dataclasses.replace(MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)),))
GOALS = {"T1": T1, "reference craft 1": MOVEMENT_SPEED_BOOTS}
ORBS = (*(orb(tier) for orb in (Exalted, Chaos) for tier in OrbTier), Annulment())


@pytest.fixture(scope="module")
def prices():
    return with_prices(load_price_file(PRICES), {RUIN_NAME: float(RUIN)})


def searched(data, prices, target, replacing):
    offers = [offer for offer in offers_for(data, BOOTS, prices).offered if replacing or not isinstance(offer.action, ReplaceWithEssence)]
    start = Item.build(data, BOOTS, target.item_level, Rarity.NORMAL)
    return Search(data, resolve_target(target, data), tuple(offers), start, BASE.exalted), [o.action for o in offers]


def random_rare(data, rng):
    item = Item.build(data, BOOTS, 82, Rarity.RARE)
    for _ in range(rng.randint(1, 6)):
        entries = sorted(pool(data, item).entries, key=lambda entry: entry.mod_id)
        if not entries:
            break
        item = dataclasses.replace(item, mods=(*item.mods, ExplicitMod(rng.choice(entries).mod_id)))
    if rng.random() < 0.5:
        crafted = rng.randrange(len(item.mods))
        item = dataclasses.replace(item, mods=tuple(dataclasses.replace(m, crafted=i == crafted) for i, m in enumerate(item.mods)))
    return item


def partner(data, key, item, rng, by_weights, mods_of):
    """Y for X (see the module docstring), or None when no swap is possible."""
    held = {tuple(sorted(data.mods[mod.mod_id].groups)) for mod in item.mods}

    def junk_when(groups, crafted):  # whether the key holds a slot of `groups` as junk (`Keying.__call__`)
        return groups in key.junk and (groups not in key.read or (crafted and groups in key.read_free))

    mods, swapped = [], False
    for mod in item.mods:
        groups = tuple(sorted(data.mods[mod.mod_id].groups))
        choices = []
        if junk_when(groups, mod.crafted):
            choices = [
                other
                for other in by_weights[key.junk[groups]]
                if other != groups and other not in held and other in mods_of and junk_when(other, mod.crafted)
            ]
        if choices:
            other = rng.choice(choices)
            held.add(other)
            mods.append(ExplicitMod(rng.choice(mods_of[other]), crafted=mod.crafted))
            swapped = True
        else:
            mods.append(mod)
    if rng.random() < 0.5:  # the crafted mark moved to a random mod, or taken off
        target = rng.randrange(len(mods) + 1)
        mods = [dataclasses.replace(m, crafted=i == target) for i, m in enumerate(mods)]
        swapped = True
    if not swapped:
        return None
    try:
        return Item.build(data, BOOTS, 82, Rarity.RARE, mods)
    except ItemError:
        return None


def by_key(data, key, item, action):
    reason = action.refusal(data, item)
    if reason is not None:
        return reason
    found: dict = {}
    for outcome in action.outcomes(data, item, key.meets):
        state = key(outcome.item)
        found[state] = found.get(state, Fraction(0)) + outcome.probability
    return found


@pytest.mark.parametrize("replacing", [False, True], ids=["orbs", "with replacing essences"])
@pytest.mark.parametrize("goal", GOALS)
def test_pairs_of_one_key_give_every_rare_action_the_same_outcomes_by_key(data, prices, goal, replacing):
    search, offered = searched(data, prices, GOALS[goal], replacing)
    key = search.key
    assert key.reader is None and key.crafted is replacing
    actions = (*ORBS, *(action for action in offered if isinstance(action, ReplaceWithEssence)))
    assert any(isinstance(action, ReplaceWithEssence) for action in actions) is replacing
    by_weights: dict = {}
    for groups, weights in sorted(key.junk.items()):  # sorted: the key's dict order follows the hash seed
        by_weights.setdefault(weights, []).append(groups)
    start = pool(data, Item.build(data, BOOTS, 82, Rarity.RARE))
    mods_of: dict = {}
    for entry in sorted(start.entries, key=lambda entry: entry.mod_id):
        mods_of.setdefault(tuple(sorted(data.mods[entry.mod_id].groups)), []).append(entry.mod_id)
    rng = random.Random(f"1915 {goal} {replacing}")
    pairs = tries = 0
    while pairs < PAIRS:
        tries += 1
        assert tries < 20 * PAIRS, f"only {pairs} pairs in {tries} tries"
        first = random_rare(data, rng)
        second = partner(data, key, first, rng, by_weights, mods_of)
        if second is None or key(first) != key(second):
            continue
        for action in actions:
            assert by_key(data, key, first, action) == by_key(data, key, second, action), (action.name, first.mods, second.mods)
        pairs += 1
