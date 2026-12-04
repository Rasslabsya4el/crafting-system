"""The growth keeps its pattern model across rounds (#2051, board #1434 H94; `planner/_kept.py`, `abstraction/_keeping.py`).

The world is the belt of `test_planner_blocking_crafts` with every method of the fixture (its plan, about 3.29 c, reaches Life by the Chaos
Orb), planned through the planner's entry. Its own growth names a single round, so the growth here is scripted (`_scripted`): the rounds hold
the offers each test names, by label, and everything else (the rounds' shares, the searches, the widening after the growth) is the planner's.
Each run is made twice, the kept model on (`_kept.KEEPS`) and off, and compared round by round: the bound's start value, the round's status and
figures, and the plan.
"""

import dataclasses

import pytest
from test_planner_blocking_crafts import TARGET, _prices, data  # noqa: F401  (the belt world and its fixture)

from crafting_system.abstraction._keeping import FINER, SAME, keeps
from crafting_system.planner import PlanSettings, _envelope, _envelope_plan, _kept, _offers, plan_target
from crafting_system.planner import _plan as planner_plan
from crafting_system.targets import load_target

EXALT, FILLER, FILLER_TWO = "Exalted Orb", "Bench craft +1 to Filling [TestMasterFiller]", "Bench craft +1 to Filling [TestMasterFillerTwo]"
DAMAGE, ELEMENTAL = "Bench craft (12-14)% increased Damage", "Bench craft (15-23)% increased Elemental Damage with Attack Skills"
LOCK, CHAOS = "Bench craft Prefixes Cannot Be Changed", "Chaos Orb"


@pytest.fixture(autouse=True)
def every_shared_kernel_checked(monkeypatch):
    monkeypatch.setattr(_envelope, "CHECK_SHARED", True)  # the search builds every kernel it shares by key again and compares (#886)
    monkeypatch.setattr(_offers, "BLOCKING_CRAFTS", True)  # the lock and the fillers are offered


def _scripted(monkeypatch, rounds: list[set[str]]) -> None:
    """The growth's rounds are `rounds` (sets of labels), in order; the growth's own reading of the plan is not asked."""
    real = planner_plan.rounds_grower

    def grower(data, goal, target, priced, *args, **kwargs):  # noqa: F811
        grow = real(data, goal, target, priced, *args, **kwargs)
        by_label = {p.offer.label: n for n, p in enumerate(priced)}
        steps = iter([(tuple(sorted(by_label[label] for label in labels)), f"scripted round {n + 1}") for n, labels in enumerate(rounds)])
        grow.seed = grow.next = grow.stop = lambda: next(steps, None)
        return grow

    monkeypatch.setattr(planner_plan, "rounds_grower", grower)


def _run(data, tmp_path, monkeypatch, rounds, keeps_model: bool):  # noqa: F811
    """The belt planned through the entry with the growth's `rounds`: the plan, each bound's start value in order, and the kept models made."""
    with monkeypatch.context() as patch:
        return _run_in(data, tmp_path, patch, rounds, keeps_model)


def _run_in(data, tmp_path, monkeypatch, rounds, keeps_model: bool):  # noqa: F811
    monkeypatch.setattr(_kept, "KEEPS", keeps_model)
    _scripted(monkeypatch, rounds)
    starts, made = [], []
    real_bound, real_kept = _envelope_plan.pattern_lower_bound, _kept.KeptModel

    def bound(*args, **kwargs):
        found = real_bound(*args, **kwargs)
        starts.append(found.start_value)
        return found

    class Kept(real_kept):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(_envelope_plan, "pattern_lower_bound", bound)
    monkeypatch.setattr(_kept, "KeptModel", Kept)
    path = tmp_path / "belt.yaml"
    path.write_text(TARGET, encoding="utf-8")
    prices = dataclasses.replace(_prices(), chaos_per_divine=1.0)  # the lock at 2 c: no price cut leaves it out of its round
    plan = plan_target(data, load_target(path, data), prices, PlanSettings(recipe_starts=False, start_price=50.0, solver="envelope"))
    return plan, starts, made


def _same_runs(data, tmp_path, monkeypatch, rounds):  # noqa: F811
    """Both runs, compared: the same floors round by round, the same rounds, the same plan and cost. Returns the kept model of the run with it on."""
    on, on_starts, (kept,) = _run(data, tmp_path, monkeypatch, rounds, True)
    off, off_starts, none = _run(data, tmp_path, monkeypatch, rounds, False)
    assert not none
    assert on_starts == pytest.approx(off_starts, rel=1e-9)
    assert [(r.offers, r.status) for r in on.search.widening] == [(r.offers, r.status) for r in off.search.widening]
    for a, b in zip(on.search.widening, off.search.widening):
        for x, y in ((a.lower, b.lower), (a.upper, b.upper)):
            assert x == y if x is None or y is None else x == pytest.approx(y, rel=1e-9)
    assert on.mean_remaining == pytest.approx(off.mean_remaining, rel=1e-9)
    assert sorted({d.label for d in on.policy.values()}) == sorted({d.label for d in off.policy.values()})
    return kept


def test_a_round_whose_offers_keep_the_same_state_extends_the_kept_model_and_gives_the_same_floors_and_plan(data, tmp_path, monkeypatch):  # noqa: F811
    kept = _same_runs(data, tmp_path, monkeypatch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE, ELEMENTAL}, {EXALT, FILLER, CHAOS}])
    assert kept.verdicts[:2] == ["none kept", SAME] and kept.reused >= 1


def test_a_round_that_adds_a_metamod_is_refused_and_rebuilt_and_a_round_after_it_without_the_lock_runs_on_the_finer_kept_model(data, tmp_path, monkeypatch):  # noqa: F811
    kept = _same_runs(data, tmp_path, monkeypatch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, LOCK}, {EXALT, FILLER, FILLER_TWO}])
    assert kept.verdicts[0] == "none kept"
    assert kept.verdicts[1].startswith("refused:") and "metamods" in kept.verdicts[1]
    assert kept.verdicts[2] == FINER


def test_off_every_round_builds_from_nothing(data, tmp_path, monkeypatch):  # noqa: F811
    _plan, _starts, made = _run(data, tmp_path, monkeypatch, [{EXALT, FILLER}, {EXALT, FILLER, FILLER_TWO}], False)
    assert not made


WIDE = {EXALT, CHAOS, FILLER, FILLER_TWO, DAMAGE}  # the Chaos Orb's model: every number of junk mods on each side


def test_the_size_rule_extends_a_kept_model_whose_keys_the_round_reaches_and_rebuilds_one_far_larger_than_the_round_needs(data, tmp_path, monkeypatch):  # noqa: F811
    # extending gives each expanded kept key the offers added; a build from nothing gives each key the round's held offers reach every offer
    # of the round. The second round holds every offer of the first and one more: it reaches every kept key, and is extended
    kept = _same_runs(data, tmp_path, monkeypatch, [WIDE, WIDE | {ELEMENTAL}])
    assert kept.verdicts[:2] == ["none kept", SAME]
    # the second round holds only the Exalted Orb of the first and the elemental damage craft: from the start the Exalted Orb reaches a few of the Chaos
    # Orb's keys, so one offer more at every kept key costs more than the round's own model, and it is built from nothing
    kept = _same_runs(data, tmp_path, monkeypatch, [WIDE, {EXALT, ELEMENTAL}])
    assert kept.verdicts[1].startswith("rebuilt: extending costs")
    work, scratch = (int(n.replace(",", "")) for n in kept.verdicts[1].split("costs ")[1].split(" key-offer pairs, a build from nothing at least "))
    assert work > scratch


def test_a_craft_that_names_a_family_of_the_pool_changes_the_kinds_of_the_kept_states_and_is_refused(data, tmp_path, monkeypatch):  # noqa: F811
    # the armour craft reads whether the item holds its family, which the belt's pool has: that family is told apart by name, the family types
    # are made without it and numbered again, so the kept states' kinds would change (`Kinds._distinct`, read through `Kinds.of`)
    armour = "Bench craft +(105-150) to Armour / +(11-15) to maximum Energy Shield"
    kept = _same_runs(data, tmp_path, monkeypatch, [WIDE, WIDE | {armour}])
    assert kept.verdicts[1].startswith("refused: the kind of ")


def test_an_extension_a_net_stops_leaves_the_start_alone_as_the_bound_and_lets_the_kept_builder_go(data, tmp_path, monkeypatch):  # noqa: F811
    # a stop inside the extension leaves the kept keys without the offers added at some of them: their rows are not the round's, so only the
    # start stands, a tip at the cheapest offer (a lower bound), and no later round extends that builder
    bounds = []
    real_extend, real_bound = _kept.KeptModel.extend, _envelope_plan.pattern_lower_bound

    def stopped(self, offers, stop, say):
        return real_extend(self, offers, lambda: "the test's stop", say)

    def bound(*args, **kwargs):
        found = real_bound(*args, **kwargs)
        bounds.append(found)
        return found

    with monkeypatch.context() as patch:
        patch.setattr(_kept.KeptModel, "extend", stopped)
        patch.setattr(_envelope_plan, "pattern_lower_bound", bound)
        plan, _starts, (kept,) = _run(data, tmp_path, monkeypatch, [{EXALT, FILLER}, {EXALT, FILLER, FILLER_TWO}], True)
    assert kept.verdicts[1] == SAME and kept.verdicts[2] == "none kept"  # the stopped builder was let go: the next round has none
    second = bounds[1]
    assert second.stopped == "the test's stop" and second.stats.keys == 1 and second.start_value <= bounds[0].start_value
    assert plan.mean_remaining == pytest.approx(3.2902297309753057, rel=1e-9)  # the run goes on: the widening after the growth finds the Chaos Orb's plan


def test_an_extension_that_raises_lets_the_kept_builder_go(data, tmp_path, monkeypatch):  # noqa: F811
    from crafting_system.abstraction._pattern import PatternBuilder

    real = PatternBuilder.extend

    def extend(self, offers, *args, **kwargs):
        if self.grow:  # the kept builder's extension (a plain build from nothing does not keep members)
            raise ValueError("the test's model gap")
        return real(self, offers, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(PatternBuilder, "extend", extend)
        _plan, _starts, (kept,) = _run(data, tmp_path, monkeypatch, [{EXALT, FILLER}, {EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO}], True)
    assert kept.verdicts[1] == SAME and kept.verdicts[2] == "none kept"


def test_each_round_on_the_kept_model_has_notes_of_its_own(data, tmp_path, monkeypatch):  # noqa: F811
    seen = []
    real = _kept.KeptModel.take

    def take(self, own, start, item, offers):
        found = real(self, own, start, item, offers)
        seen.append(found[0])
        assert found[0].gaps is own.gaps and found[0].prunings is own.prunings  # what was noted on the round's own before it asked stays its
        return found

    with monkeypatch.context() as patch:
        patch.setattr(_kept.KeptModel, "take", take)
        _run(data, tmp_path, monkeypatch, [{EXALT, FILLER}, {EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE}], True)
    second, third = seen[1:3]
    assert second is not third and second.gaps is not third.gaps and second.prunings is not third.prunings  # each its own round's (`own`)
    assert second._contexts is third._contexts  # one model: the same kinds and numbers


def test_the_rounds_of_the_queue_after_the_growth_extend_the_kept_model_too_with_the_same_floors_and_plan(data, tmp_path, monkeypatch):  # noqa: F811
    # after the growth the widening runs the queue: the base of the plan's support with one group each, a few offers on the plain path (R20's
    # 22 groups, H101). They ask the kept model as a growth round does; the floors and the plan are those of a build from nothing
    kept = _same_runs(data, tmp_path, monkeypatch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE}])
    growth, queue = kept.verdicts[:2], kept.verdicts[2:]
    assert growth == ["none kept", SAME] and queue
    assert any(verdict in (SAME, FINER) for verdict in queue) and kept.reused >= 2


def _watched(monkeypatch):
    """`KeptModel.take` wrapped: for each round that asks, (its verdict, the kept builder before, the kept builder after)."""
    seen = []
    real = _kept.KeptModel.take

    def take(self, own, start, item, offers):
        before = self.builder
        found = real(self, own, start, item, offers)
        seen.append((self.verdicts[-1], before, self.builder))
        return found

    monkeypatch.setattr(_kept.KeptModel, "take", take)
    return seen


def test_a_refused_round_of_the_queue_leaves_the_kept_model_for_the_rounds_after_it_and_the_rounds_let_it_go_at_their_end(data, tmp_path, monkeypatch):  # noqa: F811
    # the belt's queue after this growth: the Chaos Orb and the Alteration served; the bench crafts (one names a family of the pool), the
    # imprint's restore and the lock refused. A refused round builds its own and the kept builder waits: before H101 it was let go, and a
    # round whose own build stops (R20's groups) left every later round to build from nothing
    with monkeypatch.context() as patch:
        seen = _watched(patch)
        _plan, _starts, (kept,) = _run(data, tmp_path, monkeypatch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE}], True)
    refused = [(before, after) for verdict, before, after in seen if verdict.startswith("refused:")]
    assert refused and all(before is not None and after is before for before, after in refused)
    assert kept.builder is None  # the caller let it go once the rounds ended


def test_a_round_on_the_offers_floors_neither_asks_nor_drops_the_kept_model(data, tmp_path, monkeypatch):  # noqa: F811
    # with `MIN_OFFERS` at 7 the queue's round of the bench crafts (7 offers) takes the offers' floors: it builds its own, and the kept
    # model of the rounds before is there for the round after it
    from crafting_system.planner import _pattern_bound

    floors = []
    real = _pattern_bound.pattern_lower_bound

    def bound(abstraction, start, priced, **kwargs):
        keeper = kwargs.get("keeper")
        holder = next((k for k in made if k is not None), None)
        before = None if holder is None else holder.builder
        found = real(abstraction, start, priced, **kwargs)
        if kwargs.get("item") is not None:
            floors.append((keeper, before, None if holder is None else holder.builder))
        return found

    made = []
    real_kept = _kept.KeptModel

    class Kept(real_kept):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    with monkeypatch.context() as patch:
        patch.setattr(planner_plan, "MIN_OFFERS", 7)
        patch.setattr(_pattern_bound, "MIN_OFFERS", 7)
        patch.setattr(_envelope_plan, "pattern_lower_bound", bound)
        patch.setattr(_kept, "KeptModel", Kept)
        path = tmp_path / "belt.yaml"
        path.write_text(TARGET, encoding="utf-8")
        _scripted(patch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE}])
        prices = dataclasses.replace(_prices(), chaos_per_divine=1.0)
        plan_target(data, load_target(path, data), prices, PlanSettings(recipe_starts=False, start_price=50.0, solver="envelope"))
    assert floors  # a round took the offers' floors
    assert all(keeper is None and before is not None and after is before for keeper, before, after in floors)


def test_a_refused_round_whose_own_build_completes_replaces_the_waiting_kept_model(data, tmp_path, monkeypatch):  # noqa: F811
    # the waiting model is replaced only by a complete plain build of a later round (`KeptModel.adopt`): the round after a refused one asks
    # the builder that refused round built, not the one it refused
    adopted = []
    real = _kept.KeptModel.adopt

    def adopt(self, builder, abstraction):
        adopted.append(builder)
        return real(self, builder, abstraction)

    with monkeypatch.context() as patch:
        seen = _watched(patch)
        patch.setattr(_kept.KeptModel, "adopt", adopt)
        _run(data, tmp_path, monkeypatch, [{EXALT, FILLER, FILLER_TWO}, {EXALT, FILLER, FILLER_TWO, DAMAGE}], True)
    refused = [i for i, (verdict, _before, _after) in enumerate(seen) if verdict.startswith("refused:") and i + 1 < len(seen)]
    assert refused
    for i in refused:
        waiting = seen[i][2]
        asked_next = seen[i + 1][1]
        assert asked_next is waiting or (asked_next in adopted and asked_next is not waiting)  # kept, or replaced by a complete own build
    assert any(seen[i + 1][1] is not seen[i][2] for i in refused)  # at least one refused round's own build was adopted in its place
