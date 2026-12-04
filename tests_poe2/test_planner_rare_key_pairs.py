"""The rare key's differential check (#1915): on many pairs of rares of one key, every action that acts on a rare and that the key
lets keep the smaller key (`POOL_ONLY_ON_A_RARE`: Exalted and Chaos in three tiers, Annulment; `READS_CRAFTED_AND_ITS_GROUPS`: the
Perfect and Corrupted essences, #1920) gives the same distribution over keys, or the same refusal.

The pairs are drawn, seeded (and in a sorted order, so the same in every process), at item level 82 on Tasalian Greaves
(`test_planner_entry.BOOTS`) for two goals: T1 (movement speed at the top tier) and reference craft 1 (`MOVEMENT_SPEED_BOOTS`), each
with and without the replacing essences of the dated snapshot offered. An item X is 1 to 6 mods, each drawn from the pool of the
item as it stands (a random tier of a random pool mod), one of them crafted half the time. Its partner Y holds, in place of each junk
mod of X, a mod of another junk group set of the same weights (a random tier of it), half the time in place of each other mod
another mod of its groups that meets the same requirements (#1988: on a wand, another element's spell damage prefix, which adds
other tags), and half the time its crafted mark moved to a random mod or taken off; a pair counts when the key says X and Y are one
(a moved mark is one key only where the key drops the mark, no replacing essence offered). #1896's checker ran such a check by hand
(~1,440 pairs, no difference); this keeps it, at 1,440 pairs. #1988 adds an Attuned Wand of the pinned export, where explicit mods
add tags that refuse mods of other groups, for two goals, at 180 pairs each. #2015 adds the side omens of the rare orbs (Exalted with
Sinistral, Dextral and Greater Exaltation and Greater with a side, Chaos with Sinistral and Dextral Erasure, Annulment with
Sinistral and Dextral Annulment, every tier), offered as the planner offers them, for the two goals at 90 pairs each (the Greater omen makes each pair dear).
#2034 adds the Fracturing Orb: for the two goals at 180 pairs each, X has one mod fractured half the time (Y the mod in its place),
and the Fracturing Orb and every rare orb (with its side omens) give X and Y the same outcomes by key: a fractured junk mod is a
`Junk` with the fractured mark, and a Fracturing Orb that fractures a junk mod of X and the junk mod in its place on Y leaves one key. #2025 adds desecration
as the planner offers it on the Greaves (the Preserved and Ancient Ribs alone and with each Necromancy omen, the Orb of Annulment with
Omen of Light, and the reveal, compared by the distribution over the sets of keys its shown options lead to, `Reveal.choices`), on
pairs given the same unrevealed slot (of either floor) or the same desecrated mark, for the two goals at 90 pairs each, and with the
Fracturing Orb and its fractured mods too (both junk marks present), at 90 pairs each.
"""

import dataclasses
import random
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, PRICES, RUIN, RUIN_NAME, data, with_prices  # noqa: F401 (data: the fixture)
from test_planner_rare import BASE

from crafting_system_poe2.abstraction import Keying
from crafting_system_poe2.actions import (
    AnnulDesecrated, Annulment, Chaos, Desecrate, Exalted, Fracture, OrbTier, ReplaceWithEssence, Reveal,
)  # fmt: skip
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, Rarity, Side, pool
from crafting_system_poe2.planner import offers_for
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import MOVEMENT_SPEED_BOOTS, Requirement, resolve_target

PAIRS = 360  # per goal and offer set: 4 x 360 = 1,440 pairs
T1 = dataclasses.replace(MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)),))
GOALS = {"T1": T1, "reference craft 1": MOVEMENT_SPEED_BOOTS}
ORBS = (*(orb(tier) for orb in (Exalted, Chaos) for tier in OrbTier), Annulment())
OMEN_ORBS = (
    *(Exalted(tier, side, greater) for tier in OrbTier for side in (None, *Side) for greater in (False, True) if side or greater),
    *(Chaos(tier, side) for tier in OrbTier for side in Side),
    *(Annulment(side) for side in Side),
)


@pytest.fixture(scope="module")
def prices():
    return with_prices(load_price_file(PRICES), {RUIN_NAME: float(RUIN)})


def searched(data, prices, target, replacing, fracturing=False, desecration=False):
    offers = offers_for(data, BOOTS, prices, replacing_essences=replacing, fracturing=fracturing, desecration=desecration).offered
    start = Item.build(data, BOOTS, target.item_level, Rarity.NORMAL)
    return Search(data, resolve_target(target, data), tuple(offers), start, BASE.exalted), [o.action for o in offers]


def random_rare(data, rng, base=BOOTS, fractured=False):
    """A random rare (see the module docstring); with `fractured`, one of its mods fractured half the time (#2034)."""
    item = Item.build(data, base, 82, Rarity.RARE)
    for _ in range(rng.randint(1, 6)):
        entries = sorted(pool(data, item).entries, key=lambda entry: entry.mod_id)
        if not entries:
            break
        item = dataclasses.replace(item, mods=(*item.mods, ExplicitMod(rng.choice(entries).mod_id)))
    if rng.random() < 0.5:
        crafted = rng.randrange(len(item.mods))
        item = dataclasses.replace(item, mods=tuple(dataclasses.replace(m, crafted=i == crafted) for i, m in enumerate(item.mods)))
    if fractured and rng.random() < 0.5:
        chosen = rng.randrange(len(item.mods))
        item = dataclasses.replace(item, mods=tuple(dataclasses.replace(m, fractured=i == chosen) for i, m in enumerate(item.mods)))
    return item


def partner(data, key, item, rng, by_weights, mods_of, base=BOOTS):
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
        same = [
            other for other in mods_of.get(groups, ()) if other != mod.mod_id and key.meets(other) == key.meets(mod.mod_id)
        ]
        if choices:
            other = rng.choice(choices)
            held.add(other)
            mods.append(ExplicitMod(rng.choice(mods_of[other]), crafted=mod.crafted, fractured=mod.fractured))
            swapped = True
        elif same and rng.random() < 0.5:  # an explicit slot: another mod of its groups meeting the same requirements (#1988)
            mods.append(ExplicitMod(rng.choice(same), crafted=mod.crafted, fractured=mod.fractured))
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
        return Item.build(data, base, 82, Rarity.RARE, mods)
    except ItemError:
        return None


def by_key(data, key, item, action):
    reason = action.refusal(data, item)
    if reason is not None:
        return reason
    found: dict = {}
    if isinstance(action, Reveal):  # the player's choice: the sets of keys shown, each with its chance (#2025)
        for options, probability in action.choices(data, item, key.meets):
            shown = frozenset(key(option) for option in options)
            found[shown] = found.get(shown, Fraction(0)) + probability
        return found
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
    check_pairs(data, key, actions, BOOTS, f"1915 {goal} {replacing}")


@pytest.mark.parametrize("goal", GOALS)
def test_pairs_of_one_key_give_every_side_omen_orb_the_same_outcomes_by_key(data, prices, goal):
    """#2015: the orbs with their side omens stay in `POOL_ONLY_ON_A_RARE` (the key's module docstring says why); every one of them,
    offered by the planner, gives two rares of one key the same distribution over keys, or the same refusal."""
    search, offered = searched(data, prices, GOALS[goal], False)
    assert set(OMEN_ORBS) <= set(offered) and search.key.reader is None
    check_pairs(data, search.key, OMEN_ORBS, BOOTS, f"2015 {goal}", count=PAIRS // 4)


DESECRATION = (
    *(Desecrate(bone, omen) for bone in ("Preserved Rib", "Ancient Rib") for omen in (None, "Omen of Sinistral Necromancy", "Omen of Dextral Necromancy")),
    AnnulDesecrated(), Reveal(), Reveal(True),
)  # fmt: skip


def desecrated(data, rng):
    """A change made to both items of a pair alike (#2025): an unrevealed slot on a free side with either floor, the desecrated mark
    on the mod at one place, or nothing."""
    pick, side, floor, place = rng.random(), rng.choice(list(Side)), rng.choice((None, 40)), rng.randrange(6)

    def change(item):
        if pick < 0.45 and item.free(data, side) > 0:
            return dataclasses.replace(item, unrevealed=(side,), unrevealed_floor=floor)
        if pick < 0.75 and place < len(item.mods):
            if item.mods[place].fractured:  # a desecrated mod is never fractured (`fracturing_orb.not_desecrated`)
                return item
            mods = [dataclasses.replace(m, crafted=False, desecrated=i == place) for i, m in enumerate(item.mods)]
            return dataclasses.replace(item, mods=tuple(mods))
        return item

    return change


@pytest.mark.parametrize("goal", GOALS)
def test_pairs_of_one_key_give_desecration_the_same_outcomes_by_key(data, prices, goal):
    """#2025: the bones, Light and the reveal stay in `POOL_ONLY_ON_A_RARE` with the key's cuts (its module docstring says why)."""
    search, offered = searched(data, prices, GOALS[goal], False, desecration=True)
    assert set(DESECRATION) <= set(offered) and search.key.reader is None and 40 in search.key.floors
    used = check_pairs(data, search.key, DESECRATION, BOOTS, f"2025 {goal}", count=PAIRS // 4, change=True)
    assert used[Reveal()] >= PAIRS // 24 and used[AnnulDesecrated()] >= PAIRS // 24  # each acted on a fair share of the 90 pairs


@pytest.mark.parametrize("goal", GOALS)
def test_pairs_of_one_key_give_desecration_and_the_fracturing_orb_the_same_outcomes_by_key(data, prices, goal):
    """#2025 with #2034: both offered, the key holds a junk mod's desecrated and fractured marks together (`Junk`); on pairs of one key
    with a fractured mod half the time and a desecration change alike, desecration, the Fracturing Orb and the rare orbs give the same
    outcomes by key."""
    search, offered = searched(data, prices, GOALS[goal], False, fracturing=True, desecration=True)
    assert set(DESECRATION) <= set(offered) and Fracture() in offered and search.key.reader is None
    actions = (*DESECRATION, Fracture(), *ORBS)
    used = check_pairs(data, search.key, actions, BOOTS, f"2025+2034 {goal}", count=PAIRS // 4, fractured=True, change=True)
    assert all(used[action] for action in (Reveal(), AnnulDesecrated(), Fracture()))


@pytest.mark.parametrize("goal", GOALS)
def test_pairs_of_one_key_give_the_fracturing_orb_the_same_outcomes_by_key(data, prices, goal):
    """#2034: the Fracturing Orb, offered by the planner, stays in `POOL_ONLY_ON_A_RARE` (the key's module docstring says why); on
    pairs of one key, a fractured mod among them half the time, it and every rare orb give the same outcomes by key."""
    search, offered = searched(data, prices, GOALS[goal], False, fracturing=True)
    assert Fracture() in offered and search.key.reader is None
    actions = (Fracture(), *ORBS, *OMEN_ORBS)
    used = check_pairs(data, search.key, actions, BOOTS, f"2034 {goal}", count=PAIRS // 2, fractured=True)
    assert used[Fracture()] >= PAIRS // 12  # the orb acted (was not refused) on a fair share of the pairs (43 and more of 180)


def check_pairs(data, key, actions, base, seed, count=PAIRS, fractured=False, change=False):
    """`count` pairs of rares of `base` (item level 82) of one key, each giving every action of `actions` the same outcomes by key;
    with `change`, each pair given one change of `desecrated` alike; returns how many pairs each action acted on (was not refused)."""
    used = dict.fromkeys(actions, 0)
    by_weights: dict = {}
    for groups, weights in sorted(key.junk.items()):  # sorted: the key's dict order follows the hash seed
        by_weights.setdefault(weights, []).append(groups)
    start = pool(data, Item.build(data, base, 82, Rarity.RARE))
    mods_of: dict = {}
    for entry in sorted(start.entries, key=lambda entry: entry.mod_id):
        mods_of.setdefault(tuple(sorted(data.mods[entry.mod_id].groups)), []).append(entry.mod_id)
    rng = random.Random(seed)
    pairs = tries = 0
    while pairs < count:
        tries += 1
        assert tries < 20 * count, f"only {pairs} pairs in {tries} tries"
        first = random_rare(data, rng, base, fractured)
        second = partner(data, key, first, rng, by_weights, mods_of, base)
        if second is not None and change:
            made = desecrated(data, rng)
            first, second = made(first), made(second)
        if second is None or key(first) != key(second):
            continue
        for action in actions:
            found = by_key(data, key, first, action)
            assert found == by_key(data, key, second, action), (action.name, first.mods, second.mods)
            used[action] += not isinstance(found, str)
        pairs += 1
    return used


WAND = "Metadata/Items/Weapons/OneHandWeapons/Wands/FourWand3"  # Attuned Wand
WAND_GOALS = {"cast speed": ("IncreasedCastSpeed",), "ignite chance": ("IgniteChanceIncrease",)}


@pytest.mark.parametrize("goal", WAND_GOALS)
def test_on_a_wand_pairs_of_one_key_give_every_rare_orb_the_same_outcomes_by_key(pinned_export, goal):
    """#1988: on an Attuned Wand (pinned export) the spell damage prefixes, the spell gem levels and the ignite, freeze and shock
    suffixes add tags that refuse each other across mod groups (`mod_weight.explicit_mods_add_tags`). The goal is one mod group
    (any tier of it meets it); the key's junk must leave those groups out, and its slots hold the tags their mods add."""
    data = pinned_export
    start = Item.build(data, WAND, 82, Rarity.NORMAL)
    wanted = WAND_GOALS[goal]
    key = Keying.of(data, start, lambda mod_id: (0,) if data.mods[mod_id].groups == wanted else (), ORBS)
    assert key.reader is None and key.junk
    check_pairs(data, key, ORBS, WAND, f"1988 {goal}", count=PAIRS // 2)
