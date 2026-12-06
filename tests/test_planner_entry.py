"""The planner's one entry, called with no command line (ticket #880): `plan_target(data, target, prices, settings)` on R12's fixture.

Done when (the ticket): a test calls the planner's entry directly and gets the same plan the command prints. The command is run once on
R12 (`cli_support.run`); the entry is then called with the settings that run had, and its plan must give the same text report and the same
JSON policy, line for line, but for the two run times. The other tests pin what the entry is: `plan_with_starts` under one name, with
the planner's own defaults, and a plan that cannot be finished when nobody presents it (issue #882).
"""

import dataclasses
import inspect
import json

import pytest
from cli_support import R12, TODAY, price_file, r12_named, read_json
from cli_support import run as run_command
from limits_support import labels_of, of_kind, only
from targets_support import DATA

import crafting_system.planner as planner
from crafting_system.budget import Budget
from crafting_system.cli import build_report, policy_document, reference_beside, render_text
from crafting_system.config import load_config
from crafting_system.planner import BUDGET_SECONDS, Plan, PlanError, PlanSettings, USABLE_STEP_USES, make_plan, plan_target, plan_with_starts
from crafting_system.planner import _presenter
from crafting_system.targets import TargetError, load_target

RUN_TIME = "Run time: "  # the one line of the text that holds seconds
TIMINGS = "timings_seconds"  # the one object of the JSON that holds seconds


def without_times(text: str) -> list[str]:
    return [line for line in text.splitlines() if not line.startswith(RUN_TIME)]


def settings_of_the_command() -> PlanSettings:
    """What `cli_support.run` makes the command ask of the planner: the settings file's defaults, the fixed day, the default aim and no net."""
    config = load_config({})
    return PlanSettings(
        recipe_starts=config.recipe_starts,
        price_source=config.price_source,
        price_gap_percent=config.price_gap_percent,
        today=TODAY,
        budget=Budget(aim_seconds=BUDGET_SECONDS, seconds=None, memory_mb=None),
        strands=config.memory_strands,
    )


def test_the_entry_gives_the_plan_the_command_prints_on_r12(tmp_path, capsys, monkeypatch):
    # counted in states on both sides (#886: with every method on R12 is searched in rounds, whose limit states each round's seconds
    # otherwise; `Budget.in_states`, docs/ci.md). 100,000 states never bind: the fixture R12's rounds close in under 100 states each.
    from crafting_system.cli import _main

    monkeypatch.setattr(_main, "run_budget", lambda *args, **kwargs: Budget.in_states(100_000))
    code, out = run_command(tmp_path, prices=price_file())
    printed = capsys.readouterr().out
    assert code == 0

    settings = dataclasses.replace(settings_of_the_command(), budget=Budget.in_states(100_000))
    plan = plan_target(DATA, load_target(R12, DATA), price_file(), settings)

    assert isinstance(plan, Plan)
    report = build_report(plan, DATA)
    guide, recorded = reference_beside(DATA, plan, load_target(R12, DATA)).cost()  # R12 is a reference craft: its guide's cost is said (#1584)
    text = render_text(report, None, target_name=R12.name, guide=guide, guide_recorded=recorded)
    assert without_times(text) == without_times(printed)[: len(without_times(text))]  # the command then says where it wrote its files
    assert [line for line in without_times(printed)[len(without_times(text)) :] if line] == [
        f"JSON policy written to {out}",
        f"Route view written to {out.parent / (R12.stem + '.route.html')}",
    ]
    document = json.loads(json.dumps(policy_document(report, None, target_name=R12.name, guide=guide, guide_recorded=recorded)))  # as the file holds it
    written = read_json(out)
    assert document.keys() == written.keys() and TIMINGS in written
    assert {key: value for key, value in document.items() if key != TIMINGS} == {key: value for key, value in written.items() if key != TIMINGS}


def test_the_entry_is_the_start_choice_with_the_settings_passed_by_name(monkeypatch):
    seen = {}

    def spy(data, target, prices, **fields):
        seen.update(data=data, target=target, prices=prices, fields=fields)
        return "the plan"

    monkeypatch.setattr(planner._entry, "plan_with_starts", spy)
    monkeypatch.setattr(planner._entry, "with_break_evens", lambda data, target, prices, plan, budget, **settings: plan)  # #354: after the answer
    settings = PlanSettings(
        recipe_starts=False, start_price=7.0, price_source="trade", price_gap_percent=35.0, today=TODAY,
        budget=Budget(aim_seconds=None, seconds=5.0, memory_mb=None), strands=True, solver="envelope", judges_route=True,
    )  # fmt: skip

    assert plan_target("data", "target", "prices", settings) == "the plan"
    assert (seen["data"], seen["target"], seen["prices"]) == ("data", "target", "prices")
    # every setting, each under its own name, and nothing else; the request's time limit is folded into the budget (#1577, `request_budget`),
    # and the net on one step's uses is the entry's own, read on the plan it hands over (#1628, `tests/test_usable_plan_1628.py`)
    # and the two time limits are the entry's own stages (#1712, `tests/test_second_time_limit.py`), as is a hint's group (#1927)
    # and the break-evens of the starts with no price are worked out after the whole answer (#354), never inside it
    assert seen["fields"] == {
        **{name: value for name, value in vars(settings).items() if name not in ("time_limit_seconds", "usable_step_uses", "second_limit_seconds", "found", "hint", "hint_share", "recipe_share")},
        "break_evens": False,
    }


def test_the_defaults_of_the_settings_are_the_planners_own():
    """A caller that gives no settings gets what `plan_with_starts` and `make_plan` do by themselves."""
    start_choice = inspect.signature(plan_with_starts).parameters
    one_plan = inspect.signature(make_plan).parameters
    for field in dataclasses.fields(PlanSettings):
        if field.name == "time_limit_seconds":  # the entry's own: None keeps the budget as given (#1577, `tests/test_request_time_limit.py`)
            assert field.default is None
            continue
        if field.name == "usable_step_uses":  # the entry's own net on one step's uses (#1628, `tests/test_usable_plan_1628.py`)
            assert field.default == USABLE_STEP_USES
            continue
        if field.name in ("second_limit_seconds", "found"):  # the entry's own second stage: none by default (#1712)
            assert field.default is None
            continue
        if field.name == "recipe_share":  # the entry's own recipe search after the answer: none by default (#2261, `tests/test_recipe_with_plan_2261.py`)
            assert field.default is None
            continue
        if field.name in ("hint", "hint_share"):  # the entry's own group searched first: none by default (#1927, `tests/test_method_hint.py`)
            assert field.default == {"hint": None, "hint_share": 0.5}[field.name]
            continue
        own = start_choice[field.name] if field.name in start_choice else one_plan[field.name]
        assert field.default == own.default, field.name


def test_with_recipe_starts_off_the_entry_is_the_plan_of_the_targets_own_item():
    target = load_target(R12, DATA)

    # counted in states on both sides, as above: under a net of time the rounds' limit states each round's seconds, which two runs do not share
    states = Budget.in_states(100_000)
    plan = plan_target(DATA, target, price_file(), PlanSettings(recipe_starts=False, budget=states))
    direct = make_plan(DATA, target, price_file(), budget=states)

    assert plan.starts is None and direct.starts is None
    assert plan.mean_remaining == direct.mean_remaining and plan.limits == direct.limits
    assert plan.risk.p90 == direct.risk.p90


def test_a_plan_is_not_finished_when_no_presenter_is_named(monkeypatch):
    """Issue #882: the page's maths tells part of `Plan.limits`, so a plan with no presenter is an error, never a plan with fewer limits."""
    monkeypatch.setattr(_presenter, "_SOURCE", None)

    with pytest.raises(RuntimeError, match="no presenter of plans is named"):
        plan_target(DATA, load_target(R12, DATA), price_file())


def test_a_caller_that_presents_nothing_says_so_and_gets_the_other_limits(monkeypatch):
    # R12's methods named: one search (#886: with every method on, the rounds' limit states each round's seconds, which two runs do not share)
    target = r12_named()
    shown = plan_target(DATA, target, price_file())
    monkeypatch.setattr(_presenter, "_SOURCE", None)
    planner.present_with(lambda plan: ())

    bare = plan_target(DATA, target, price_file())

    assert set(bare.limits) <= set(shown.limits) and bare.mean_remaining == shown.mean_remaining


# -- the methods a run may use are its setting, not the target's (#405, OR-5, OR-13, OR-41) ------------------------------------------------

NAMED = ("chaos-orb", "harvest-reforge")  # the methods a file of R12 once named (#405: a target names none)


def test_a_target_is_planned_with_every_beta_method_and_a_methods_setting_restricts_the_run_to_its_methods(tmp_path, monkeypatch):
    """Done when of #405: a target whose file named only some kinds (`NAMED`) is refused with its key, planned with every beta method
    without it, and planned with those kinds alone when the run's setting names them; the answer says which methods it left out. What a run
    considered is read off the plan's offers, those of the round that made it: so the rounds here are main's widening alone, whose every
    round holds the rounds before it (the plan-led growth, #1414, holds the plan's support and the offers it names instead)."""
    from crafting_system.planner import _growth

    monkeypatch.setattr(_growth, "GROWS", False)
    keyed = tmp_path / R12.name
    keyed.write_text(R12.read_text(encoding="utf-8") + f"\nactions: [{', '.join(NAMED)}]\n", encoding="utf-8")
    with pytest.raises(TargetError, match="a target no longer names the methods the planner may use"):
        load_target(keyed, DATA)

    target = load_target(R12, DATA)
    states = Budget.in_states(100_000)  # counted in states: with every method R12 is searched in rounds (see the first test)
    every = plan_target(DATA, target, price_file(), PlanSettings(recipe_starts=False, budget=states))
    named = plan_target(DATA, target, price_file(), PlanSettings(recipe_starts=False, budget=states, methods=NAMED))

    assert target.actions is None and every.target.actions is None and named.target.actions == NAMED
    # what each run considered: the offers it priced, and those it had to leave out for want of a price (the fixture prices few)
    offered, restricted = (labels_of(plan.limits, "unpriced") | {priced.label for priced in plan.offers} for plan in (every, named))
    assert restricted < offered  # the setting takes methods away and adds none
    assert {"Exalted Orb", "Orb of Annulment", "Essence of Hysteria"} <= offered - restricted  # beta methods a key used to hide (OR-41)
    assert not of_kind(every.limits, "kinds-not-named")  # every beta method: nothing is said to be left out by the setting
    left_out = only(named.limits, "kinds-not-named")
    assert "Exalted Orb" in left_out.labels and "Chaos Orb" not in left_out.labels
    assert left_out.why == "kinds the run's methods setting does not name"
    assert named.mean_remaining >= every.mean_remaining - 1e-9  # fewer methods never make the plan cheaper


def test_the_command_passes_its_methods_option_to_the_planner_and_says_what_the_run_left_out(tmp_path, capsys, monkeypatch):
    from crafting_system.cli import _main

    monkeypatch.setattr(_main, "run_budget", lambda *args, **kwargs: Budget.in_states(100_000))
    code, out = run_command(tmp_path, "--methods", " chaos-orb, harvest-reforge ,chaos-orb", prices=price_file())
    printed = capsys.readouterr().out

    assert code == 0
    named = plan_target(DATA, load_target(R12, DATA), price_file(), dataclasses.replace(settings_of_the_command(), budget=Budget.in_states(100_000), methods=NAMED))
    assert read_json(out)["offered_actions"] == [priced.label for priced in named.offers]  # the command planned what the setting allows
    guide, recorded = reference_beside(DATA, named, load_target(R12, DATA)).cost()  # R12 is a reference craft: its guide's cost is said (#1584)
    assert render_text(build_report(named, DATA), None, target_name=R12.name, guide=guide, guide_recorded=recorded).splitlines()[:5] == printed.splitlines()[:5]
    assert "kinds the run's methods setting does not name" in printed  # the text says the run allowed fewer than every beta method


def test_a_methods_setting_that_names_an_unknown_method_or_none_is_refused_in_the_planners_words(tmp_path, capsys):
    with pytest.raises(ValueError, match="unknown action kind"):
        plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, methods=("no-such-orb",)))
    with pytest.raises(PlanError, match="the methods setting must name at least one method"):
        plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, methods=()))
    with pytest.raises(SystemExit):
        run_command(tmp_path, "--methods", " , ")
    assert "name at least one method" in capsys.readouterr().err
