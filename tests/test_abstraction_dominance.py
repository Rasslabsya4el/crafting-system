"""The influence crafts in the compressed state: influenced mods told apart, Elevated tiers (ticket #155, ADR-0030, ADR-0019).

The data is the Contract Helmet of `influence_support.py` cut down to the influence mods and a few ordinary ones, plus a family that holds ordinary and
influence mods together (the real data has 268 such families of 358 with an influence mod), an Elevated mod of it, and a mod that is ordinary until the
item gets the Elder influence.

* layer 1 (ADR-0019): for every concrete item that the Orb of Dominance, the influenced Exalted Orbs, the beast recipes and the Awakener's Orb reach from
  several starts, the kernel of the item's state equals the finished items of the action on it, compressed one by one and added up exactly
  (`abstraction_b2_support.check_layer_1`), for goals that name influence mods, their Elevated versions and a tier of a mixed family;
* the Elevated tier: a top-tier mod becomes its Elevated version in the state, an Elevated mod stays one, and a requirement of the best tier is met by it
  (a tier leaf accepts the Elevated version of each mod it accepts, #1225);
* what the state holds: an influence mod is the kind `$<mod id>` (also when its family holds ordinary mods), an ordinary mod of that family is not, and an
  item with no influence has the states it had;
* a mod that becomes an influence mod when the item gets an influence is read again by the kept slot (`Abstraction._reread`).
"""

import dataclasses
from fractions import Fraction

import pytest
from abstraction_b2_support import check_layer_1, closure, real_graph
from abstraction_oracle import assert_same_distribution, compressed_distribution
from abstraction_rolls_oracle import reroll_values
from influence_support import (
    ELDER_P,
    ELDER_P_MAVEN,
    ELDER_S,
    ELDER_S_MAVEN,
    ELEVATED,
    HELMET,
    HUNTER_S,
    INFLUENCE_DATA,
    OLD,
    P1,
    P2,
    P3,
    P3_MAVEN,
    PLAIN,
    S1,
    S2,
    S2_MAVEN,
    helmet,
    roll,
)

from crafting_system.abstraction import Abstraction, Goal, Status, Wanted
from crafting_system.actions import (
    AnnulmentOrb,
    AwakenersOrb,
    BeastInfluenceRecipe,
    InfluencedExaltedOrb,
    NotApplicableError,
    OrbOfDominance,
    OutOfScopeError,
)
from crafting_system.actions.pool import tiers_of
from crafting_system.data import Weight
from crafting_system.data.elevated import ElevatedMods
from crafting_system.items import Influence, Rarity, accepted_by_tier, tiers

SHAPER, ELDER = Influence.SHAPER, Influence.ELDER
LEVEL = 84
LOCK_SUFFIXES = "DexMasterItemGenerationCannotChangeSuffixes"  # a crafted prefix: the suffixes cannot be changed
LOCK_PREFIXES = "StrMasterItemGenerationCannotChangePrefixes"  # a crafted suffix: the prefixes cannot be changed

# a prefix family with an ordinary mod and two Shaper mods, as the real data has them; the Elevated version of its best Shaper mod
MIXED = "ContractHelmetMixed"
MIX_O, MIX_S1, MIX_S2, MIX_S2_MAVEN = "ContractHelmetMixedO1", "ContractHelmetMixedS1", "ContractHelmetMixedS2", "ContractHelmetMixedS2Maven"
ODD = "ContractHelmetOdd1"  # a suffix with the Elder tag before the default one: ordinary on a plain item, an Elder mod (weight 0) once the item is Elder
ELEVATED_ALL = (*ELEVATED, (MIX_S2, MIX_S2_MAVEN))


def build_data():
    base = INFLUENCE_DATA.mods
    template, suffix_template = base[PLAIN], base[S1]

    def prefix(mod_id, level, weights):
        return dataclasses.replace(
            template, id=mod_id, name="Mixed", type=MIXED, families=(MIXED,), required_level=level, spawn_weights=weights, generation_weights=()
        )

    mods = {
        MIX_O: prefix(MIX_O, 1, (Weight("helmet", 1000), Weight("default", 0))),
        MIX_S1: prefix(MIX_S1, 68, (Weight("helmet_shaper", 300), Weight("default", 0))),
        MIX_S2: prefix(MIX_S2, 80, (Weight("helmet_shaper", 200), Weight("default", 0))),
    }
    mods[MIX_S2_MAVEN] = dataclasses.replace(
        mods[MIX_S2], id=MIX_S2_MAVEN, name="Elevated Mixed", type=MIXED + "Maven", required_level=90, spawn_weights=(Weight("helmet_shaper", 0), Weight("default", 0))
    )
    mods[ODD] = dataclasses.replace(
        suffix_template, id=ODD, name="Odd", type="ContractHelmetOdd", families=("ContractHelmetOdd",), required_level=1,
        spawn_weights=(Weight("helmet_elder", 0), Weight("default", 800)), generation_weights=(),
    )
    keep = {
        PLAIN, P1, P2, P3, S1, S2, OLD, ELDER_S, ELDER_P, HUNTER_S, P3_MAVEN, S2_MAVEN, ELDER_S_MAVEN, ELDER_P_MAVEN, LOCK_SUFFIXES, LOCK_PREFIXES,
    }
    return dataclasses.replace(INFLUENCE_DATA, mods={**{mod_id: base[mod_id] for mod_id in keep}, **mods})


DATA = build_data()
DOMINANCE = OrbOfDominance(elevated=ELEVATED_ALL)
EXALTED = (InfluencedExaltedOrb(SHAPER), InfluencedExaltedOrb(ELDER))
RECIPES = (BeastInfluenceRecipe(SHAPER), BeastInfluenceRecipe(ELDER))
AWAKENERS = (AwakenersOrb(HELMET, LEVEL, ELDER, ELDER_S), AwakenersOrb(HELMET, LEVEL, SHAPER, P3))

TOP_PREFIX = Wanted(frozenset({P3, P3_MAVEN}))  # the best Shaper prefix, or the Elevated one
SHAPER_SUFFIX = Wanted(frozenset({S2, S2_MAVEN}))
ELDER_SUFFIX = Wanted(frozenset({ELDER_S, ELDER_S_MAVEN}))
# tier 1 of the mixed family: the best Shaper mod, or its Elevated version, which has no natural tier but is better (#1225, ADR-0030): a tier
# leaf accepts the Elevated version of each mod it accepts. `test_a_top_tier_mod_becomes_its_elevated_version_and_that_still_meets_a_tier_leaf`
# reads this `tier_ok` from the one tier rule (`items.tiers.accepted_by_tier`).
MIXED_BEST = Wanted(frozenset({MIX_S1, MIX_S2, MIX_S2_MAVEN}), min_tier=1, tier_ok=frozenset({MIX_S2, MIX_S2_MAVEN}))
GOAL = Goal((TOP_PREFIX, SHAPER_SUFFIX, ELDER_SUFFIX, MIXED_BEST))


def rolled(mod_id: str, tier: int | None = None, **flags):
    """A mod at the tier of its table (that of the item's influences: the tests below give each item the tier it has there)."""
    return roll(mod_id, tier, DATA, **flags)


def item(*mods, influences=(), rarity=Rarity.RARE, **fields):
    return helmet(*mods, level=LEVEL, rarity=rarity, data=DATA, influences=frozenset(influences), **fields)


def ability(actions, goal=GOAL, **options) -> Abstraction:
    return Abstraction(DATA, goal, HELMET, LEVEL, actions, **options)


def starts() -> dict:
    return {
        "two_shaper": item(rolled(P1, 3), rolled(S1, 2), influences={SHAPER}),
        "three": item(rolled(P2, 2), rolled(S1, 2), rolled(ELDER_S, 1), influences={SHAPER, ELDER}),
        "top_and_elevated": item(rolled(P3, 1), rolled(S2_MAVEN, 1), rolled(PLAIN, 1), influences={SHAPER}),
        "mixed_both": item(rolled(MIX_O, 3), rolled(S1, 2), rolled(P1, 3), influences={SHAPER}),
        "mixed_shaper": item(rolled(MIX_S1, 2), rolled(S1, 2), rolled(PLAIN, 1), influences={SHAPER}),
        "mixed_top": item(rolled(MIX_S2, 1), rolled(S1, 2), rolled(ELDER_S, 1), influences={SHAPER, ELDER}),
        "plain": item(rolled(PLAIN, 1), rolled(MIX_O, 3)),
        "elder_one": item(rolled(PLAIN, 1), rolled(ELDER_P, 1), influences={ELDER}),
        "odd": item(rolled(ODD, 1), rolled(PLAIN, 1)),
        "magic": item(rolled(P1, 3), rolled(S1, 2), influences={SHAPER}, rarity=Rarity.MAGIC),
    }


def starts_with_locks() -> dict:
    return {
        "lock_on_suffixes": item(rolled(P1, 3), rolled(S1, 2), rolled(ELDER_S, 1), rolled(LOCK_SUFFIXES, 1, crafted=True), influences={SHAPER, ELDER}),
        "lock_on_prefixes": item(rolled(P2, 2), rolled(ELDER_P, 1), rolled(S1, 2), rolled(LOCK_PREFIXES, 1, crafted=True), influences={SHAPER, ELDER}),
    }


def sweep(found: Abstraction, items, actions) -> dict:
    applied = {action: 0 for action in actions}
    for held in items:
        for action in actions:
            applied[action] += check_layer_1(found, DATA, held, action)
    return applied


# --- layer 1 -------------------------------------------------------------------------------------------------------------


def test_layer_1_of_the_orb_of_dominance_on_every_item_it_and_an_annulment_reach():
    actions = (DOMINANCE, AnnulmentOrb())
    found = ability(actions)
    items = closure(DATA, starts().values(), actions, limit=200)
    applied = sweep(found, items, actions)
    assert all(applied.values()), applied
    assert any(S2_MAVEN in {m.mod_id for m in held.mods} or P3_MAVEN in {m.mod_id for m in held.mods} for held in items)
    assert any(MIX_S2_MAVEN in {m.mod_id for m in held.mods} for held in items)  # the mixed family's Shaper mods are upgraded too


def test_layer_1_of_the_orb_of_dominance_beside_a_lock():
    actions = (DOMINANCE, AnnulmentOrb())
    found = ability(actions, metamods=True)
    items = closure(DATA, starts_with_locks().values(), actions, limit=120)
    applied = sweep(found, items, actions)
    assert all(applied.values()), applied
    assert any(any(m.crafted for m in held.mods) for held in items)  # the locks stay on the items


def test_layer_1_of_every_influence_craft_together():
    actions = (DOMINANCE, *EXALTED, *RECIPES, *AWAKENERS)
    found = ability(actions)
    assert found.tells_influenced
    items = closure(DATA, starts().values(), actions, limit=150)
    applied = sweep(found, items, actions)
    assert all(applied.values()), applied
    assert any(len(held.influences) == 2 for held in items)  # the Awakener's Orb and the orbs reach items of two influences


@pytest.mark.parametrize("goal", [Goal((TOP_PREFIX,)), Goal((MIXED_BEST, ELDER_SUFFIX)), Goal((Wanted(frozenset({P1, P2, P3, P3_MAVEN}), min_tier=2, tier_ok=frozenset({P2, P3, P3_MAVEN})),))], ids=["one", "mixed_tier", "tier_two"])
def test_layer_1_for_other_goals(goal):
    actions = (DOMINANCE, *EXALTED, RECIPES[0])
    found = ability(actions, goal)
    items = closure(DATA, starts().values(), actions, limit=100)
    applied = sweep(found, items, actions)
    assert all(applied.values()), applied


# --- the Elevated tier ---------------------------------------------------------------------------------------------------


def test_a_top_tier_mod_becomes_its_elevated_version_and_that_still_meets_a_tier_leaf(monkeypatch):
    # #1225: a tier leaf accepts the Elevated version of each mod it accepts, by the one tier rule, read here on the Shaper helmet's table
    monkeypatch.setattr(tiers, "load_elevated", lambda: ElevatedMods(DATA.version, "fixture", dict(ELEVATED_ALL), ()))
    table = tiers_of(DATA, item(rolled(MIX_S2, 1), influences={SHAPER}))
    assert accepted_by_tier(DATA, HELMET, LEVEL, MIXED_BEST.mod_ids, 1, table) == MIXED_BEST.tier_ok == {MIX_S2, MIX_S2_MAVEN}
    assert accepted_by_tier(DATA, HELMET, LEVEL, frozenset({MIX_S1, MIX_S2}), 1, table) == {MIX_S2}  # only a mod of the leaf is accepted
    assert accepted_by_tier(DATA, HELMET, LEVEL, MIXED_BEST.mod_ids, None, table) == {MIX_S2, MIX_S2_MAVEN}  # the top tier of OR-1 too
    found = ability((DOMINANCE,), Goal((MIXED_BEST,)))
    start = found.compress(item(rolled(MIX_S2, 1), rolled(S1, 2), influences={SHAPER}))
    assert start.status == (Status.PASSING,)
    after = found.kernel(start, DOMINANCE)  # removed S1 and upgraded the mixed top mod to its Elevated version, or the other way round
    assert sorted((float(chance), state.status) for state, chance in after.items()) == [(0.5, (Status.ABSENT,)), (0.5, (Status.PASSING,))]
    # the Elevated mod meets the leaf as tier 1 does, and Dominance upgrades each to the Elevated one: the state no longer tells them apart (#1238)
    held = found.compress(item(rolled(MIX_S2_MAVEN, 1), rolled(S1, 2), influences={SHAPER}))
    assert held == start and held.status == (Status.PASSING,)
    assert found.kernel(held, DOMINANCE) == after
    natural = ability((DOMINANCE,), Goal((Wanted(frozenset({MIX_S2})),)))  # `mod:` names the natural mod alone (OR-2): its Elevated one does not meet it
    assert natural.compress(item(rolled(MIX_S2_MAVEN, 1), rolled(S1, 2), influences={SHAPER})).status == (Status.ABSENT,)
    assert sorted(float(chance) for state, chance in natural.kernel(natural.compress(item(rolled(MIX_S2, 1), rolled(S1, 2), influences={SHAPER})), DOMINANCE).items()
                  if state.status == (Status.PASSING,)) == []  # the upgrade loses it, the removal of MIX_S2 too
    named = ability((DOMINANCE,), Goal((Wanted(frozenset({MIX_S2_MAVEN})),)))  # `mod:` names the Elevated mod: no tier is asked
    assert [state.status for state in named.kernel(named.compress(item(rolled(MIX_S2, 1), rolled(S1, 2), influences={SHAPER})), DOMINANCE)
            if any(slot.kind == f"${MIX_S2_MAVEN}" for slot in state.slots)] == [(Status.PASSING,)]


def test_the_elevated_mod_is_the_same_in_the_item_the_orb_makes_and_in_the_state_that_rebuilds_it():
    found = ability((DOMINANCE,), Goal((Wanted(frozenset({P3_MAVEN})),)))  # the Elevated mod named, no tier asked
    start = item(rolled(P3, 1), rolled(S1, 2), influences={SHAPER})
    for chance, result in DOMINANCE.outcomes(DATA, start).results:
        state = found.compress(result)
        rebuilt, _ = found._item_of(state, False)
        # the Elevated mod the goal names is rebuilt as itself; S1 and S2, which the goal does not read, are one group (#1238)
        assert {m.mod_id for m in rebuilt.mods} - {S1, S2} == {m.mod_id for m in result.mods} - {S1, S2}
        assert found.compress(rebuilt) == state
    assert found.kernel(found.compress(start), DOMINANCE)  # a state that holds the Elevated mod exists
    assert {state.status for state in found.kernel(found.compress(start), DOMINANCE)} == {(Status.ABSENT,), (Status.PASSING,)}


def rolled_results(start):
    """Every finished item of the orb on `start` with the values of its new mods and of the Elevated mod it rerolls rolled (#993)."""
    held = {(entry.mod_id, entry.fractured, entry.crafted) for entry in start.mods}
    found: dict = {}
    for chance, part in DOMINANCE.outcomes(DATA, start).components:  # the Elevated mod a result rerolls is that result's picked one
        rolling = lambda entry, part=part: (entry.mod_id, entry.fractured, entry.crafted) not in held or entry.mod_id in part.rerolled  # noqa: E731
        for each_item, each in reroll_values(DATA, part.retained, rolling):
            found[each_item] = found.get(each_item, 0) + chance * each
    return list(found.items())


@pytest.mark.parametrize("least", [6, 9, 11])
def test_a_roll_limit_on_an_elevated_mod_follows_its_roll_where_dominance_picks_it_or_puts_it_on(least):
    """#993: an Elevated mod that is picked has its values rolled afresh, and one the orb puts on rolls them as a new mod: the kernel spreads both
    over the law of the mod (it refused them before), exactly as every finished item with its values. S2 Elevated rolls 6..11."""
    limited = ability((DOMINANCE,), Goal((Wanted(frozenset({S2_MAVEN}), min_roll=(least,)),)))
    for start in (item(rolled(S2_MAVEN, 1), rolled(P1, 3), influences={SHAPER}), item(rolled(S2, 1), rolled(P1, 3), influences={SHAPER})):
        kernel = limited.kernel(limited.compress(start), DOMINANCE)
        assert_same_distribution(kernel, compressed_distribution(rolled_results(start), limited.compress))
        # one pair of two upgrades S2 (or its Elevated version) to the Elevated S2, which passes at 12 - least rolls of 6
        assert sum(chance for state, chance in kernel.items() if state.status[0] is Status.PASSING) == Fraction(12 - least, 12)


@pytest.mark.parametrize("least", [6, 9, 11])
def test_an_elevated_mod_the_orb_does_not_pick_keeps_its_roll(least):
    """The checker's case for #993: the Elevated S2 held at its top roll 11, P1 and the Elder prefix, three influenced mods, six pairs of 1/6.
    The two that remove S2 Elevated fail; the two that upgrade it roll it afresh and pass with q = (12 - least)/6; the two that upgrade
    another mod keep its 11 and pass. P = 2/6 q + 2/6."""
    limited = ability((DOMINANCE,), Goal((Wanted(frozenset({S2_MAVEN}), min_roll=(least,)),)))
    start = item(rolled(S2_MAVEN, 1), rolled(P1, 3), rolled(ELDER_P, 1), influences={SHAPER, ELDER})
    start = start.changed(DATA, mods=tuple(dataclasses.replace(e, values=(11,)) if e.mod_id == S2_MAVEN else e for e in start.mods))
    kernel = limited.kernel(limited.compress(start), DOMINANCE)
    assert_same_distribution(kernel, compressed_distribution(rolled_results(start), limited.compress))
    q = Fraction(12 - least, 6)
    assert sum(chance for state, chance in kernel.items() if state.status[0] is Status.PASSING) == Fraction(2, 6) * q + Fraction(2, 6)


def test_the_sampler_rolls_what_the_kernel_spreads():
    """`DominanceResults.sample` rolls the new tier and the picked Elevated mod (#993): the share of samples whose Elevated S2 reaches 9 is
    the kernel's 1/4 on the two-mod start, within the sampling noise of 4,000 draws."""
    import random

    start = item(rolled(S2_MAVEN, 1), rolled(P1, 3), influences={SHAPER})
    outcomes = DOMINANCE.outcomes(DATA, start)
    rng = random.Random(993)
    hits = sum(any(e.mod_id == S2_MAVEN and e.values[0] >= 9 for e in outcomes.sample(rng).mods) for _ in range(4000))
    assert abs(hits / 4000 - 0.25) < 0.03

    # the 3-mod start with the Elevated S2 at 11: gone 1/3; kept at 11 (not picked) 1/3, or picked and rolled 11 with 1/6 of 1/3; each other
    # value 6..10 only when picked and rolled, 1/18 each
    three = item(rolled(S2_MAVEN, 1), rolled(P1, 3), rolled(ELDER_P, 1), influences={SHAPER, ELDER})
    three = three.changed(DATA, mods=tuple(dataclasses.replace(e, values=(11,)) if e.mod_id == S2_MAVEN else e for e in three.mods))
    outcomes, runs = DOMINANCE.outcomes(DATA, three), 6000
    counts: dict = {}
    for _ in range(runs):
        value = next((e.values[0] for e in outcomes.sample(rng).mods if e.mod_id == S2_MAVEN), None)
        counts[value] = counts.get(value, 0) + 1
    assert abs(counts.get(None, 0) / runs - 1 / 3) < 0.03
    assert abs(counts.get(11, 0) / runs - (1 / 3 + 1 / 18)) < 0.03
    assert all(abs(counts.get(v, 0) / runs - 1 / 18) < 0.015 for v in range(6, 11))


# --- what the state holds ------------------------------------------------------------------------------------------------


def test_an_influence_mod_is_a_kind_of_its_own_and_an_ordinary_mod_of_its_family_is_not():
    found = ability((DOMINANCE,))
    state = found.compress(starts()["mixed_both"])
    kinds = sorted(slot.kind for slot in state.slots)
    assert kinds == sorted(["", f"${S1}", f"${P1}"])  # the ordinary mod of the mixed family is alike with any ordinary mod; the two influence mods are named
    other = found.compress(item(rolled(MIX_S1, 2), rolled(S1, 2), rolled(P1, 3), influences={SHAPER}))
    assert sorted(slot.kind for slot in other.slots) == sorted([f"${MIX_S1}", f"${S1}", f"${P1}"])
    assert state != other
    rebuilt, _ = found._item_of(state, False)
    assert sorted(m.mod_id for m in rebuilt.mods) == sorted([PLAIN, S1, P1])  # the representative of the ordinary slot is an ordinary mod, not a Shaper one
    assert found.compress(rebuilt) == state


def test_an_item_with_no_influence_has_no_influence_mod_and_the_states_it_had():
    with_reader, without = ability((DOMINANCE,)), ability((AnnulmentOrb(),))
    plain = starts()["plain"]
    assert not any(slot.kind.startswith("$") for slot in with_reader.compress(plain).slots)
    assert with_reader.compress(plain).flags == without.compress(plain).flags
    # a model with only the orbs that put influence mods on an item names none of them
    only_makers = ability((*EXALTED, *RECIPES))
    assert not only_makers.tells_influenced
    assert not any(slot.kind.startswith("$") for slot in only_makers.compress(starts()["two_shaper"]).slots)


def test_dominance_alone_counts_the_ordinary_mods_by_side_only():
    found = ability((DOMINANCE,))
    one = found.compress(item(rolled(P1, 3), rolled(S1, 2), rolled(PLAIN, 1), influences={SHAPER}))
    two = found.compress(item(rolled(P1, 3), rolled(S1, 2), rolled(MIX_O, 3), influences={SHAPER}))
    assert one == two


def test_the_orb_is_refused_where_the_game_refuses_it():
    found = ability((DOMINANCE,))
    for name in ("plain", "elder_one", "odd"):
        with pytest.raises(NotApplicableError):
            DOMINANCE.outcomes(DATA, starts()[name])
        with pytest.raises(NotApplicableError):
            found.kernel(found.compress(starts()[name]), DOMINANCE)


# --- a mod that becomes an influence mod with the item's next influence ----------------------------------------------------------


def test_a_kept_mod_that_the_new_influence_makes_an_influence_mod_is_read_again():
    """The Odd suffix has the Elder tag before the default one: ordinary on this plain item, an influence mod (no tier: weight 0) once an Elder orb has run.

    The Elder orb keeps it, so its slot must be the kind `$` of the result's context or the state is not the one of the item (layer 1 above does not
    reach this item from its starts except through the orb, so it is asserted here too).
    """
    actions = (InfluencedExaltedOrb(ELDER), DOMINANCE)
    found = ability(actions)
    start = starts()["odd"]
    assert not any(slot.kind.startswith("$") for slot in found.compress(start).slots)  # ordinary while the item has no influence
    kernel = found.kernel(found.compress(start), actions[0])
    assert kernel and all(f"${ODD}" in {slot.kind for slot in state.slots} for state in kernel)
    items = closure(DATA, [start], actions, limit=60)
    for held in items:
        for action in actions:
            check_layer_1(found, DATA, held, action)
    after_orb = [held for held in items if ELDER in held.influences]
    assert after_orb
    with pytest.raises(OutOfScopeError):  # Odd is an Elder mod of no tier now: the orb cannot name its upgrade, for the item and for the state alike
        DOMINANCE.outcomes(DATA, after_orb[0])
    with pytest.raises(OutOfScopeError):
        found.kernel(found.compress(after_orb[0]), DOMINANCE)


# --- the graph -------------------------------------------------------------------------------------------------------------


def test_the_pilot_count_of_a_model_with_dominance_equals_the_graph_the_kernels_make():
    actions = (DOMINANCE, AnnulmentOrb(), InfluencedExaltedOrb(ELDER))
    found = ability(actions)
    start = found.compress(starts()["three"])
    seen, transitions = real_graph(found, [start], actions)
    pilot = found.estimate([start], actions)
    assert (pilot.states, pilot.transitions) == (len(seen), transitions) and pilot.states > 5
