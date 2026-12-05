"""A run that names its methods, and a reference that names its guide's (#2090, OR-5, OR-59), through the planner's one entry.

A run's methods setting (`PlanSettings.methods`, `--methods`, the site's `methods.allowed`) may leave methods out; a reference craft may name
its guide's own methods in its data (`BenchmarkRoute.methods = GUIDE_METHODS`), as the owner allowed for the guide's hints on 2026-12-04.
Either way the answer lists what was left out ("Not offered", "Offered only as named") and is never said proved: it is proved, at most, over
the methods the run was asked to use, and its proof sentence says "every method this run was asked to use", never "every method offered on this item" (#2147: no count of crafts)
(OR-59). The small world is the fixture belt of `test_planner_blocking_crafts`: an Exalted Orb reaches the top Life prefix, two bench
filler crafts do not. R12's fixture stands for a reference whose guide names one action.
"""

import dataclasses
import re
from html import escape

import pytest
from cli_support import price_file, read_json
from cli_support import run as run_command
from test_cli_benchmark import entry_of, run_benchmark
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_stop_is_not_unreachable import _settings, _target

import crafting_system.cli._benchmark as benchmark_module
from crafting_system.planner import (
    PROOF_BEST_FOUND,
    PROOF_NAMED_OUT,
    PROOF_PROVED,
    UnusablePlan,
    _growth,
    named_only,
    no_plan_answer,
    plan_target,
    proof_words,
)
from crafting_system.planner._limits import NAMED_IN_PART, NOT_NAMED

ASKED = "every method this run was asked to use"  # the methods, never a count of crafts (#2147)


@pytest.fixture(autouse=True)
def _one_search(monkeypatch):
    monkeypatch.setattr(_growth, "GROWS", False)


def test_a_run_whose_setting_leaves_kinds_out_is_proved_only_over_the_methods_it_was_asked_to_use(tmp_path, data):
    plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(None, methods=("exalted-orb", "bench-craft")))
    assert named_only(plan) and any(limit.kind == NOT_NAMED for limit in plan.limits)
    words = proof_words(plan, guide=500.0)
    assert words.case == PROOF_BEST_FOUND and words.open == words.tried_together
    assert words.sentence.startswith(
        f"Best plan found, not proved to be the cheapest over every method: no cheaper plan exists among {ASKED}, each checked to the end."
        + PROOF_NAMED_OUT
    )
    assert "this planner can use on this item" not in words.sentence and "Proved" not in words.sentence
    assert words.sentence.endswith("this plan is cheaper than the guide's.")  # the cost against the guide stays (OR-59)


def test_a_run_that_names_single_actions_of_a_kind_says_they_were_offered_only_as_named(tmp_path, data):
    plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(None, methods=("Exalted Orb", "bench-craft")))
    (in_part,) = [limit for limit in plan.limits if limit.kind == NAMED_IN_PART]
    assert in_part.what == "Offered only as named" and len(in_part.labels) == 1 and "Exalted Orb" in in_part.labels[0]
    words = proof_words(plan)
    assert words.case == PROOF_BEST_FOUND and ASKED in words.sentence and words.sentence.endswith(PROOF_NAMED_OUT)


def test_a_run_that_stops_with_named_methods_names_them(tmp_path, data):
    plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(5, methods=("exalted-orb", "bench-craft")))
    words = proof_words(plan)
    assert words.case == PROOF_BEST_FOUND and "ran out of time or memory" in words.sentence and f"checking {ASKED} together" in words.sentence and "this planner can use on this item" not in words.sentence


def test_the_same_plan_with_nothing_left_out_is_proved(tmp_path, data):
    # the rule is the setting's, not the plan's: the same plan without the setting's limits reads as before (every action held and finished)
    plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(None, methods=("exalted-orb", "bench-craft")))
    every = dataclasses.replace(plan, limits=tuple(limit for limit in plan.limits if limit.kind not in (NOT_NAMED, NAMED_IN_PART)))
    assert not named_only(every) and proof_words(every).case == PROOF_PROVED


def test_the_command_s_text_json_and_page_say_a_named_run_is_not_proved(tmp_path, capsys):
    code, out = run_command(tmp_path, "--methods", "chaos-orb,harvest-reforge", prices=price_file())
    assert code == 0
    proof = read_json(out)["proof"]
    assert proof["case"] == PROOF_BEST_FOUND and ASKED in proof["sentence"]
    (line,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("Proof: ")]
    assert line == f"Proof: {proof['sentence']}"
    page = (out.parent / "r12-lightning-amulet.route.html").read_text(encoding="utf-8")
    assert f"How sure: {escape(proof['sentence'].split(' It costs ')[0])}" in page and "How sure: Proved" not in page
    assert re.search(r"left out by the run(&#x27;|')s own setting", page)


def test_a_reference_that_names_its_guide_s_methods_is_planned_with_them_and_its_record_says_so(tmp_path, monkeypatch):
    r12 = dataclasses.replace(benchmark_module.BENCHMARKS[0], methods=benchmark_module.GUIDE_METHODS)
    monkeypatch.setattr(benchmark_module, "BENCHMARKS", (r12,))
    seen = []
    real = benchmark_module.plan_target
    monkeypatch.setattr(benchmark_module, "plan_target", lambda data, target, prices, settings: seen.append(settings) or real(data, target, prices, settings))

    code, path = run_benchmark(tmp_path, "--net")

    assert code == 0
    assert [(settings.methods, settings.route_actions) for settings in seen] == [(("Harvest Reforge Lightning",), None)]
    entry = entry_of(read_json(path))
    assert entry["methods"] == ["Harvest Reforge Lightning"]
    assert entry["record"]["stop"] in ("exact, over the 1 method named only", "proved within 1.00% of the cheapest, over the 1 method named only")
    assert entry["given_route"] is not None  # the guide is judged on the plan of its own methods


def test_a_reference_that_names_no_methods_is_planned_with_every_beta_method(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark_module, "BENCHMARKS", benchmark_module.BENCHMARKS[:1])
    seen = []
    real = benchmark_module.plan_target
    monkeypatch.setattr(benchmark_module, "plan_target", lambda data, target, prices, settings: seen.append(settings) or real(data, target, prices, settings))
    _, path = run_benchmark(tmp_path, "--net")
    assert [settings.methods for settings in seen] == [None] and entry_of(read_json(path))["methods"] is None


def test_a_reference_names_its_guide_s_methods_or_none():
    r12 = benchmark_module.BENCHMARKS[0]
    with pytest.raises(ValueError, match="names its methods as"):
        dataclasses.replace(r12, methods="exalted-orb")
    with pytest.raises(ValueError, match="no guide's methods to name"):
        dataclasses.replace(r12, route=None, methods=benchmark_module.GUIDE_METHODS)


def test_a_named_run_whose_search_finished_with_an_unusable_plan_says_it_finished_over_the_methods_named(tmp_path, data):
    # checker on #2090: a finished search over the named methods is no search that ran out of time; more time would not help it
    settings = dataclasses.replace(_settings(None, methods=("exalted-orb", "bench-craft")), usable_step_uses=0.5)
    with pytest.raises(UnusablePlan) as raised:
        plan_target(data, _target(tmp_path, data), _prices(), settings)
    error = raised.value
    assert error.proved and error.named and not error.longer
    assert f"No cheaper plan exists among {ASKED}" in error.words.sentence
    assert "ran out of time" not in error.words.sentence and "this planner can use on this item" not in error.words.sentence
    answer = no_plan_answer(error, _target(tmp_path, data))
    assert "every method this run was asked to use" in answer.said  # named as the proof sentence names it (#2147)
    assert any("The search finished over every method this run was asked to use" in line for line in answer.why)


def test_r17_names_its_guide_s_fourteen_methods():
    # the owner's yes to the guide's hints on R17, 2026-12-04 (#2090): its data names them, so its plans use them only
    from pathlib import Path

    r17 = next(bench for bench in benchmark_module.REFERENCES if bench.id == "R17")
    named = benchmark_module.named_methods(Path(__file__).resolve().parents[1], r17)
    assert r17.methods == benchmark_module.GUIDE_METHODS and len(named) == 14 and "Harvest Add Remove Lightning" in named
    assert [bench.id for bench in benchmark_module.REFERENCES if bench.methods is not None] == ["R17"]
