"""#1983: the plan page of a run limited to a group of methods. A kind the run's methods name one action of by its label is offered in part,
never listed as "not offered"; a count of goods that could not be solved is never printed "about inf"; a cost line names goods paid as
another resource as the goods; a restart that buys the start item again says why when the run leaves out the Orb of Scouring.

Through the planner's entry on R12's fixture. Rules: OR-13, OR-42, OR-46, OR-59.
"""

import math
from types import SimpleNamespace

from cli_support import R12, price_file
from limits_support import only
from targets_support import DATA

from crafting_system.budget import Budget
from crafting_system.cli._marking import price_inputs
from crafting_system.cli._price_marks import UNCOUNTED, PriceUse, use_line
from crafting_system.planner import PlanSettings, kind_title, plan_target
from crafting_system.targets import load_target

STATES = Budget.in_states(100_000)


def test_a_kind_one_action_of_which_the_methods_name_by_label_is_offered_in_part_not_listed_as_not_offered():
    plan = plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, budget=STATES, methods=("chaos-orb", "Exalted Orb")))
    exalted = kind_title("exalted-orb")
    not_named = only(plan.limits, "kinds-not-named")
    in_part = only(plan.limits, "kinds-named-in-part")
    assert exalted not in not_named.labels and kind_title("chaos-orb") not in not_named.labels
    assert in_part.labels == (exalted,) and in_part.what == "Offered only as named"
    assert kind_title("scouring-orb") in not_named.labels  # what the restart's words read
    # the player's page: the kind offered in part is not under "Not tried" (checker: same kind fell into it)
    from crafting_system.cli._route_player import _NOT_TRIED

    assert "kinds-named-in-part" not in _NOT_TRIED


def test_a_run_that_names_the_scouring_orb_by_its_label_says_no_restart_left_it_out():
    from crafting_system.cli._route_view import PLANNER_LABEL, _View

    plan = plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, budget=STATES, methods=("chaos-orb", "Orb of Scouring")))
    assert kind_title("scouring-orb") in only(plan.limits, "kinds-named-in-part").labels
    fake = SimpleNamespace(inp=SimpleNamespace(label=PLANNER_LABEL), plan=plan)
    assert _View.no_wipe_words(fake) == ""


def test_a_deep_market_keeps_no_thin_mark_when_the_report_s_counts_could_not_be_solved(monkeypatch):
    from crafting_system.cli import _price_marks

    plan = plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, budget=STATES, methods=("chaos-orb",)))
    before = {use.name: use.marks for use in _price_marks.price_uses(plan, plan.view_policy)}
    monkeypatch.setattr(_price_marks, "expected_uses", lambda chain, labels: {label: math.inf for label in labels})
    after = {use.name: use.marks for use in _price_marks.price_uses(plan, plan.view_policy, all_uses=True)}
    assert after == before  # the count asked for the report alone changes no mark


def test_a_run_of_whole_kinds_says_nothing_of_a_kind_offered_in_part():
    plan = plan_target(DATA, load_target(R12, DATA), price_file(), PlanSettings(recipe_starts=False, budget=STATES, methods=("chaos-orb",)))
    assert only(plan.limits, "kinds-not-named").what == "Not offered"


def test_a_count_that_could_not_be_solved_is_never_printed_about_inf():
    use = PriceUse("Regal Orb", 0.192, "poe.ninja daily rows, Allflame, 2026-07-31", 33_076, math.inf, (), supply="33,076 units traded that day")
    line = use_line(use)
    assert "inf" not in line and UNCOUNTED in line
    assert "about 12" in use_line(PriceUse("Regal Orb", 0.192, "poe.ninja", 33_076, 12.0, (), supply="33,076 units traded that day"))
    mark = SimpleNamespace(reason="price on 33,076 units")
    (said,) = price_inputs((PriceUse("Regal Orb", 0.192, "poe.ninja", 33_076, math.inf, (mark,)),))
    assert "inf" not in said.statement and "could not be computed" in said.statement


def test_the_cost_line_names_goods_paid_as_chaos_orbs_as_the_goods():
    from crafting_system.cli._report import ReportStep, _step_lines

    step = ReportStep(8, "Imprint with the Fenumal Plagued Arachnid", 1, "rare", cost_parts=(("Fenumal Plagued Arachnid", 1, 95.0, ""), ("Chaos Orb", 3, 3.0, "")),
                      cost=98.0, stand_ins=(("Chaos Orb", "rare beast of any kind", 3),))  # fmt: skip
    (line,) = [text for text in _step_lines(step) if "cost per use" in text]
    assert line == "  cost per use: 1 Fenumal Plagued Arachnid + 3 rare beast of any kind (a set price of 1.00 Chaos each) = 98.00 Chaos"


def test_a_restart_says_the_run_left_out_the_scouring_orb_only_where_it_did():
    from crafting_system.cli._route_view import PLANNER_LABEL, _View

    scouring = kind_title("scouring-orb")
    def fake(labels):
        limit = SimpleNamespace(kind="kinds-not-named", labels=labels)
        return SimpleNamespace(inp=SimpleNamespace(label=PLANNER_LABEL), plan=SimpleNamespace(limits=(limit,)))
    assert "made without the Orb of Scouring" in _View.no_wipe_words(fake((scouring,)))
    assert _View.no_wipe_words(fake(("Chaos Orb",))) == ""
