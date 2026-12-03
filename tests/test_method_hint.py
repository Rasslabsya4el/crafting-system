"""A group of methods the caller names to be searched first, the method hint (#1927, OR-39, OR-40, OR-46, OR-59), through the planner's entry.

The small belt of `test_planner_blocking_crafts` with the rounds set by hand as in `test_proof_words` (round 1 the Exalted Orb, round 2 the
bench's two filler crafts). Worked by hand on that world (`test_second_time_limit`): with no net both rounds close and the plan costs 183.00
Chaos in all, proved; under 15 states 203.33 Chaos (round 1's plan, the Exalted Orb alone); under 8 states 615.00 Chaos. The Exalted Orb
alone, searched to its end, is 203.33 Chaos: the group `exalted-orb` as a hint is dearer than the usual search's 183.00. The group of both
methods, searched to its end, is 183.00 Chaos: as a hint it is cheaper than a usual search stopped at 8 states (615.00).

Each search of the run is the real search of that world; which net each runs under is set per search (`searches`: the hint's group is told
apart by its methods), and the clock is a hand clock each search moves by the seconds the test says it took, so the time each is given is
worked out by hand. Nothing reads the real clock.
"""

import dataclasses

import pytest
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_stop_is_not_unreachable import _settings, _target

import crafting_system.planner._entry as entry
from crafting_system.budget import NO_PLAN, Budget
from crafting_system.planner import PROOF_BEST_FOUND, PROOF_PROVED, PlanError, plan_cost, plan_hint, plan_stage, plan_target, proof_words
from crafting_system.planner import _limits
from crafting_system.prices import PriceFile

FIRST, SECOND = 600.0, 14_400.0
MACHINE = Budget(aim_seconds=60.0, seconds=FIRST, memory_mb=12_288.0, gap=0.01)
NO_NET = object()  # a search with no net: it runs to its end


class HandClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def perf_counter(self) -> float:
        return self.now


class Seen(list):
    """(which search, the budget it was given) in order: "hint" for the hint's group, "usual" for a stage of the usual search."""


@pytest.fixture
def searches(monkeypatch):
    """`searches(hint=..., usual=[...], hint_takes=..., usual_takes=...)`: the net of the hint's search and of each stage of the usual search
    in order (a states figure, `NO_NET`, or an error to raise), and the seconds each takes on the hand clock."""
    clock = HandClock()
    monkeypatch.setattr(entry, "time", clock)
    real = entry.plan_with_starts

    def set_up(hint=NO_NET, usual=(NO_NET,), hint_takes: float = 60.0, usual_takes: float = FIRST, hinted: bool = True):
        seen, stages = Seen(), list(usual)

        def plan_with_starts(*args, **kwargs):
            which = "hint" if hinted and not seen else "usual"  # the hint's group is searched first, before any stage of the usual search
            seen.append((which, kwargs["budget"]))
            how, takes = (hint, hint_takes) if which == "hint" else (stages.pop(0), usual_takes)
            clock.now += takes
            if isinstance(how, Exception):
                raise how
            kwargs["budget"] = None if how is NO_NET else Budget.in_states(how)
            return real(*args, **kwargs)

        monkeypatch.setattr(entry, "plan_with_starts", plan_with_starts)
        return seen

    return set_up


def settings(hint, second: float | None = None, found=None, **rest) -> entry.PlanSettings:
    return dataclasses.replace(_settings(None), budget=MACHINE, hint=hint, second_limit_seconds=second, found=found, **rest)


def run(tmp_path, data, asked, prices=None):
    return plan_target(data, _target(tmp_path, data), prices or _prices(), asked)


def hint_records(plan):
    return [limit for limit in plan.limits if limit.kind == _limits.HINT]


def test_a_hint_dearer_than_the_usual_search_keeps_the_usual_plan_and_says_what_the_hint_cost(tmp_path, data, rounds, searches):
    seen = searches()
    shown = []
    plan = run(tmp_path, data, settings(("exalted-orb",), found=shown.append))
    # the hint's group first, under half the craft's time (one limit of 600 s: 300 s), then the usual search with the 540 s left
    assert [(which, budget.seconds) for which, budget in seen] == [("hint", 300.0), ("usual", 540.0)]
    assert seen[0][1] == dataclasses.replace(MACHINE, seconds=300.0) and seen[1][1] == dataclasses.replace(MACHINE, seconds=540.0)
    # the first plan told is the hint's (203.33), then the usual search's cheaper 183.00; none told reads as proved
    assert [round(plan_cost(told), 2) for told in shown] == [203.33, 183.0]
    assert {proof_words(told).case for told in shown} == {PROOF_BEST_FOUND}
    # the answer is the usual search's plan, proved over every method, and its record says the hint's plan cost 203.33
    assert plan_cost(plan) == pytest.approx(183.0) and proof_words(plan).case == PROOF_PROVED and plan_hint(plan) is False
    (record,) = hint_records(plan)
    assert record.what == _limits.HINT_BEATEN
    assert record.reason() == (
        "this run was asked to search the group of methods exalted-orb first, and its plan cost 203.33 Chaos; then the search over every "
        "method ran in the time left, and its best plan cost 183.00 Chaos; so its plan is kept"
    )


def test_a_hint_cheaper_than_the_usual_search_is_the_answer_and_never_proved(tmp_path, data, rounds, searches):
    seen = searches(hint=NO_NET, usual=[8])  # the hint's group of both methods to its end: 183.00; the usual search stopped: 615.00
    shown = []
    plan = run(tmp_path, data, settings(("exalted-orb", "bench-craft", "exalted-orb"), found=shown.append, methods=None))
    assert [which for which, _ in seen] == ["hint", "usual"]
    assert seen[0][1].seconds == 300.0 and seen[1][1].seconds == 540.0
    assert plan_cost(plan) == pytest.approx(183.0) and plan_hint(plan) is True
    (record,) = hint_records(plan)
    assert record.what == _limits.HINT_KEPT
    assert record.reason() == (
        "this run was asked to search the group of methods exalted-orb, bench-craft first, and its plan cost 183.00 Chaos; then the search "
        "over every method ran in the time left, and its best plan cost 615.00 Chaos; so the plan of the group searched first is kept"
    )
    # proved over its own group, yet never said proved (OR-59): the sentence says where it comes from
    words = proof_words(plan)
    assert words.case == PROOF_BEST_FOUND and "Proved" not in words.sentence
    assert words.sentence.startswith("Best plan found, not proved to be the cheapest: it comes from the 5 crafts of the group of methods this run was asked to search first")
    # the plans told are the hint's, as its own groups held them (203.33, then 183.00); the usual search's dearer 615.00 is not told after them
    assert [round(plan_cost(told), 2) for told in shown] == [203.33, 183.0]


def test_a_hint_whose_group_gives_no_plan_leaves_the_usual_search_the_answer(tmp_path, data, rounds, searches):
    seen = searches(hint=PlanError(f"stopped after 300 s, {NO_PLAN}: nothing"))
    plan = run(tmp_path, data, settings(("exalted-orb",)))
    assert [which for which, _ in seen] == ["hint", "usual"] and plan_cost(plan) == pytest.approx(183.0) and plan_hint(plan) is False
    assert "and it gave no plan (stopped after 300 s, no plan found yet" in hint_records(plan)[0].reason()


def test_a_usual_search_with_no_plan_answers_with_the_hints_plan(tmp_path, data, rounds, searches):
    searches(hint=NO_NET, usual=[PlanError(f"stopped after 540 s, {NO_PLAN}: nothing")])
    plan = run(tmp_path, data, settings(("exalted-orb",)))
    assert plan_cost(plan) == pytest.approx(203.0 + 1 / 3) and plan_hint(plan) is True
    assert proof_words(plan).case == PROOF_BEST_FOUND and "ended with no cheaper plan" in proof_words(plan).sentence
    assert hint_records(plan)[0].reason().endswith("and it gave no plan (stopped after 540 s, no plan found yet: nothing); so the plan of the group searched first is the answer")


def test_with_a_second_limit_the_hint_takes_half_the_craft_and_the_usual_stages_keep_their_limits(tmp_path, data, rounds, searches):
    # the hint's group may take half the craft's 14,400 s; it takes 60 s, so the usual first stage has 540 s, and the second stage the time
    # left to 14,400 s counted from the start of the craft: 14,400 - 60 - 600 (the first stage's time on the hand clock) = 13,740 s
    seen = searches(hint=NO_NET, usual=[15, NO_NET], usual_takes=600.0)
    plan = run(tmp_path, data, settings(("exalted-orb",), second=SECOND))
    assert [(which, budget.seconds) for which, budget in seen] == [("hint", 7_200.0), ("usual", 540.0), ("usual", 13_740.0)]
    assert plan_stage(plan) == 2 and plan_cost(plan) == pytest.approx(183.0) and plan_hint(plan) is False


def test_a_hint_that_takes_the_whole_first_limit_leaves_the_usual_search_one_stage_to_the_second(tmp_path, data, rounds, searches):
    seen = searches(hint=NO_NET, usual=[NO_NET], hint_takes=900.0)  # past the first limit of 600 s
    plan = run(tmp_path, data, settings(("exalted-orb",), second=SECOND))
    assert [(which, budget.seconds) for which, budget in seen] == [("hint", 7_200.0), ("usual", 13_500.0)]
    assert plan_stage(plan) is None and plan_cost(plan) == pytest.approx(183.0)


def test_the_hints_share_is_a_setting(tmp_path, data, rounds, searches):
    seen = searches()
    run(tmp_path, data, settings(("exalted-orb",), hint_share=0.25))
    assert seen[0][1].seconds == 150.0
    for share in (0, 1, 1.5, -0.1, float("nan"), True, "half"):
        with pytest.raises(PlanError, match="share of the craft's time"):
            run(tmp_path, data, settings(("exalted-orb",), hint_share=share))


def test_a_run_counted_in_states_gives_the_hint_the_same_states_net(tmp_path, data, rounds):
    # nothing reads the clock: the hint's group and the usual search each run under the run's own states net (8 states: 615.00 both)
    plan = run(tmp_path, data, dataclasses.replace(_settings(8), hint=("exalted-orb", "bench-craft")))
    assert plan_cost(plan) == pytest.approx(615.0) and plan_hint(plan) is False


@pytest.mark.parametrize(
    "hint,words",
    [
        (("no-such-method",), "unknown action kind(s) or action label(s) no-such-method"),
        (("exalted-orb", "Essence of Nothing"), "unknown action kind(s) or action label(s) Essence of Nothing"),
        (("chaos-orb",), "the method hint names chaos-orb, which this run's methods setting does not offer"),
        (("hinekora-lock",), "the method hint names hinekora-lock, which this run's methods setting does not offer"),
        ((), "a method hint names at least one method"),
        ("exalted-orb", "a method hint names at least one method"),
        (("exalted-orb", " "), "a method hint names at least one method"),
    ],
)
def test_a_hint_naming_a_method_the_run_cannot_use_is_refused_by_name_before_any_search(tmp_path, data, rounds, searches, hint, words):
    seen = searches()
    with pytest.raises(PlanError) as raised:
        run(tmp_path, data, settings(hint))
    assert words in str(raised.value) and seen == []


def test_a_hint_naming_an_unpriced_method_is_refused_by_name(tmp_path, data, rounds, searches):
    seen = searches()
    full = _prices()
    prices = PriceFile(full.league, full.fetched_at, full.chaos_per_divine, {k: v for k, v in full.prices.items() if k != "Exalted Orb"})
    with pytest.raises(PlanError) as raised:
        run(tmp_path, data, settings(("exalted-orb",)), prices)
    assert str(raised.value) == "the method hint names methods with no price in this run's prices: exalted-orb (no price for Exalted Orb)"
    assert seen == []


def test_with_no_methods_setting_a_hint_naming_a_deferred_method_is_refused(tmp_path, data, rounds, searches):
    seen = searches()
    with pytest.raises(PlanError, match="the method hint names vaal, which"):
        run(tmp_path, data, settings(("vaal",), methods=None))
    assert seen == []


def test_no_hint_is_the_run_with_no_hint(tmp_path, data, rounds, searches):
    # one search under the machine's budget as given, no record of a hint, the same plan with or without the new settings' defaults
    seen = searches(usual=[15], hinted=False)
    plan = run(tmp_path, data, settings(None))
    assert [(which, budget) for which, budget in seen] == [("usual", MACHINE)]
    assert plan_hint(plan) is None and not hint_records(plan) and plan_cost(plan) == pytest.approx(203.0 + 1 / 3)
    assert entry.PlanSettings().hint is None


def test_a_hint_past_its_share_takes_nothing_more_from_the_usual_search(tmp_path, data, rounds, searches):
    # the hint's group ran 400 s against its 300 s (a build that ends nearly done may pass its net): the usual search still has 600 - 300 s
    seen = searches(hint=NO_NET, hint_takes=400.0)
    run(tmp_path, data, settings(("exalted-orb",)))
    assert [(which, budget.seconds) for which, budget in seen] == [("hint", 300.0), ("usual", 300.0)]


def test_a_hint_past_its_share_with_a_second_limit_moves_the_craft_on_by_its_overrun(tmp_path, data, rounds, searches):
    # 8,000 s against 7,200: the usual search runs once (the first limit is gone) with 14,400 - 7,200 = 7,200 s, as if the hint took its share
    seen = searches(hint=NO_NET, usual=[NO_NET], hint_takes=8_000.0)
    run(tmp_path, data, settings(("exalted-orb",), second=SECOND))
    assert [(which, budget.seconds) for which, budget in seen] == [("hint", 7_200.0), ("usual", 7_200.0)]


def test_a_tie_keeps_the_usual_searchs_plan(tmp_path, data, rounds, searches):
    # the hint's group of both methods and the usual search both end at 183.00: the usual plan, proved over every method, is kept
    searches(hint=NO_NET, usual=[NO_NET])
    plan = run(tmp_path, data, settings(("exalted-orb", "bench-craft")))
    assert plan_hint(plan) is False and proof_words(plan).case == PROOF_PROVED


def test_the_hints_group_is_searched_without_the_judged_routes_actions(tmp_path, data, rounds, searches, monkeypatch):
    given = []
    real = entry.plan_with_starts
    monkeypatch.setattr(entry, "plan_with_starts", lambda *a, **k: given.append(k["route_actions"]) or real(*a, **k))
    run(tmp_path, data, settings(("exalted-orb",), route_actions=("Exalted Orb",)))
    assert given == [None, ("Exalted Orb",)]


def test_a_hint_naming_a_method_offered_nothing_of_on_this_item_is_refused(tmp_path, data, rounds, searches):
    # the Divine Orb is a known kind, but the model offers none on this belt (no roll limit asked): the group would not hold it
    seen = searches()
    with pytest.raises(PlanError, match="the method hint names methods the planner offers nothing of on this item: divine-orb"):
        run(tmp_path, data, settings(("exalted-orb", "divine-orb"), methods=None))
    assert seen == []
