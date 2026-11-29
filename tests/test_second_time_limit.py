"""A craft whose plan is not proved when the first time limit ends plans on to a second limit (#1712, OR-39, OR-40, OR-59).

Through the planner's entry on the small belt of `test_planner_blocking_crafts` (the rounds set by hand as in `test_proof_words`: round 1 the
Exalted Orb, round 2 the bench's two filler crafts). Worked by hand on that world, one run of the search ends so, by the states it may know:

* no net: both rounds close, the plan costs 183.00 Chaos in all and is proved;
* 15 states: round 1 closes and round 2 stops, 203.33 Chaos, best found, not proved;
* 8 states: round 1 stops, 615.00 Chaos, best found, not proved;
* 3 states: no round makes a plan, "no plan found yet".

The entry's two stages run on the clock; here each stage's search is the real search of that world under the states net the stage's seconds
stand for (`STAGES`), and the clock is a hand clock that each stage moves by the seconds the test says it took, so every figure is worked
out by hand: a first limit of 600 s and a second of 14,400 s, a first stage that takes its 600 s, a second stage whose net is
14,400 - 600 = 13,800 s. Nothing reads the real clock.
"""

import dataclasses
import json

import pytest
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_stop_is_not_unreachable import _settings, _target

import crafting_system.planner._entry as entry
from crafting_system.budget import NO_PLAN, Budget
from crafting_system.config import load_config
from crafting_system.cli import _main
from crafting_system.planner import (
    FIRST_STAGE,
    PROOF_BEST_FOUND,
    PROOF_PROVED,
    SECOND_STAGE,
    PlanError,
    plan_cost,
    plan_stage,
    plan_target,
    proof_words,
)
from crafting_system.planner import _limits, _rounds

FIRST, SECOND = 600.0, 14_400.0
MACHINE = Budget(aim_seconds=60.0, seconds=FIRST, memory_mb=12_288.0, gap=0.01)
NO_NET = object()  # a stage whose search has no net: it runs to its end


class HandClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def perf_counter(self) -> float:
        return self.now


@pytest.fixture
def stages(monkeypatch):
    """`stages(first=..., second=...)`: what each stage's search is (a states net, `NO_NET`, or an error to raise) and how long it takes on
    the hand clock; returns the budgets the stages were run under, in order."""
    clock = HandClock()
    monkeypatch.setattr(entry, "time", clock)
    real = entry.plan_with_starts

    def set_up(first, second=None, first_takes: float = FIRST, second_takes: float = 1_000.0):
        seen = Seen()

        def plan_with_starts(*args, **kwargs):
            budget = kwargs["budget"]
            seen.append(budget)
            how, takes = (first, first_takes) if len(seen) == 1 else (second, second_takes)
            clock.now += takes
            if isinstance(how, Exception):
                raise how
            kwargs["budget"] = None if how is NO_NET else Budget.in_states(how)
            try:
                return real(*args, **kwargs)
            finally:
                seen.ended += 1

        monkeypatch.setattr(entry, "plan_with_starts", plan_with_starts)
        return seen

    return set_up


class Seen(list):
    """The budgets the stages were run under, in order, and how many stages have ended."""

    ended = 0


class Shown(list):
    """What `found` was told, in order; with `seen`, also when: (the stage running, the stages ended) as each was told."""

    def __init__(self, seen: Seen | None = None) -> None:
        super().__init__()
        self.seen, self.when = seen, []

    def append(self, plan) -> None:
        super().append(plan)
        if self.seen is not None:
            self.when.append((len(self.seen), self.seen.ended))

    def costs(self) -> list[float]:
        return [round(plan_cost(plan), 2) for plan in self]


def settings(second: float | None = SECOND, shown: Shown | None = None, **rest) -> entry.PlanSettings:
    told = shown if shown is not None else Shown()
    return dataclasses.replace(_settings(None), budget=MACHINE, second_limit_seconds=second, found=told.append, **rest)


def stage_record(plan):
    return [limit for limit in plan.limits if limit.kind == _limits.TIME_STAGES]


def run(tmp_path, data, asked):
    return plan_target(data, _target(tmp_path, data), _prices(), asked)


def test_a_plan_proved_at_the_first_limit_is_returned_at_once(tmp_path, data, rounds, stages):
    seen = stages(first=NO_NET)
    shown = Shown(seen)
    plan = run(tmp_path, data, settings(shown=shown))
    assert len(seen) == 1 and seen[0] == MACHINE  # one stage, under the first limit
    assert proof_words(plan).case == PROOF_PROVED and plan_cost(plan) == pytest.approx(183.0)
    assert plan_stage(plan) is None and not stage_record(plan)
    # the plans the rounds held were told meanwhile (#1759), round 1's 203.33 then round 2's 183.00, while the stage ran; each reads as the
    # best so far, never as proved: only the answer is proved
    assert shown.costs() == [203.33, 183.0] and shown.when == [(1, 0), (1, 0)]
    assert {proof_words(told).case for told in shown} == {PROOF_BEST_FOUND} and {told.search.stopped for told in shown} == {entry.HELD}


def test_a_plan_not_proved_plans_on_and_the_second_limit_counts_from_the_start(tmp_path, data, rounds, stages):
    seen = stages(first=15, second=NO_NET)
    shown = Shown(seen)
    plan = run(tmp_path, data, settings(shown=shown))
    # the second stage has the second limit less the 600 s the first took: 13,800 s; the aim, the memory net and the gap are the machine's
    assert [budget.seconds for budget in seen] == [FIRST, SECOND - FIRST]
    assert seen[1] == dataclasses.replace(MACHINE, seconds=13_800.0)
    # told meanwhile (#1759): round 1's plan as the first stage held it (203.33), then the second stage's cheaper 183.00 while that stage
    # ran; the first limit's answer, the same 203.33, is not told twice; none reads as proved
    assert shown.costs() == [203.33, 183.0] and shown.when == [(1, 0), (2, 1)]
    assert {proof_words(told).case for told in shown} == {PROOF_BEST_FOUND}
    # the second stage's plan is cheaper (183.00) and proved: it is the answer, and the answer says it came from the second limit
    assert plan_cost(plan) == pytest.approx(183.0) and proof_words(plan).case == PROOF_PROVED
    assert plan_stage(plan) == 2
    (record,) = stage_record(plan)
    assert record.what == SECOND_STAGE
    assert record.reason() == (
        "the plan was not proved within the first time limit of 10 minutes, and the search had not finished every group of methods, so it "
        "started over with the time left to the second limit of 240 minutes; it made this plan at 183.00 Chaos, against 203.33 Chaos at the first limit; 27 minutes in all"
    )  # 600 s and 1,000 s on the hand clock: 1,600 s, 27 minutes


def test_a_second_stage_that_finds_nothing_better_keeps_the_first_plan(tmp_path, data, rounds, stages):
    stages(first=15, second=8)  # the second run stops sooner (615.00 Chaos): dearer than the plan in hand
    plan = run(tmp_path, data, settings())
    assert plan_cost(plan) == pytest.approx(203.0 + 1 / 3) and plan_stage(plan) == 1
    (record,) = stage_record(plan)
    assert record.what == FIRST_STAGE and "its best plan cost 615.00 Chaos, no less than the 203.33 Chaos of this plan" in record.reason()
    # the honest label stays: the plan kept is still best found, not proved (OR-59)
    assert proof_words(plan).case == PROOF_BEST_FOUND


def test_a_second_stage_that_ends_the_same_and_not_proved_keeps_the_first_plan(tmp_path, data, rounds, stages):
    stages(first=15, second=15)
    plan = run(tmp_path, data, settings())
    assert plan_stage(plan) == 1 and plan_cost(plan) == pytest.approx(203.0 + 1 / 3)


def test_a_second_stage_that_fails_keeps_the_first_plan(tmp_path, data, rounds, stages):
    stages(first=15, second=PlanError(f"stopped after 13,800 s, {NO_PLAN}: nothing"))
    plan = run(tmp_path, data, settings())
    assert plan_stage(plan) == 1 and plan_cost(plan) == pytest.approx(203.0 + 1 / 3)
    assert "that run ended with no plan it could answer with, so the plan of the first limit is kept" in stage_record(plan)[0].reason()


def test_a_first_stage_with_no_plan_yet_shows_each_cheaper_plan_of_the_second_as_it_is_found(tmp_path, data, rounds, stages):
    # #1759 (R04 in launch mode: no plan at the first limit, 17,359 c held at minute 31 and shown only when the second stage ended)
    seen = stages(first=3, second=NO_NET)
    shown = Shown(seen)
    plan = run(tmp_path, data, settings(shown=shown))
    assert len(seen) == 2
    # nothing at the first limit; in the second stage, round 1's plan (203.33) as soon as its round ended, then the cheaper 183.00 of round
    # 2, both while the second stage still ran (it had not ended: one stage ended, the first)
    assert shown.costs() == [203.33, 183.0] and shown.when == [(2, 1), (2, 1)]
    # the answer is as it was before the plans were told: the second stage's, with its record
    assert plan_stage(plan) == 2 and plan_cost(plan) == pytest.approx(183.0)
    assert "since the first run stopped with no plan" in stage_record(plan)[0].reason()


def test_a_plan_dearer_than_the_one_shown_is_not_shown(tmp_path, data, rounds, stages):
    seen = stages(first=15, second=8)  # the second stage's only plan, round 1's 615.00, is dearer than the 203.33 shown
    shown = Shown(seen)
    plan = run(tmp_path, data, settings(shown=shown))
    assert shown.costs() == [203.33] and shown.when == [(1, 0)]  # nothing told in the second stage, nor the same plan twice
    assert plan_stage(plan) == 1 and plan_cost(plan) == pytest.approx(203.0 + 1 / 3)


def test_a_cheaper_plan_of_the_second_stage_replaces_the_first_limits(tmp_path, data, rounds, stages):
    seen = stages(first=8, second=NO_NET)  # 615.00 at the first limit; the second stage holds 203.33, then 183.00
    shown = Shown(seen)
    run(tmp_path, data, settings(shown=shown))
    # the second stage's round 1 plan is cheaper than the 615.00 shown: told as its round ended, before the stage did; so is round 2's
    assert shown.costs() == [615.0, 203.33, 183.0] and shown.when == [(1, 0), (2, 1), (2, 1)]


@pytest.mark.parametrize("first,second", [(NO_NET, None), (15, NO_NET), (15, 8), (3, NO_NET), (8, NO_NET)])
def test_telling_the_plans_changes_neither_the_answer_nor_its_records(tmp_path, data, rounds, stages, first, second):
    stages(first=first, second=second)
    told = run(tmp_path, data, settings(shown=Shown()))
    stages(first=first, second=second)
    quiet = run(tmp_path, data, dataclasses.replace(settings(), found=None))
    assert plan_cost(told) == plan_cost(quiet) and told.limits == quiet.limits and proof_words(told) == proof_words(quiet)
    untimed = lambda plan: [dataclasses.replace(record, seconds=0.0) for record in plan.search.widening]  # noqa: E731 (a round's seconds are the real clock's)
    assert untimed(told) == untimed(quiet) and told.policy == quiet.policy


def test_a_first_limit_answer_with_no_plan_told_before_is_told(tmp_path, data, rounds, stages, monkeypatch):
    # a search that tells nothing while it runs (one search, no rounds): the first limit's answer is told when the run plans on
    monkeypatch.setattr(_rounds, "told", lambda plan: None)
    seen = stages(first=15, second=8)
    shown = Shown(seen)
    run(tmp_path, data, settings(shown=shown))
    assert shown.costs() == [203.33] and shown.when == [(1, 1)]


def test_an_unusable_plan_is_not_shown(tmp_path, data, rounds, stages):
    # a plan the answer would refuse as unusable (#1628) is not shown meanwhile either
    stages(first=15, second=NO_NET)
    shown = Shown()
    with pytest.raises(entry.UnusablePlan):
        run(tmp_path, data, settings(shown=shown, usable_step_uses=0.5))
    assert shown == []


def test_no_plan_at_either_limit_raises_the_second_stages_words(tmp_path, data, rounds, stages):
    stages(first=3, second=3)
    with pytest.raises(PlanError, match=NO_PLAN):
        run(tmp_path, data, settings())


def test_a_refusal_that_is_no_stop_is_raised_at_once(tmp_path, data, rounds, stages):
    seen = stages(first=PlanError("no price for the start item"))
    with pytest.raises(PlanError, match="no price for the start item"):
        run(tmp_path, data, settings())
    assert len(seen) == 1


def test_no_time_left_to_the_second_limit_is_a_run_of_one_stage(tmp_path, data, rounds, stages):
    seen = stages(first=15, first_takes=700.0)  # the first stage ran 700 s against a second limit of 650 s
    shown = Shown()
    plan = run(tmp_path, data, settings(second=650.0, shown=shown))
    assert len(seen) == 1 and plan_stage(plan) is None  # no second stage ran: the run is of one stage
    assert shown.costs() == [203.33]  # the plan held while the first stage ran was told; the answer is the run's, returned


@pytest.mark.parametrize(
    "asked",
    [
        settings(second=None),  # no second limit set
        settings(second=FIRST),  # a second limit not past the first
        settings(time_limit_seconds=300),  # a request that names its own limit: that limit is the whole craft's (#1577)
    ],
)
def test_one_stage_when_the_run_has_no_second_limit(tmp_path, data, rounds, stages, asked):
    seen = stages(first=15)
    plan = run(tmp_path, data, asked)
    assert len(seen) == 1 and plan_stage(plan) is None and proof_words(plan).case == PROOF_BEST_FOUND


def test_a_first_stage_with_no_time_net_has_no_second_stage(tmp_path, data, rounds, stages):
    seen = stages(first=15)
    run(tmp_path, data, dataclasses.replace(settings(), budget=dataclasses.replace(MACHINE, seconds=None)))
    assert len(seen) == 1


def test_a_second_limit_is_a_number_of_seconds(tmp_path, data, rounds):
    with pytest.raises(PlanError, match="a number of seconds above zero"):
        run(tmp_path, data, settings(second=0))


def test_a_run_counted_in_states_has_one_stage_whatever_the_second_limit(tmp_path, data, rounds):
    # its work is counted in states, never in seconds: the machine's second limit does not apply to it (the goldens, fixtures and records)
    shown = Shown()
    plan = run(tmp_path, data, dataclasses.replace(settings(shown=shown), budget=Budget.in_states(15)))
    assert plan_stage(plan) is None and shown == [] and plan_cost(plan) == pytest.approx(203.0 + 1 / 3)


def ended_as(plan, status):
    """`plan` with every group of methods that its share stopped ended by `status` instead (a hand-made end, read by `plans_on` only)."""
    info = plan.search
    records = tuple(dataclasses.replace(record, status=status) if record.status == _rounds.STOPPED else record for record in info.widening)
    plan.packed.info["envelope"] = dataclasses.replace(info, widening=records)
    return plan


def test_only_a_group_ended_on_its_share_or_not_tried_plans_on(tmp_path, data, rounds):
    stopped = run(tmp_path, data, _settings(15))  # round 1 closed, round 2 stopped on its share
    assert entry.plans_on(stopped)
    assert entry.plans_on(ended_as(run(tmp_path, data, _settings(15)), _rounds.UNTRIED))
    assert entry.plans_on(ended_as(run(tmp_path, data, _settings(15)), _rounds.GAVE_WAY))
    # a refused group took no time from the others and is refused again by a longer run: no second stage
    assert not entry.plans_on(ended_as(run(tmp_path, data, _settings(15)), _rounds.REFUSED))
    assert not entry.plans_on(run(tmp_path, data, _settings(None)))  # proved


def test_a_show_that_fails_loses_neither_the_plan_nor_the_second_stage(tmp_path, data, rounds, stages):
    seen = stages(first=15, second=NO_NET)

    def broken(plan):
        raise OSError("the disk is full")

    plan = run(tmp_path, data, dataclasses.replace(settings(), found=broken))
    assert len(seen) == 2 and plan_stage(plan) == 2


def test_the_command_writes_the_first_plan_meanwhile_and_says_so(tmp_path, data, rounds, capsys):
    plan = run(tmp_path, data, _settings(15))
    out = tmp_path / "out" / "belt.policy.json"
    out.parent.mkdir()
    _main.show_plan_found(plan, out, "belt.yaml", 1_860.0)
    assert json.loads(out.read_text(encoding="utf-8"))["proof"]["case"] == PROOF_BEST_FOUND
    said = capsys.readouterr().out
    assert said.startswith("At minute 31 the search holds a plan that costs 203.33 Chaos, best found so far") and "and the search goes on" in said
    # a record that cannot be written is said, and the run goes on
    (tmp_path / "a file").write_text("")
    _main.show_plan_found(plan, tmp_path / "a file" / "x.json", "belt.yaml", 60.0)  # a folder that is a file
    assert "not written" in capsys.readouterr().err


def test_the_machine_setting_is_four_hours_by_default_and_can_be_turned_off(tmp_path):
    (tmp_path / "pyproject.toml").write_text("")
    assert load_config({}, project_root=tmp_path).second_time_limit_seconds == 14_400.0
    (tmp_path / "crafting.toml").write_text('[planner]\nsecond_time_limit_seconds = "none"\n')
    assert load_config({}, project_root=tmp_path).second_time_limit_seconds is None
    (tmp_path / "crafting.toml").write_text("[planner]\nsecond_time_limit_seconds = 1800\n")
    assert load_config({}, project_root=tmp_path).second_time_limit_seconds == 1800.0
    (tmp_path / "crafting.toml").write_text("[planner]\nsecond_time_limit_seconds = 0\n")
    with pytest.raises(ValueError, match="second_time_limit_seconds"):
        load_config({}, project_root=tmp_path)


def test_the_command_takes_the_second_limit_from_its_settings_unless_a_time_limit_is_given_alone(tmp_path):
    (tmp_path / "pyproject.toml").write_text("")
    config = load_config({}, project_root=tmp_path)
    assert _main.second_limit(config) == 14_400.0
    assert _main.second_limit(config, time_limit=120.0) is None  # `--time-limit` alone is the whole run's limit
    assert _main.second_limit(config, time_limit=120.0, second=900.0) == 900.0
    assert _main.second_limit(config, second=None) is None  # `--second-time-limit none`


def test_the_command_writes_and_says_each_plan_the_rounds_hold(tmp_path, data, rounds, stages, capsys):
    # the command's own listener inside the entry (#1759): a plan a round holds has no risk yet, and its record and line are still written
    stages(first=3, second=NO_NET)
    out = tmp_path / "out" / "belt.policy.json"
    out.parent.mkdir()
    records = []

    def show(plan):
        _main.show_plan_found(plan, out, "belt.yaml", 1_860.0)
        records.append(json.loads(out.read_text(encoding="utf-8")))

    plan = run(tmp_path, data, dataclasses.replace(settings(), found=show))
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("At minute 31")]
    assert len(lines) == 2 and "203.33 Chaos" in lines[0] and "183.00 Chaos" in lines[1]
    assert [round(record["totals"]["mean_cost"]["value"], 2) for record in records] == [203.33, 183.0]
    # each reads as the best so far while the search runs, never as proved (OR-59)
    for record in records:
        assert record["proof"]["case"] == PROOF_BEST_FOUND and "the search is still running" in record["proof"]["sentence"]
    assert proof_words(plan).case == PROOF_PROVED  # the answer says what it proved
