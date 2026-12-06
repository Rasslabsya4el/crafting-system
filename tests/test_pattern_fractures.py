"""A fracture's row made from the slots it picks, and a refusal read off the count of mods, once a key (ticket #2343, H116 of #1434).

On a six-mod Talisman key of 60,652 members the Talisman fracture made one kernel per member, 117 distinct, and the build of the count stopped
there; most other pairs were refusals asked member by member. A fracture declares `Action.fracture_picks` (one result per set of mods
fractured, each equally likely), and its row at a member is the share of its picks on the successor key of each, a function of the key and the
picked slots (`abstraction/_pattern.py`, "The fractures"); an action that declares `Action.refusal_by_count` is refused at every member of a key
where its first member is ("The refusals by count"). On the hand-worked bow of `test_abstraction_pattern.py`:

* the declarations hold on the contract's fixture items and on Talisman items of four to six mods: the results are one per set of mods, each
  with the same chance; every refusal of a fracture is a refusal by count; a refusal by count is a refusal of `outcomes` and does not move when a
  junk mod is swapped for another of its side;
* the row of a six-mod key, by hand: a Fracturing Orb's six picks one sixth each, the junk prefix's to the ruined state; "Fracture two"'s
  fifteen pairs, the five with the junk prefix to the ruined state (5/15), each other pair a key of its own (1/15);
* the model built with both and without either is the same model (keys, rows, kernels, in the same order), exact and approximate, from far
  fewer fracture kernels: as many as the members it takes to see each pick once, not one a member; the refusals by count are each member's
  answer;
* with workers the model is the model of one process, and rows made from picks in a worker reach the parent with their outcomes;
* the plan through the planner's entry (`plan_target`) is the plan without them.
"""

import contextlib
import dataclasses
import datetime
from fractions import Fraction
from itertools import combinations

import pytest
from abstraction_removals_support import AS_5, BOW_DATA, SOCKET_LEAF, SPEED_TIER_1, bow
from beasts_support import BEAST_DATA, SIX_MODS, TALISMAN, rare, roll
from contract_support import CONTRACT_DATA, contract_pairs, fixture_items
from test_abstraction_pattern import BOW, EXTRA_PREFIXES, EXTRA_SUFFIXES, FIRE, FIRE_RES, LEVEL, SOCKET, build, pattern_data
from test_pattern_items_kept import same_model

import crafting_system.cli  # noqa: F401 - names the presenter of plans (`planner.present_with`)
from crafting_system import parallel
from crafting_system.abstraction import Abstraction, Goal, Wanted, _build_ahead, _pattern
from crafting_system.abstraction._pattern import PatternBuilder, PatternOffer, Ruin, build_pattern_model
from crafting_system.actions import ActionError, ChaosOrb, ExaltedOrb, FracturingOrb, NotApplicableError
from crafting_system.actions import beasts
from crafting_system.data import Weight
from crafting_system.actions.beasts import TalismanFracture
from crafting_system.items import ExplicitMod, ItemError
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry, PriceFile
from crafting_system.prices.provenance import EXCHANGE, Provenance
from crafting_system.targets import parse_target

JUNK_PREFIX, NEEDED_PREFIX = EXTRA_PREFIXES[0][0], EXTRA_PREFIXES[2][0]
# the four leaves of `test_pattern_ruined`: three prefixes and the attack speed; a fractured junk prefix leaves two prefixes for three leaves
THREE_PREFIXES = Goal((SOCKET_LEAF, Wanted(frozenset({FIRE})), Wanted(frozenset({NEEDED_PREFIX})), SPEED_TIER_1))
SIX = (FIRE, SOCKET, JUNK_PREFIX, AS_5, FIRE_RES, EXTRA_SUFFIXES[1][0])  # 3 prefixes, 3 suffixes; the junk: a prefix and two suffixes
FRACTURES = {"fracture": FracturingOrb(), "fracture-one": TalismanFracture(1), "fracture-two": TalismanFracture(2)}
ACTIONS = {"chaos": ChaosOrb(), "exalted": ExaltedOrb(), **FRACTURES}
COSTS = {"chaos": 1.0, "exalted": 2.0, "fracture": 3.0, "fracture-one": 4.0, "fracture-two": 6.0}
RESTART = 10.0


@pytest.fixture
def talismans(monkeypatch):
    """The fixture bow taken for a Talisman: the recipe reads the base by its tag alone, and the bow has the slots this world needs."""
    monkeypatch.setattr(beasts, "_is_talisman", lambda data, item: True)


@contextlib.contextmanager
def every_member():
    """The build before #2343: a fracture is asked at every member, and a refusal by count at each."""
    before = _pattern.SHARE_FRACTURES, _pattern.SHARE_COUNT_REFUSALS
    _pattern.SHARE_FRACTURES = _pattern.SHARE_COUNT_REFUSALS = False
    try:
        yield
    finally:
        _pattern.SHARE_FRACTURES, _pattern.SHARE_COUNT_REFUSALS = before


def abstraction(names=tuple(ACTIONS)) -> Abstraction:
    return Abstraction(pattern_data(), THREE_PREFIXES, BOW, LEVEL, tuple(ACTIONS[name] for name in names), metamods=True)


def offers(names=tuple(ACTIONS)) -> list[PatternOffer]:
    return [PatternOffer("restart", None, RESTART), *(PatternOffer(name, ACTIONS[name], COSTS[name]) for name in names)]


def spied(monkeypatch, ab: Abstraction) -> list:
    """The fracture kernels `ab` makes (one entry each: the action)."""
    made: list = []
    real = ab.kernel

    def kernel(state, action, *args, **kwargs):
        if action in FRACTURES.values():
            made.append(action)
        return real(state, action, *args, **kwargs)

    monkeypatch.setattr(ab, "kernel", kernel)
    return made


# --- the declarations ------------------------------------------------------------------------------------


def _outcome_items(outcomes) -> dict:
    return {result.mods: chance for chance, result in outcomes.results}


def _check_picks(action, data, item) -> bool:
    """For a fracture: its results on `item` are one per set of `fracture_picks` mods, each fractured, at the same chance; a refusal is a
    refusal by count. Whether it took the item."""
    count = action.fracture_picks()
    try:
        outcomes = action.outcomes(data, item)
    except NotApplicableError:
        assert action.refusal_by_count(data, item) is not None, (action, item)
        return False
    except ActionError:
        return False
    picks = list(combinations(range(len(item.mods)), count))
    expected = {tuple(dataclasses.replace(mod, fractured=k in pick) for k, mod in enumerate(item.mods)): Fraction(1, len(picks)) for pick in picks}
    assert {mods: chance for mods, chance in _outcome_items(outcomes).items()} == expected
    assert all(result.mods == item.changed(data, mods=result.mods).mods and result.rarity == item.rarity for _, result in outcomes.results)
    return True


def test_the_fractures_declare_their_picks_and_the_others_none():
    declaring = {type(action).__name__ for _, action, _ in contract_pairs() if action.fracture_picks() is not None}
    assert declaring == {"FracturingOrb", "TalismanFracture"}
    assert (FracturingOrb().fracture_picks(), TalismanFracture(1).fracture_picks(), TalismanFracture(2).fracture_picks()) == (1, 1, 2)


def test_a_fracture_gives_one_result_per_set_of_mods_and_refuses_by_count_only():
    taken = 0
    for _, action, name in contract_pairs():
        if action.fracture_picks() is not None:
            taken += _check_picks(action, CONTRACT_DATA, fixture_items()[name])
    for count in range(2, 7):  # Talisman items of two to six mods: refused under four (one) and six (two), taken from there
        item = rare(TALISMAN, SIX_MODS[:count])
        for action in (TalismanFracture(1), TalismanFracture(2), FracturingOrb()):
            taken += _check_picks(action, BEAST_DATA, item)
    fractured = rare(TALISMAN, SIX_MODS[1:], extra=(roll(SIX_MODS[0], fractured=True),))
    for action in (TalismanFracture(1), TalismanFracture(2), FracturingOrb()):
        assert not _check_picks(action, BEAST_DATA, fractured)
    assert taken >= 6


def _swaps(data, item, per_mod: int = 6):
    """`item` with one ordinary mod swapped for another mod of its side and domain (up to `per_mod` for each mod): an item alike in all that a
    refusal by count reads."""
    for index, entry in enumerate(item.mods):
        if entry.fractured or entry.crafted:
            continue
        mod = data.mods[entry.mod_id]
        tried = 0
        for other in data.mods.values():
            if tried >= per_mod:
                break
            if other.id == mod.id or other.generation_type != mod.generation_type or other.domain != mod.domain:
                continue
            low = tuple(min(stat.min, stat.max) for stat in other.stats)
            try:
                swapped = dataclasses.replace(item, mods=(*item.mods[:index], ExplicitMod(other.id, low), *item.mods[index + 1 :]))
                swapped.validate(data)
            except (ItemError, ValueError):
                continue
            tried += 1
            yield swapped


def test_a_refusal_by_count_is_a_refusal_and_reads_no_family():
    declaring = {type(action).__name__ for _, action, _ in contract_pairs() if type(action).refusal_by_count is not type(ChaosOrb()).refusal_by_count}
    assert declaring == {"ExaltedOrb", "FoulbornExaltedOrb", "FracturingOrb", "TalismanFracture"}  # the Foulborn orb is the Exalted Orb with its cut
    reasons = swaps = 0
    cases = [(action, CONTRACT_DATA, fixture_items()[name]) for _, action, name in contract_pairs() if type(action).__name__ in declaring]
    cases += [(action, BEAST_DATA, rare(TALISMAN, SIX_MODS[:count])) for count in range(2, 7) for action in (TalismanFracture(1), TalismanFracture(2), ExaltedOrb())]
    for action, data, item in cases:
        reason = action.refusal_by_count(data, item)
        if reason is not None:
            reasons += 1
            with pytest.raises(NotApplicableError):
                action.outcomes(data, item)
        for swapped in _swaps(data, item):
            swaps += 1
            assert (action.refusal_by_count(data, swapped) is None) == (reason is None), (action, item, swapped)
    assert reasons >= 5 and swaps > 50
    full = rare(TALISMAN, SIX_MODS)  # three prefixes and three suffixes: an Exalted Orb has no open slot
    assert ExaltedOrb().refusal_by_count(BEAST_DATA, full) is not None
    assert ExaltedOrb().refusal_by_count(BEAST_DATA, rare(TALISMAN, SIX_MODS[:5])) is None


# --- the rows, by hand -----------------------------------------------------------------------------------


def _key(ab: Abstraction, pattern, *fractured: str):
    return pattern.key(ab.compress(build(pattern_data(), BOW, SIX, fractured=fractured)))


@pytest.mark.parametrize("approximate", [False, True], ids=["exact", "approximate"])
def test_the_rows_of_a_six_mod_key_by_hand(talismans, approximate):
    ab = abstraction()
    start = ab.compress(build(pattern_data(), BOW, SIX))
    offered = offers()
    model = build_pattern_model(ab, start, offered, tags=True, approximate=approximate)
    pattern = _pattern.Pattern(ab, True, [offer.action for offer in offered if offer.action is not None])
    key = pattern.key(start)
    j = model.index[key]
    rows = {offered[oi].label: model.kernels[kid] for oi, kid in model.actions[j]}
    ruined = model.ruined
    assert ruined is not None
    one = {model.index[_key(ab, pattern, mod)] if mod != JUNK_PREFIX else ruined for mod in SIX}
    assert len(one) == 6
    if approximate:  # a float kernel: each chance shrunk a little, the rest to the sink (`SINK`); the successors are the exact ones
        assert set(rows["fracture"][0]) - {_pattern.SINK} == one
        return
    assert rows["fracture"] == (tuple(sorted(one)), (1,) * 6)  # one sixth each, the junk prefix's to the ruined state
    assert rows["fracture-one"] == rows["fracture"]
    pairs: dict[int, int] = {}
    for a, b in combinations(SIX, 2):
        k = ruined if JUNK_PREFIX in (a, b) else model.index[_key(ab, pattern, a, b)]
        pairs[k] = pairs.get(k, 0) + 1
    assert pairs[ruined] == 5 and len(pairs) == 11  # five pairs of fifteen to the ruined state, each other pair a key of its own
    assert rows["fracture-two"] == (tuple(sorted(pairs)), tuple(pairs[k] for k in sorted(pairs)))
    assert "exalted" not in rows  # full: refused at every member, by count


def canonical(model) -> tuple:
    """The model with its numbers read as what they stand for: a key by itself, the ruined state and the sink by a name. The build with the picks
    numbers a key a pick makes when the pick is met (`_Fractures.view`), not when a member's kernel lists it, so the numbers may differ."""

    def name(j: int):
        return "ruined" if j == model.ruined else "sink" if j == _pattern.SINK else model.keys[j]

    def kernel(kid: int) -> frozenset:
        successors, weights = model.kernels[kid]
        return frozenset(zip(map(name, successors), weights))

    rows = {name(j): frozenset((oi, kernel(kid)) for oi, kid in model.actions[j]) for j in range(len(model.keys))}
    index = {key: name(j) for key, j in model.index.items()}
    return rows, index, {name(j): model.goal[j] for j in range(len(model.keys))}, {name(j): model.expanded[j] for j in range(len(model.keys))}, model.stopped


def same_rows(old, new) -> None:
    """The same keys, each with the same rows (offer and kernel, to the integer weight), the same goals and the same stop."""
    assert len(new.keys) == len(old.keys) and len(new.kernels) == len(old.kernels)
    for one, other in zip(canonical(old), canonical(new)):
        assert other == one


# --- the model, both ways --------------------------------------------------------------------------------


STARTS = (SIX, (FIRE, SOCKET, JUNK_PREFIX, AS_5), (FIRE, SOCKET, AS_5, FIRE_RES, EXTRA_SUFFIXES[0][0]))


@pytest.mark.parametrize("approximate", [False, True], ids=["exact", "approximate"])
@pytest.mark.parametrize("ids", STARTS, ids=["six", "four", "five"])
def test_the_model_is_the_model_built_at_every_member_from_fewer_fracture_kernels(talismans, monkeypatch, ids, approximate):
    def made(before: bool):
        ab = abstraction()
        kernels = spied(monkeypatch, ab)
        start = ab.compress(build(pattern_data(), BOW, ids))
        with every_member() if before else contextlib.nullcontext():
            return build_pattern_model(ab, start, offers(), tags=True, approximate=approximate), len(kernels)

    (old, old_kernels), (new, new_kernels) = made(True), made(False)
    same_rows(old, new)
    assert new.stopped is None and all(new.expanded)
    assert new.stats.pairs == old.stats.pairs and new.stats.refused_pairs == old.stats.refused_pairs
    assert old.stats.view_pairs == 0 < new.stats.view_pairs
    assert new_kernels < old_kernels, (new_kernels, old_kernels)


def wide_data(more: int = 8):
    """`pattern_data` with eight more junk prefixes and eight more junk suffixes, each a family type of its own weight: a key then has many
    members (every assignment of the junk types to its junk slots, `ALL`)."""
    base = pattern_data()
    mods = dict(base.mods)
    for side, template in (("Prefix", FIRE), ("Suffix", FIRE_RES)):
        for n in range(more):
            name = f"FractureJunk{side}{n}"
            weight = (Weight("bow", 100 + 37 * n), Weight("default", 0))
            mods[name] = dataclasses.replace(BOW_DATA.mods[template], id=name, type=name, families=(name,), spawn_weights=weight)
    return dataclasses.replace(base, mods=mods)


@pytest.mark.parametrize("name", ["fracture", "fracture-two"])
def test_the_fracture_kernels_grow_with_the_distinct_picks_not_with_the_members(talismans, monkeypatch, name):
    """At the six-mod key of the wide world: one kernel made (the first member's, checked), against one a member; one row for each multiset of
    the junk suffixes, since every junk prefix fractured is the ruined state (the members that differ in their junk prefix alone give one row);
    the rows are the rows of every member asked, kernel for kernel."""
    data = wide_data()

    def expanded(before: bool):
        ab = Abstraction(data, THREE_PREFIXES, BOW, LEVEL, (ACTIONS[name], ChaosOrb()), metamods=True)
        made = spied(monkeypatch, ab)
        start = ab.compress(build(data, BOW, SIX))
        builder = PatternBuilder(ab, start, tags=True, ruin=Ruin.of(ab, offers((name, "chaos"))))
        builder.offers = offers((name, "chaos"))
        with every_member() if before else contextlib.nullcontext():
            builder._offers_of_key(builder.start_id, [1], lambda *_: None)
        members = builder.pattern.members(builder.keys[builder.start_id], _pattern.Mode.ALL)
        return builder, len(made), members

    (old, old_made, members), (new, new_made, _) = expanded(True), expanded(False)
    junk_suffixes = {tuple(slot for slot in member.slots if slot.side.value == "suffix" and slot.kind.startswith("~")) for member in members}
    assert len(members) > 100 and old_made == len(members)
    assert new_made == 1
    assert len(new.rows[new.start_id]) == len(junk_suffixes) < len(members)
    assert new.stats.view_pairs == len(members) - 1
    for one, other in zip(canonical(old._snapshot(None)), canonical(new._snapshot(None))):
        assert other == one


def test_a_refusal_by_count_is_the_answer_of_every_member_of_the_key(talismans):
    """Every key of the built model, every declaring action: where the first member is refused by count, `kernel_key` refuses each member."""
    ab = abstraction()
    start = ab.compress(build(pattern_data(), BOW, SIX))
    model = build_pattern_model(ab, start, offers(), tags=True)
    pattern = _pattern.Pattern(ab, True, list(ACTIONS.values()))
    refused = taken = 0
    for key in model.keys:
        if not isinstance(key, _pattern.PatternKey):
            continue
        members = pattern.members(key, _pattern.Mode.ALL)
        for action in ACTIONS.values():
            if not members or not ab.refused_by_count(members[0], action):
                taken += 1
                continue
            refused += 1
            for member in members:
                with pytest.raises(NotApplicableError):
                    ab.kernel_key(member, action)
    assert refused > 50 and taken > 50


# --- with workers ----------------------------------------------------------------------------------------


@pytest.mark.skipif(not parallel.can_inherit(), reason="no fork here: the build runs in one process (OR-57)")
@pytest.mark.parametrize(("ids", "wide"), [(STARTS[0], False), (STARTS[1], False), (STARTS[0], True)], ids=["six", "four", "wide"])
def test_with_workers_the_model_is_the_model_of_one_process(talismans, monkeypatch, ids, wide):
    """In the wide world many picks of a key lead to distinct ruined keys (each junk prefix fractured): the parent's index holds each of them,
    as one process's does (the checker of #2343: a row sent by its key numbers alone named one)."""
    monkeypatch.setattr(_build_ahead, "ALWAYS", True)
    picked: list = []
    real = PatternBuilder._replay

    def replay(self, event):
        if event[1] == _pattern.PICKED:
            picked.append(event)
        return real(self, event)

    monkeypatch.setattr(PatternBuilder, "_replay", replay)

    data = wide_data(3) if wide else pattern_data()
    names = ("chaos", "fracture") if wide else tuple(ACTIONS)

    def made(workers: int, before: bool = False):
        ab = Abstraction(data, THREE_PREFIXES, BOW, LEVEL, tuple(ACTIONS[name] for name in names), metamods=True)
        builder = PatternBuilder(ab, ab.compress(build(data, BOW, ids)), tags=True, workers=workers, ruin=Ruin.of(ab, offers(names)))
        with every_member() if before else contextlib.nullcontext():
            return builder.extend(offers(names)), builder

    (alone, _), (ahead, builder) = made(1), made(3)
    same_model(alone, ahead)
    if wide:
        every, _ = made(3, before=True)
        same_rows(every, ahead)
        assert len(every.index) - len(every.keys) > 20  # the ruined keys, each an alias of the ruined state
    assert builder.ahead.taken > 0
    assert picked, "no row made from picks came from a worker"


# --- through the planner's entry -------------------------------------------------------------------------


TARGET = f"""\
base: Thicket Bow
item_level: {LEVEL}
influence: []
requirements:
  - family: IncreaseSocketedGemLevel
    min_tier: any
  - family: FireDamage
    min_tier: any
  - family: ColdDamage
    min_tier: any
  - family: IncreasedAttackSpeed
start_item:
  rarity: normal
start: bought
"""


def test_the_plan_through_the_planners_entry_is_the_plan_built_at_every_member():
    data = BOW_DATA
    start_item = bow(FIRE, SOCKET, AS_5, FIRE_RES)  # a rare bow of four mods, none fractured: a Fracturing Orb takes it
    target = dataclasses.replace(parse_target(TARGET, data, source="t.yaml"), start_item=start_item, actions=("chaos-orb", "exalted-orb", "fracturing-orb"))
    day = "2026-12-06"
    prices = PriceFile(
        "Test",
        datetime.datetime(2026, 12, 6, tzinfo=datetime.UTC),
        300.0,
        {name: PriceEntry(cost, "poe.ninja", None, None, Provenance(EXCHANGE, "Test", day, 1e9)) for name, cost in (("Fracturing Orb", 3.0), ("Exalted Orb", 2.0))},
    )

    def plan(before: bool):
        with every_member() if before else contextlib.nullcontext():
            return plan_target(data, target, prices, PlanSettings(recipe_starts=False, start_price=RESTART, solver="envelope"))

    old, new = plan(True), plan(False)
    assert new.mean_remaining == pytest.approx(old.mean_remaining, rel=1e-12)
    assert new.search.lower == pytest.approx(old.search.lower, rel=1e-12)
    assert new.search.bound_keys == old.search.bound_keys
