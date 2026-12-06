"""The route view (ticket #78, piece C): the page model of a plan, the HTML page, golden pages and the CLI line.

Model-level tests read `build_section` directly; golden pages (`tests/golden/*.html`) pin the whole page of
R12 on the fixture data (through the command), of hand-made policies on the fixture belt (an essence, a bench
craft, Remove Crafted Mods, look-alike states that branch) and of given routes on the amulet (a restart with a
trade link, a gap). Expected numbers come from the definitions (`Outcomes.chance_all`, the risk run), not from
the view. The rows are written to be read by the owner, so the golden files are read once by a person too.
"""

import dataclasses
import gzip
import json
import math
import re
import textwrap
from pathlib import Path
from urllib.parse import unquote

import pytest
from catalog_lists_support import FIXTURE_WORLD
from cli_support import R12, TODAY, price_file
from cli_support import START as START_KEY
from items_support import DATA, roll
from oracle import page_lint as pl
from route_view_support import (
    COLD_REQ,
    DAMAGE,
    FRACTURED_COLD,
    HYSTERIA_REQ,
    LIFE,
    START_NAME,
    alike_key,
    assert_golden,
    belt,
    crafted_damage,
    hand_input,
)
from targets_support import EXAMPLES

from crafting_system.actions import HarvestReforge, OpenListing, unopened_listing
from crafting_system.budget import Budget
from crafting_system.prices.trade_stats import RECORDED_STATS
from crafting_system.cli import _route_flow, evaluate_route, main, make_plan, parse_route
from crafting_system.planner._limits import STRANDS
from crafting_system.cli._reach import policy_states
from crafting_system.cli._report import build_report, render_text
from crafting_system.cli._route import route_actions
from crafting_system.cli._route_flow import build_flow
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_trade import buy_step
from crafting_system.cli._route_view import (
    OPEN_NOTE,
    RULES_ABOVE,
    AGAINST_GUIDE,
    Branch,
    Outcome,
    DRAW_TITLE,
    Field,
    Line,
    Page,
    PageError,
    RouteInput,
    RouteSection,
    StepRow,
    _View,
    build_section,
    chance_text,
    against_guide,
    with_block,
    count,
    given_route_input,
    merge_sections,
    money,
    route_input,
    write_route_page,
)
from crafting_system.cli._route_tiers import TierLine, TierShare
from crafting_system.prices import PriceEntry, load_buy_spec
from crafting_system.prices.trade_query import build_query
from crafting_system.prices.trade_stats import parse_trade_stats, resolve_buy_mod
from crafting_system.items import Rarity
from crafting_system.risk import evaluate
from crafting_system.targets import Requirement, buy_spec_of, load_target, parse_target, start_price_key

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "trade"
SPEC = load_buy_spec(FIXTURES / "r12_buy_spec.yaml")
STATS_FILE = FIXTURES / "stats_excerpt.json"
STATS = parse_trade_stats(json.loads(STATS_FILE.read_text(encoding="utf-8")))
ROUTE = EXAMPLES.parents[0] / "routes" / "r12-lightning-amulet.yaml"
GEM = "GlobalLightningGemLevel1"
GEM_TEXT = "+1 to Level of all Lightning Skill Gems"
DAMAGE_REQ = Requirement("AllDamage", None, frozenset({DAMAGE}))
MODS = tuple(DATA.mods.values())
TRADE_LINK = "https://www.pathofexile.com/trade/search/"


def page_of(*inputs: RouteInput, buy=None) -> str:
    sections = tuple(
        build_section(inp, DATA, buy, prefix="" if k == 0 else "g-", anchor="policy" if k == 0 else "given")
        for k, inp in enumerate(inputs)
    )
    return render_page(Page("Test page", sections))


def lines_of(row, label: str) -> list[str]:
    for field in row.fields:
        if field.label == label:
            return [line.text for line in field.lines]
    return []


def labels_of(row) -> list[str]:
    return [field.label for field in row.fields]


# --- the policies of the tests -----------------------------------------------------------------------------


def chaos_for_life(state, ab):
    return "Chaos Orb"


def essence_for_hysteria(state, ab):
    return "Essence of Hysteria"


def bench_damage(state, ab):
    return "Benchcraft: All Damage"


def remove_then_chaos(state, ab):
    return "Remove Crafted Mods" if state.crafted else "Chaos Orb"


def junk_decides(state, ab):
    """Look-alike states (the life mod absent in both): the essence while there is little junk, else a Chaos Orb."""
    return "Chaos Orb" if len(state.slots) >= 2 else "Essence of Hysteria"


def dead_end_on_junk(state, ab):
    return None if len(state.slots) >= 2 else "Chaos Orb"


def chaos_at_the_start_only(state, ab):
    return "Chaos Orb" if not state.slots else None


START = belt(FRACTURED_COLD, roll("LifeRegeneration1"))
LIFE_GOAL = (COLD_REQ, LIFE)

INPUTS = {
    "essence": lambda: hand_input(belt(FRACTURED_COLD), (COLD_REQ, HYSTERIA_REQ, LIFE), essence_for_hysteria),
    "bench": lambda: hand_input(START, (COLD_REQ, DAMAGE_REQ), bench_damage),
    "remove_crafted_then_chaos": lambda: hand_input(crafted_damage(START), LIFE_GOAL, remove_then_chaos),
    "branch": lambda: hand_input(START, LIFE_GOAL, junk_decides),
    "dead_end": lambda: hand_input(belt(FRACTURED_COLD), LIFE_GOAL, dead_end_on_junk),
}


def judged_plan(target, prices, route_actions: tuple[str, ...] = ("Chaos Orb",)):
    """The plan that judges a given route on `target`, with the default offers: the labels the judged routes name lead the first round
    of its search (`route_actions`, as `--route` gives them, #1110), so it holds every action they take. It runs counted in states, as the
    command does here (`counted_in_states`): a round's line names its states, not the seconds it took (a golden holds no measured time)."""
    return make_plan(DATA, target, prices, judges_route=True, route_actions=route_actions, budget=Budget.in_states(GOLDEN_STATES))


@pytest.fixture(scope="module")
def r12_plan():
    return judged_plan(load_target(R12, DATA), price_file(), route_actions(ROUTE))


TWO_LEAVES = f"""\
base: Paua Amulet
item_level: 84
requirements:
  - stat: "{GEM_TEXT}"
  - family: LightningResistance
    min_tier: any
start_item:
  rarity: rare
start: bought
"""
RESTART_ROUTE = f"""\
name: Restart on a lone gem
rules:
  - when:
      requirements:
        - stat: "{GEM_TEXT}"
          status: passing
        - family: LightningResistance
          status: absent
    do: restart
  - do: Chaos Orb
"""
GAP_ROUTE = f"""\
name: Chaos until the gem
rules:
  - when:
      requirements:
        - stat: "{GEM_TEXT}"
          status: absent
    do: Chaos Orb
"""


@pytest.fixture(scope="module")
def two_leaf_plan():
    target = parse_target(TWO_LEAVES, DATA, source="two.yaml")
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(4.0, "trade-api")  # the start item is priced under the key computed from the target
    return judged_plan(target, prices)


def given(plan, text: str) -> RouteInput:
    route = parse_route(textwrap.dedent(text), plan, DATA, "route.yaml")
    return given_route_input(plan, route, evaluate_route(plan, route, DATA))


# --- the page of R12 -----------------------------------------------------------------------------------------


def test_r12_is_a_buy_the_draw_and_one_step_that_loops_until_the_gem(r12_plan):
    q = float(HarvestReforge("lightning").outcomes(DATA, r12_plan.target.start_item).chance_all([GEM]))
    # since #656 the bought amulet, a Rare whose every mod is fractured, is a listing whose other mods are drawn first (OR-43): the page's step 2
    # checks the mods it came with, which already hold the gem with the draw's chance p; the reforge loop follows on the other amulets
    listing = unopened_listing(DATA, r12_plan.target.start_item)
    p = float(OpenListing(Rarity.RARE, keeps_fractured=True).outcomes(DATA, listing).chance_all([GEM]))

    section = build_section(route_input(r12_plan), DATA)

    buy, draw, reforge = section.rows
    assert [row.title for row in section.rows] == [f"Buy {START_KEY}", "Check the mods the bought item came with", "Harvest Reforge Lightning"]
    assert labels_of(buy) == ["Accepts", "Cost per use"]
    assert lines_of(buy, "Cost per use") == ["4 c"]
    assert lines_of(draw, "Cost per use") == ["free: the listing's price is paid in step 1"] and lines_of(draw, "Uses on average") == ["1"]
    drawn, other = lines_of(draw, "Chance per use")
    assert drawn.startswith("the target: ") and float(drawn.split(": ")[1].strip("≈%")) / 100 == pytest.approx(p, rel=0.06)
    assert other.startswith(f"without {GEM_TEXT} · T1, then Harvest Reforge Lightning: ")
    assert draw.final and 0.0 < p < 1.0
    assert labels_of(reforge) == ["Goal", "Accepts", "Chance per use", "Tier chances", "Cost per use", "Uses on average", "Step cost", "Note"]
    assert lines_of(reforge, "Note") == [OPEN_NOTE]  # the finished amulet may keep an open slot: the target asks no craft in it (#1298 point 3)
    assert lines_of(reforge, "Goal") == [f"{GEM_TEXT} · T1"]
    target, again = lines_of(reforge, "Chance per use")  # nothing is lost on a miss, so no "On failure": the miss is the step again
    assert target.startswith("the target: ") and float(target.split(": ")[1].strip("≈%")) / 100 == pytest.approx(q, rel=0.06)
    assert again.startswith("not yet, this step again: ")  # a reroll that missed is used again, never a mod "lost" (#889)
    assert lines_of(reforge, "Cost per use") == ["50 × Primal Crystallised Lifeforce 0.5 c"]
    (uses,) = lines_of(reforge, "Uses on average")  # a geometric run, reached on the amulets the draw left without the gem
    whole, each, reached = (float(number) for number in re.findall(r"≈ ?([0-9.]+)", uses))
    assert uses.endswith("% of runs)") and each == pytest.approx(1 / q, rel=0.06) and reached / 100 == pytest.approx(1 - p, rel=0.01)
    assert whole == pytest.approx((1 - p) / q, rel=0.01)
    (tier,) = lines_of(reforge, "Tier chances")  # the gem is one mod: its one tier is the chance of the target (OR-31)
    assert tier.startswith(f"{GEM_TEXT}: T1 ")
    assert float(tier.split("T1 ")[1].split("%")[0].strip("≈")) / 100 == pytest.approx(q, rel=0.06)
    assert reforge.final and not buy.final


def test_the_goal_card_gives_route_mean_p90_and_prices(r12_plan):
    risk = r12_plan.risk

    fields = {field.label: field.lines[0].text for field in build_section(route_input(r12_plan), DATA).goal.fields}

    assert list(fields) == ["Route", "Proof", "Mean", "9 runs in 10", "Implicit", "Approximate inputs", "Prices"]  # the belt's implicit, not asked (#1651)  # no success line: it is 100%; the Harvest reforge reads an approximate claim (#197)
    assert fields["Route"] == "Best plan found"  # how far it is proved the cheapest is the "Proof" field's (#1161, `tests/test_route_proof.py`)
    assert fields["Mean"] == f"{money(risk.mean.value + 4.0)} ({risk.mean.value / 300 + 4 / 300:.2g} Divine)"
    assert fields["9 runs in 10"].endswith(" or less") and money(risk.p90.value + 4.0) in fields["9 runs in 10"]
    assert fields["Prices"] == "league Test, fetched 2026-10-30"


def test_a_plan_the_search_walked_to_says_beside_its_mean_that_it_is_not_shown_near_the_best(r12_plan):
    # #1142, OR-33, OR-40: a stopped search whose plan began as a walk toward the target (a `REACHED` limit) is a fallback, said at the top
    from dataclasses import replace as replaced

    from crafting_system.planner import REACHED, Limit

    walked = Limit(REACHED, "The plan began as one found by heading for the target, not by its cost", "why", "Not proved: near the best.")
    fields = {field.label: field for field in build_section(route_input(replaced(r12_plan, limits=(*r12_plan.limits, walked))), DATA).goal.fields}
    assert list(fields)[:4] == ["Route", "Proof", "Mean", "Not shown near the best"]
    warning = fields["Not shown near the best"]
    assert warning.tone == "warn" and "fallback, not a recommendation" in warning.lines[0].text
    assert "Not shown near the best" not in {field.label for field in build_section(route_input(r12_plan), DATA).goal.fields}


def test_a_walked_plan_cheaper_than_the_guide_is_not_called_a_fallback(r12_plan):
    # readers of R08 and R09 (read13, 2026-11-29): "a fallback, not a recommendation" beside "this plan is cheaper than the guide's" could not
    # both be followed; against a dearer guide the note says what is not known, how close it is to the cheapest (#1787's read)
    from dataclasses import replace as replaced

    from crafting_system.cli._route_view import NOT_NEAR_BEST, NOT_NEAR_BEST_UNDER_GUIDE
    from crafting_system.planner import REACHED, Limit

    walked = replaced(r12_plan, limits=(*r12_plan.limits, Limit(REACHED, "The plan began as one found by heading for the target, not by its cost", "why", "Not proved: near the best.")))
    cost = walked.start_price.chaos + walked.risk.mean.value

    def note(guide):
        fields = {field.label: field for field in build_section(route_input(walked, guide=guide), DATA).goal.fields}
        return fields["Not shown near the best"].lines[0].text

    assert note(cost * 2) == NOT_NEAR_BEST_UNDER_GUIDE and "fallback" not in NOT_NEAR_BEST_UNDER_GUIDE
    assert note(cost / 2) == NOT_NEAR_BEST and note(None) == NOT_NEAR_BEST  # dearer than the guide, or no guide: the fallback note as before


def test_the_target_card_of_the_goal_row_is_the_target_item(r12_plan):
    card = build_section(route_input(r12_plan), DATA).goal.target

    assert card.name == "Paua Amulet"
    assert card.prefixes[0].text == GEM_TEXT
    # the start amulet's fractured resistance meets the leaf, so the goal shows that mod, marked (#895)
    held = card.suffixes[0]
    assert (held.text, held.tone, held.marks, held.note) == ("+(12-17)% to Lightning Resistance", "wanted", ("fractured",), "T7")


def run_command(tmp_path: Path, *arguments: str, cache: Path | None = None):
    out = tmp_path / "out" / "policy.json"
    cache = cache if cache is not None else tmp_path / "cache"
    code = main(
        [str(R12), "--json", str(out), *arguments],
        data=DATA,
        prices=price_file(),
        env={"CRAFTING_CACHE_DIR": str(cache)},
        today=TODAY,
    )
    return code, out


@pytest.fixture
def stats_cache(tmp_path) -> Path:
    cache = tmp_path / "cache"
    (cache / "trade").mkdir(parents=True)
    document = {"fetched_at": "2026-10-31T00:00:00+00:00", "stats": json.loads(STATS_FILE.read_text(encoding="utf-8"))}
    (cache / "trade" / "stats.json").write_text(json.dumps(document), encoding="utf-8")
    return cache


# The fixture world's R12 splits its offers into rounds with every method on (#886), so its golden pages plan counted in states
# (`Budget.in_states`, docs/ci.md): no round's seconds on the page, the same page on every runner. 100,000 states: each round of the toy R12
# closes in a handful (the page names them), so the figure never binds. Every run of the command here is counted so: a run with the
# default budget has the memory net of its share of the machine, which a process that loaded the real game data for an earlier module
# already holds (PR CI 44024487664: "the process held 4,675 MB, the limit is 3,197 MB" before the toy plan began).
GOLDEN_STATES = 100_000


@pytest.fixture(autouse=True)
def counted_in_states(monkeypatch):
    from crafting_system.budget import Budget
    from crafting_system.cli import _main

    monkeypatch.setattr(_main, "run_budget", lambda *args, **kwargs: Budget.in_states(GOLDEN_STATES))


def test_golden_r12_through_the_command_the_buy_spec_is_computed_from_the_target(tmp_path, stats_cache, capsys, counted_in_states):
    code, out = run_command(tmp_path, cache=stats_cache)

    assert code == 0
    page = out.parent / "r12-lightning-amulet.route.html"
    assert f"Route view written to {page}" in capsys.readouterr().out
    assert_golden("r12_fixture", page.read_text(encoding="utf-8"), without=FIXTURE_WORLD)


def test_golden_r12_with_a_given_route_that_is_the_same_draws_one_section(tmp_path, capsys, counted_in_states):
    code, out = run_command(tmp_path, "--route", str(ROUTE))

    assert code == 0
    html = (out.parent / "r12-lightning-amulet.route.html").read_text(encoding="utf-8")
    assert_golden("r12_fixture_given_route", html, without=FIXTURE_WORLD)
    assert html.count("<h2>") == html.count("<h2>What this plan does not cover</h2>") + html.count("<h2>Short recipe") and "<nav>" not in html  # no section heading (the short recipe's own heading above it, #2196)
    ids = re.findall(r' id="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(ids)


def test_golden_a_given_route_that_differs_is_a_second_section_with_its_differing_steps(two_leaf_plan):
    policy = build_section(route_input(two_leaf_plan), DATA, anchor="policy")
    drawn = build_section(given(two_leaf_plan, RESTART_ROUTE), DATA, prefix="g-", anchor="given", route_field=False)
    policy = with_block(policy, against_guide(policy.rows, drawn.rows))  # as `route_page` puts it under the proof sentence (#1584)

    html = render_page(Page("Test page", merge_sections(policy, drawn, "Restart on a lone gem")))

    assert_golden("given_route_differs", html, without=FIXTURE_WORLD)
    assert html.count("<h2>") - html.count("<h2>What this plan does not cover</h2>") == 2 and "<nav>" in html
    assert html.count("What this plan does not cover") == 1  # the plan's limits are said once, in the planner's section
    ids = re.findall(r' id="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'href="#([^"]+)"', html)) <= set(ids)


def test_the_command_writes_the_page_next_to_the_json(tmp_path, capsys):
    code, out = run_command(tmp_path)

    assert code == 0
    assert (out.parent / "r12-lightning-amulet.route.html").exists()
    assert "Route view written to" in capsys.readouterr().out
    assert "buy_spec" not in json.loads(out.read_text(encoding="utf-8"))  # the page is a view; the JSON policy is the same with or without it


def test_the_buy_step_of_a_bought_target_always_has_the_trade_link_and_without_the_stat_list_in_the_cache_the_shipped_one_filters(tmp_path):
    """#1716: a cache with no stat list (a machine that never fetched a price) still gives a link that filters the start's mods, from the
    list that ships with the package; nothing is left to check by eye."""
    run_command(tmp_path / "a")  # no stats.json in this cache

    page = (tmp_path / "a" / "out" / "r12-lightning-amulet.route.html").read_text(encoding="utf-8")

    assert ">Buy<" in page and "Rare Paua Amulet" in page and "item level 84 or more" in page
    assert "fractured: +#% to Lightning Resistance<" in page  # bought at any tier (#522): no minimum
    assert "The link does not filter" not in page and TRADE_LINK in page
    assert "fractured.stat_1671376347" in unquote(page)  # the shipped list's id of the fractured Lightning Resistance
    assert "The link asks for all of the above; buy the cheapest listing." in page


def test_the_buy_spec_flag_is_gone_because_the_spec_is_computed_from_the_target(tmp_path):
    with pytest.raises(SystemExit) as stop:
        run_command(tmp_path, "--buy-spec", str(FIXTURES / "r12_buy_spec.yaml"))

    assert stop.value.code == 2


# --- hand-made policies -------------------------------------------------------------------------------------


def test_golden_an_essence_step_on_the_belt():
    assert_golden("essence", page_of(INPUTS["essence"]()))


def test_golden_a_bench_craft():
    assert_golden("bench_craft", page_of(INPUTS["bench"]()))


def test_golden_remove_crafted_mods_then_chaos():
    assert_golden("remove_crafted_then_chaos", page_of(INPUTS["remove_crafted_then_chaos"]()))


def test_golden_look_alike_states_that_need_different_actions_branch():
    assert_golden("branch", page_of(INPUTS["branch"]()))


def test_the_titles_are_the_exact_actions():
    essence = build_section(INPUTS["essence"](), DATA).rows[1]
    bench = build_section(INPUTS["bench"](), DATA).rows[1]
    removal = build_section(INPUTS["remove_crafted_then_chaos"](), DATA).rows

    assert essence.title == "Essence of Hysteria"
    assert bench.title == f"Benchcraft: {DATA.mods[DAMAGE].text}"
    assert [row.title for row in removal] == [f"Buy {START_NAME}", "Benchcraft: Remove Crafted Mods", "Chaos Orb"]
    assert lines_of(removal[1], "Goal") == ["crafted mods removed"]
    assert lines_of(removal[1], "Chance per use") == []  # one outcome of chance 1 says nothing
    assert lines_of(bench, "Goal") == [f"{DATA.mods[DAMAGE].text} · crafted"]  # the crafted mod, named once


def test_a_bench_row_shows_the_price_of_each_resource_and_the_sum():
    section = build_section(INPUTS["bench"](), DATA)

    assert lines_of(section.rows[1], "Cost per use") == ["1 × Divine Orb 300 c"]
    assert lines_of(section.rows[1], "Step cost") == ["300 c"]
    assert section.rows[1].after.prefixes[0].marks == ("crafted",)


def test_a_policy_taking_one_action_in_look_alike_states_is_one_row_and_two_actions_are_two_rows():
    one = build_section(hand_input(START, LIFE_GOAL, chaos_for_life), DATA)
    two = build_section(INPUTS["branch"](), DATA)

    assert [row.title for row in one.rows] == [f"Buy {START_NAME}", "Chaos Orb"]
    assert [row.title for row in two.rows] == [f"Buy {START_NAME}", "Essence of Hysteria", "Chaos Orb"]


@pytest.mark.parametrize("name", ["essence", "branch", "remove_crafted_then_chaos"])
def test_the_goal_chances_times_the_uses_of_the_rows_add_up_to_one_finish_per_run(name):
    inp = INPUTS[name]()
    flow = build_flow(inp.plan.start, inp.policy, inp.plan.is_goal)

    # a run reaches the goal once; this holds only if each row's chances are the mixture weighted by its states' visits
    finishes = sum(edge.chance * step.uses for step in flow.steps for edge in step.edges if edge.kind == "goal")

    assert finishes == pytest.approx(1.0)


def test_a_use_that_loses_nothing_wanted_reads_under_chance_per_use_whatever_the_next_step_costs_and_on_failure_is_only_a_loss():
    section = build_section(INPUTS["branch"](), DATA)  # the essence gives life 84% of the time, else the item goes on to the Chaos Orb step

    essence = section.rows[1]
    target, onward = [line for field in essence.fields if field.label == "Chance per use" for line in field.lines]
    # the item that goes on is named by what it lacks and the action it goes on with, never "the item of step 3" (#1442); step 3 is the row
    # below, and it is named all the same: where a step leads to several places, every one says its step (#1442, tpage2)
    assert (target.text, onward.text, onward.href, onward.anchor) == ("the target: ≈84%", "without +# to maximum Life · any tier, then Chaos Orb: ≈16%", "#s3", "→ step 3")
    assert "On failure" not in labels_of(essence)  # the 16% lose no wanted mod (PRES-6: the cost to finish from there decides nothing)


def test_a_use_that_lowers_a_leaf_of_the_target_reads_under_on_failure_in_the_words_of_the_leaf():
    regeneration = Requirement("LifeRegeneration", None, frozenset({"LifeRegeneration1"}))  # the start belt holds it: a Chaos Orb can take it away
    section = build_section(hand_input(START, (COLD_REQ, LIFE, regeneration), chaos_for_life), DATA)

    chaos = section.rows[1]
    (failure,) = [field for field in chaos.fields if field.label == "On failure"]
    assert failure.tone == "warn" and any("Regenerate" in line.text and " lost" in line.text for line in failure.lines)  # the wanted mod the Chaos Orb took
    assert not any("lost" in line.text for field in chaos.fields if field.label == "Chance per use" for line in field.lines)


def test_a_craft_step_with_several_outcomes_says_what_it_accepts_and_a_sure_one_does_not():
    branch = build_section(INPUTS["branch"](), DATA)
    bench = build_section(INPUTS["bench"](), DATA)

    essence, chaos = branch.rows[1], branch.rows[2]
    assert labels_of(essence)[:3] == ["Goal", "Accepts", "Chance per use"]  # between the goal and the chances
    assert lines_of(essence, "Accepts") == ["after it the item holds 4 or 5 mods", "other mods: any"]
    assert lines_of(chaos, "Accepts") == ["after it the item holds 4 or 5 mods", "other mods: any"]
    assert all("Accepts" not in labels_of(row) for row in bench.rows[1:])  # a bench craft has one outcome


def test_the_route_field_of_the_goal_card_is_left_out_when_the_page_has_a_heading_with_it():
    one = build_section(INPUTS["branch"](), DATA)
    stacked = build_section(INPUTS["branch"](), DATA, route_field=False)

    assert [field.label for field in one.goal.fields][0] == "Route"
    assert "Route" not in [field.label for field in stacked.goal.fields]


def test_the_command_with_a_route_the_same_as_the_policy_draws_it_once_and_says_so(tmp_path):
    code, out = run_command(tmp_path, "--route", str(ROUTE))

    html = (out.parent / "r12-lightning-amulet.route.html").read_text(encoding="utf-8")
    assert code == 0 and html.count("<section") == 2 and '<section id="recipe">' in html  # the plan's own section under its short recipe (#2196)
    assert html.count("Same as the guide&#x27;s route (PoE Vault guide)") == 1 and "R12, " not in html  # no reference id on the page (#1885)


def test_a_given_route_the_same_as_the_policy_is_not_drawn_again(r12_plan):
    policy = build_section(route_input(r12_plan), DATA, anchor="policy", route_field=False)
    given_section = build_section(
        given(r12_plan, ROUTE.read_text(encoding="utf-8")), DATA, prefix="g-", anchor="given", route_field=False
    )

    (merged,) = merge_sections(policy, given_section, "the guide")

    assert merged.rows == policy.rows
    assert [field.label for field in merged.goal.fields][:2] == ["Route", "Given route"]
    assert lines_of_card(merged.goal, "Given route") == ["Same as the guide's route (the guide)"]


def lines_of_card(goal, label: str) -> list[str]:
    return [line.text for field in goal.fields if field.label == label for line in field.lines]


def test_a_given_route_that_differs_is_drawn_with_its_differing_steps_only_and_links_to_the_shared_ones(two_leaf_plan):
    policy = build_section(route_input(two_leaf_plan), DATA, anchor="policy")
    given_section = build_section(
        given(two_leaf_plan, RESTART_ROUTE), DATA, prefix="g-", anchor="given", route_field=False
    )

    drawn, guide = merge_sections(policy, given_section, "restart route")

    assert drawn == policy  # the planner's section is drawn as it is: the block against the guide is the page's (`route_page`, #1584)
    assert [row.number for row in guide.rows] == [row.number for row in given_section.rows if row.number != 1]  # the buy is shared
    assert lines_of_card(guide.goal, "Same as the plan") == ["step 1: the plan's step 1"]
    (shared,) = [field for field in guide.goal.fields if field.label == "Same as the plan"]
    assert shared.lines[0].href == "#s1"
    hrefs = [line.href for row in guide.rows for field in row.fields for line in field.lines if line.href]
    assert all(href.startswith(("#s", "#g-s")) for href in hrefs)
    html = render_page(Page("x", (drawn, guide)))
    assert all(f'id="{anchor}"' in html for anchor in {href[1:] for href in hrefs})


def hand_section(rows, prefix: str = "") -> RouteSection:
    """A section of made-up rows `(title, [(text, target number or None)])`, the item card after each from the branch policy."""
    base = build_section(INPUTS["branch"](), DATA)
    made = tuple(
        StepRow(
            number,
            title,
            (Field("On failure", tuple(Line(text, None if to is None else f"#{prefix}s{to}", "→ step 9" if to else "") for text, to in lines), "warn"),)
            if lines
            else (),
            base.rows[0].after,
            f"{prefix}s{number}",
        )
        for number, (title, lines) in enumerate(rows, 1)
    )
    return RouteSection("Hand", base.goal, made, "given" if prefix else "policy")


def costed(rows, prefix: str = "") -> tuple[StepRow, ...]:
    """Made-up rows `(title, step cost, uses)`, numbered from 1, with the branch policy's item card after each."""
    after = build_section(INPUTS["branch"](), DATA).rows[0].after
    return tuple(
        StepRow(number, title, (), after, f"{prefix}s{number}", cost=cost, uses=uses) for number, (title, cost, uses) in enumerate(rows, 1)
    )


def test_the_block_against_the_guide_gives_both_costs_and_the_three_kinds_of_step_where_they_part():
    """#1584 (#1305, crafter Q9): a plan far under the guide says the two costs, their ratio and the steps that make the difference, by name,
    Chaos and uses, with no reason beyond them. Hand numbers: the plan spends 10 c on the start, 100 c of essences (50 uses), 20 c on a
    restart and 5 c of Annulments (135 c); the guide 10 c on the start, 900 c of fossil pairs (45 uses), 5 c of Annulments and 50 c of
    Exalted Orbs (965 c): 135 / 965 = 0.14 times. By difference: fossils 900, essences 100, Exalted 50, then the start item 20 (30 against
    10, the restart counted with row 1), the fourth, in the line of the rest; the Annulments are equal and named by nobody."""
    plan = costed([("Buy the belt", 10.0, None), ("Essence", 100.0, 50.0), ("Restart: buy the belt again", 20.0, 2.0), ("Annul", 5.0, 0.4)])
    guide = costed([("Buy the belt", 10.0, None), ("Fossil", 900.0, 45.0), ("Annul", 5.0, 0.4), ("Exalt", 50.0, 1.0)], "g-")

    field = against_guide(plan, guide)

    assert field is not None and field.label == AGAINST_GUIDE
    assert [line.text for line in field.lines] == [
        "this plan 135 c, the guide's route 965 c: 0.14 times its cost",
        "the guide's route spends 900 c (45 uses) on Fossil; this plan does not use it",
        "this plan spends 100 c (50 uses) on Essence; the guide's route does not use it",
        "the guide's route spends 50 c (1 use) on Exalt; this plan does not use it",
        "the other kind of step that differs (the start item (step 1 and every restart)): this plan 30 c, the guide's route 10 c",
    ]


def test_a_kind_of_step_both_routes_use_names_both_spends_and_a_dearer_plan_says_its_ratio():
    """#1584 on R17 (1.80 times the guide): the block stands beside the proof sentence's "dearer than the guide's" and names where the plan
    spends more. Hand numbers: the plan 1 c + 400 c of imprints (40 uses) + 80 c of Annulments (8 uses) = 481 c; the guide 1 c + 300 c of
    imprints (30 uses) + 10 c of Annulments (1 use) = 311 c: 481 / 311 = 1.55 times."""
    plan = costed([("Buy", 1.0, None), ("Imprint", 400.0, 40.0), ("Annul", 80.0, 8.0)])
    guide = costed([("Buy", 1.0, None), ("Imprint", 300.0, 30.0), ("Annul", 10.0, 1.0)], "g-")

    field = against_guide(plan, guide, reading="its steps as written do not finish")

    assert [line.text for line in field.lines] == [
        "this plan 481 c, the guide's route 311 c (its steps as written do not finish): 1.55 times its cost",
        "Imprint: this plan 400 c (40 uses), the guide's route 300 c (30 uses)",
        "Annul: this plan 80 c (8 uses), the guide's route 10 c (1 use)",
    ]


def test_the_plans_finish_step_and_the_given_routes_catalysts_cost_the_same():
    """Checker on #1305, #1234: a guide that names the catalyst is priced on its own plan, which keeps the quality in its model, while the site
    plan draws it as a finish step after its mods. Plan 100 c of mods and a 17 c finish step; the guide 100 c of the same steps and 17 c of
    catalysts: 117 c each, the same cost, and no step is named."""
    plan = costed([("Buy", 1.0, None), ("Essence", 99.0, 30.0), ("Intrinsic Catalyst until the item has 20% Intrinsic quality", 17.0, 9.53)])
    guide = costed([("Buy", 1.0, None), ("Essence", 99.0, 30.0), ("Intrinsic Catalyst", 17.0, 9.53)], "g-")
    assert [line.text for line in against_guide(plan, guide).lines] == ["this plan 117 c, the guide's route 117 c: the same cost, to within 1%"]
    without = costed([("Buy", 1.0, None), ("Essence", 99.0, 30.0)])
    field = against_guide(without, guide)  # a plan without the step would read 17 c cheaper, with the catalyst as its reason
    assert field is not None and "the guide's route spends 17 c (9.53 uses) on Intrinsic Catalyst; this plan does not use it" in [line.text for line in field.lines]


def test_the_block_folds_the_small_differences_and_says_the_figures_alone_when_the_guide_has_no_rows_to_split():
    plan = costed([("Buy", 1.0, None), ("A", 50.0, 1.0), ("B", 40.0, 1.0), ("C", 30.0, 1.0), ("D", 20.0, 1.0), ("G", 15.0, 1.0), ("E", 3.0, 1.0), ("F", 2.0, 1.0)])
    guide = costed([("Buy", 1.0, None), ("A", 10.0, 1.0), ("B", 10.0, 1.0), ("C", 10.0, 1.0), ("D", 10.0, 1.0), ("G", 10.0, 1.0), ("E", 1.0, 1.0), ("F", 1.0, 1.0)], "g-")
    field = against_guide(plan, guide)
    assert field is not None
    assert field.lines[-1].text == "the other 4 kinds of step that differ (D; G; E; F): this plan 40 c, the guide's route 22 c"  # each named (OR-15, #1885); the equal buy is no difference
    assert len(field.lines) == 1 + 3 + 1

    gap = costed([("Buy", 1.0, None), ("No action", None, None)], "g-")  # a guide whose rules stop: no rows to split
    assert against_guide(costed([("Buy", 1.0, None), ("A", 9.0, 1.0)]), gap) is None  # and no figure: nothing to say
    recorded = against_guide(costed([("Buy", 1.0, None), ("A", 9.0, 1.0)]), gap, (10.0, 40.0))
    assert [line.text for line in recorded.lines] == ["this plan 10 c, the guide's route 40 c: 0.25 times its cost"]
    assert against_guide(costed([("Buy", 1.0, None), ("A", 9.0, 1.0)]), None) is None  # a site user's own target: no guide, no block


def test_a_step_whose_branch_ends_in_the_target_draws_that_branch_as_the_target_and_not_the_joined_card_above_it(two_leaf_plan):
    """#1675 (crafter on R04 step 11): the card after a step joins the target and the items that go on; drawn green as the target, it read
    as the end item with "any mod or empty" where the wanted mods are. The branch that ends in the target is the green card."""
    section = build_section(route_input(two_leaf_plan), DATA, anchor="policy")
    row = section.rows[-1]
    outcomes = (Outcome("it has the target's mods", 0.41, "done", None, row.after, True), Outcome("", 0.59, "go to step 2", 2, row.after))
    html = render_page(Page("x", (dataclasses.replace(section, rows=(*section.rows[:-1], dataclasses.replace(row, final=True, outcomes=outcomes))),)))

    last = html[html.rindex('<div class="ar">') :]
    assert last.count('class="cd tg"') == 1  # the card of the result that ends in the target, its caption inside it (#1709 rule 7)
    assert last.index('class="cd tg"') < last.index("Result of row 1 (41%)") < last.index("Result of row 2 (59%)")


def test_the_block_goes_right_under_the_proof_sentence(two_leaf_plan):
    """#1584: "near the top": the block is the goal card's field after the proof sentence."""
    policy = build_section(route_input(two_leaf_plan), DATA, anchor="policy")
    block = Field(AGAINST_GUIDE, (Line("this plan 1 c, the guide's route 2 c: 0.50 times its cost"),))

    labels = [field.label for field in with_block(policy, block).goal.fields]

    assert labels[labels.index("Proof") + 1] == AGAINST_GUIDE
    assert with_block(policy, None) is policy


def test_a_step_with_the_same_words_but_another_follow_up_is_drawn_once_and_its_follow_up_stays_linked():
    """OR-19 (#1289): a given step whose words are the planner's is not drawn again when only what follows it differs
    (R11: the same essence step, then another bench craft). The given section names it as the plan's step and says
    where this route goes on from it."""
    policy = hand_section([("Buy", []), ("Chaos", [("life lost (50%)", 3), ("nothing gained (40%)", 2)]), ("Alchemy", [])])
    given_route = hand_section(
        [("Buy", []), ("Chaos", [("life lost (50%)", 3), ("nothing gained (40%)", 2)]), ("Scour", []), ("Alchemy", [])], "g-"
    )
    # the given route's Chaos says the same words, but its follow-up is a Scour, not the planner's Alchemy

    drawn, guide = merge_sections(policy, given_route, "the guide")

    assert drawn is policy
    assert [row.title for row in guide.rows] == ["Scour"]  # Buy, Chaos and Alchemy are the planner's
    shared = [field for field in guide.goal.fields if field.label == "Same as the plan"][0]
    assert [(line.text, line.href, line.anchor) for line in shared.lines] == [
        ("step 1: the plan's step 1", "#s1", ""),
        ("step 2: the plan's step 2", "#s2", ""),
        ("after step 2 this route goes on to its own", "#g-s3", "step 3"),  # the link back to step 2 itself is the planner's
        ("step 4: the plan's step 3", "#s3", ""),
    ]
    html = render_page(Page("x", (drawn, guide)))
    assert len(re.findall(r"\bChaos<", html)) == 1 and 'href="#g-s3"' in html and 'id="g-s3"' in html
    assert pl.check_route_not_twice(pl.read_page(html)) == []


def test_a_shared_step_that_goes_on_to_another_of_the_planners_steps_says_which():
    policy = hand_section([("Buy", []), ("Chaos", [("life lost (50%)", 3)]), ("Alchemy", []), ("Regal", [])])
    given_route = hand_section([("Buy", []), ("Chaos", [("life lost (50%)", 3)]), ("Regal", []), ("Scour", [])], "g-")

    drawn, guide = merge_sections(policy, given_route, "the guide")

    assert [row.title for row in guide.rows] == ["Scour"]
    shared = [field for field in guide.goal.fields if field.label == "Same as the plan"][0]
    assert [(line.text, line.href, line.anchor) for line in shared.lines] == [
        ("step 1: the plan's step 1", "#s1", ""),
        ("step 2: the plan's step 2", "#s2", ""),
        ("after step 2 this route goes on to the planner's", "#s4", "step 4"),
        ("step 3: the plan's step 4", "#s4", ""),
    ]


def test_a_given_route_of_the_planners_steps_wired_another_way_keeps_its_section_with_no_row():
    policy = hand_section([("Buy", []), ("Chaos", [("life lost (50%)", 3)]), ("Alchemy", []), ("Regal", [])])
    given_route = hand_section([("Buy", []), ("Chaos", [("life lost (50%)", 4)]), ("Alchemy", []), ("Regal", [])], "g-")

    drawn, guide = merge_sections(policy, given_route, "the guide")

    assert guide.rows == ()  # every step is one of the planner's; the routes differ by where the Chaos goes on
    assert "after step 2 this route goes on to the planner's" in lines_of_card(guide.goal, "Same as the plan")
    assert lines_of_card(drawn.goal, "Given route") == []  # so the page does not say "Same as the given route"
    render_page(Page("x", (drawn, guide)))


def test_a_shared_step_is_named_and_linked_by_the_planners_number_even_when_the_numbers_differ():
    policy = hand_section([("Buy", []), ("A", []), ("B", [("life lost (1%)", 2)])])
    given_route = hand_section([("Buy", []), ("B", [("life lost (1%)", 3)]), ("A", []), ("C", [("a miss (9%)", 2)])], "g-")

    drawn, guide = merge_sections(policy, given_route, "the guide")

    assert [row.title for row in guide.rows] == ["C"]
    (line,) = [line for field in guide.rows[0].fields for line in field.lines]
    assert (line.href, line.anchor) == ("#s3", "→ step 3")  # the given B is the plan's step 3
    shared = [field for field in guide.goal.fields if field.label == "Same as the plan"][0]
    assert [(l.text, l.href) for l in shared.lines] == [
        ("step 1: the plan's step 1", "#s1"),
        ("step 2: the plan's step 3", "#s3"),
        ("step 3: the plan's step 2", "#s2"),
    ]


def test_two_given_rows_that_repeat_one_planner_row_are_not_the_same_route():
    policy = hand_section([("Buy", []), ("A", []), ("B", [])])
    given_route = hand_section([("Buy", []), ("A", []), ("A", [])], "g-")

    assert len(merge_sections(policy, given_route, "the guide")) == 2


def test_when_the_chain_cannot_be_solved_in_floats_the_rows_have_no_uses_or_step_costs_and_the_step_says_so(monkeypatch):
    solved = _route_flow._visits

    def unsolvable(*arguments):  # the one place the numbers can still stop: a chance per use lost in the float
        visits, _, _, _ = solved(*arguments)
        return visits * 0.0, False, None, float("inf")

    monkeypatch.setattr(_route_flow, "_visits", unsolvable)

    section = build_section(INPUTS["branch"](), DATA)

    assert all("Uses on average" not in labels_of(row) and "Step cost" not in labels_of(row) for row in section.rows)
    assert lines_of(section.rows[1], "Cost per use") == ["1 × Essence of Hysteria 3 c"]
    joined = [row for row in section.rows if any("plain mean of its" in line for line in lines_of(row, "Note"))]
    assert joined  # said on a step that joins states (the goal card says it as a limit, `flow_limits`)


def test_the_page_of_a_policy_solved_by_the_iteration_instead_of_the_dense_solve_is_the_same_page(monkeypatch):
    """No size of policy leaves out the share of runs that enter a step (#490): the two ways to the same numbers give one page."""
    dense = build_section(INPUTS["branch"](), DATA)
    monkeypatch.setattr(_route_flow, "DENSE_LIMIT", 1)

    sparse = build_section(INPUTS["branch"](), DATA)

    assert [lines_of(row, "Uses on average") for row in sparse.rows] == [lines_of(row, "Uses on average") for row in dense.rows]
    assert lines_of(sparse.rows[1], "Chance per use")[0] == "the target: ≈84%"  # the mixture does not depend on it
    assert any("reached in" in line or "of runs come to this step" in line for row in sparse.rows for line in lines_of(row, "Uses on average"))


def test_a_step_with_several_branches_draws_the_card_of_each_whose_items_differ_from_the_card_after_it():
    section = build_section(INPUTS["branch"](), DATA)

    essence = section.rows[1]
    onward = "without +# to maximum Life · any tier, then Chaos Orb (≈16%)"
    assert [branch.caption for branch in essence.branches] == ["the target (≈84%)", onward]
    assert all(branch.card != essence.after for branch in essence.branches)
    html = render_page(Page("x", (section,)))
    assert [(outcome.place, chance_text(outcome.chance)) for outcome in essence.outcomes] == [("done", "≈84%"), ("go to step 3", "≈16%")]
    assert html.count("Result of row 1 (≈84%)") == 1 and html.count("Result of row 2 (≈16%): anything else → step 3") == 1
    assert not build_section(INPUTS["bench"](), DATA).rows[1].branches  # one outcome: one card


@pytest.mark.parametrize("name", INPUTS)
def test_every_reachable_state_is_in_exactly_one_step_and_a_step_has_one_action(name):
    inp = INPUTS[name]()
    plan = inp.plan

    flow = build_flow(plan.start, inp.policy, plan.abstraction.is_goal, inp.reasons)

    reachable = [s for s in policy_states(plan.start, inp.policy, plan.is_goal) if not plan.is_goal(s)]
    assert set(flow.step_of) == set(reachable)
    assert sum(len(step.states) for step in flow.steps) == len(reachable)
    for step in flow.steps:
        assert {inp.policy[s].label for s in step.states if s in inp.policy} <= {step.action.label if step.action else None}
        assert {flow.step_of[s] for s in step.states} == {step.number}
    assert len(build_section(inp, DATA).rows) == len(flow.steps) + 1


@pytest.mark.parametrize("name", ["essence", "bench", "remove_crafted_then_chaos", "branch"])
def test_the_buy_and_the_step_costs_add_up_to_the_risk_mean_and_the_start_price(name):
    inp = INPUTS[name]()
    risk = evaluate(inp.policy, inp.plan.start, inp.plan.is_goal)

    section = build_section(inp, DATA)

    assert sum(row.cost for row in section.rows) == pytest.approx(risk.mean.value + 6.0, rel=1e-9)


def test_the_sum_identity_holds_for_r12_and_for_a_given_route_with_a_restart(r12_plan, two_leaf_plan):
    for inp in (route_input(r12_plan), given(two_leaf_plan, RESTART_ROUTE)):
        section = build_section(inp, DATA)

        assert sum(row.cost for row in section.rows) == pytest.approx(inp.risk.mean.value + 4.0, rel=1e-9)


# --- given routes: a restart and a gap ---------------------------------------------------------------------


def test_golden_a_given_route_with_a_restart_and_a_trade_link(two_leaf_plan):
    buy = buy_step(SPEC, "Test", MODS, STATS)
    assert_golden("restart", page_of(given(two_leaf_plan, RESTART_ROUTE), buy=buy))


FRACTURED_START = f"""\
base: Paua Amulet
item_level: 84
requirements:
  - stat: "{GEM_TEXT}"
  - family: ChaosResistance
    min_tier: any
start_item:
  rarity: rare
  mods:
    - mod: LightningResist2
      values: [14]
      fractured: true
start: bought
"""
RESTART_ON_A_LONE_GEM = RESTART_ROUTE.replace("LightningResistance", "ChaosResistance")


@pytest.fixture(scope="module")
def fractured_start_plan():
    target = parse_target(FRACTURED_START, DATA, source="fractured.yaml")
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(4.0, "trade-api")
    return judged_plan(target, prices)


def test_golden_a_restart_that_buys_a_rare_item_with_a_fractured_mod_draws_it_as_the_first_card_does(fractured_start_plan):
    """The restart of R10, R11 and R12 buys the Rare item with its fractured mod again (OR-17, #598); the page lint reads this golden."""
    html = page_of(given(fractured_start_plan, RESTART_ON_A_LONE_GEM))
    assert_golden("restart_fractured", html)
    section = build_section(given(fractured_start_plan, RESTART_ON_A_LONE_GEM), DATA)
    (restart,) = [row for row in section.rows if row.title.startswith("Restart")]
    assert "fractured" in restart.title and restart.after.properties[0] == "Rare"
    assert [s.text for s in restart.after.prefixes] == ["any mod or empty"] * 3
    assert any(s.text == "any mod or empty" for s in restart.after.suffixes) and any("fractured" in s.marks for s in restart.after.suffixes)


def test_a_restart_row_buys_again_and_goes_back_to_the_first_step(two_leaf_plan):
    buy = buy_step(SPEC, "Test", MODS, STATS)

    section = build_section(given(two_leaf_plan, RESTART_ROUTE), DATA, buy)

    (restart,) = [row for row in section.rows if row.title.startswith("Restart")]
    assert restart.title == f"Restart: buy {two_leaf_plan.start_price.name} again"
    assert labels_of(restart) == ["Trade", "Cost per use", "Uses on average", "Step cost", "Next step"]  # buying again is the step, not its failure (#892)
    assert lines_of(restart, "Cost per use") == ["4 c"]
    failure = restart.fields[-1].lines[0]
    assert failure.text == "the start item bought again" and failure.href == "#s2"
    # a step whose failure restarts the item says the restart's step and what it costs: its row may be far from this one (#1442)
    restarted = [line for row in section.rows for field in row.fields if field.label == "On failure" for line in field.lines if "item is given up" in line.text]
    assert restarted and all(line.text.endswith("the item is given up: a new one is bought for 4 c") for line in restarted)  # after the item that sends there (#1442)
    # the share of uses that lose the item comes first: R13's Fracturing Orb, 44% of its cost, loses the belt on about half its uses (#1602)
    assert all(re.match(r"^[≈<>]?\s?[\d.]+% of uses: ", line.text) for line in restarted)
    assert {line.anchor for line in restarted} == {f"→ step {restart.number}"}
    # a bought rare: the other mods are not known
    assert restart.after.suffixes[0].text == "any mod or empty" and restart.after.properties == ("Rare", "item level 84")
    assert section.goal.fields[0].lines[0].text == "The guide's route (Restart on a lone gem)"


def test_golden_a_gap_of_a_given_route_is_a_row_with_no_action(two_leaf_plan):
    assert_golden("gap", page_of(given(two_leaf_plan, GAP_ROUTE)))


def test_a_gap_row_says_why_and_the_route_never_finishes(two_leaf_plan):
    section = build_section(given(two_leaf_plan, GAP_ROUTE), DATA)

    gap = section.rows[-1]
    assert gap.title == "No action" and labels_of(gap) == ["Why"]
    assert lines_of(gap, "Why") == ["no rule matches this state"]
    mean = {field.label: field.lines[0].text for field in section.goal.fields}["Mean"]
    assert mean == "never finishes: the route has gaps"
    assert "Success chance" in [field.label for field in section.goal.fields]
    assert not any(field.label == "Step cost" for field in gap.fields)


def test_a_route_that_only_restarts_finishes_by_the_draw_of_the_bought_item(two_leaf_plan):
    """Before the draw of a bought item's mods (ADR-0064) a route that only restarts never finished; now the draw can land the goal itself."""
    only_restart = "rules:\n  - do: restart\n"

    section = build_section(given(two_leaf_plan, only_restart), DATA)

    assert section.rows[1].title == DRAW_TITLE  # the bought rare opens with the draw of its mods (a player checks them), then the route restarts
    row = section.rows[2]
    assert row.title.startswith("Restart")
    assert lines_of(row, "Uses on average")[0].startswith("an item comes to this step ≈")  # one restart each time, many times in a run (#892)
    assert "Step cost" in labels_of(row) and row.cost is not None
    assert {field.label: field.lines[0].text for field in section.goal.fields}["Mean"].startswith("≈")


def test_a_step_whose_every_exit_is_a_gap_says_it_never_finishes_without_cost_numbers():
    inp = hand_input(belt(FRACTURED_COLD), (COLD_REQ, HYSTERIA_REQ, LIFE), chaos_at_the_start_only)  # a Chaos Orb cannot give the essence mod

    section = build_section(inp, DATA)

    chaos, gap = section.rows[1], section.rows[-1]
    assert chaos.title == "Chaos Orb" and gap.title == "No action"
    assert lines_of(chaos, "Uses on average") == ["never finishes from here"]
    assert "Step cost" not in labels_of(chaos) and chaos.cost is None
    assert {field.label: field.lines[0].text for field in section.goal.fields}["Mean"] == "never finishes"


def test_a_dead_end_of_the_planners_own_policy_is_a_no_action_row_too():
    section = build_section(INPUTS["dead_end"](), DATA)

    assert section.rows[-1].title == "No action"
    assert lines_of(section.rows[-1], "Why") == ["no action is available here"]


def test_a_start_that_already_meets_the_goal_is_the_buy_row_alone():
    inp = hand_input(belt(FRACTURED_COLD), (COLD_REQ,), chaos_for_life)

    section = build_section(inp, DATA)

    assert [row.title for row in section.rows] == [f"Buy {START_NAME}"] and section.rows[0].final


# --- the page ------------------------------------------------------------------------------------------------


def all_pages(r12_plan, two_leaf_plan) -> list[str]:
    buy = buy_step(SPEC, "Test", MODS, STATS)
    pages = [page_of(inp()) for inp in INPUTS.values()]
    pages.append(page_of(route_input(r12_plan), given(r12_plan, ROUTE.read_text(encoding="utf-8")), buy=buy))
    pages.append(page_of(given(two_leaf_plan, RESTART_ROUTE), given(two_leaf_plan, GAP_ROUTE), buy=buy))
    return pages


def test_a_page_is_self_contained_and_makes_no_request(r12_plan, two_leaf_plan):
    for html in all_pages(r12_plan, two_leaf_plan):
        assert "<script" not in html and "src=" not in html and "@import" not in html and "url(" not in html
        assert 'name="viewport"' in html and html.startswith("<!doctype html>")
        addresses = re.findall(r"https?://[^\"'<> ]+", html)
        assert all(address.startswith(TRADE_LINK) for address in addresses)
        for tag in re.findall(r"<a [^>]*href=\"https?://[^>]*>", html):
            assert 'rel="noopener noreferrer"' in tag and 'target="_blank"' in tag


def test_a_page_shows_nothing_absent_and_no_stray_python_values(r12_plan, two_leaf_plan):
    for html in all_pages(r12_plan, two_leaf_plan):
        text = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
        assert not re.search(r"\bNone\b|\bnan\b|\binf\b", text)


def test_nothing_is_shown_as_absent_outside_the_buy_filter(r12_plan):
    buy = buy_step(SPEC, "Test", MODS, STATS)
    html = page_of(route_input(r12_plan), buy=buy)
    html = re.sub(r' data-[a-z]+="[^"]*"', "", html)  # the steps' records for the page's checks, which no player sees (#1709)

    accepts = html[html.index(">Buy<", html.index('id="s1"')) : html.index(">Trade<")]
    assert "no influence" in accepts and "not corrupted" in accepts
    assert html.count("no influence") == 1 and html.count("not corrupted") == 1
    visible = re.sub(r'href="[^"]*"', "", html.replace(accepts, ""))  # the link's query names the filter, the page does not
    visible = re.sub(r"What this plan does not cover.*?</section>", "", visible, flags=re.S)  # the kinds left out are named in game words ("Corrupted essences")
    assert "orrupted" not in visible and "nfluence" not in visible


def test_every_text_is_escaped():
    inp = INPUTS["bench"]()
    section = build_section(inp, DATA)
    nasty = Page("<b>x</b> & \"y\"", (section,))

    html = render_page(nasty)

    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt; &amp; &quot;y&quot;" in html


def test_a_tier_line_marks_the_tiers_of_the_target_ends_with_none_and_is_in_the_one_mod_format():
    line = TierLine("+# to maximum Life", (TierShare(1, 2 / 15, True), TierShare(2, 0.1, False), TierShare(3, 0.0, False)), 0.77)
    all_wanted = TierLine("#% increased Damage", (TierShare(1, 0.5, True), TierShare(2, 0.25, True)), 0.25)

    assert _View.tier_text(line) == "+# to maximum Life: T1 ≈13% (target) · T2 10% · T3 0% · none 77%"
    assert _View.tier_text(all_wanted) == "#% increased Damage: T1 50% · T2 25% · none 25% · every tier is the target"  # nothing to tell apart


def test_runs_of_tiers_with_the_same_chance_are_joined_and_the_target_tier_stays_apart_the_format_the_owner_chose_on_491():
    life = TierLine(
        "+# to maximum Life", tuple(TierShare(tier, 0.0143, tier == 1) for tier in range(1, 11)), 1 - 10 * 0.0143
    )  # Life on a helmet: ten tiers of the same weight
    two = TierLine("x", (TierShare(1, 0.1, False), TierShare(2, 0.1, False), TierShare(3, 0.2, False), TierShare(5, 0.1, False)), 0.5)
    both = TierLine("y", (TierShare(1, 0.1, True), TierShare(2, 0.1, True), TierShare(3, 0.1, False)), 0.7)

    assert _View.tier_text(life) == "+# to maximum Life: T1 ≈1.4% (target) · T2 to T10 ≈1.4% each · none ≈86%"
    assert _View.tier_text(two) == "x: T1 and T2 10% each · T3 20% · T5 10% · none 50%"  # a missing tier (T4 cannot spawn) breaks a run
    assert _View.tier_text(both) == "y: T1 and T2 10% each (target) · T3 10% · none 70%"  # the target's tiers never join the others


def test_two_branches_that_read_alike_say_what_the_player_does_next_and_the_plain_mean_is_said_on_its_step(monkeypatch):
    section = build_section(INPUTS["branch"](), DATA)
    for row in section.rows:  # no step prints two lines that read alike
        for field in row.fields:
            if field.label in ("Chance per use", "On failure"):
                texts = [alike_key(line.text) for line in field.lines]
                assert len(texts) == len(set(texts)), (row.title, texts)

    solved = _route_flow._visits

    def unsolvable(*arguments):
        visits, _, _, _ = solved(*arguments)
        return visits * 0.0, False, None, float("inf")

    monkeypatch.setattr(_route_flow, "_visits", unsolvable)
    rows = build_section(hand_input(START, LIFE_GOAL, chaos_for_life), DATA).rows
    joined = [row for row in rows if "Note" in labels_of(row)]
    assert joined and "plain mean of its" in lines_of(joined[0], "Note")[-1]  # on the step that joins states, not only on the goal card


def test_the_same_model_renders_the_same_bytes():
    inp = INPUTS["branch"]()

    assert page_of(inp) == page_of(inp)


def test_a_route_view_page_row_has_its_anchor_and_every_link_inside_goes_to_a_row(r12_plan):
    html = page_of(INPUTS["branch"]())

    assert 'id="s1"' in html and 'id="s2"' in html and 'id="s3"' in html
    ids = set(re.findall(r'id="(s\d+)"', html))
    assert set(re.findall(r'href="#(s\d+)"', html)) <= ids


def test_write_route_page_without_a_stat_list_in_the_cache_writes_the_page(tmp_path, r12_plan):
    report = build_report(r12_plan, DATA)

    path = write_route_page(tmp_path / "deep" / "x.route.html", report, DATA, buy_spec=SPEC, cache_dir=tmp_path / "none")

    assert path.read_text(encoding="utf-8").startswith("<!doctype html>")
    assert "The link does not filter" not in path.read_text(encoding="utf-8")  # the shipped list filters it (#1716)


def test_a_stat_list_in_the_cache_wins_over_the_shipped_one(tmp_path, r12_plan):
    """#1716: the cache's list is the one a fetch keeps fresh, so the page reads it first; the shipped list only stands in for none."""
    document = json.loads(gzip.decompress(RECORDED_STATS.read_bytes()))
    for group in document["stats"]["result"]:
        for entry in group["entries"]:
            if entry["id"] == "fractured.stat_1671376347":
                entry["id"] = "fractured.stat_1"  # a list that differs from the shipped one in this id only
    (tmp_path / "trade").mkdir()
    (tmp_path / "trade" / "stats.json").write_text(json.dumps(document), encoding="utf-8")

    path = write_route_page(tmp_path / "x.route.html", build_report(r12_plan, DATA), DATA, buy_spec=SPEC, cache_dir=tmp_path)
    link = unquote(path.read_text(encoding="utf-8"))

    assert '"id":"fractured.stat_1"' in link and "fractured.stat_1671376347" not in link


def test_a_damaged_stat_list_in_the_cache_gives_way_to_the_shipped_one(tmp_path, r12_plan, monkeypatch):
    (tmp_path / "trade").mkdir()
    (tmp_path / "trade" / "stats.json").write_text("{not json", encoding="utf-8")
    report = build_report(r12_plan, DATA)

    path = write_route_page(tmp_path / "x.route.html", report, DATA, buy_spec=SPEC, cache_dir=tmp_path)
    assert "The link does not filter" not in path.read_text(encoding="utf-8")  # #1716

    from crafting_system.cli import _route_view

    monkeypatch.setattr(_route_view, "recorded_trade_stats", lambda: (_ for _ in ()).throw(OSError("gone")))  # neither list: the page says so
    path = write_route_page(tmp_path / "y.route.html", report, DATA, buy_spec=SPEC, cache_dir=tmp_path)
    assert "The link does not filter +#% to Lightning Resistance" in path.read_text(encoding="utf-8")


# --- the numbers ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "chance, text",
    [
        (1.0, "100%"),
        (0.5, "50%"),
        (0.37, "37%"),
        (1 / 3, "≈33%"),
        (0.043, "4.3%"),
        (0.0426, "≈4.3%"),
        (0.00093, "0.093%"),
        (1e-7, "< 0.001%"),
        (0.99999, "> 99.9%"),
        (0.9951, "≈99.5%"),
    ],
)
def test_chances_are_percentages_with_an_approximately_sign_only_when_rounded(chance, text):
    assert chance_text(chance) == text


@pytest.mark.parametrize(
    "chaos, text",
    [(1.0, "1 c"), (0.5, "0.5 c"), (4.0, "4 c"), (58.52, "≈ 58.5 c"), (1234.0, "≈ 1,230 c"), (300.0, "300 c"), (1000.0, "1,000 c")],
)
def test_money_has_three_significant_digits_commas_and_an_approximately_sign_only_when_rounded(chaos, text):
    assert money(chaos) == text


def test_uses_have_three_significant_digits():
    assert (count(2.0), count(1.0999), count(25.0), count(math.pi)) == ("2", "≈ 1.1", "25", "≈ 3.14")


def test_a_mod_of_the_family_without_a_text_does_not_stop_the_trade_link(tmp_path, r12_plan):
    """The real dump has `IzaroLightningResistanceBuff1` in the family of the fractured resistance, with no text."""
    textless = dataclasses.replace(DATA.mods["LightningResist1"], id="IzaroLightningResistanceBuff1", text=None)
    data = dataclasses.replace(DATA, mods={**DATA.mods, textless.id: textless})
    (tmp_path / "trade").mkdir()
    (tmp_path / "trade" / "stats.json").write_text(
        json.dumps({"stats": json.loads(STATS_FILE.read_text(encoding="utf-8"))}), encoding="utf-8"
    )
    report = build_report(r12_plan, data)

    path = write_route_page(tmp_path / "x.route.html", report, data, buy_spec=SPEC, cache_dir=tmp_path)

    html = path.read_text(encoding="utf-8")
    assert "not in the link" not in html and "fractured.stat_1671376347" in unquote(html)


# --- a price taken for a wider item says so next to the price (OR-3, OR-7) ----------------------------------------


def plan_with_a_wider_price():
    target = load_target(R12, DATA)
    spec = buy_spec_of(DATA, target)
    body = build_query(spec, [resolve_buy_mod(mod, list(DATA.mods.values()), STATS) for mod in spec.mods]).body()
    del body["query"]["filters"]["misc_filters"]["filters"]["ilvl"]  # the stored search had no item level at all
    prices = price_file(start=None)
    prices.prices[spec.name] = PriceEntry(4.0, "trade-api", "a note", {"query": body})
    return judged_plan(target, prices, ())  # no route is judged here


def test_the_buy_step_prints_the_line_next_to_the_price_and_a_price_for_the_same_item_prints_none(r12_plan):
    wider = build_section(route_input(plan_with_a_wider_price()), DATA).rows[0]
    same = build_section(route_input(r12_plan), DATA).rows[0]

    assert lines_of(wider, "Cost per use") == [
        "4 c",
        "price taken for a wider item (any item level)",
        "what to do: buy the cheapest item the trade link shows; the plan is worked out on Paua Amulet, item level 84-100, fractured "
        "+#% to Lightning Resistance (any tier), and the exact item's own listings were not read, so a player buys the wider item",
    ]  # #483, #937: one line a player acts on
    assert lines_of(same, "Cost per use") == ["4 c"]


def test_the_text_report_prints_the_line_under_the_start_price():
    lines = render_text(build_report(plan_with_a_wider_price(), DATA)).splitlines()

    start = next(number for number, line in enumerate(lines) if line.startswith("Start item"))
    assert lines[start + 1] == "  price taken for a wider item (any item level)"


def test_the_buy_and_restart_titles_name_a_shared_base_in_words_and_never_by_its_id():
    """#553 (#481): a price key says which base is meant by its id (`Name [Id]`); the page says it in words, and the key stays what it was."""
    from crafting_system.planner._plan import StartPrice
    from route_view_support import BELT

    inp = hand_input(START, LIFE_GOAL, chaos_for_life)
    base = DATA.base_items[BELT]
    twin = dataclasses.replace(base, id=BELT + "Twin", item_class="Ring")  # the same name, another item class
    data = dataclasses.replace(DATA, base_items={**DATA.base_items, twin.id: twin})
    key = f"{base.name} [{BELT.rsplit('/', 1)[-1]}], normal, item level 80"
    plan = dataclasses.replace(inp.plan, start_price=StartPrice(key, 6.0, "trade-api"))
    section = build_section(dataclasses.replace(inp, plan=plan), data)

    assert section.rows[0].title == f"Buy {base.name} (item class Belt), normal, item level 80"
    assert plan.start_price.name == key


def test_every_approximate_claim_the_plan_reads_has_its_line_on_the_goal_card_of_the_page(r12_plan):
    """OR-23 (#553): the claims of `approximate_inputs(plan)` are the lines of the goal card, each as its statement and its source."""
    from crafting_system.cli._marking import approximate_inputs, approximate_page_lines

    read = approximate_inputs(r12_plan, r12_plan.view_policy, DATA)
    card = {field.label: [line.text for line in field.lines] for field in build_section(route_input(r12_plan), DATA).goal.fields}

    assert read, "the Harvest reforge of R12 reads an approximate claim"
    # each rule printed once, with the steps that read it, in the facts card; the goal card's field points there (#1952)
    facts = dict(build_section(route_input(r12_plan), DATA).top.facts)["Rules taken on trust"]
    assert [re.sub(r"^Steps? [\d, and]+: ", "", line) for line in facts] == approximate_page_lines(read)
    assert card["Approximate inputs"][0] == RULES_ABOVE
    assert all(" Source: " in line and "harvest_reforge." not in line for line in facts)


# --- a page is drawn only from a plan with limits (ticket #550, OR-13) ---------------------------------------------


def test_the_page_builder_refuses_a_plan_with_no_limits_and_names_the_cause():
    inp = INPUTS["essence"]()
    assert inp.plan.limits  # the fixture's limits come from the planner's own functions (`plan_support.planner_plan`)
    bare = dataclasses.replace(inp, plan=dataclasses.replace(inp.plan, limits=()))

    with pytest.raises(PageError, match=r"no limits.*OR-13"):
        build_section(bare, DATA)


def test_a_plan_without_the_limit_every_planner_plan_has_is_refused_even_with_other_limits():
    inp = INPUTS["essence"]()
    other = tuple(limit for limit in inp.plan.limits if limit.kind != STRANDS)
    assert other  # the fixture has more than the Memory Strands limit
    odd = dataclasses.replace(inp, plan=dataclasses.replace(inp.plan, limits=other))

    with pytest.raises(PageError, match="Memory Strands"):
        build_section(odd, DATA)


def test_a_page_drawn_from_a_fixture_plan_has_the_part_what_this_answer_leaves_out():
    section = build_section(INPUTS["essence"](), DATA)

    assert section.goal.leaves_out
    assert "Memory Strands" in [field.label for field in section.goal.leaves_out]


# --- ticket #512: a quantile with a cause of its own (M7) reads the same sentence on the page and in the text report ------------------------


def _subcritical_risk():
    """The risk of a small policy that starts two runs of its input per attempt while half of them come back: no finite mean (`subcritical`)."""
    from crafting_system.solver import Action

    policy = {
        "A": Action("a", 1.0, (("goal", 1), ("A", 1)), extra_inputs=("B", "B")),
        "B": Action("b", 1.0, (("donor_done", 1), ("A", 1))),
    }
    return evaluate(policy, "A", lambda state: state == "goal" or state.endswith("done"))


def test_512_the_page_and_the_text_report_give_the_same_sentence_for_a_subcritical_policy(r12_plan):
    from crafting_system.cli._report import NOT_COMPUTED, PERCENTILE_WORDS, ROW_WIDTH

    risk = _subcritical_risk()
    assert risk.grid.cause == "subcritical" and math.isinf(risk.p90.value)
    plan = dataclasses.replace(r12_plan, risk=risk)

    fields = {field.label: field.lines[0].text for field in build_section(route_input(plan), DATA).goal.fields}
    text = render_text(build_report(plan, DATA))
    (row,) = [line for line in text.splitlines() if line.startswith(f"  {PERCENTILE_WORDS['p90']:<{ROW_WIDTH}}")]

    assert fields["9 runs in 10"] == NOT_COMPUTED["subcritical"]
    assert row[2 + ROW_WIDTH :] == fields["9 runs in 10"]
    assert not re.search(r"#\d", fields["9 runs in 10"])  # no ticket number reaches the player


def _hand_set_wider_plan(provenance_of, any_base: bool = False):
    """R12 priced from a stored search wider than its item (#483, #937): hand-set (OR-44), with `provenance_of(the stored body)`'s
    exact-item listings; `any_base` drops the search's base type, so it takes any amulet base."""
    from crafting_system.prices.provenance import HAND_SET, Provenance

    target = load_target(R12, DATA)
    spec = buy_spec_of(DATA, target)
    body = build_query(spec, [resolve_buy_mod(mod, list(DATA.mods.values()), STATS) for mod in spec.mods]).body()
    del body["query"]["filters"]["misc_filters"]["filters"]["ilvl"]
    if any_base:
        body["query"].pop("type", None)
        body["query"]["filters"].setdefault("type_filters", {"filters": {}})["filters"]["category"] = {"option": "accessory.amulet"}
    prices = price_file(start=None)
    provenance = provenance_of(Provenance)
    prices.prices[spec.name] = PriceEntry(4.0, "hand-set", "a hand-set note", {"query": body}, dataclasses.replace(provenance, kind=HAND_SET))
    return judged_plan(target, prices, ()), spec, body


@pytest.mark.parametrize(
    ("listings", "price", "words"),
    [
        (0, None, "the exact item had no listings on 2026-11-10"),  # R14: the exact item has no market at all
        (1, 20.0, "the exact item had 1 listing on 2026-11-10, at 20 c,"),
        (3, 3616.73, "the exact item had 3 listings on 2026-11-10, at "),
    ],
)
def test_the_advice_line_says_what_the_exact_item_had_on_the_market(listings, price, words):
    """#483, #937: the line a player acts on names the exact item's listings, none included, and their price when it has some."""
    plan, _, _ = _hand_set_wider_plan(lambda P: P("trade", "Allflame", "2026-11-10", 5.0, item="wider", for_item="any item level", exact_listings=listings, exact_price=price))
    advice = lines_of(build_section(route_input(plan), DATA).rows[0], "Cost per use")[-1]

    assert advice.startswith("what to do: buy the cheapest item the trade link shows; the plan is worked out on Paua Amulet")
    assert words in advice and advice.endswith("so a player buys the wider item")
    assert ("on average" in advice) == (listings > 1)


def test_a_start_priced_as_any_base_of_its_kind_draws_no_base_name_and_no_implicit():
    """#937, outside a golden: a search with no base type (R05's any ring) prices any base of the kind, so no card of the route names
    the planned base or draws its implicit; the buy step's title and Accepts say the base is any."""
    from crafting_system.cli._route_view import _any_base
    from crafting_system.prices.query_compare import searched_spec

    plan, spec, body = _hand_set_wider_plan(lambda P: P("trade", "Allflame", "2026-11-10", 5.0, item="wider", exact_listings=1, exact_price=20.0), any_base=True)
    buy = buy_step(searched_spec(spec, body), "Allflame", MODS, STATS, body)
    section = build_section(route_input(plan), DATA, buy)
    cards = [row.after for row in section.rows] + [branch.card for row in section.rows for branch in row.branches] + [section.goal.target]

    assert buy.accepts[0] == "Rare, any amulet base"
    assert section.rows[0].title == "Buy any amulet, fractured +#% to Lightning Resistance"  # this search has no item level filter
    assert all(card.name != "Paua Amulet" for card in cards)
    assert any(card.name == "Amulet, any base" for card in cards)
    assert all(card.implicits == () for card in cards if card.name == "Amulet, any base")
    other = dataclasses.replace(section.rows[0].after, name="Coral Amulet")
    assert _any_base(other, ("Paua Amulet", "Amulet, any base")) is other  # a card of another base is left as it is


def test_a_loss_line_speaks_only_of_the_items_whose_outcomes_land_there_losing_the_mod(two_leaf_plan):
    """`losers` through the step's own edges (checker on page chain 5): an item that holds the mod is one the line speaks of only when an
    outcome of its use lands in the edge without it; an edge whose landing items all keep the mod has none, though the step's items hold it."""
    import dataclasses

    from crafting_system.abstraction import Status
    from crafting_system.cli._route_view import _View

    view = _View(route_input(two_leaf_plan), DATA, None, "", True)
    index = {state: i for i, state in enumerate(view.chain.states)}
    seen = 0
    for step in view.flow.steps:
        for edge in step.edges:
            if not edge.lost or edge.kind != "failure":
                continue
            landing = {index[state] for state in edge.states if state in index}
            expected = set()
            for state in step.states:  # the oracle reads the items' own statuses, not the planner's table of met leaves
                k = int(view.chain.kernel[index[state]])
                succ = view.chain.kernels.k_succ[view.chain.kernels.k_ptr[k] : view.chain.kernels.k_ptr[k + 1]]
                kept = [view.chain.states[int(t)] for t in succ if int(t) in landing]
                if any(state.status[i] is Status.PASSING and any(t.status[i] is not Status.PASSING for t in kept) for i in edge.lost):
                    expected.add(state)
            assert view.losers(step, edge) == expected
            seen += 1

            keepers = tuple(  # the step's landing items that keep every mod the edge says lost: an edge of those loses nothing
                state for other in step.edges if other.kind != "goal" for state in other.states
                if all(state.status[i] is Status.PASSING for i in edge.lost)
            )
            holding = [state for state in step.states if any(state.status[i] is Status.PASSING for i in edge.lost)]
            if keepers and holding:
                kept = dataclasses.replace(edge, states=keepers)
                assert view.losers(dataclasses.replace(step, edges=(*step.edges, kept)), kept) == set()
                seen += 1
    assert seen >= 4, "the fixture's plan has failure edges, and items that keep the mod"


def test_a_step_no_essence_can_come_before_names_the_tier_of_a_mod_an_essence_of_the_route_forces(monkeypatch):
    """#1781 (OR-47) through the page's view: on a belt whose Cold Resistance an essence of the route forced and that also rolls with no
    essence (R13's tier 1 Cold under the Deafening Essence of Hatred), the step before the essence says the tier, the essence's step its
    essence, and the finished item both. A stand-in: the fixture's Essence of Hysteria is said to force the Cold Resistance."""
    from route_view_support import COLD

    from crafting_system.cli import _route_card, _route_view

    stand_in = lambda data, base_id, names: {COLD: "from the Test essence"} if "Essence of Hysteria" in names else {}  # noqa: E731
    monkeypatch.setattr(_route_view, "essence_notes", stand_in)
    monkeypatch.setattr(_route_card, "essence_notes", stand_in)
    start = belt(roll("LifeRegeneration1"))
    first: list = []

    def chaos_then_essence(state, ab):  # a Chaos Orb on the bought belt, the essence after it
        first.append(first[0] if first else state)
        return "Chaos Orb" if state == first[0] else "Essence of Hysteria"

    section = build_section(hand_input(start, (COLD_REQ,), chaos_then_essence), DATA)
    rows = {row.title: repr(row) for row in section.rows}
    (chaos,) = [text for title, text in rows.items() if title.startswith("Chaos Orb")]
    (essence,) = [text for title, text in rows.items() if "Hysteria" in title]
    assert re.search(r"Cold Resistance · T\d", chaos) and "Test essence" not in chaos  # no essence can come before the first step
    assert "from the Test essence" in essence and not re.search(r"Cold Resistance · T\d", essence)  # every way passes the essence
    notes = {slot.note for slot in (*section.goal.target.prefixes, *section.goal.target.suffixes) if "Cold Resistance" in slot.text}
    assert len(notes) == 1 and re.fullmatch(r"T\d+", notes.pop())  # the item is finished both ways


def test_the_lower_tier_lookup_leaves_the_views_own_methods_callable(r12_plan):
    # checker of read13: a cache named "_type_families" on the instance shadowed the method of that name, and a later page step crashed
    view = _View(route_input(r12_plan), DATA, None, "", True)
    view.lower_tier_lines()
    for step in view.flow.steps:
        view.lower_as_junk(step.states)
    assert callable(view._type_families)
