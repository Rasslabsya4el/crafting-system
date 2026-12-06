"""Given routes (ticket #57): a route written as rules, evaluated as a fixed policy at the solver's prices.

The expected numbers come from the definition, not from the code under test. The example route of
R12 (Harvest Reforge Lightning until the mod) is the solver's own policy, so its mean is the solver's
mean. A route that rerolls with a Chaos Orb until the mod is a geometric run: mean = start price +
1 Chaos / q, q being the exact chance one Chaos Orb leaves the mod (`Outcomes.chance_all`). A route
that restarts is solved by hand on a two-leaf target. No test asserts a run time.
"""

import dataclasses
import math
import textwrap
from pathlib import Path

import pytest
from cli_support import R12, geometric_p90_clicks, given, given_file, price_file, read_json
from cli_support import run as run_command
from targets_support import DATA, EXAMPLES

from crafting_system.actions import DRAW_LABEL, ChaosOrb
from crafting_system.planner._limits import unpriced_limits
from crafting_system.cli import RouteError, RouteResult, evaluate_route, load_route, make_plan, parse_route
from crafting_system.prices import PriceEntry
from crafting_system.targets import load_target, parse_target, start_price_key

ROUTE = EXAMPLES.parent / "routes" / "r12-lightning-amulet.yaml"
GEM = "GlobalLightningGemLevel1"
GEM_TEXT = "+1 to Level of all Lightning Skill Gems"
START_PRICE = 4.0
CHAOS = "Chaos Orb"
REFORGE = "Harvest Reforge Lightning"


def run(tmp_path, *arguments, prices="default", **fields):
    return run_command(tmp_path, *arguments, prices=price_file() if prices == "default" else prices, **fields)


def priced_for(target):
    """The fixture prices with the start item of `target` priced under the key computed from it (`START_PRICE` Chaos)."""
    prices = price_file(start=None)
    prices.prices[start_price_key(DATA, target)] = PriceEntry(START_PRICE, "trade-api")
    return prices


def route_file(tmp_path: Path, text: str, name: str = "route.yaml") -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def target():
    # the methods of R12's route, named: these tests read conditions on its states and what its plan does not offer, and every beta
    # method on by default (#886) offers an imprint and the bench, and tracks more of the item
    return dataclasses.replace(load_target(R12, DATA), actions=("chaos-orb", "harvest-reforge"))


@pytest.fixture(scope="module")
def plan(target):
    return make_plan(DATA, target, price_file(), judges_route=True)


@pytest.fixture(scope="module")
def given_plan(target):
    """R12's plan from its start item given (OR-6), for a test whose subject is a route's rules, not the bought start: since #656 the bought
    start (a Rare whose every mod is fractured) is a listing whose other mods are drawn first (OR-43), and the route's first state is that draw."""
    return make_plan(DATA, given(target), price_file(), judges_route=True)


def read(text: str, plan, source: str = "route.yaml"):
    return parse_route(textwrap.dedent(text).lstrip("\n"), plan, DATA, source)


def error_of(text: str, plan, **kwargs) -> str:
    with pytest.raises(RouteError) as caught:
        read(text, plan, **kwargs)
    return str(caught.value)


# --- the ticket's Done-when --------------------------------------------------------------------------


def test_the_given_route_of_r12_costs_what_the_solver_costs(tmp_path, capsys):
    code, out = run(tmp_path, "--route", str(ROUTE))

    assert code == 0
    document = read_json(out)
    totals, given = document["totals"], document["given_route"]
    assert given["name"] == "R12, PoE Vault guide"
    assert given["file"] == "r12-lightning-amulet.yaml"
    assert given["success_probability"]["value"] == 1.0 == totals["success_probability"]["value"]
    assert given["mean_cost"]["value"] == pytest.approx(totals["mean_cost"]["value"], rel=1e-9)
    assert given["p50"]["value"] == pytest.approx(totals["p50"]["value"], rel=1e-9)
    assert given["p90"]["value"] == pytest.approx(totals["p90"]["value"], rel=1e-9)
    assert given["first_divergence"] is None
    assert given["gaps"] == []
    assert given["timings_seconds"]["route_evaluate"] >= 0.0
    text = capsys.readouterr().out
    assert "Given route" in text and "no divergence" in text.lower()
    assert text.isascii()


def test_a_chaos_orb_route_costs_its_geometric_run_and_names_where_it_leaves_the_policy(tmp_path, target, capsys):
    q = float(ChaosOrb().outcomes(DATA, target.start_item).chance_all([GEM]))
    worse = route_file(
        tmp_path,
        f"""
        name: Chaos until the mod
        rules:
          - do: {CHAOS}
        """,
    )

    code, out = run(tmp_path, "--route", str(worse), target=given_file(tmp_path))  # the start given (OR-6): no draw of a bought listing (#656)

    assert code == 0
    document = read_json(out)
    given = document["given_route"]
    assert given["success_probability"]["value"] == 1.0
    assert given["mean_cost"]["value"] == pytest.approx(1.0 / q, rel=1e-9)  # a given start costs nothing (OR-6): the geometric run alone
    assert given["p90"]["value"] == pytest.approx(geometric_p90_clicks(q), rel=1e-9)
    assert given["mean_cost"]["value"] > document["totals"]["mean_cost"]["value"]
    divergence = given["first_divergence"]
    assert divergence["state"] == "S1"
    assert divergence["policy_action"] == REFORGE
    assert divergence["route_action"] == CHAOS
    assert divergence["description"] == document["states"][0]["description"]
    text = capsys.readouterr().out
    section = text[text.index("Given route") :]
    assert "First divergence" in section and "step 2 (Harvest Reforge Lightning)" in section and "S1" not in section
    assert f"policy does {REFORGE}" in section and f"route does {CHAOS}" in section
    assert text.isascii()


# --- evaluating a route ------------------------------------------------------------------------------


def test_a_state_no_rule_covers_is_a_gap_and_the_route_never_finishes(given_plan):
    route = read(
        f"""
        rules:
          - when:
              rarity: magic
            do: {REFORGE}
        """,
        given_plan,
    )

    result = evaluate_route(given_plan, route, DATA)

    assert isinstance(result, RouteResult)
    assert [gap.state for gap in result.gaps] == [given_plan.start]
    assert "no rule" in result.gaps[0].reason
    assert result.policy == {}
    assert result.risk.success_probability.value < 1.0
    assert math.isinf(result.risk.mean.value)
    assert result.divergence is None  # a gap is not a divergence
    assert result.seconds >= 0.0


def test_the_cli_reports_a_gap_with_its_state_and_a_mean_that_never_comes(tmp_path, capsys):
    gappy = route_file(
        tmp_path,
        f"""
        rules:
          - when:
              rarity: magic
            do: {REFORGE}
        """,
    )

    code, out = run(tmp_path, "--route", str(gappy), target=given_file(tmp_path))  # the start given (OR-6): its first state is the item, not a draw (#656)

    assert code == 0
    given = read_json(out)["given_route"]
    assert given["mean_cost"]["value"] is None and given["success_probability"]["value"] == 0.0
    (gap,) = given["gaps"]
    assert gap["state"] == "S1" and "no rule" in gap["reason"] and gap["description"].startswith("rare;")
    text = capsys.readouterr().out
    section = text[text.index("Given route") :]
    assert "never" in section and "Gaps" in section and "step 2 (Harvest Reforge Lightning)" in section and "no rule" in section


def test_the_first_matching_rule_wins(given_plan):
    route = read(
        f"""
        rules:
          - when:
              rarity: rare
            do: {REFORGE}
          - do: {CHAOS}
        """,
        given_plan,
    )

    result = evaluate_route(given_plan, route, DATA)

    assert result.policy[given_plan.start].label == REFORGE
    assert result.gaps == () and result.divergence is None


def test_a_goal_state_is_never_acted_on(given_plan):
    route = read(f"rules:\n  - do: {REFORGE}\n", given_plan)

    result = evaluate_route(given_plan, route, DATA)

    assert set(result.policy) == {given_plan.start}  # the goal reached by the reforge has no entry


def test_fractured_conditions_read_the_fractured_mods_of_the_state(given_plan):
    lines = f"""
        rules:
          - when:
              fractured: {{FRACTURED}}
            do: {REFORGE}
        """

    held = evaluate_route(given_plan, read(lines.replace("{FRACTURED}", "[{family: LightningResistance}]"), given_plan), DATA)
    none = evaluate_route(given_plan, read(lines.replace("{FRACTURED}", "none"), given_plan), DATA)

    assert set(held.policy) == {given_plan.start} and held.gaps == ()
    assert none.policy == {} and len(none.gaps) == 1


def test_fractured_without_matches_a_state_whose_fractured_mod_is_not_a_listed_family(given_plan):
    lines = """
        rules:
          - when:
              fractured:
                without: [{family: FAMILY}]
            do: REFORGE
        """

    other = evaluate_route(given_plan, read(lines.replace("FAMILY", "IncreasedLife").replace("REFORGE", REFORGE), given_plan), DATA)
    same = evaluate_route(given_plan, read(lines.replace("FAMILY", "LightningResistance").replace("REFORGE", REFORGE), given_plan), DATA)

    assert set(other.policy) == {given_plan.start} and other.gaps == ()  # the start fractures a Lightning Resistance, not a Life
    assert same.policy == {} and len(same.gaps) == 1


def test_fractured_without_needs_a_list_of_families(plan):
    with pytest.raises(RouteError, match=r"rules\[0\]\.when\.fractured\.without"):
        read("rules:" + chr(10) + "  - when:" + chr(10) + "      fractured:" + chr(10) + "        without: none" + chr(10) + "    do: Chaos Orb" + chr(10), plan)


@pytest.mark.parametrize(
    ("when", "matches"),
    [
        ("corrupted: false", True),
        ("corrupted: true", False),
        ("crafted_mods: false", True),
        ("crafted_mods: true", False),
        ("rarity: [magic, rare]", True),
        ("rarity: normal", False),
    ],
)
def test_flag_conditions(given_plan, when, matches):
    route = read(f"rules:\n  - when:\n      {when}\n    do: {REFORGE}\n", given_plan)

    result = evaluate_route(given_plan, route, DATA)

    assert (given_plan.start in result.policy) is matches


@pytest.mark.parametrize(
    ("selector", "status", "matches"),
    [
        (f'stat: "{GEM_TEXT}"', "absent", True),
        (f'stat: "{GEM_TEXT}"', "[below, passing]", False),
        ("family: LightningResistance", "passing", True),
        ("family: LightningResistance", "absent", False),
    ],
)
def test_requirement_conditions_read_the_status_of_a_leaf(given_plan, selector, status, matches):
    route = read(
        f"""
        rules:
          - when:
              requirements:
                - {selector}
                  status: {status}
            do: {REFORGE}
        """,
        given_plan,
    )

    assert (given_plan.start in evaluate_route(given_plan, route, DATA).policy) is matches


def test_a_restart_buys_the_start_item_again_at_the_start_price(plan):
    route = read("rules:\n  - do: restart\n", plan)

    result = evaluate_route(plan, route, DATA)

    # R12's bought start is a listing whose other mods are drawn first (#656, OR-43): the route opens it with the draw, and every drawn item
    # restarts: it buys the start item again at the start price, back to the listing
    assert plan.start.flags.unopened and result.policy[plan.start].label == DRAW_LABEL
    restarts = [action for state, action in result.policy.items() if state != plan.start]
    assert restarts and all(action.label == "restart" and action.cost == START_PRICE for action in restarts)
    assert all([(state, weight) for state, weight in action.outcomes] == [(plan.start, 1)] for action in restarts)
    # a drawn listing that already holds the gem is the goal (#656), so buying again until one does finishes: with p the draw's chance of the
    # goal and d its cost, V = d + (1 - p) (START_PRICE + V), V = (d + (1 - p) START_PRICE) / p (before #656: never, the clean item restarted forever)
    draw = result.policy[plan.start]
    total = sum(weight for _, weight in draw.outcomes)
    p = sum(weight for state, weight in draw.outcomes if plan.is_goal(state)) / total
    assert 0.0 < p < 1.0 and result.risk.success_probability.value == 1.0
    assert result.risk.mean.value == pytest.approx((draw.cost + (1 - p) * START_PRICE) / p, rel=1e-9)
    assert result.divergence.route_action == "restart"


def test_a_restart_costs_the_closed_form_on_a_two_leaf_target():
    """Start on a bare rare amulet that needs the gem AND Lightning Resistance; Chaos rerolls everything.

    From any non-goal state a Chaos Orb ends in the goal with chance g (both mods). A state with the gem
    but no resistance restarts for the start price; every other state rerolls. All states reroll alike,
    so E = (1 + 4 b) / g, b = the chance of the gem without the resistance.
    """
    text = f"""\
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
    two = parse_target(text, DATA, source="two.yaml")
    plan = make_plan(DATA, two, priced_for(two), judges_route=True, route_actions=("Chaos Orb",))  # the route's label leads the first round, as `--route` gives it (#1110)
    outcomes = ChaosOrb().outcomes(DATA, two.start_item)
    resists = [mod_id for mod_id, mod in DATA.mods.items() if "LightningResistance" in mod.families]
    gem_chance = float(outcomes.chance_all([GEM]))
    goal_chance = sum(float(outcomes.chance_all([GEM, mod_id])) for mod_id in resists)
    gem_only = gem_chance - goal_chance
    route = read(
        f"""
        rules:
          - when:
              requirements:
                - stat: "{GEM_TEXT}"
                  status: passing
                - family: LightningResistance
                  status: absent
            do: restart
          - do: {CHAOS}
        """,
        plan,
    )

    result = evaluate_route(plan, route, DATA)

    assert result.gaps == ()
    assert result.risk.success_probability.value == 1.0
    # The bought rare is the item the market sells (ADR-0064): the route opens with the draw, an Orb of Alchemy's, which is the draw of a Chaos Orb on a
    # bare rare. After it a state with the gem alone restarts (START_PRICE, then the draw again) and every other state rerolls, so with g the chance of the
    # goal, b of the gem alone, d what the draw costs and V what the route costs from the listing:
    #   X = 1 + b (S + V) + (1 - g - b) X   (a rerolled state)   and   V = d + b (S + V) + (1 - g - b) X.
    d = next(entry.cost for entry in plan.offers if entry.offer.action.opens_listing)
    s, g, b = START_PRICE, goal_chance, gem_only
    expected = (d + b * s + (1 - g - b) * (1 + b * s) / (g + b)) / (1 - b - (1 - g - b) * b / (g + b))
    assert result.risk.mean.value == pytest.approx(expected, rel=1e-9)
    assert {action.label for action in result.policy.values()} == {"restart", CHAOS, DRAW_LABEL}


def test_the_risk_of_a_route_is_that_of_its_whole_policy_though_it_is_read_on_blocks_of_alike_states(plan):
    """#717: `evaluate_route` hands the risk the policy lumped (`risk.lump`); the numbers are those of the policy state by state."""
    from crafting_system.planner._offers import free_action_cost
    from crafting_system.planner._plan import evaluate_risk

    for text in ("rules:\n  - do: Chaos Orb\n", f"rules:\n  - do: {REFORGE}\n"):
        result = evaluate_route(plan, read(text, plan), DATA)

        whole = evaluate_risk(result.policy, plan.start, plan.is_goal, plan.mean_remaining, free_cost=free_action_cost(plan.offers))

        for name in ("success_probability", "mean", "variance", "cvar"):
            assert getattr(result.risk, name).value == pytest.approx(getattr(whole, name).value, rel=1e-9)
        for level in (0.5, 0.9):
            assert result.risk.quantiles[level].low == pytest.approx(whole.quantiles[level].low, rel=1e-9)
            assert result.risk.quantiles[level].high == pytest.approx(whole.quantiles[level].high, rel=1e-9)


# --- the reader's errors -----------------------------------------------------------------------------


def test_the_example_route_is_read(given_plan):
    route = load_route(ROUTE, given_plan, DATA)

    assert route.name == "R12, PoE Vault guide" and len(route.rules) == 1


def test_a_missing_route_file_is_named(plan, tmp_path):
    with pytest.raises(RouteError, match="no-such-route.yaml: the route file does not exist"):
        load_route(tmp_path / "no-such-route.yaml", plan, DATA)


def test_skip_refused_passes_a_rule_the_game_refuses_over_to_the_next_that_matches(plan, monkeypatch):
    """Ticket #70: a route completed by a last `restart` says `skip_refused: true`, so a refused Exalted Orb falls through to the restart."""
    from crafting_system.actions import NotApplicableError
    from crafting_system.cli import _route

    def refuse(abstraction, priced, state, start=None):
        raise NotApplicableError("the game refuses it here")

    monkeypatch.setattr(_route, "offer_action", refuse)
    rules = f"rules:\n  - do: {REFORGE}\n  - do: restart\n"

    strict = evaluate_route(plan, read(rules, plan), DATA)
    skipping = evaluate_route(plan, read("skip_refused: true\n" + rules, plan), DATA)

    assert read("skip_refused: true\n" + rules, plan).skip_refused is True and read(rules, plan).skip_refused is False
    assert [gap.state for gap in strict.gaps] == [plan.start] and "cannot be used here" in strict.gaps[0].reason
    assert skipping.gaps == () and skipping.policy[plan.start].label == "restart"


def test_skip_refused_must_be_true_or_false(plan):
    assert "must be true or false" in error_of("skip_refused: sometimes\nrules:\n  - do: restart\n", plan)


def test_an_unknown_top_key_has_a_hint(plan):
    message = error_of("name: x\nrulez:\n  - do: Chaos Orb\n", plan)

    assert message == "route.yaml:2: rulez: unknown key `rulez`; did you mean `rules`?"


def test_a_route_without_rules_is_refused(plan):
    assert error_of("name: x\n", plan) == "route.yaml:1: rules: this key is required but missing"
    assert error_of("rules: []\n", plan) == "route.yaml:1: rules: must hold at least one rule"


def test_a_rule_without_do_is_refused(plan):
    message = error_of("rules:\n  - when:\n      rarity: rare\n", plan)

    assert message == "route.yaml:2: rules[0].do: this key is required but missing"


def test_an_unknown_when_key_has_a_hint(plan):
    message = error_of("rules:\n  - when:\n      rarty: rare\n    do: Chaos Orb\n", plan)

    assert message == "route.yaml:3: rules[0].when.rarty: unknown key `rarty`; did you mean `rarity`?"


@pytest.mark.parametrize(
    "key", ["prefixes", "suffixes", "free_prefixes", "free_suffixes", "free_slots", "metamods", "mods_per_side"]
)
def test_a_condition_the_state_cannot_answer_is_refused(plan, key):
    message = error_of(f"rules:\n  - when:\n      {key}: 1\n    do: Chaos Orb\n", plan)

    assert message.startswith(f"route.yaml:3: rules[0].when.{key}: ")
    assert "compressed state does not hold" in message and "later ticket" in message


def test_a_bad_status_names_file_line_and_key(plan):
    text = f"""
        rules:
          - do: {CHAOS}
          - when:
              requirements:
                - stat: "{GEM_TEXT}"
                  status: gone
            do: {CHAOS}
        """

    message = error_of(text, plan)

    assert message.startswith("route.yaml:6: rules[1].when.requirements[0].status: ")
    assert "`absent`, `below`, `passing`" in message and '"gone"' in message


def test_a_bad_rarity_a_bad_flag_and_a_requirement_without_status(plan):
    assert "rules[0].when.rarity: must be one of `normal`, `magic`, `rare`" in error_of(
        "rules:\n  - when:\n      rarity: unique\n    do: Chaos Orb\n", plan
    )
    assert "rules[0].when.corrupted: must be true or false" in error_of(
        "rules:\n  - when:\n      corrupted: maybe\n    do: Chaos Orb\n", plan
    )
    assert "rules[0].when.requirements[0].status: this key is required but missing" in error_of(
        f'rules:\n  - when:\n      requirements:\n        - stat: "{GEM_TEXT}"\n    do: Chaos Orb\n', plan
    )


def test_an_unknown_action_lists_the_known_ones_with_a_close_match(plan):
    message = error_of("rules:\n  - do: Chaos Orbs\n", plan)

    assert message.startswith('route.yaml:2: rules[0].do: unknown action "Chaos Orbs"')
    assert f"`{CHAOS}`" in message and f"`{REFORGE}`" in message and "`restart`" in message
    assert f"did you mean `{CHAOS}`?" in message


def test_an_action_dropped_for_lack_of_a_price_names_the_missing_price(target):
    unpriced = make_plan(DATA, target, price_file(lifeforce=None), judges_route=True)

    message = error_of(f"rules:\n  - do: {REFORGE}\n", unpriced)

    assert message.startswith(f'route.yaml:2: rules[0].do: "{REFORGE}" has no price')
    assert "Primal Crystallised Lifeforce" in message


def test_an_essence_that_no_price_source_lists_is_refused_in_a_route_without_a_blank_missing_price(plan):
    """The limit of an essence priced by its own item has no `names`: the message says no source lists a price, not "missing ."."""
    essence = "Shrieking Essence of Spite"
    unpriced = dataclasses.replace(plan, limits=(*plan.limits, *unpriced_limits([(essence, (essence,), "essence")])))

    message = error_of(f"rules:\n  - do: {essence}\n", unpriced)

    assert message.startswith(f'route.yaml:2: rules[0].do: "{essence}" has no price: no source lists a price for it. ')
    assert "missing ." not in message and "Price it or remove the rule" in message


def test_a_restart_is_refused_for_a_given_start_item_and_the_message_says_why(target):
    free = make_plan(DATA, given(target), price_file(), judges_route=True)

    message = error_of("rules:\n  - do: restart\n", free)

    assert message.startswith("route.yaml:2: rules[0].do: ") and "`start: given`" in message and "never bought again" in message


def test_a_restart_is_read_for_a_bought_start_item(plan):
    # the bought listing's draw is the route's first rule, read before the file's (ADR-0064; R12's start is one since #656)
    assert [rule.do for rule in read("rules:\n  - do: restart\n", plan).rules] == [DRAW_LABEL, "restart"]


def test_an_unknown_requirement_selector_lists_the_selectors_of_the_target(plan):
    message = error_of(
        "rules:\n  - when:\n      requirements:\n        - stat: Nonsense\n          status: absent\n    do: Chaos Orb\n",
        plan,
    )

    assert message.startswith("route.yaml:4: rules[0].when.requirements[0].stat: ")
    assert f'stat "{GEM_TEXT}"' in message and "family LightningResistance" in message


def test_a_selector_that_names_two_leaves_is_ambiguous():
    twice = parse_target(
        f"base: Paua Amulet\nitem_level: 84\nrequirements:\n  - stat: \"{GEM_TEXT}\"\n  - stat: \"{GEM_TEXT}\"\n"
        "start_item:\n  rarity: rare\nstart: bought\n",
        DATA,
        source="twice.yaml",
    )
    plan = make_plan(DATA, twice, priced_for(twice), judges_route=True, route_actions=("Chaos Orb",))  # the route's label leads the first round (#1110)

    message = error_of(
        f'rules:\n  - when:\n      requirements:\n        - stat: "{GEM_TEXT}"\n          status: absent\n    do: Chaos Orb\n',
        plan,
    )

    assert message.startswith("route.yaml:4: rules[0].when.requirements[0].stat: ") and "ambiguous" in message


def test_an_unknown_fractured_family_is_an_error(plan):
    message = error_of(
        "rules:\n  - when:\n      fractured:\n        - family: LightningResistanc\n    do: Chaos Orb\n", plan
    )

    assert message.startswith("route.yaml:4: rules[0].when.fractured[0].family: ")
    assert "LightningResistance" in message


def test_a_bad_yaml_file_names_the_line(plan):
    assert error_of("rules: [\n", plan).startswith("route.yaml:")
    assert error_of("- just\n- a list\n", plan).startswith("route.yaml:1: ")


def test_a_route_error_stops_the_command_with_exit_1(tmp_path, capsys):
    bad = route_file(tmp_path, "rules:\n  - do: Chaos Orbs\n")

    code, _ = run(tmp_path, "--route", str(bad))

    assert code == 1
    assert "Error: " in capsys.readouterr().err


def test_the_route_composes_with_verify(tmp_path, capsys):
    code, out = run(tmp_path, "--route", str(ROUTE), "--verify", "--runs", "200")

    document = read_json(out)
    assert code == 0 and "verification" in document and "given_route" in document
    assert "Given route" in capsys.readouterr().out


# --- imprints held (ticket #223) -----------------------------------------------------------------


def test_imprints_is_refused_when_the_plan_offers_no_imprint(plan):
    message = error_of(f"rules:\n  - when:\n      imprints: 1\n    do: {REFORGE}\n", plan)

    assert message.startswith("route.yaml:3: rules[0].when.imprints: ")
    assert "no imprint" in message


def test_imprints_counts_the_imprints_the_item_holds():
    """`imprints: n` matches a state that holds exactly n imprints (ADR-0060: at most `max_imprints`, default 1)."""
    from items_support import item, roll

    from crafting_system.actions import AlterationOrb, Imprint, Restore
    from crafting_system.cli import Offer
    from crafting_system.items import Rarity

    target = parse_target(
        "base: Paua Amulet\nitem_level: 84\nrequirements:\n  - stat: \"+1 to Level of all Lightning Skill Gems\"\n"
        "start_item:\n  rarity: magic\nstart: given\n",
        DATA,
        source="amulet.yaml",
    )
    croaker = "Craicic Croaker"
    prices = price_file()
    prices.prices[croaker] = PriceEntry(20.0, "poe.ninja")
    prices.prices["Orb of Alteration"] = PriceEntry(0.1, "poe.ninja")
    offers = [
        Offer("Orb of Alteration", AlterationOrb(), {"Orb of Alteration": 1}),
        Offer("Imprint with the Craicic Croaker", Imprint("magic"), {croaker: 1}),
        Offer("Restore imprint 1", Restore(0), {}),
    ]
    amulet_plan = make_plan(DATA, target, prices, offers=offers, judges_route=True)
    route = read(
        """
        rules:
          - when:
              imprints: 1
            do: Restore imprint 1
          - when:
              imprints: 0
            do: Imprint with the Craicic Croaker
        """,
        amulet_plan,
    )
    magic = item(roll("IncreasedLife1"), base_id=target.base_id, item_level=84, rarity=Rarity.MAGIC)
    bare = amulet_plan.abstraction.compress(magic)
    (held,) = amulet_plan.abstraction.kernel(bare, Imprint("magic"))

    assert bare.imprints == () and len(held.imprints) == 1
    assert [rule.when.matches(bare, DATA) for rule in route.rules] == [False, True]
    assert [rule.when.matches(held, DATA) for rule in route.rules] == [True, False]
    message = error_of("rules:\n  - when:\n      imprints: -1\n    do: Restore imprint 1\n", amulet_plan)
    assert message.startswith("route.yaml:3: rules[0].when.imprints: must be a whole number")


# --- open slots (ticket #60) ---------------------------------------------------------------------


def test_open_suffixes_is_refused_when_the_plan_keeps_no_mods_besides_the_fractured_ones(plan):
    message = error_of(f"rules:\n  - when:\n      open_suffixes: 1\n    do: {CHAOS}\n", plan)

    assert message.startswith("route.yaml:3: rules[0].when.open_suffixes: ")
    assert "no bench action is offered" in message


def test_open_suffixes_must_be_a_whole_number(plan):
    message = error_of(f"rules:\n  - when:\n      open_suffixes: lots\n    do: {CHAOS}\n", plan)

    assert message.startswith("route.yaml:3: rules[0].when.open_suffixes: must be a whole number")


def test_open_prefixes_and_suffixes_count_what_is_free_on_the_item():
    """A rare belt holds 3 prefixes and 3 suffixes; `open_*: n` asks for at least n of them free."""
    from cli_support import price_file as prices_of
    from items_support import item, roll

    from crafting_system.actions import BenchCraft
    from crafting_system.cli import Offer

    belt = "Metadata/Items/Belts/Belt3"
    target = parse_target(
        f"base: Leather Belt\nitem_level: 86\nrequirements:\n  - family: IncreasedLife\nstart_item:\n  rarity: rare\nstart: given\n",
        DATA,
        source="belt.yaml",
    )
    offers = [Offer(CHAOS, ChaosOrb(), {CHAOS: 1}), Offer("Craft damage", BenchCraft("JunMaster2AllDamage2_"), {CHAOS: 4})]
    belt_plan = make_plan(DATA, target, prices_of(), offers=offers, judges_route=True)
    route = read(
        """
        rules:
          - when:
              open_prefixes: 3
            do: Chaos Orb
          - when:
              open_prefixes: 2
              open_suffixes: 2
            do: Craft damage
          - do: Chaos Orb
        """,
        belt_plan,
    )
    state_of = lambda *mods: belt_plan.abstraction.compress(item(*mods, base_id=belt, item_level=86))  # noqa: E731
    empty, two_held = state_of(), state_of(roll("IncreasedLife1"), roll("LightningResist1"))
    crowded = state_of(roll("IncreasedLife1"), roll("JunMaster2AllDamage2_", crafted=True))  # two prefixes

    assert [rule.when.matches(empty, DATA) for rule in route.rules] == [True, True, True]
    assert [rule.when.matches(two_held, DATA) for rule in route.rules] == [False, True, True]
    assert [rule.when.matches(crowded, DATA) for rule in route.rules] == [False, False, True]


def test_the_actions_a_route_names_are_read_before_any_plan_and_a_file_that_cannot_be_read_names_none(tmp_path):
    # #1110: the planner offers them from the first round of its offers; a bad file is said by `load_route` after the plan, as before
    from crafting_system.cli._route import route_actions

    path = tmp_path / "route.yaml"
    path.write_text("rules:\n  - do: '  Chaos Orb '\n  - do: restart\n  - when: {rarity: magic}\n    do: Regal Orb\n  - do: Chaos Orb\n  - do: [x]\n  - when: {}\n", encoding="utf-8")
    assert route_actions(path) == ("Chaos Orb", "Regal Orb")
    assert route_actions(tmp_path / "missing.yaml") == ()
    path.write_text("rules: [\n", encoding="utf-8")
    assert route_actions(path) == ()
    path.write_text("- do: Chaos Orb\n", encoding="utf-8")
    assert route_actions(path) == ()
