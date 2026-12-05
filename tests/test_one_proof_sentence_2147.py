"""One proof sentence, made in one place (#2147, OR-59, ADR-0063): `planner/_proof_words.py` makes it, and the route page, the text report and
the JSON say it word for word, with no count of the planner's crafts; the methods searched to the end are named by the planner too
(`searched_methods`), the same in all three. The page has no wording of its own to fall out of step with the planner's (the regex of #2069,
`_route_player._COUNTED`, is gone).

The command runs on the R12 fixture (one search, proved; a guide's route beside it), once with every method and once with its methods named
(`--methods`, #2090: best found, not proved over every method). Each run's three renderings are read and compared.
"""

import re
from html import unescape

import pytest
from cli_support import price_file, read_json, run
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_stop_is_not_unreachable import _settings, _target

from crafting_system.cli._route_player import how_sure
from crafting_system.planner import PROOF_BEST_FOUND, PROOF_PROVED, plan_target, proof_words

COUNTED = re.compile(r"\d[\d,]* (crafts|actions)\b|\bcrafts? this planner\b")  # a count of the planner's crafts, in any of its old wordings


def _page_lines(page: str) -> list[str]:
    """The page's visible lines: one to an element of text."""
    return [unescape(text).strip() for text in re.findall(r">([^<>]+)<", page) if text.strip()]


def _three(tmp_path, capsys, *arguments):
    code, out = run(tmp_path, *arguments, prices=price_file())
    assert code == 0
    proof = read_json(out)["proof"]
    printed = capsys.readouterr().out.splitlines()
    page = _page_lines((out.parent / "r12-lightning-amulet.route.html").read_text(encoding="utf-8"))
    return proof, printed, page


def _one(lines: list[str], head: str) -> str:
    (line,) = [line for line in lines if line.startswith(head)]
    return line.removeprefix(head)


@pytest.mark.parametrize(("arguments", "case"), [((), PROOF_PROVED), (("--methods", "chaos-orb,harvest-reforge"), PROOF_BEST_FOUND)])
def test_the_page_the_text_and_the_json_say_one_sentence_and_name_the_same_methods(tmp_path, capsys, arguments, case):
    proof, printed, page = _three(tmp_path, capsys, *arguments)
    sentence = proof["sentence"]
    assert proof["case"] == case and not COUNTED.search(sentence), sentence

    # the text report: the sentence and the methods, as the JSON holds them
    assert _one(printed, "Proof: ") == sentence
    searched = proof["methods_searched"]
    assert searched and _one(printed, "Methods searched to the end: ") == ", ".join(searched)

    # the page: "How sure" is the sentence, its cost against the guide the next line; together they are the sentence, word for word
    said, against = _one(page, "How sure: "), _one(page, "Against the guide: ")
    assert f"{said} {against}" == sentence
    # "Other ways, searched to the end" names methods of the planner's list, by the same names (the plan's own are its steps)
    other = _one(page, "Other ways, searched to the end: ").removesuffix(". The plan shown is the best the search found with them too.")
    names = re.split(r", | and ", other)
    assert names and set(names) <= set(searched), (names, searched)
    assert not any(COUNTED.search(line) for line in page if line.startswith(("How sure", "Against the guide", "Other ways")))


def test_how_sure_is_the_planner_s_sentence_in_every_case(tmp_path, data, rounds):  # noqa: F811
    # proved (both groups closed) and best found (the second group stopped by a net of 15 states): the page words neither apart (#2147)
    # the methods searched to the end: both groups when both closed, the Exalted Orb's alone when the bench's group stopped
    for net, case, searched in ((None, PROOF_PROVED, ["Bench crafts", "Exalted Orb"]), (15, PROOF_BEST_FOUND, ["Exalted Orb"])):
        plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(net))
        words = proof_words(plan, guide=500.0)
        assert words.case == case and not COUNTED.search(words.sentence), words.sentence
        assert how_sure(plan) == f"How sure: {words.said}" and words.said + words.against == words.sentence and words.against
        assert words.document()["methods_searched"] == list(words.searched) == searched


def test_a_wide_gap_and_a_simplified_model_are_said_by_the_one_sentence_with_no_count():
    # the two cases no command run above reaches (checker on #2147): the R12 fixture's plan as if its search had proved only 5%, and as if it
    # had worked on a simplified model; the page's "How sure" is still the planner's sentence, word for word
    import dataclasses
    from types import SimpleNamespace

    from test_route_proof import r12 as r12_fixture
    from test_route_proof import searched

    plan = r12_fixture.__wrapped__()
    wide = searched(plan, (), exact=False, within=0.05, stopped=None, lower=plan.risk.mean.value * 0.95)
    words = proof_words(wide)
    assert words.case == PROOF_BEST_FOUND and re.search(r"only to within 5\.\d\d% of the cheapest, not 1%", words.sentence), words.sentence
    approximate = dataclasses.replace(plan, approximation=SimpleNamespace())
    for each in (wide, approximate):
        words = proof_words(each, guide=500.0)
        assert words.case == PROOF_BEST_FOUND and not COUNTED.search(words.sentence), words.sentence
        assert how_sure(each) == f"How sure: {words.said}" and words.said + words.against == words.sentence
    assert "simplified model" in proof_words(approximate).sentence
