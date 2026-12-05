"""The proof sentence marks a guide's figure that is OUR completion of its steps (#1677, OR-59, OR-46).

A reference craft whose guide's steps do not finish on the item, and which has a completed route (the guide's steps with steps added where
its words stop), is priced as that completed route (`reference_beside`, #1584). The guide never states that figure, so the proof sentence
says how it was made, in the words of the page's block against the guide (`COMPLETED_READING`), as it says a recorded figure as recorded
(#1596). The page, the text report and the JSON say it word for word, from `planner._proof_words`.

A tiny world (the one of `test_guide_words_1596`): Paua Amulet, a bare rare start, the gem and a Lightning Resistance of any tier, planned
with the classic offers; the "completed route" is a route of Chaos Orb at every state, which finishes.
"""

import json
import os
import re
from html import unescape

import yaml

import pytest
from cli_support import price_file
from targets_support import DATA

from crafting_system.cli import build_report, evaluate_route, make_plan, parse_route
from crafting_system.cli import _main, _page_main
from crafting_system.cli._page_main import page_main
from crafting_system.cli._plan_file import save_plan
from crafting_system.cli._report import policy_document, render_text
from crafting_system.cli._route_view import RESTART_READING, GuideBeside, route_page
from crafting_system.planner import COMPLETED_READING, proof_words
from crafting_system.planner._proof_words import RECORDED, _guide_words

CLASSIC_OFFERS = True  # tests/conftest.py: this module plans a tiny target with `cli_support.CLASSIC_KINDS` (#886)

MARK = f" ({COMPLETED_READING})"


def test_a_completed_figure_is_marked_in_every_wording_and_a_walked_one_is_not():
    assert _guide_words(4_000.0, 5_000.0, completed=True) == (
        f" It costs 4,000.00 Chaos in all, less than the guide's route at 5,000.00 Chaos{MARK}: this plan is cheaper than the guide's."
    )
    assert _guide_words(1_500.0, 1_000.0, completed=True) == (
        f" It costs 1,500.00 Chaos in all, 1.50 times the guide's route at 1,000.00 Chaos{MARK}: this plan is dearer than the guide's."
    )
    assert _guide_words(1_000.5, 1_000.0, completed=True).startswith(f" It costs 1,000.50 Chaos in all, 0.50 Chaos more than the guide's route at 1,000.00 Chaos{MARK} (")
    assert _guide_words(38.801, 38.799, completed=True) == f" It costs 38.80 Chaos in all, the same as the guide's route{MARK}."
    assert _guide_words(4_000.0, 5_000.0) == " It costs 4,000.00 Chaos in all, less than the guide's route at 5,000.00 Chaos: this plan is cheaper than the guide's."
    assert RECORDED in _guide_words(4_000.0, 5_000.0, recorded=True, completed=True) and MARK not in _guide_words(4_000.0, 5_000.0, recorded=True)


TINY = """\
base: Paua Amulet
item_level: 84
requirements:
  - stat: "+1 to Level of all Lightning Skill Gems"
  - family: LightningResistance
    min_tier: any
start_item:
  rarity: rare
start: given
"""


@pytest.fixture(scope="module")
def tiny():
    from crafting_system.targets import parse_target

    target = parse_target(TINY, DATA, source="tiny.yaml")
    plan = make_plan(DATA, target, price_file(start=None), judges_route=True)
    route = parse_route("rules:\n  - do: Chaos Orb\n", plan, DATA)
    return target, plan, route, evaluate_route(plan, route, DATA, divergences=False)


def _words(html: str) -> str:
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)))


def test_the_page_the_text_and_the_json_mark_the_completed_figure_word_for_word(tiny):
    target, plan, route, given = tiny
    beside = GuideBeside(plan, route, given, COMPLETED_READING, completed=True)
    guide, recorded = beside.cost()
    assert guide is not None and not recorded and beside.completed

    sentence = proof_words(plan, guide, completed=True).sentence
    assert sentence.count(MARK) == 1  # the guide's figure, marked once in the one sentence
    report = build_report(plan, DATA)
    assert f"Proof: {sentence}" in render_text(report, None, guide=guide, guide_recorded=recorded, guide_completed=beside.completed)
    document = policy_document(report, None, guide=guide, guide_recorded=recorded, guide_completed=beside.completed)
    assert json.loads(json.dumps(document))["proof"]["sentence"] == sentence
    page = _words(route_page(report, DATA, beside=beside))
    words = proof_words(plan, guide, completed=True)  # the page says the sentence's two parts on two lines of its In short
    assert f"How sure: {words.said}" in page and f"Against the guide: {words.against.strip()}" in page


def test_other_readings_of_the_guide_are_not_said_as_completed(tiny):
    _, plan, route, given = tiny
    assert not GuideBeside(plan, route, given).completed  # the guide's words as written, walked on the plan
    assert not GuideBeside(plan, route, given, RESTART_READING, recorded=True).completed  # a recorded figure, said as recorded
    assert not GuideBeside(plan, None, None, refused="why", figure=10.0).completed  # not priced: the figure is the file's


def test_the_page_command_marks_a_completed_guide_in_the_proof_sentence(tiny, tmp_path, monkeypatch):
    """#1677's "Done when": through the page command, as a reference craft's page is built with no `--route`."""
    target, plan, route, given = tiny
    beside = GuideBeside(plan, route, given, COMPLETED_READING, completed=True)
    monkeypatch.setattr(_page_main, "reference_beside", lambda *args, **kwargs: beside)
    saved = save_plan(tmp_path / "tiny.plan", plan, target, DATA, "tiny")
    out = tmp_path / "tiny.html"
    assert page_main([str(saved), "--out", str(out)], env=dict(os.environ), data=DATA) == 0

    against = proof_words(plan, beside.cost()[0], completed=True).against.strip()
    assert MARK.strip() in against and against in _words(out.read_text(encoding="utf-8"))


def _completed_beside(data, plan, target):
    """A reference's guide priced as its completed route, on the plan the run made (stands in for `reference_beside` on a tiny target)."""
    route = parse_route("rules:\n  - do: Chaos Orb\n", plan, data)
    return GuideBeside(plan, route, evaluate_route(plan, route, data, divergences=False), COMPLETED_READING, completed=True)


def test_the_plain_command_marks_it_in_the_text_the_json_and_the_page(tmp_path, monkeypatch, capsys):
    from cli_support import run

    made = []
    monkeypatch.setattr(_main, "reference_beside", lambda data, plan, target: made.append(_completed_beside(data, plan, target)) or made[-1])
    path = tmp_path / "tiny.yaml"
    path.write_text(TINY, encoding="utf-8")
    code, out = run(tmp_path, target=path, prices=price_file(start=None))
    assert code == 0 and len(made) == 1

    plan = made[0].judged
    sentence = proof_words(plan, made[0].cost()[0], completed=True).sentence
    assert MARK in sentence
    assert f"Proof: {sentence}" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["proof"]["sentence"] == sentence


def test_the_site_s_work_marks_it_in_the_json(monkeypatch):
    from web_support import FixtureWorld

    from crafting_system.config import load_config
    from crafting_system.web import _work

    made = []
    monkeypatch.setattr(_work, "reference_beside", lambda data, plan, target: made.append(_completed_beside(data, plan, target)) or made[-1])
    world = FixtureWorld(DATA, price_file(start=None), load_config({}))
    route = _work.plan_request(world, {"target": yaml.safe_load(TINY)}, "poe1", lambda standing: None)

    assert len(made) == 1
    sentence = route["policy"]["proof"]["sentence"]
    assert MARK in sentence and sentence == proof_words(made[0].judged, made[0].cost()[0], completed=True).sentence
