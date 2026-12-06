"""R12 through the whole chain on the fixture amulet pool: targets -> prices -> abstraction -> solver -> risk.

The expected numbers are written from the definition: one click of the Harvest reforge leaves the
wanted mod with the exact chance `chance_all` gives, the policy repeats the click until it does, so
the clicks are geometric. Mean cost = start price + click cost / q, and the p90 is the cost of the
least number of clicks that is done with chance 0.9 (the costs share one unit, so the budget DP is exact).
"""

import dataclasses

import pytest
from cli_support import LIFEFORCE, R12, START, geometric_p90_clicks, given, given_file, price_file, read_json
from cli_support import run as run_command
from targets_support import DATA

from crafting_system.actions import ChaosOrb, HarvestReforge, OpenListing, RemoveCraftedMods, unopened_listing
from crafting_system.items import Rarity
from crafting_system.cli import Offer, PlanError, build_report, default_offers, make_plan, policy_document, render_text
from crafting_system.planner._limits import unpriced_limits
from crafting_system.prices import write_price_file
from crafting_system.rules import get_rule
from crafting_system.targets import ImplicitRequirement, PlainQualityRequirement, load_target

GEM = "GlobalLightningGemLevel1"
LIFEFORCE_PRICE = 0.01
CLICK = 50 * LIFEFORCE_PRICE


def run(tmp_path, *arguments, prices="default", **fields):
    """The command on the fixture data with a price file that has the lifeforce and the start amulet."""
    return run_command(tmp_path, *arguments, prices=price_file() if prices == "default" else prices, **fields)


@pytest.fixture(scope="module")
def target():
    return load_target(R12, DATA)


@pytest.fixture(scope="module")
def q(target):
    """The exact chance that one Harvest reforge click leaves the gem-level mod on the start item."""
    return float(HarvestReforge("lightning").outcomes(DATA, target.start_item).chance_all([GEM]))


def test_the_click_cost_is_fifty_primal_lifeforce_from_the_registry():
    rule = get_rule("harvest_reforge.lifeforce_cost")

    assert dict(rule.value["lightning"]) == {LIFEFORCE: 50}
    harvest = next(offer for offer in default_offers() if offer.label == "Harvest Reforge Lightning")
    assert dict(harvest.resources) == {LIFEFORCE: 50}


def test_the_default_offers_are_the_chaos_orb_and_the_reforge():
    assert [offer.label for offer in default_offers()] == ["Chaos Orb", "Harvest Reforge Lightning"]


def test_the_cli_returns_the_policy_with_odds_mean_cost_and_p90(tmp_path, q):
    code, out = run(tmp_path, target=given_file(tmp_path))  # the start given (OR-6): the reforge loop alone, no draw of a bought listing (#656)

    assert code == 0
    document = read_json(out)
    (state,) = document["states"]
    assert state["id"] == "S1" and state["action"] == "Harvest Reforge Lightning"
    assert state["cost_per_use"] == pytest.approx(CLICK)
    assert state["goal_chance_per_use"] == pytest.approx(q, rel=1e-12)
    assert state["reach_probability"] == pytest.approx(1.0)
    odds = {step["to"]: step["probability"] for step in state["transitions"]}
    assert odds == {"goal": pytest.approx(q, rel=1e-12), "S1": pytest.approx(1 - q, rel=1e-12)}

    totals = document["totals"]
    assert totals["success_probability"]["value"] == 1.0
    assert totals["mean_cost"]["value"] == pytest.approx(CLICK / q, rel=1e-9)  # a given start costs nothing (OR-6)
    assert totals["mean_cost_without_start"] == pytest.approx(CLICK / q, rel=1e-9)
    assert totals["p90"]["value"] == pytest.approx(CLICK * geometric_p90_clicks(q), rel=1e-9)
    assert totals["p90"]["low"] <= totals["p90"]["value"] <= totals["p90"]["high"]
    assert totals["mean_cost_divine"] == pytest.approx(totals["mean_cost"]["value"] / 300.0)

    code, out = run(tmp_path)  # bought: the start's price is named and added to the plan's cost
    bought = read_json(out)
    assert code == 0 and bought["start"] == {
        "state": "S1", "price_name": START, "price_chaos": 4.0, "price_source": "trade-api", "given": False
    }  # fmt: skip
    assert bought["totals"]["mean_cost"]["value"] == pytest.approx(4.0 + bought["totals"]["mean_cost_without_start"], rel=1e-9)


def test_the_text_tree_shows_the_main_line_the_miss_the_odds_the_mean_and_p90(tmp_path, q, capsys):
    run(tmp_path, target=given_file(tmp_path))  # the start given (OR-6): its one step is the reforge loop, no draw of a bought listing (#656)

    text = capsys.readouterr().out
    assert "Step 2: Harvest Reforge Lightning" in text and "S1" not in text  # one block for the one action, named as the page's row 2
    assert "the item: rare; fractured +#% to Lightning Resistance; lacks +1 to Level of all Lightning Skill Gems" in text
    assert "cost per use: 50 Primal Crystallised Lifeforce = 0.50 Chaos" in text
    assert f"{q * 100:.2f}%  the target" in text
    assert f"{(1 - q) * 100:.2f}%  not yet, this step again" in text
    assert "the mean cost" in text and "the cost 9 runs in 10 stay under" in text and "Divine" in text
    assert "risk figures" in text and "JSON policy written to" in text
    assert text.isascii()


def test_the_cheaper_action_wins_when_the_lifeforce_is_dear(tmp_path):
    # A click of the reforge costs 10 Chaos here, far more than a Chaos Orb draw is worth.
    code, out = run(tmp_path, prices=price_file(lifeforce=0.2), target=given_file(tmp_path))  # the start given (OR-6): no draw first (#656)

    assert code == 0
    assert read_json(out)["states"][0]["action"] == "Chaos Orb"


def test_a_start_price_given_on_the_command_line_wins(tmp_path, target, q):
    code, out = run(tmp_path, "--start-price", "10")

    document = read_json(out)
    assert code == 0 and document["start"]["price_chaos"] == 10.0
    assert document["start"]["price_source"] == "given on the command line"
    # R12's bought start is a listing whose other mods are drawn first (#656, OR-43): the draw costs d, holds the gem already with chance p, and
    # every other drawn item reforges as the clean item did (a reforge rerolls every mod but the fractured one): 10 + d + (1 - p) CLICK / q
    listing = unopened_listing(DATA, target.start_item)
    p = float(OpenListing(Rarity.RARE, keeps_fractured=True).outcomes(DATA, listing).chance_all([GEM]))
    d = next(entry.cost for entry in make_plan(DATA, target, price_file(), solve_it=False).offers if entry.offer.action.opens_listing)
    assert 0.0 < p < 1.0 and document["totals"]["mean_cost"]["value"] == pytest.approx(10.0 + d + (1 - p) * CLICK / q, rel=1e-9)


def test_a_hand_override_of_the_start_price_wins_over_the_trade_price(tmp_path):
    write_price_file(tmp_path / "prices.json", price_file())
    (tmp_path / "price_overrides.toml").write_text(f'[prices]\n"{START}" = 6.5\n', encoding="utf-8")
    target_file = tmp_path / "r12.yaml"
    target_file.write_text(R12.read_text(encoding="utf-8") + "price_file: prices.json\n", encoding="utf-8")

    code, out = run(tmp_path, target=target_file, prices=None)  # prices=None: read the file the target names

    assert code == 0
    start = read_json(out)["start"]
    assert start["price_chaos"] == 6.5 and start["price_source"] == "override"


def test_a_start_item_without_a_price_stops_with_a_message(tmp_path, capsys):
    code, _ = run(tmp_path, prices=price_file(start=None))

    assert code == 1
    assert f"no price for the start item {START!r}" in capsys.readouterr().err


def test_an_action_without_a_price_is_dropped_and_listed(tmp_path, capsys):
    code, out = run(tmp_path, prices=price_file(lifeforce=None), target=given_file(tmp_path))  # the start given (OR-6): no draw first (#656)

    assert code == 0
    document = read_json(out)
    unpriced = [limit for limit in document["limits"] if limit["kind"] == "unpriced"]  # U1
    dropped = {label: limit["names"] for limit in unpriced for label in limit["labels"]}
    assert dropped["Harvest Reforge Lightning"] == [LIFEFORCE]  # the other reforges lack their own lifeforce
    assert document["states"][0]["action"] == "Chaos Orb"
    assert f"(no price for {LIFEFORCE}). The plan is the cheapest among the actions that have a price" in capsys.readouterr().out


def test_the_unpriced_actions_of_a_plan_are_one_limit_with_their_names_in_the_text(target):
    plan = make_plan(DATA, target, price_file())
    limits = unpriced_limits((label, (LIFEFORCE,)) for label in ("Alpha", "Beta", "Gamma"))

    text = render_text(build_report(dataclasses.replace(plan, limits=limits), DATA))

    assert f"Not offered: Alpha, Beta, Gamma (no price for {LIFEFORCE}). The plan is the cheapest among the actions that have a price" in text


def test_many_unpriced_actions_are_one_limit_to_a_missing_price_and_the_text_names_every_one(target):
    plan = make_plan(DATA, target, price_file())
    tangled = [(f"Tangled set {n}", ("Tangled Fossil",)) for n in range(1, 308)]
    hollow = [(f"Hollow set {n}", ("Hollow Fossil",)) for n in range(1, 4)]
    # interleaved, so the limits must come out grouped by the missing price, not by the order of the list
    dropped = (tangled[0], hollow[0], tangled[1], hollow[1], tangled[2], hollow[2]) + tuple(tangled[3:])

    report = build_report(dataclasses.replace(plan, limits=unpriced_limits(dropped)), DATA)
    lines = [line for line in render_text(report).splitlines() if line.startswith("  Not offered")]

    every = ", ".join(f"Tangled set {n}" for n in range(1, 308))  # OR-16: nothing left out is hidden, however many
    assert lines == [
        f"  Not offered, 307 in all: {every} (no price for Tangled Fossil). "
        "The plan is the cheapest among the actions that have a price. A price for these could make it cheaper.",
        "  Not offered: Hollow set 1, Hollow set 2, Hollow set 3 (no price for Hollow Fossil). "
        "The plan is the cheapest among the actions that have a price. A price for these could make it cheaper.",
    ]
    listed = [limit for limit in policy_document(report)["limits"] if limit["kind"] == "unpriced"]
    assert sorted(limit["count"] for limit in listed) == [3, 307]  # the JSON holds every label


def test_the_offers_priced_by_their_own_item_are_one_limit_for_each_kind_and_the_others_stay_by_what_they_lack(target):
    plan = make_plan(DATA, target, price_file())
    essences = [(f"{name} Essence of {noun}", (f"{name} Essence of {noun}",), "essence") for name, noun in (("Screaming", "Greed"), ("Shrieking", "Spite"), ("Wailing", "Hatred"), ("Deafening", "Zeal"))]
    dropped = (
        essences[0],
        ("Harvest Reforge Fire", (LIFEFORCE,), "harvest-reforge"),
        essences[1],
        ("Perfect Catalyst", ("Perfect Catalyst",), "catalyst"),
        ("Harvest Reforge Cold", (LIFEFORCE,), "harvest-reforge"),
        *essences[2:],
        ("Bare Essence", ("Bare Essence",)),  # no kind given: it is told by the price it lacks, as before
    )

    limits = unpriced_limits(dropped)
    lines = [line for line in render_text(build_report(dataclasses.replace(plan, limits=limits), DATA)).splitlines() if "have no price" in line or "has no price" in line or "no price for" in line]

    claim = "The plan is the cheapest among the actions that have a price. A price for these could make it cheaper."
    assert lines == [
        "  These essences have no price, 4 in all: Screaming Essence of Greed, Shrieking Essence of Spite, Wailing Essence of Hatred, Deafening Essence of Zeal. " + claim,
        "  This action has no price: Perfect Catalyst. " + claim,
        f"  Not offered: Harvest Reforge Fire, Harvest Reforge Cold (no price for {LIFEFORCE}). " + claim,
        "  Not offered: Bare Essence (no price for Bare Essence). " + claim,
    ]
    listed = [limit for limit in policy_document(build_report(dataclasses.replace(plan, limits=limits), DATA))["limits"] if limit["what"] == "These essences have no price"]
    assert [limit["labels"] for limit in listed] == [[label for label, _, _ in essences]]  # the JSON names every one


def test_a_plan_with_no_priced_action_is_refused(target):
    offers = [Offer("Chaos Orb", ChaosOrb(), {"Unobtainium": 1})]

    with pytest.raises(PlanError, match="no action has a price; missing: Unobtainium"):
        make_plan(DATA, target, price_file(), offers=offers)


def test_the_offer_filter_keeps_the_usable_offers_in_their_order(target):
    """Remove Crafted Mods is dropped (the start item has no crafted mod); the two Chaos offers are kept, in their order."""
    offers = [
        Offer("Remove Crafted Mods", RemoveCraftedMods(), {"Chaos Orb": 1}),
        Offer("Chaos Orb", ChaosOrb(), {"Chaos Orb": 1}),
        Offer("Chaos Orb 2", ChaosOrb(), {"Chaos Orb": 2}),
    ]

    plan = make_plan(DATA, given(target), price_file(), offers=offers, solve_it=False)

    assert [priced.label for priced in plan.offers] == ["Chaos Orb", "Chaos Orb 2"]


def test_a_start_item_that_already_meets_the_target_costs_only_its_price(tmp_path):
    text = R12.read_text(encoding="utf-8").replace(
        '- stat: "+1 to Level of all Lightning Skill Gems"', "- family: LightningResistance\n    min_tier: any"
    )
    target_file = tmp_path / "done.yaml"
    target_file.write_text(text, encoding="utf-8")

    code, out = run(tmp_path, target=target_file)

    document = read_json(out)
    assert code == 0 and document["states"] == []
    assert document["totals"]["mean_cost"]["value"] == 4.0


def test_a_start_item_that_already_meets_the_target_is_planned_the_same_by_the_packed_solver(tmp_path):
    text = R12.read_text(encoding="utf-8").replace(
        '- stat: "+1 to Level of all Lightning Skill Gems"', "- family: LightningResistance\n    min_tier: any"
    )
    target_file = tmp_path / "done.yaml"
    target_file.write_text(text, encoding="utf-8")

    plan = make_plan(DATA, load_target(target_file, DATA), price_file(), solver="packed")

    assert plan.mean_remaining == 0.0 and len(plan.policy) == 0 and plan.risk is not None


def test_a_target_with_the_plain_quality_of_a_weapon_or_armour_is_refused_because_the_planner_would_ignore_it(target):
    # the catalyst quality is planned since #159 (`tests/test_planner_catalysts.py`); the quality currency is not a planner kind yet
    asked = dataclasses.replace(target, quality=PlainQualityRequirement(20))

    with pytest.raises(PlanError, match=r"plain quality of a weapon or armour.*cannot plan yet"):
        make_plan(DATA, asked, price_file())


def test_a_target_with_a_corrupted_implicit_requirement_is_refused_for_the_same_reason(target):
    """The Eldritch implicits are planned since #835 and a base implicit's roll since #1231; a corrupted implicit is still refused."""
    wanted = ImplicitRequirement(None, "#% chance to Avoid being Shocked", frozenset({"AvoidShockEldritchImplicit1"}), corrupted=True)
    asked = dataclasses.replace(target, implicits=(wanted,))

    with pytest.raises(PlanError, match="a corrupted implicit, which the planner cannot plan yet"):
        make_plan(DATA, asked, price_file())


def test_the_command_reports_the_refusal_and_exits_with_an_error(tmp_path, capsys):
    code, _ = run(tmp_path, "--strands")  # Memory Strands on: refused before anything is planned

    assert code == 1
    assert "cannot plan yet" in capsys.readouterr().err
