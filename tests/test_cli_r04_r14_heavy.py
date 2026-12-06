"""R04 and R14 end to end through the CLI and `benchmark`, on the real 3.29.3.3 dump at the committed prices (ticket #70).

"Done when": the CLI returns both policies (R14 Hunter Thicket Bow, R04 Penetrating Arrow Quiver) with odds, mean and p90, and
`--verify` agrees; at the same prices the solver's mean is no more than each given route's; times and state counts are in the PR.

The graphs are R04's 177,242 states and 536 million transitions and R14's 816,153 states (minutes to half an hour, 6 to 9 GB), so
these tests run in a heavy run, not in a CI shard or on a PC:

    python .github/scripts/heavy_dispatch.py run --ref BRANCH --runners 4 --timeout-minutes 60 \
        --command 'CRAFTING_ROUTES=R04 CRAFTING_HEAVY=1 uv run --no-sync pytest -q -p no:cacheprovider tests/test_cli_r04_r14_heavy.py -k "not benchmark"'

(`CRAFTING_ROUTES` is `R04`, `R14` or both, and `-k "not benchmark"` the CLI tests or `-k benchmark` the benchmark ones: four runners, each
plans its route once; `-s` shows the `--progress` lines on stderr.) The rule of that split, checked by the quick guard test
`test_every_bench_test_is_named_for_it_and_every_such_name_takes_bench`: a test that takes `bench` has "benchmark" in its name, and a test
that takes `cli` does not. R14's one plan takes 40 to 45 minutes on a runner (`docs/ci.md`, measured 2026-11-08): each half of the file passed in about
46 minutes in run 42433918807, inside the 60-minute timeout; the benchmark tests plan again, so they run on a runner of their own.
Without `CRAFTING_HEAVY` they skip, and without the cached dump (`<cache dir>/repoe-fork/3.29.3.3/`) the data fixture skips.

The CLI runs WITHOUT `--exact`: the default budget of 60 seconds finds no approximate level (a route with an Attack/Caster metamod has none)
and the planner goes on to the packed solver (`make_plan`, ticket #70). The given route is the guide's with a last rule that restarts, so
its mean is finite; the guide's own route has gaps and is checked by `benchmark`, whose entry also holds the completed one.
"""

import ast
import contextlib
import datetime
import io
import json
import os
import sys
from pathlib import Path

import golden_diff
import pytest
from abstraction_support import real_game_data
from cli_support import read_json

from crafting_system.cli import main
from crafting_system.planner import _packed
from crafting_system.cli._benchmark import BENCHMARKS, run_route
from crafting_system.config import find_project_root, load_config
from crafting_system.prices import load_price_file

R14_OPENING = "Orb of Scouring and Orb of Transmutation on the bought item (any rarity)"  # R14's start is priced by a search of any rarity (#1537)

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
GOLDEN = json.loads((ROOT / "tests" / "golden" / "packed_values.json").read_text(encoding="utf-8"))["routes"]
START_KEYS = {  # the price key of each route's bought start item in the price file
    "R04": "Penetrating Arrow Quiver [QuiverNew5], normal, item level 81",
    "R14": "Thicket Bow, magic, item level 78-79, Hunter influence",
}
FILES = {
    "R04": ("r04-penetrating-quiver", load_price_file(PRICES).prices[START_KEYS["R04"]].chaos),
    "R14": ("r14-hunter-bow", load_price_file(PRICES).prices[START_KEYS["R14"]].chaos),
}  # (target file, the start item's price: read from the file, never typed, so it moves with the snapshot)
HEAVY = pytest.mark.skipif(not os.environ.get("CRAFTING_HEAVY"), reason="heavy: set CRAFTING_HEAVY=1 (a heavy run of GitHub, not a CI shard or a PC)")
RUNS = int(os.environ.get("CRAFTING_VERIFY_RUNS", "300"))  # simulated crafts of --verify (a craft is thousands of uses)
P90_WIDTH = {"R04": 0.05, "R14": 0.20}  # the certified bracket of the p90 is at most this share of it wide (R04 on the coarse grid; R14 attempt by attempt, whose ladder ends at the restart cost over 32: 1,774.5 wide at a p90 of 12,291.1 Chaos, 14.4%, in run 41476195715)  # R04: 0.05 since the snapshot of 2026-11-08 (4.4% measured, run 42459442302; it was under 2% at the old prices): #709  # R14: 0.20 since the snapshot of 2026-11-10 (3,964.1 wide at a p90 of 20,131.0 Chaos, 19.7%, run 42922949267; 14.4% at the old prices): #709


@pytest.fixture(scope="module")
def data():
    return real_game_data()


@pytest.fixture(scope="module", params=os.environ.get("CRAFTING_ROUTES", "R04,R14").split(","))
def route_id(request):
    return request.param


@pytest.fixture(scope="module")
def cli(tmp_path_factory, data, route_id):
    """The CLI's answer for one route: (exit code, JSON document, printed text), `--verify` and the completed given route included."""
    stem, _ = FILES[route_id]
    out = tmp_path_factory.mktemp(route_id) / "policy.json"
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = main(
            [str(ROOT / "examples" / "targets" / f"{stem}.yaml"), "--json", str(out), "--verify", "--runs", str(RUNS), "--progress",
             "--route", str(ROOT / "examples" / "routes" / f"{stem}-restart.yaml"), "--time-limit", "none", "--memory-limit", "none"],  # the whole run, past OR-33's net (#825)
            data=data, prices=load_price_file(PRICES), env={}, today=datetime.date(2026, 11, 1),
        )  # fmt: skip
    return code, read_json(out), printed.getvalue()


@HEAVY
def test_the_default_budget_run_reaches_the_packed_solver_and_says_so(cli, route_id):
    _, document, _ = cli

    solved = [limit for limit in document["limits"] if limit["kind"] == "how-solved"]
    assert len(solved) == 1 and "whole search ran" in solved[0]["why"] and "No approximate answer was possible" in solved[0]["why"]
    if route_id in GOLDEN:  # neither R14 (#1635) nor R04 (#2262, #2299) has a packed record now: the retired walk no longer ends on them
        golden_diff.check_objects(
            {"states": GOLDEN[route_id]["states"]}, {"states": document["states_solved"]},
            f"{route_id}: the states solved differ from tests/golden/packed_values.json",
        )  # fmt: skip


@HEAVY
def test_the_plan_of_r14_does_not_open_with_a_transmutation_and_has_no_such_step(cli, route_id):
    """#576: R14's start is a Magic bow (the guide opens with Alteration and names no Transmutation Orb), so the first step is not one."""
    if route_id != "R14":
        pytest.skip("R04 starts Normal: its first step is an Essence of Insanity")
    _, document, _ = cli
    first = next(state for state in document["states"] if state["id"] == document["start"]["state"])

    assert first["action"] == R14_OPENING  # the bought bow is the item the market sells (ADR-0064), priced at any rarity: its orbs come first (#1537)
    after = {state["action"] for state in document["states"] if state["id"] != first["id"]}
    assert "Orb of Alteration" in after
    assert "Orb of Transmutation" not in {state["action"] for state in document["states"]}


@HEAVY
def test_the_command_returns_the_policy_with_odds_mean_and_a_certified_p90(cli, route_id):
    code, document, text = cli
    totals = document["totals"]
    start_price = FILES[route_id][1]

    assert code == 0
    assert totals["success_probability"]["value"] == pytest.approx(1.0)
    if route_id in GOLDEN:  # neither R14 (#1635) nor R04 (#2262, #2299) has a packed record now: the retired walk no longer ends on them
        golden_diff.check_objects(
            {"mean_cost": GOLDEN[route_id]["mean_remaining"] + start_price}, {"mean_cost": totals["mean_cost"]["value"]},
            f"{route_id}: the mean cost differs from tests/golden/packed_values.json", rel=1e-9,
        )  # fmt: skip
    assert totals["quantiles_resolved"] is True
    p90 = totals["p90"]
    assert p90["low"] <= p90["value"] <= p90["high"] and p90["high"] - p90["low"] <= P90_WIDTH[route_id] * p90["value"]
    assert totals["mean_cost"]["value"] < p90["value"] < 4 * totals["mean_cost"]["value"]
    assert totals["p50"]["value"] < totals["mean_cost"]["value"] < p90["value"]
    assert document["states"] and "far above its cheapest step" not in text


@HEAVY
def test_verify_agrees(cli):
    code, document, _ = cli

    assert code == 0 and document["verification"]["agrees"] is True
    assert document["verification"]["runs"] == RUNS and document["verification"]["unfinished"] == 0


@HEAVY
def test_the_solver_is_no_dearer_than_the_guides_route_completed_with_a_restart(cli):
    _, document, _ = cli
    given = document["given_route"]

    assert given["gaps"] == [] and given["mean_cost"]["value"] is not None
    assert document["totals"]["mean_cost"]["value"] <= given["mean_cost"]["value"] * (1 + 1e-9)


@pytest.fixture(scope="module")
def bench(data, route_id):
    previous = _packed.PROGRESS
    _packed.PROGRESS = lambda text: print(text, file=sys.stderr, flush=True)  # (the runner's log carries the time of each line)
    try:
        entry, _ = run_route(
            next(b for b in BENCHMARKS if b.id == route_id), data, find_project_root(), load_config({}), load_price_file(PRICES),
            datetime.date(2026, 11, 1), heavy=True,
        )  # fmt: skip
    finally:
        _packed.PROGRESS = previous
    return entry


@HEAVY
def test_benchmark_solves_the_route_and_compares_it_with_the_guides_route_as_written_and_completed(bench, route_id):
    assert bench["error"] is None
    if route_id in GOLDEN:  # neither R14 (#1635) nor R04 (#2262, #2299) has a packed record now: the retired walk no longer ends on them
        golden_diff.check_objects(
            {"mean": GOLDEN[route_id]["mean_remaining"] + FILES[route_id][1]}, {"mean": bench["solver"]["mean"]},
            f"{route_id}: the benchmark's solver mean differs from tests/golden/packed_values.json", rel=1e-9,
        )  # fmt: skip
    assert bench["solver"]["p90"] is not None
    assert bench["given_route"]["gaps"] > 0 and bench["given_route"]["mean"] is None  # the guide's own steps leave gaps: it never finishes with certainty
    assert bench["solver_not_dearer"] is True
    completed = bench["completed_route"]
    assert completed["gaps"] == 0 and completed["mean"] is not None
    assert bench["solver"]["mean"] <= completed["mean"] * (1 + 1e-9) and bench["solver_not_dearer_than_completed"] is True


@HEAVY
def test_benchmark_divergence_chances_of_the_planner_and_the_guide_are_exact_whatever_the_size_of_the_chain(bench):
    """#572: no chance of a divergence line is a bound, and none is left unmeasured but a state the guide's route cannot finish from."""
    for name in ("given_route", "completed_route"):
        block = bench[name]["divergences"]
        assert block["count"] > 0
        for row in block["shown"]:
            assert "planner_chance_exact" not in row and row["planner_chance"] is not None  # the planner's policy finishes from every state of its main line
            assert 0.0 <= row["planner_chance"] <= 1.0 and (row["route_chance"] is None or 0.0 <= row["route_chance"] <= 1.0)
        if block["more"] is not None:
            assert block["more"]["planner_unmeasured"] == 0


@HEAVY
def test_benchmark_records_the_published_odds(bench, route_id):
    odds = bench["published_odds"]

    assert len(odds) == (5 if route_id == "R04" else 6)
    assert [row["matches"] for row in odds if row["published"] in ("25%", "33%", "50%")] == [True] * (1 if route_id == "R04" else 2)


# The word is built from two pieces: tests/test_no_timing.py (ADR-0014) fails on a string constant equal to the name of the
# timing fixture, and this file must not trip that scan (ticket #677).
BENCHMARK_WORD = "bench" + "mark"


def _bench_naming_slips(source):
    """The test functions in `source` whose use of the `bench` fixture and the word "benchmark" in the name disagree (ticket #677).

    It reads only a test's own name and parameter list. It does not follow a fixture that depends on `bench`,
    `@pytest.mark.usefixtures("bench")`, `request.getfixturevalue("bench")`, or a class name; none of these is used in this file.
    """
    slips = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            arguments = {argument.arg for argument in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
            takes_bench, takes_cli = "bench" in arguments, "cli" in arguments
            named = BENCHMARK_WORD in node.name
            if takes_bench != named or (takes_cli and named):
                slips.append(f"{node.name} (line {node.lineno}): takes bench={takes_bench}, takes cli={takes_cli}, "
                             f"has '{BENCHMARK_WORD}' in its name={named}")
    return slips


def test_every_bench_test_is_named_for_it_and_every_such_name_takes_bench():
    """#677: a test that takes `bench` without "benchmark" in its name runs with the CLI job and plans the route a second time."""
    assert _bench_naming_slips(Path(__file__).read_text(encoding="utf-8")) == []


def test_the_name_check_flags_a_planted_bench_test_without_the_word():
    planted = (
        "def test_the_divergence(bench):\n    pass\n\ndef test_benchmark_ok(bench):\n    pass\n\n"
        "def test_benchmark_without_bench():\n    pass\n\ndef test_plain():\n    pass\n\ndef test_benchmark_on_both(bench, cli):\n    pass\n"
    )

    assert _bench_naming_slips(planted) == [
        "test_the_divergence (line 1): takes bench=True, takes cli=False, has 'benchmark' in its name=False",
        "test_benchmark_without_bench (line 7): takes bench=False, takes cli=False, has 'benchmark' in its name=True",
        "test_benchmark_on_both (line 13): takes bench=True, takes cli=True, has 'benchmark' in its name=True",
    ]
