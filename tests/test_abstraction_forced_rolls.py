"""A roll limit on a mod that an essence forces, a bench craft puts on or a fixed result adds or rerolls (#993).

Such a mod rolls its values in its range like a drawn one (claim `affix_pool.values_uniform_integers`: every modifier's stats roll uniform
integers; `essence.yaml` and `bench_craft.yaml` state no other rule for the forced and the crafted mod), so the kernel spreads it over its roll
law (`_rolls.roll_law`) as it spreads a drawn mod. Before #993 the kernel refused every such mod a roll limit named. Each kernel here is compared,
exactly, with the brute force over every concrete item with its values (`abstraction_rolls_oracle`, the tiny pool `TINY`), and the chance that
the limited leaf passes with the number worked by hand.
"""

import dataclasses
import itertools
from fractions import Fraction

import pytest
from abstraction_oracle import assert_same_distribution, compressed_distribution, finished_items
from abstraction_pool import CRAFTED, LEVEL, LIFE_1, LIFE_2, LIVES, RESIST_1, RESISTS
from abstraction_rolls_oracle import TINY, ToyDivine, reroll_values, rolled, tiny_item, with_new_values
from items_support import AMULET

from crafting_system.abstraction import Abstraction, Goal, Status, Wanted, reach_bound
from crafting_system.actions import Action, Adds, ChaosOrb, Finite, OutOfScopeError, Reads
from crafting_system.actions.outcomes import Outcomes
from crafting_system.items import Rarity

PASSING, BELOW = Status.PASSING, Status.BELOW
LIFE_3 = Wanted(LIVES, min_roll=(3,))  # Life 1 (1..4) passes at 3 and 4: one roll in two; Life 2 (5..8) always
LIFE_8 = Wanted(LIVES, min_roll=(8,))  # Life 1 never; Life 2 at 8 only: one roll in four
CRAFT_2 = Wanted(frozenset({CRAFTED}), min_roll=(2,))  # the crafted lock (1..2) passes at 2: one roll in two


@dataclasses.dataclass(frozen=True)
class ToyEssence(Action):
    """An essence of the tiny pool: a reroll that forces `forced` on the item, as `actions.essence` builds one (`Outcomes.reroll(forced=...)`)."""

    forced: str = LIFE_1

    def label(self, data=None) -> str:
        return f"Toy Essence of {self.forced}"

    def resources(self, data=None) -> dict[str, int]:
        return {f"Toy Essence of {self.forced}": 1}

    def reads(self, data) -> Reads:
        return Reads.nothing(block_invariant=True)

    def adds(self, data=None, item=None) -> Adds:
        return Adds.erasing(named=frozenset({self.forced}))

    def outcomes(self, data, item) -> Outcomes:
        return Outcomes.reroll(data, item, None, forced=data.mods[self.forced])


@dataclasses.dataclass(frozen=True)
class ToyFixed(Action):
    """A fixed result that puts `mod` on the item at its lowest values, crafted (a bench craft) or not (a fixed result's new tier)."""

    mod: str = CRAFTED
    crafted: bool = True

    def label(self, data=None) -> str:
        return f"Toy Fixed {self.mod}"

    def resources(self, data=None) -> dict[str, int]:
        return {"Toy Fixed Orb": 1}

    def reads(self, data) -> Reads:
        return Reads(junk=True, families=frozenset())

    def adds(self, data=None, item=None) -> Adds:
        return Adds(named=frozenset({self.mod}), crafted=self.crafted, draws=False)

    def outcomes(self, data, item):
        low = tuple(min(stat.min, stat.max) for stat in data.mods[self.mod].stats)
        return Finite(data, item, ((Fraction(1), item.add_mod(data, rolled(self.mod, *low, crafted=self.crafted))),))


@dataclasses.dataclass(frozen=True)
class ToyKeepAndReroll(Action):
    """A fixed result that keeps every mod and rolls the values of `mod` afresh (what an Orb of Dominance does to the Elevated mod it picks)."""

    mod: str = LIFE_1
    by_mod: bool = True  # it declares that it rolls values afresh (`Reads.rerolls_values`), so the state tells the rollable mods apart by id

    def label(self, data=None) -> str:
        return "Toy Keep And Reroll"

    def resources(self, data=None) -> dict[str, int]:
        return {"Toy Reroll Orb": 1}

    def reads(self, data) -> Reads:
        return Reads(junk=True, families=frozenset(), rerolls_values=self.by_mod)

    def adds(self, data=None, item=None) -> Adds:
        return Adds(named=frozenset(), draws=False)

    def outcomes(self, data, item):
        low = tuple(dataclasses.replace(entry, values=tuple(min(stat.min, stat.max) for stat in data.mods[entry.mod_id].stats)) if entry.mod_id == self.mod else entry for entry in item.mods)
        return Finite(data, item, ((Fraction(1), item.changed(data, mods=low)),), frozenset({self.mod}))


def build(goal: Goal, *actions) -> Abstraction:
    return Abstraction(TINY, goal, AMULET, LEVEL, actions, metamods=True)


def passing(kernel, leaf: int = 0) -> Fraction:
    return sum((chance for state, chance in kernel.items() if state.status[leaf] is PASSING), Fraction(0))


def essence_items(start, forced: str) -> list:
    """Every finished item of the toy essence on `start`: the reroll with the forced mod kept, then every mod but the fractured ones rolled,
    the forced mod included (the sampler rolls it: `Outcomes.sample`)."""
    kept = {entry.mod_id for entry in start.fractured_mods}
    result: dict = {}
    for item, chance in finished_items(TINY, start, None, forced=forced):
        for each_item, each in reroll_values(TINY, item, lambda entry: entry.mod_id not in kept):
            result[each_item] = result.get(each_item, Fraction(0)) + chance * each
    assert sum(result.values()) == 1
    return list(result.items())


STARTS = {
    "normal": lambda: tiny_item(rarity=Rarity.NORMAL),
    "rare": lambda: tiny_item(rolled(RESIST_1, 1)),
    "fractured_resist": lambda: tiny_item(rolled(RESIST_1, 2, fractured=True)),
}
GOALS = {
    "life_3": Goal((LIFE_3,)),
    "life_8": Goal((LIFE_8,)),
    "life_and_resist": Goal((LIFE_3, Wanted(RESISTS, min_roll=(2,)))),
}


# --- an essence's forced mod ------------------------------------------------------------------------------------


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("enabled", [(), (ToyDivine(),)], ids=["plain", "with_divine"])
def test_the_forced_mod_of_an_essence_rolls_its_values_and_the_kernel_is_exact(goal, start, enabled):
    essence = ToyEssence(LIFE_1)
    ab = build(GOALS[goal], essence, *enabled)
    item = STARTS[start]()
    expected = compressed_distribution(essence_items(item, LIFE_1), ab.compress)
    assert_same_distribution(ab.kernel(ab.compress(item), essence), expected)


def test_an_essence_forcing_a_mod_that_passes_at_half_its_rolls_passes_half_the_time():
    """Hand-worked: the forced Life 1 rolls 1..4 and the limit is 3, so 2 rolls in 4 pass; its family is taken, so no draw adds a Life mod."""
    ab = build(GOALS["life_3"], ToyEssence(LIFE_1))
    assert passing(ab.kernel(ab.compress(tiny_item(rarity=Rarity.NORMAL)), ToyEssence(LIFE_1))) == Fraction(1, 2)
    assert passing(ab.kernel(ab.compress(tiny_item(rarity=Rarity.NORMAL)), ToyEssence(LIFE_2))) == 1  # 5..8 against 3: every roll
    eight = build(GOALS["life_8"], ToyEssence(LIFE_2))
    assert passing(eight.kernel(eight.compress(tiny_item(rarity=Rarity.NORMAL)), ToyEssence(LIFE_2))) == Fraction(1, 4)  # 8 of 5..8


def test_the_bound_follows_the_rolls_of_the_forced_mod():
    """`reach_bound` read the forced mod at its low roll: Life 1 at 1 is BELOW, and the loose bound of the drawn mods alone is 0 (the Life family
    is taken), below the true chance of 1/2. It now reads each roll of the forced mod: exact is the kernel's chance, the loose one never below it."""
    essence = ToyEssence(LIFE_1)
    for goal in GOALS.values():
        ab = build(goal, essence)
        for make in STARTS.values():
            state = ab.compress(make())
            kernel = ab.kernel(state, essence)
            for size in range(1, len(goal.leaves) + 1):
                for subset in itertools.combinations(range(len(goal.leaves)), size):
                    want = sum((chance for after, chance in kernel.items() if all(after.status[i] is PASSING for i in subset)), Fraction(0))
                    assert reach_bound(ab, state, essence, subset, exact=True) == want
                    assert want <= reach_bound(ab, state, essence, subset) <= 1


def test_two_essences_whose_forced_mods_roll_alike_share_a_kernel_key_and_others_do_not():
    ab = build(GOALS["life_3"], ToyEssence(LIFE_1), ToyEssence(LIFE_2))
    state = ab.compress(tiny_item(rarity=Rarity.NORMAL))
    assert ab.kernel_key(state, ToyEssence(LIFE_1)) != ab.kernel_key(state, ToyEssence(LIFE_2))  # one passes at half its rolls, one at all


# --- a bench craft and a fixed result's new mod -------------------------------------------------------------------


@pytest.mark.parametrize("start", ["empty", "life"])
@pytest.mark.parametrize("enabled", [(), (ToyDivine(),)], ids=["plain", "with_divine"])
def test_a_crafted_mod_rolls_its_values_and_the_kernel_is_exact(start, enabled):
    craft = ToyFixed(CRAFTED, crafted=True)
    ab = build(Goal((CRAFT_2, LIFE_3)), craft, *enabled)
    item = tiny_item() if start == "empty" else tiny_item(rolled(LIFE_1, 3))
    kernel = ab.kernel(ab.compress(item), craft)
    result = craft.outcomes(TINY, item).components[0][1].retained
    expected = compressed_distribution(with_new_values(TINY, [(result, Fraction(1))], item), ab.compress)
    assert_same_distribution(kernel, expected)
    assert passing(kernel, 0) == Fraction(1, 2)  # hand-worked: 2 of 1..2


@pytest.mark.parametrize("goal", ["life_3", "life_8", "life_and_resist"])
def test_a_fixed_result_that_puts_an_ordinary_mod_on_rolls_it(goal):
    add = ToyFixed(LIFE_2, crafted=False)
    ab = build(GOALS[goal], add)
    item = tiny_item(rolled(RESIST_1, 1))
    result = add.outcomes(TINY, item).components[0][1].retained
    kernel = ab.kernel(ab.compress(item), add)
    assert_same_distribution(kernel, compressed_distribution(with_new_values(TINY, [(result, Fraction(1))], item), ab.compress))
    assert passing(kernel) == (Fraction(1, 4) if goal == "life_8" else 1)


# --- a kept mod a fixed result rolls afresh --------------------------------------------------------------------------


@pytest.mark.parametrize("value", [1, 3])
def test_a_kept_mod_that_a_fixed_result_rolls_afresh_spreads_over_its_law(value):
    """With the mods told apart by id (the action declares it rolls values), the kept Life 1 rolls 1..4 again: it passes 3 at one roll in two, whatever it held."""
    reroll = ToyKeepAndReroll(LIFE_1)
    ab = build(GOALS["life_3"], reroll)
    item = tiny_item(rolled(LIFE_1, value), rolled(RESIST_1, 1))
    kernel = ab.kernel(ab.compress(item), reroll)
    expected = compressed_distribution(reroll_values(TINY, item, lambda entry: entry.mod_id == LIFE_1), ab.compress)
    assert_same_distribution(kernel, expected)
    assert passing(kernel) == Fraction(1, 2)


def test_a_kept_mod_rolled_afresh_whose_slot_does_not_name_its_mod_is_still_out_of_scope():
    """Without an action that tells the rollable mods apart by id the slot of Life 1 is its family's kind, which does not say which Life mod it
    holds: the reroll has no law there."""
    reroll = ToyKeepAndReroll(LIFE_1, by_mod=False)
    ab = build(GOALS["life_3"], reroll)
    with pytest.raises(OutOfScopeError, match="rolls its value afresh"):
        ab.kernel(ab.compress(tiny_item(rolled(LIFE_1, 1), rolled(RESIST_1, 1))), reroll)


def test_a_goal_without_a_roll_limit_reads_the_forced_mod_as_before():
    essence = ToyEssence(LIFE_1)
    ab = build(Goal((Wanted(LIVES),)), essence)
    kernel = ab.kernel(ab.compress(tiny_item(rarity=Rarity.NORMAL)), essence)
    assert passing(kernel) == 1
    assert ab._splits_of(ab._prepared(ab.compress(tiny_item(rarity=Rarity.NORMAL)), essence))[0].rolls == ()


def test_the_chaos_orb_is_unchanged():
    ab = build(GOALS["life_3"], ChaosOrb())
    assert sum(ab.kernel(ab.compress(tiny_item(rolled(RESIST_1, 1))), ChaosOrb()).values()) == 1
