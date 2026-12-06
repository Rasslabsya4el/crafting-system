"""R10, R11 and R05 end to end on the real 3.29.3.3 dump, at the committed prices (ticket #60).

The prices are `tests/fixtures/prices/routes-allflame-2026-07-31.json`: poe.ninja's daily exchange rows of Allflame's league day 7 (and, for the names it
lost, Mirage's league day 7, each stamped in the file) and the 2026-11-10 trade-API
price of each start item kept as a marked stand-in (#838), so the checks do not move with the market. These tests need the cached dump
(`<cache dir>/repoe-fork/3.29.3.3/`; point `CRAFTING_CACHE_DIR` at it; CI fetches it, ticket #165) and skip
cleanly without it. Each route is planned once per process that runs it; R05 takes minutes.

Done when (the ticket): the CLI returns the policy with odds, mean and p90 and `--verify` agrees, and at the
same prices the solver's mean is no more than the guide's given route's.

The route view pages of the three routes (ticket #96) are golden files, `tests/golden/real_r10.html` and so on: the
planner's policy, the guide's route stacked under it, the buy step with its trade link. `UPDATE_GOLDEN=1` rewrites them.

Every test here plans with the CLASSIC offers (`cli_support.CLASSIC_KINDS`, `CLASSIC_OFFERS` below): what a target with no
`actions:` was offered before #886 turned every beta method on, so its records of before hold. It is not a test of the default plan:
with every method on, a real route gives no plan within CI's time and memory, and the heavy benchmark records those plans.
"""

import gzip
import re
from pathlib import Path

import pytest
from abstraction_support import real_game_data
from limits_support import labels_of, only
from route_view_support import alike_key, assert_golden

from crafting_system.actions import BenchCraft, RemoveCraftedMods
from crafting_system.cli import RESTART, build_report, evaluate_route, load_route, make_plan, policy_document, verify
from crafting_system.cli._reach import policy_states
from crafting_system.cli._route_flow import build_flow
from crafting_system.cli._route_view import build_section, route_input, write_route_page
from crafting_system.prices import load_price_file
from crafting_system.targets import KOfN, buy_spec_of, load_target

CLASSIC_OFFERS = True  # tests/conftest.py: this module plans with `cli_support.CLASSIC_KINDS` (#886)

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "tests" / "fixtures" / "prices" / "routes-allflame-2026-07-31.json"
TRADE_STATS = ROOT / "src" / "crafting_system" / "prices" / "trade_stats_recorded.json.gz"  # the trade site's stat list, 2026-10-31
RUNS = {"R10": 3_000, "R11": 300, "R05": 3_000}  # R11 takes about a thousand uses per finish, so fewer runs
UNPRICED_ESSENCES = {
    f"{level} Essence of {name}"
    for level, name in [
        ("Screaming", "Greed"), ("Screaming", "Sorrow"), ("Screaming", "Wrath"), ("Screaming", "Doubt"),
        ("Screaming", "Scorn"), ("Shrieking", "Doubt"), ("Shrieking", "Dread"),
    ]
}  # fmt: skip

#         target file stem            crafts kept by the rule (mod ids that count toward a requirement)
ROUTES = {
    "R10": "r10-fractured-boots",
    "R11": "r11-reservation-helmet",
    "R05": "r05-strength-ring",
}


@pytest.fixture(scope="module")
def data():
    return real_game_data()


# #1309: the exact plan of R11's whole helmet (#1289) takes 79 s on the quiet server and from 182 s to past the suite's 300 s on a runner, so its rows wait for the search to plan it in time
SLOW = {"R11": pytest.mark.skip(reason="#1309: the exact plan of R11's whole target runs at the suite's 300 s on a runner")}


@pytest.fixture(scope="module", params=[pytest.param(route, marks=SLOW[route]) if route in SLOW else route for route in ROUTES])
def solved(request, data):
    """(route id, target, plan) for one benchmark route."""
    stem = ROUTES[request.param]
    target = load_target(ROOT / "examples" / "targets" / f"{stem}.yaml", data)
    plan = make_plan(data, target, load_price_file(PRICES), judges_route=True)  # the given route is judged against it (on the route's own reach, #986)
    return request.param, stem, target, plan


def leaf_mods(target) -> set[str]:
    found: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, KOfN):
            for member in node.of:
                walk(member)
        elif not node.not_crafted:
            found.update(node.mod_ids)

    for requirement in target.requirements:
        walk(requirement)
    return found


def test_the_policy_reaches_the_goal_with_odds_mean_and_p90(solved):
    _, _, _, plan = solved

    risk = plan.risk
    assert risk.success_probability.value == pytest.approx(1.0)
    assert 0.0 < risk.mean.value < float("inf")
    assert risk.p90.value >= risk.p50.value > 0.0
    assert plan.craft_mean == pytest.approx(risk.mean.value, rel=1e-9)  # the mods and the finish steps (#1234)
    # only some essences that no source prices (poe.ninja, poe.watch, an earlier league) are dropped, and the
    # Harvest reforges whose lifeforce the fixture price file lacks (it holds the Primal lifeforce only)
    assert {label for label in labels_of(plan.limits, "unpriced") if not label.startswith("Harvest Reforge")} <= UNPRICED_ESSENCES


def test_the_json_policy_keeps_the_group_of_the_target(solved, data):
    """`policy_document(...)["requirements"]` of the real plan (ticket #630): a group of the target stays a group, not a list of required mods.

    R11 asks for 1 of 2 (the reservation of the Shrieking or of the Deafening essence) and, since #1289, for 1 of the 6 bench crafts the guide
    finishes with. R05 asked for 1 of 4 (Life or one resistance) until
    #895; the owner's target asks the Life itself, so it has no group (the old reading is the fixture of `test_cli_report_requirements.py`).
    """
    route_id, _, target, plan = solved

    requirements = policy_document(build_report(plan, data))["requirements"]

    groups = [node for node in target.requirements if isinstance(node, KOfN)]
    assert len(requirements["groups"]) == len(groups)
    assert len(requirements["plain"]) == len(target.requirements) - len(groups)
    if route_id == "R11":
        group, finish = requirements["groups"]
        assert group["at_least"] == 1 and len(group["of"]) == 2
        assert [member["side"] for member in group["of"]] == ["suffix", "suffix"]  # the Shrieking and the Deafening reservation
        assert finish["at_least"] == 1 and len(finish["of"]) == 6  # the guide's last step: a crafted resistance or attribute (#890, #1289)
        assert {member["side"] for member in finish["of"]} == {"suffix"}
        assert not any("ReducedManaReservationsCost" in label for label in requirements["plain"])
    if route_id == "R05":
        assert requirements["groups"] == [] and len(requirements["plain"]) == 3  # the attributes, the Strength and the Life, each asked itself


def test_verify_agrees_with_the_computed_mean(solved, data):
    route_id, _, _, plan = solved

    check = verify(data, plan, runs=RUNS[route_id], seed=11)

    assert check.agrees, check.reason
    assert check.report.successes == RUNS[route_id]


def test_only_the_crafts_whose_mod_counts_toward_a_requirement_are_offered(solved):
    _, _, target, plan = solved

    counting = leaf_mods(target)
    crafts = [priced.offer.action for priced in plan.offers if isinstance(priced.offer.action, BenchCraft)]
    assert all(craft.mod_id in counting for craft in crafts)
    left = only(plan.limits, "crafts")  # the rest of the bench is left out and listed, none of it unpriced (the pruning lists its own)
    assert len(left.labels) > 100
    assert any(isinstance(priced.offer.action, RemoveCraftedMods) for priced in plan.offers) == bool(crafts)


def test_the_start_item_can_be_bought_again_from_every_state_but_the_start(solved):
    _, _, _, plan = solved

    restart = next(priced for priced in plan.offers if priced.label == RESTART)

    assert restart.cost == plan.start_price.chaos > 0


def test_the_solver_is_no_dearer_than_the_guides_given_route(solved, data):
    route_id, stem, _, plan = solved

    route = load_route(ROOT / "examples" / "routes" / f"{stem}.yaml", plan, data)
    result = evaluate_route(plan, route, data)

    assert result.gaps == ()
    assert result.risk.success_probability.value == pytest.approx(1.0)
    assert plan.risk.mean.value <= result.risk.mean.value * (1 + 1e-9), route_id


def test_the_states_of_a_policy_with_crafts_show_the_crafted_and_the_other_mods(solved, data):
    from crafting_system.cli import build_report

    route_id, _, _, plan = solved

    text = " | ".join(state.description for state in build_report(plan, data).states)

    if route_id == "R05":
        # since ticket #457 a bench Life or resistance has no natural tier and counts toward no line of R05: no craft is offered,
        # so no state holds a crafted mod (before it, the cheap answer was a bench craft that met "Life T1"). Its 20% Intrinsic quality
        # (#1289) is a finish step after the mods since #1234, also in a plan a route is judged against: no catalyst is in the model, which
        # then has no action that reads the other mods, so the states do not count them.
        assert "crafted" not in text.replace("not crafted", "")
        return
    assert "other mods:" in text


# --- the route view pages (ticket #96) ---------------------------------------------------------------------------


def route_page(route_id, stem, plan, data, tmp_path) -> str:
    """The page the command writes for the route: the policy, the guide's route, the buy step's trade link."""
    cache_dir = tmp_path / "trade-cache"
    (cache_dir / "trade").mkdir(parents=True)
    (cache_dir / "trade" / "stats.json").write_bytes(gzip.decompress(TRADE_STATS.read_bytes()))
    route = load_route(ROOT / "examples" / "routes" / f"{stem}.yaml", plan, data)
    spec = buy_spec_of(data, plan.target)  # computed from the target (#474)
    path = write_route_page(
        tmp_path / f"{stem}.route.html", build_report(plan, data), data, route=route,
        given=evaluate_route(plan, route, data), buy_spec=spec, cache_dir=cache_dir,
    )  # fmt: skip
    return path.read_text(encoding="utf-8")


def test_the_route_view_page_is_the_golden_file(solved, data, tmp_path):
    route_id, stem, _, plan = solved

    html = route_page(route_id, stem, plan, data, tmp_path)

    assert_golden(f"real_{route_id.lower()}", html)


def test_every_reachable_state_is_in_exactly_one_step_and_a_step_has_one_action(solved):
    _, _, _, plan = solved

    flow = build_flow(plan.start, plan.policy, plan.is_goal)

    reachable = [s for s in policy_states(plan.start, plan.policy, plan.is_goal) if not plan.is_goal(s)]
    assert set(flow.step_of) == set(reachable)
    assert sum(len(step.states) for step in flow.steps) == len(reachable)
    for step in flow.steps:
        assert {(plan.policy[s].label, plan.policy[s].cost) for s in step.states} == {(step.action.label, step.action.cost)}
        assert {flow.step_of[s] for s in step.states} == {step.number}


def test_the_buy_and_the_step_costs_add_up_to_the_mean_and_the_start_price(solved, data):
    _, _, _, plan = solved

    section = build_section(route_input(plan), data)

    assert sum(row.cost for row in section.rows) == pytest.approx(plan.risk.mean.value + plan.start_price.chaos, rel=1e-9)


def test_a_fractured_mod_reads_as_the_mod_of_the_item_not_as_a_mod_only_an_essence_gives(solved, data):
    route_id, _, _, plan = solved
    if route_id != "R10":
        pytest.skip("R10's fractured Movement Speed is the case: the abstraction names its essence-only tier")

    section = build_section(route_input(plan), data)

    for row in section.rows[1:]:
        fractured = [slot for slot in (*row.after.prefixes, *row.after.suffixes) if "fractured" in slot.marks]
        assert fractured and all("essence only" not in slot.marks for slot in fractured)
        assert all("for each nearby Enemy" not in slot.text for slot in fractured)


NOTE_PARTS = re.compile(r"T\d+( or better| to T\d+| or T\d+)?|any tier|crafted|(from the )?(Shrieking|Deafening) essence|essence only|a lower tier than asked|in some|at least \d+ of \d+|shows .+ at \d+% quality")


def test_no_step_prints_two_lines_that_read_alike(solved, data):
    _, _, _, plan = solved

    for row in build_section(route_input(plan), data).rows:
        for field in row.fields:
            if field.label in ("Chance per use", "On failure"):
                texts = [alike_key(line.text) for line in field.lines]
                assert len(texts) == len(set(texts)), (row.title, texts)  # two branches that read alike say what the player does next


def test_every_mod_line_of_the_pages_has_the_one_format_and_the_bought_item_has_no_empty_slot(solved, data):
    _, _, _, plan = solved
    section = build_section(route_input(plan), data)

    cards = [section.goal.target, *(row.after for row in section.rows), *(branch.card for row in section.rows for branch in row.branches)]
    for card in cards:
        for slot in (*card.prefixes, *card.suffixes):
            assert all(NOTE_PARTS.fullmatch(part) for part in slot.note.split(", ") if part), slot
    for card in cards:
        for slot in (*card.prefixes, *card.suffixes):
            assert slot.tone in ("any", "empty") or slot.note or "crafted" in slot.marks, slot  # a mod line has its tier
    bought = section.rows[0].after
    assert all(slot.text != "empty" for slot in (*bought.prefixes, *bought.suffixes))
    assert any("fractured" in slot.marks and slot.note.startswith("T") for slot in (*bought.prefixes, *bought.suffixes))


# what each page must say of its target, its fractured mod and its essence's mod (#895, the owner's reading of 2026-11-13): the lines of the
# target card as (text, note, marks), and the essence tier the finished item shows
OWNER_TARGETS = {
    "R05": (
        [("+(100-114) to maximum Life", "T1", ()), ("+(13-16) to all Attributes", "T1, shows +(15-19) to all Attributes at 20% quality", ("fractured",)), ("+(51-58) to Strength", "from the Deafening essence, shows +(61-69) to Strength at 20% quality", ())],
        "from the Deafening essence",
    ),
    "R10": (
        [
            ("30% increased Movement Speed", "T2", ("fractured",)),
            ("+(100-129) to maximum Life", "T1 or T2", ()),
            # T2, not the essence alone: since #656 the bought fractured boots are drawn first (OR-43), and a drawn T2 Intelligence counts too
            ("+(43-50) to Intelligence", "T2", ()),
            ("(21-25)% chance to Avoid Elemental Ailments", "crafted", ()),
        ],
        None,  # the finished boots name no essence: their Intelligence is T2 by the essence or by the draw (#656)
    ),
    "R11": (
        [("(68-100)% increased Evasion Rating", "T1 to T3", ()), ("+(130-144) to maximum Life", "T1", ()), ("+(31-35)% to Chaos Resistance", "T1", ("fractured",))],
        "from the Shrieking essence",
    ),
}


def test_the_page_shows_the_owners_target_the_fracture_on_every_card_and_the_one_essence_tier_the_plan_uses(solved, data):
    """#895: the target card states the owner's target and marks the fractured mod; every card after it keeps that mark on the same
    line; a mod an essence forces says the essence's tier and no tier number; R11's group names both essences, and its steps and its
    finished item show the one the plan chose."""
    route_id, _, _, plan = solved
    wanted, essence = OWNER_TARGETS[route_id]
    section = build_section(route_input(plan), data)

    card = section.goal.target
    assert [(slot.text, slot.note, slot.marks) for slot in (*card.prefixes, *card.suffixes) if slot.tone == "wanted"] == wanted
    # what the item shows at its quality is said on the finished item's card only (read13: R05's fractured All Attributes)
    (held,) = [(text, note.split(", shows ")[0]) for text, note, marks in wanted if marks == ("fractured",)]
    for row in section.rows:
        for shown in (row.after, *(branch.card for branch in row.branches)):
            fractured = [(slot.text, slot.note.split(", shows ")[0]) for slot in (*shown.prefixes, *shown.suffixes) if "fractured" in slot.marks]
            assert fractured == [held], (row.title, fractured)
    last = section.rows[-1].after
    forced = [slot for slot in last.suffixes if slot.note.split(", ")[0].endswith("essence")]  # then what the item shows at its quality (#1696)
    if essence is None:
        assert forced == []
        return
    assert [slot.note.split(", ")[0] for slot in forced] == [essence]
    lines = [line.text for row in section.rows for field in row.fields if field.label in ("Goal", "Tier chances") for line in field.lines]
    assert not any(text.startswith(forced[0].text.split(" · ")[0]) and " · T" in text for text in lines)  # no tier number for the essence's mod
    assert not any(text.startswith(("+# to Intelligence:", "+# to Strength:")) for text in lines)  # and no tier chance line for a mod that always comes
    if route_id == "R11":
        group, finish = card.groups
        assert [member.note for member in group.members] == ["from the Shrieking essence", "from the Deafening essence"]
        assert [member.note for member in finish.members] == ["crafted"] * 6  # the guide's last step, one of six bench crafts (#890, #1289)
        essences = {row.title for row in section.rows if "Essence of" in row.title}
        assert essences == {"Shrieking Essence of Loathing"}  # one choice, in the steps, the prices and the finished item


def test_the_owners_r10_target_is_searched_itself_and_costs_more_than_the_guides_roll_of_70(solved, data):
    """#895, the owner's worry: nothing ties the plan to the old "any tier" target. The plan of the boots with Life tier 1 or 2 is made from
    that target and is dearer than the plan of the same boots with the guide's "at least 70" (tiers 1 to 4 reach it), at the same prices."""
    route_id, _, _, plan = solved
    if route_id != "R10":
        pytest.skip("R10 has the second target file, the guide's roll of 70")
    roll_70 = load_target(ROOT / "examples" / "targets" / "r10-fractured-boots-70-life.yaml", data)

    looser = make_plan(data, roll_70, load_price_file(PRICES))

    assert plan.risk.mean.value > looser.risk.mean.value * 1.3  # two Life tiers of the four: about twice the essences


def test_the_tiers_the_target_asks_for_can_appear_at_its_item_level(solved, data):
    """The owner's rule is the top tier the item level allows: some mod the leaf accepts spawns at the item level.

    The leaf's own tier judgement picks the mods (`tier_ok`, the natural tier in the game data, no default); a leaf that asks no tier
    (`mod:`, a roll, a stated value) takes all of its mods.
    """
    _, _, target, _ = solved

    def leaves(node):
        if isinstance(node, KOfN):
            for member in node.of:
                yield from leaves(member)
        else:
            yield node

    for leaf in (found for node in target.requirements for found in leaves(node)):
        mods = [data.mods[m] for m in (leaf.mod_ids if leaf.tier_ok is None else leaf.tier_ok)]
        if all(mod.is_essence_only for mod in mods):
            continue  # an essence forces its mod whatever the item level
        assert any(mod.required_level <= target.item_level for mod in mods), (leaf.family, leaf.min_tier)
