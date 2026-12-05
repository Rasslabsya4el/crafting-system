"""The page-words batch of 2026-12-05 (checkpoints 1204, 1204b, 1204c): each fault fixed as a rule of the page code, each rule pinned here on a
small hand-worked case. One test (or a few) per ticket; the tickets of the loss note (#2142, #2143) are in `test_page_thrown_share_2116.py`.

- #2106: a mod an essence of the route forces that the item may also hold with no essence is one mod: "T1, which the Deafening essence also
  makes", never "T1 or from the Deafening essence" (read as two mods).
- #1758: a row's "without fractured X" is said by what its items hold: "X (not fractured)" (all hold X), "no X" (none do), else "X (if
  there, not fractured)"; never "(or not there)", read as "has not X".
- #1955: a card whose items all hold a wanted mod, some fractured and some not, names it (not "any mod"), with a note that some hold it
  fractured.
- #1531 / #2125: an unwanted mod's family is named by a member the base can roll, with that member's rolls, not "#".
- #2069 / #1953: the "How sure" line and the run's notes carry no count of the planner's crafts, no stage's share of the time, and no
  "file" a player does not have; the run's time limit is said with no figure where the run's whole time is said.
- #1518: what a crafted lock does at a later step is said as what the uses do with it on and without it, one effect a step.
- #1717 / #1952: a claim is listed only where an item the action is taken on reads it; a catalyst's side rule only of a side catalyst.
- #1521: the methods offered that a finished batch searched to the end are named; a pick joined into its unveil is one of the plan's own.
- #1562 point 3: a step that takes a random mod off and loses no wanted mod says why it has no "On failure".
- #2124: a start bought as any base names the bases of another mod pool and the way the wider pool moves the chances (real data).
- #2136: the short recipe says why an Orb of Annulment under Cannot roll Attack Modifiers never takes the Attack Speed.
"""

from __future__ import annotations

import dataclasses
import re
from types import SimpleNamespace

import pytest
from abstraction_support import real_game_data

from crafting_system.abstraction import Status
from crafting_system.actions.catalyst import BY_SIDE, ApplyCatalyst
from crafting_system.cli._limit_words import player_words
from crafting_system.cli._marking import CRAFTED_REROLL_CLAIM, HYBRID_REROLL_CLAIM, ODDS_CLAIMS, unread_claims
from crafting_system.cli._recipe_text import _tag_lock_lines
from crafting_system.cli._route_card import SOME_FRACTURED, Slot, _shared_whatever_marks, either_note
from crafting_system.cli._route_player import _uncounted, budget_words, searched_kinds
from crafting_system.cli._route_proof import EXACT, STOPPED_SEARCH
from crafting_system.cli._route_purpose import _effect_words
from crafting_system.cli._route_view import _View
from crafting_system.items import CatalystType
from crafting_system.planner import Sign

ODDS = next(iter(ODDS_CLAIMS))


# --- #2106 ----------------------------------------------------------------------------------------------------------------------------


def test_a_mod_an_essence_also_makes_is_said_as_one_mod():
    assert either_note("T1", "from the Deafening essence") == "T1, which the Deafening essence also makes"
    assert either_note("T2", "from the Shrieking essence or from the Screaming essence") == "T2, which the Shrieking essence or the Screaming essence also makes"
    assert " or from" not in either_note("T1", "from the Deafening essence")


# --- #1758 ----------------------------------------------------------------------------------------------------------------------------


def _noun_view(text: str):
    view = SimpleNamespace(ab=SimpleNamespace(goal=SimpleNamespace(leaves=(object(), object()))))
    view.leaf_text = lambda i: (text, "+(130-144) to maximum Life · T1")[i]
    view._fractured_leaf = lambda said: _View._fractured_leaf(view, said)
    return view


def _without_fractured(view, text: str, states) -> str:
    column = SimpleNamespace(key=("fractured", f"{text.split(' · ')[0]} · fractured"), sign="without", noun=f"{text.split(' · ')[0]} · fractured")
    return _View._player_noun(view, column, states)


def test_a_row_without_a_fractured_mod_is_said_by_what_its_items_hold():
    text = "+(46-48)% to Cold Resistance · T1"
    view = _noun_view(text)
    holds = SimpleNamespace(status=(Status.PASSING, Status.ABSENT))
    lacks = SimpleNamespace(status=(Status.ABSENT, Status.ABSENT))
    assert _without_fractured(view, text, [holds, holds]) == "+(46-48)% to Cold Resistance (not fractured)"
    assert _without_fractured(view, text, [lacks]) == "no +(46-48)% to Cold Resistance"
    mixed = _without_fractured(view, text, [holds, lacks])
    assert mixed == "+(46-48)% to Cold Resistance (if there, not fractured)"
    assert "(or not there)" not in mixed


# --- #1955 ----------------------------------------------------------------------------------------------------------------------------


def test_a_wanted_mod_every_item_holds_some_fractured_is_named_on_the_card():
    """R13 step 10's Result 1: six items hold the Life T1 plain, three fractured; the card drew "any mod"."""
    plain = Slot("+(130-144) to maximum Life", "wanted", (), "T1")
    fractured = Slot("+(130-144) to maximum Life", "wanted", ("fractured",), "T1")
    junk = Slot("any mod", "any")
    rows, rest = _shared_whatever_marks([], [[plain], [plain, junk], [fractured]])
    assert rows == [Slot("+(130-144) to maximum Life", "wanted", (), f"T1, {SOME_FRACTURED}")]
    assert rest == [[], [junk], []]
    # every item fractured: the mark is kept (the shared rows already hold such a row; here as the merge says it)
    rows, _ = _shared_whatever_marks([], [[fractured], [fractured]])
    assert rows == [fractured]
    # an item that lacks it: nothing is named
    assert _shared_whatever_marks([], [[plain], [junk]]) == ([], [[plain], [junk]])


# --- #1531, #2125 ---------------------------------------------------------------------------------------------------------------------


def test_an_unwanted_family_is_named_by_a_member_the_base_rolls_with_its_rolls():
    """R11: "+# to Level of Socketed Trap Gems" named a family by a member a Lion Pelt cannot roll."""
    mods = {
        "Trap": SimpleNamespace(id="Trap", families=("GemLevel",), generation_type="prefix", domain="item", text="+2 to Level of Socketed Trap Gems"),
        "Minion1": SimpleNamespace(id="Minion1", families=("GemLevel",), generation_type="prefix", domain="item", text="+1 to Level of all Minion Skill Gems"),
        "Ev1": SimpleNamespace(id="Ev1", families=("Evasion",), generation_type="prefix", domain="item", text="+(10-20) to Evasion Rating"),
        "Ev2": SimpleNamespace(id="Ev2", families=("Evasion",), generation_type="prefix", domain="item", text="+(21-35) to Evasion Rating"),
        "Flat": SimpleNamespace(id="Flat", families=("FlatArmour",), generation_type="prefix", domain="item", text="+(5-9) to Armour"),
    }
    view = SimpleNamespace(
        data=SimpleNamespace(mods=mods, base_items={"Pelt": SimpleNamespace(domain="item")}),
        ab=SimpleNamespace(base_id="Pelt", _kinds=object()),
        reader=SimpleNamespace(tiers={"Minion1": 1, "Ev1": 2, "Ev2": 1}),
    )
    view._type_families = lambda side, kind: {"~1": ["GemLevel"], "~2": ["Evasion"], "~3": ["FlatArmour"]}[kind]
    from crafting_system.cli import _route_view

    original = _route_view.mod_text
    _route_view.mod_text = lambda mod: mod.text
    try:
        from crafting_system.items import Side

        assert _View._type_names(view, Side.PREFIX, {"~1"}) == ["+1 to Level of all Minion Skill Gems"]
        assert _View._type_names(view, Side.PREFIX, {"~2"}) == ["+(10-35) to Evasion Rating"]  # the two tiers' rolls, not "+#"
        assert _View._type_names(view, Side.PREFIX, {"~3"}) == []  # no member the base rolls: not named
    finally:
        _route_view.mod_text = original


# --- #2069, #1953 ---------------------------------------------------------------------------------------------------------------------


def test_the_proof_sentence_says_no_count_of_the_planners_crafts():
    said = _uncounted("the search checked all 5 crafts this planner can use on this item together to the end, but it would imprint")
    assert said == "the search checked every method offered on this item together to the end, but it would imprint"
    assert _uncounted("it comes from the 52 crafts of the group") == "it comes from the crafts of the group"
    assert not re.search(r"\d", _uncounted("only 14 of the 10,872 crafts it can use on this item"))


def test_the_runs_time_limit_has_no_figure_beside_the_runs_whole_time():
    limit = SimpleNamespace(names=("the search (stopped at the time limit of 2,984 s (2,990 s spent)): the plan shown is kept",))
    assert "(2,984 seconds)" in budget_words(limit)
    assert budget_words(limit, timed=True).startswith("The run stopped at its time limit, before every method was checked")


def test_a_walked_plans_note_carries_no_count_or_stage_share_of_the_search():
    note = (
        "the count of the best possible cost was stopped before it could order the steps, so its first plan took instead, item by item, the "
        "steps that bring the item closest to the target (1 steps built this way) until it reached the target; the search then looked for "
        "cheaper steps for 6 rounds until it was stopped (the time limit of 23.4776 seconds was reached). Not proved: that it is anywhere near "
        "the best possible cost. The search proved only that no plan made of the methods this search held (when the methods were searched in "
        "rounds, those of this plan's round) costs less than 1.00 c"
    )
    said = player_words(note)
    for planner in ("steps built this way", "rounds", "23.4776", "the best possible cost", "this search held"):
        assert planner not in said, planner
    assert "the search then looked for cheaper steps until its time ran out" in said
    assert "Not proved: that it is near the cheapest plan." in said


def test_a_walked_plans_limit_as_the_page_draws_it_says_none_of_the_searchs_words():
    """#1953 / #2069 through the page's own drawing of a planner limit (`said_line`): the note of a plan the search walked to and stopped."""
    from crafting_system.cli._route_view import limit_line, said_line
    from crafting_system.planner import _envelope_plan

    info = _envelope_plan.EnvelopeInfo(
        exact=False, stopped="the time limit of 23.4776 seconds was reached", lower=0.5, upper=131.02, rounds=6, touched=10, expanded=5,
        realized=7, candidates=9, keys_missing=0, incumbent=False, first_upper=200.0, bound_keys=246, bound_seconds=10.0, seconds=23.0,
        peak_mb=None, first_plan=0, reached=1,
    )  # fmt: skip
    (limit,) = _envelope_plan.reached_limits(info)
    said = said_line(limit, limit_line).text
    for planner in ("steps built this way", "rounds", "23.4776", "the best possible cost", "this search held"):
        assert planner not in said, (planner, said)
    assert "until its time ran out" in said and "near the cheapest plan" in said


# --- #1518 ----------------------------------------------------------------------------------------------------------------------------


def test_a_locks_effect_is_said_as_the_uses_with_it_and_without_it():
    view = SimpleNamespace(leaf_text=lambda i: ["(56-60)% chance to Avoid being Shocked · from the Deafening essence", "+(42-48)% to Lightning Resistance · T1 or T2"][i])
    view.leaf_group = lambda i: None
    assert _effect_words(view, 0, "lost", 0.0, 1.0) == (
        "with this craft on, (56-60)% chance to Avoid being Shocked · from the Deafening essence stays on the item on every use; without it, "
        "100% of uses would take it off"
    )
    view.leaf_group = lambda i: (1, (1, 2, 3)) if i == 1 else None
    view._group_text = lambda members: "the target's Fire Resistance / Cold Resistance / Lightning Resistance mods · T1 or T2"
    said = _effect_words(view, 1, "made", 0.0, 0.036)
    assert said.startswith("with this craft on, no use adds the target's Fire Resistance / Cold Resistance / Lightning Resistance mods")
    assert "Lightning Resistance · T1 or T2" not in said  # one member of the three is not named alone


# --- #1717, #1952 ---------------------------------------------------------------------------------------------------------------------


def test_a_claim_no_item_reads_is_not_listed():
    matron = SimpleNamespace(claims=lambda data: frozenset({ODDS}))
    divine = SimpleNamespace(claims=lambda data: frozenset({CRAFTED_REROLL_CLAIM, HYBRID_REROLL_CLAIM}))
    offers = {"matron": matron, "divine": divine}
    kernels = {"one room": {"locked": 1.0}, "two rooms": {"a": 0.5, "b": 0.5}}
    plan = SimpleNamespace(
        offer_of=lambda action: SimpleNamespace(offer=SimpleNamespace(action=offers[action])),
        abstraction=SimpleNamespace(kernel=lambda state, craft: kernels[state.name], goal=SimpleNamespace(leaves=()), base_id="Belt"),
    )
    data = SimpleNamespace(mods={}, base_items={})
    plain = SimpleNamespace(name="one room", slots=(), fractured=(), status=())
    assert unread_claims(plan, [(plain, "matron"), (plain, "divine")], data) == {ODDS, CRAFTED_REROLL_CLAIM, HYBRID_REROLL_CLAIM}
    crafted = SimpleNamespace(name="two rooms", slots=(SimpleNamespace(crafted=True, kind="x"),), fractured=(), status=())
    assert unread_claims(plan, [(crafted, "matron"), (crafted, "divine")], data) == {HYBRID_REROLL_CLAIM}
    # a wanted hybrid held at the tier asked or below it: the Divine Orb rerolls it, so the hybrid rule is read (checker)
    data.mods["Hyb"] = SimpleNamespace(stats=(1, 2))
    plan.abstraction.goal = SimpleNamespace(leaves=(SimpleNamespace(mod_ids=("Hyb",)),))
    for status in (Status.PASSING, Status.BELOW):
        held = SimpleNamespace(name="one room", slots=(), fractured=(), status=(status,))
        assert HYBRID_REROLL_CLAIM not in unread_claims(plan, [(held, "divine")], data)
    absent = SimpleNamespace(name="one room", slots=(), fractured=(), status=(Status.ABSENT,))
    assert HYBRID_REROLL_CLAIM in unread_claims(plan, [(absent, "divine")], data)


def test_a_catalysts_side_rule_is_cited_only_by_a_side_catalyst():
    assert BY_SIDE.id not in ApplyCatalyst(CatalystType.INTRINSIC).claims()
    assert BY_SIDE.id in ApplyCatalyst(CatalystType.SINISTRAL).claims()


# --- #1521 ----------------------------------------------------------------------------------------------------------------------------


def test_the_methods_a_finished_batch_searched_are_named():
    """R24: the Veiled Exalted Orb, offered and searched to the end, was named in neither list; the plan's own crafts and its picks are not
    listed as other ways."""
    from crafting_system.cli._route_proof import FINISHED, STOPPED

    record = lambda status, kinds: SimpleNamespace(status=status, kinds=kinds)  # noqa: E731
    offer = lambda label, kind: SimpleNamespace(label=label, offer=SimpleNamespace(kind=kind))  # noqa: E731
    offers = (offer("Veiled Exalted Orb", "veiled-exalted-orb"), offer("Chaos Orb", "chaos-orb"), offer("Pick 1", "pick"), offer("Exalted Orb", "exalted-orb"))
    view = SimpleNamespace(
        plan=SimpleNamespace(offers=offers),
        flow=SimpleNamespace(steps=(SimpleNamespace(action=SimpleNamespace(label="Exalted Orb")),)),
        plan_kinds=lambda: {"exalted-orb", "pick"},
    )
    view.proof = SimpleNamespace(how=STOPPED_SEARCH, rounds=(record(FINISHED[0], ("Veiled Exalted Orb", "Exalted Orb")), record(STOPPED, ("Chaos Orb",))))
    assert searched_kinds(view) == {"Veiled Exalted Orb"}  # by method; the plan's own Exalted Orb is not another way
    view.proof = SimpleNamespace(how=STOPPED_SEARCH, rounds=())
    assert searched_kinds(view) == set()  # a single search that stopped proves none searched to the end
    view.proof = SimpleNamespace(how=EXACT, rounds=())
    assert searched_kinds(view) == {"Veiled Exalted Orb", "Chaos Orb", "Pick from the unveil offer"}
    view.proof = None
    assert searched_kinds(view) == set()


# --- #1562 point 3 --------------------------------------------------------------------------------------------------------------------


def test_a_step_that_takes_a_mod_off_and_loses_none_says_why():
    view = SimpleNamespace(_kind=lambda action: action, losing_share=lambda step: 0.0)
    step = SimpleNamespace(action="beast-side-swap", states=("an item",))
    assert _View.nothing_taken_note(view, step) == "No item that comes here holds a wanted mod this step can take off, so no use loses one."
    view.losing_share = lambda step: 0.01
    assert _View.nothing_taken_note(view, step) is None
    view.losing_share = lambda step: 0.0
    assert _View.nothing_taken_note(view, SimpleNamespace(action="exalted-orb", states=("an item",))) is None
    assert _View.nothing_taken_note(view, SimpleNamespace(action="beast-side-swap", states=())) is None  # no item read: nothing said


# --- #2136 ----------------------------------------------------------------------------------------------------------------------------


def test_the_recipe_says_why_an_annulment_under_the_attack_lock_keeps_the_attack_speed():
    names = {"crafted:ItemGenerationCannotRollAttackAffixes": "Cannot roll Attack Modifiers · crafted"}
    recipe = SimpleNamespace(flag_name=lambda flag: names.get(flag, flag), wanted=(SimpleNamespace(name="(17-19)% increased Attack Speed · T1"),))
    lock = Sign("flag", value="crafted:ItemGenerationCannotRollAttackAffixes")
    step = SimpleNamespace(action="Orb of Annulment", entering=(lock,))
    assert _tag_lock_lines(recipe, step) == [
        "Cannot roll Attack Modifiers is on the item here: while it is on, the Orb of Annulment removes none of the item's attack mods "
        "(its Attack Speed stays), only its other mods."
    ]
    assert _tag_lock_lines(recipe, SimpleNamespace(action="Exalted Orb", entering=(lock,))) == []
    plain = SimpleNamespace(flag_name=recipe.flag_name, wanted=(SimpleNamespace(name="+(130-144) to maximum Life · T1"),))
    assert "Attack Speed" not in _tag_lock_lines(plain, step)[0]  # no Attack Speed asked: none named
    assert _tag_lock_lines(recipe, SimpleNamespace(action="Orb of Annulment", entering=())) == []


# --- #2124 (real data) ----------------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def test_a_start_bought_as_any_ring_names_the_rings_of_another_pool_and_which_way_the_pool_moves(data):
    from pathlib import Path

    from crafting_system.cli._route_wider import wider_changes
    from crafting_system.targets import buy_spec_of, load_target

    target = load_target(Path(__file__).resolve().parents[1] / "examples" / "targets" / "r05-strength-ring.yaml", data)
    spec = dataclasses.replace(buy_spec_of(data, target), base_type=None, item_level_max=None)
    wanted = frozenset(mod for leaf in target.requirements for mod in (getattr(leaf, "mod_ids", None) or ()))
    words = wider_changes(data, target.start_item, spec, wanted=wanted)
    assert "these have another mod pool, so buy none of them: " in words and "Unset Ring" in words, words
    assert " of the 4" not in words and "other bases have another mod pool" not in words  # named, not counted
    # the 19 mods item level 76 adds hold none of the wanted ones: a wanted mod rolls less often there, by the added share of the weight
    assert re.search(r"a wanted prefix rolls less often \(the added prefixes hold ≈\d+% of the prefixes' weight\)", words), words
