"""The run's two time limits said as a player reads them on the route page (#1787, OR-46's reader is a player).

The planner records which time limit the plan came from (`planner._entry._staged`, #1712) in its own words: "the plan was not proved within
the first time limit of 10 minutes, and the search had not finished every group of methods, so it started over ...". Readers of R13's page
(and of nine other reference pages on one code, 2026-11-29) called it planner's words. `stage_words` says how long it searched, the plan it
held at its first limit and what searching on gave, with the record's own figures; the text report and the JSON keep the record.
"""

from crafting_system.cli._limit_words import page_limits, stage_words
from crafting_system.planner import FIRST_STAGE, SECOND_STAGE
from crafting_system.planner._limits import TIME_STAGES, Limit

LIMITS = (
    "the plan was not proved within the first time limit of 10 minutes, and the search had not finished every group of methods, so it started "
    "over with the time left to the second limit of 240 minutes"
)
GUARANTEE = "Each run's own proof is said with the plan; the plan shown is the cheaper of the two runs, and nothing was left out between them."


def record(what: str, tail: str) -> Limit:
    return Limit(TIME_STAGES, what, f"{LIMITS}{tail}", GUARANTEE)


def test_a_plan_of_the_second_limit_says_the_search_time_and_both_costs():
    said = stage_words(record(SECOND_STAGE, "; it made this plan at 1,419.72 Chaos, against 1,468.19 Chaos at the first limit; 236 minutes in all"))

    assert said.what == "It searched for 236 minutes in all"  # under the group "How long it searched"
    assert said.why == "after its first 10 minutes it held a plan of 1,468.19 Chaos, searched on, and found this one at 1,419.72 Chaos"
    assert "time limit" not in said.why and "group of methods" not in said.why and "proved" not in said.why


def test_a_plan_kept_from_the_first_limit_says_searching_on_found_none_cheaper():
    said = stage_words(record(FIRST_STAGE, "; its best plan cost 120.00 Chaos, no less than the 108.63 Chaos of this plan, so this plan is kept; 213 minutes in all"))

    assert (said.what, said.why) == ("It searched for 213 minutes in all", "it found this plan in its first 10 minutes, and searching on found none cheaper (120.00 Chaos at best)")


def test_the_other_shapes_of_the_record_and_other_limits():
    none_first = stage_words(record(SECOND_STAGE, ", since the first run stopped with no plan; 206 minutes in all"))
    assert none_first.why == "it had no plan after its first 10 minutes, and found this one after"
    kept = stage_words(record(FIRST_STAGE, "; that run ended with no plan it could answer with, so the plan of the first limit is kept"))
    assert (kept.what, kept.why) == ("It found this plan in its first 10 minutes", "it searched on after them, and that search gave no plan, so this one is kept")
    other = Limit("budget", "Stopped by a time or memory limit", "the run has a limit", "Each stage kept what it says.")
    assert stage_words(other) is other
    assert page_limits((record(SECOND_STAGE, ", since the first run stopped with no plan; 206 minutes in all"),), None)[0].what == "It searched for 206 minutes in all"


def test_the_fracturing_orb_step_says_the_rule_the_planner_keeps():
    # R13's second reader (read13) stopped at step 9, taking the orb for one that needs 5 mods: the step says the count the planner applies
    from crafting_system.actions.fracture import MIN_MODS
    from crafting_system.cli._route_view import _DOES

    words = _DOES["Fracturing Orb"]
    assert MIN_MODS == 4 and f"at least {MIN_MODS} mods" in words and "influenced" in words and "fractured mod" in words


def test_the_tagged_reforge_line_is_said_of_the_tags_only():
    # checker of read13: "Harvest Reforge More Likely" fullmatched a loose pattern and read "always gives one More Likely mod"
    from crafting_system.actions.harvest_likelihood import HarvestReforgeLikelihood
    from crafting_system.cli._route_view import _TAGGED_REFORGES

    assert {"lightning", "fire", "life"} <= _TAGGED_REFORGES and "influence" not in _TAGGED_REFORGES
    assert not any("likely" in tag for tag in _TAGGED_REFORGES)
    assert HarvestReforgeLikelihood.__name__  # its labels are "Harvest Reforge ... Likely": no key of the tags


def test_an_essence_only_mod_past_the_item_level_is_not_said_to_roll_at_some_level():
    # checker of read13: R05's Strength (StrengthEssence7_, level 82, never rolls at random) read "rolls only from item level 82 otherwise"
    from pathlib import Path

    golden = (Path(__file__).parent / "golden" / "real_r05.html").read_text(encoding="utf-8")
    assert "only an essence gives this mod, at any item level: its level 82 does not apply, and the item is 75" in golden
    assert "rolls only from item level 82 otherwise" not in golden
