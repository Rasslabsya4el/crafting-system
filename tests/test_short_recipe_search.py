"""The search that finds a short recipe (#1816 PR 2, #1967) on small invented plans, each mean worked by hand in its test.

A world here is `Toy` of `test_short_recipe.py` with the plan beside it: `plan` gives, per item, the plan's own action and its value (the
plan's expected cost of the mods from that item). Every test goes through the planner's entry (`recipe_beside` with no draft, or
`find_recipe` for what the search did).
"""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

import pytest
from test_short_recipe import Toy, look
from test_short_recipe_saved import PLANS

from crafting_system.planner import RECIPE_AGAIN, RECIPE_START_OVER, NoShortRecipe, RecordedWorld, ShortRecipe, Sign, recipe_beside
from crafting_system.planner._recipe_search import find_recipe


class Planned(Toy):
    def __init__(self, items, acts, start, plan, **kw):
        super().__init__(items, acts, start, **kw)
        self.plan = plan

    def plan_action(self, state):
        return self.plan.get(state, (None, None))[0]

    def plan_value(self, state):
        return self.plan.get(state, (None, None))[1]


def four_fixes(**kw):
    """Start N. 'Roll' (1 c) from N or X: A, B, C, D, X a fifth each. Each of A..D has its own fix, 'Fix A'..'Fix D' (1 c, to the target W);
    a fix is refused on the other three, and on X it changes nothing (1 c, X stays X).
    The plan: Roll, then the item's own fix: V(N) = 1 + 4/5 * 1 + 1/5 V(N) = 2.25; with the start (5 c), 7.25 c."""
    items = {"N": (look([0, 0, 0, 0], rarity="normal"), False), "W": (look([2, 2, 2, 2]), True), "X": (look([0, 0, 0, 0], op=0), False)}
    acts = {}
    for i, k in enumerate("ABCD"):
        status = [0, 0, 0, 0]
        status[i] = 1
        items[k] = (look(status), False)
        acts[(k, f"Fix {k}")] = (1.0, [("W", 1)])
        acts[("X", f"Fix {k}")] = (1.0, [("X", 1)])
    roll = (1.0, [(k, 1) for k in "ABCDX"])
    acts[("N", "Roll")] = roll
    acts[("X", "Roll")] = roll
    plan = {"N": ("Roll", 2.25), "X": ("Roll", 2.25), "W": (None, 0.0)} | {k: (f"Fix {k}", 1.0) for k in "ABCD"}
    return Planned(items, acts, "N", plan, plan_mean=7.25, **kw)


def test_five_checks_a_step_give_the_plan():
    # four catches (each item to its own fix), otherwise again: the plan itself, 7.25 c
    r = recipe_beside(four_fixes(), catches=5)
    assert isinstance(r, ShortRecipe) and math.isclose(r.mean, 7.25)
    roll = r.steps[0]
    assert roll.action == "Roll" and len(roll.catches) == 4 and roll.otherwise.to == RECIPE_AGAIN


def test_three_checks_a_step_cost_more_and_the_search_finds_the_best_cut():
    # three catches: two of A..D must share a line. Otherwise again (D and X rolled again): V = 1 + 3/5 + 2/5 V = 2.667, 7.667 c.
    # Otherwise to 'Fix D' (X pays a useless fix and comes back): V = 1 + 3/5 + 1/5 + 1/5 (1 + V) = 2.5, 7.5 c: the cheapest.
    r = recipe_beside(four_fixes(), catches=3)
    assert isinstance(r, ShortRecipe) and math.isclose(r.mean, 7.5)
    roll = r.steps[0]
    assert len(roll.catches) == 3 and roll.otherwise.to != RECIPE_AGAIN
    assert math.isclose(r.over_plan, 7.5 / 7.25 - 1)


def test_catches_never_overlap_and_each_is_one_sign():
    for k in (3, 5):
        r = recipe_beside(four_fixes(), catches=k)
        for st in r.steps:
            assert len(st.catches) <= k
            assert all(len(c.signs) == 1 for c in st.catches)
            total = st.done_chance + sum(c.chance for c in st.catches) + (st.otherwise.chance if st.otherwise else 0.0)
            assert math.isclose(total, 1.0)


def twin_world():
    """Start N. 'Roll' (1 c): the target W a tenth, L a tenth, Y eight tenths. L and Y look alike (no sign tells them apart); 'Fix' (2 c)
    makes W of L and leaves Y as it is. The plan (it knows L from Y): V(N) = 1 + 1/10 * 2 + 8/10 V(N) = 6; with the start, 11 c.
    A recipe cannot tell L from Y: rolling again on both, V = 1 + 9/10 V = 10 (15 c, +36.4%); fixing both, V = 1 + 1/10 * 2 + 8/10 (2 + V)
    = 14 (19 c). Over the +25% the owner's default allows: no short recipe."""
    items = {"N": (look([0], rarity="normal"), False), "W": (look([2]), True), "L": (look([0]), False), "Y": (look([0]), False)}
    roll = (1.0, [("W", 1), ("L", 1), ("Y", 8)])
    acts = {("N", "Roll"): roll, ("L", "Roll"): roll, ("Y", "Roll"): roll, ("L", "Fix"): (2.0, [("W", 1)]), ("Y", "Fix"): (2.0, [("Y", 1)])}
    plan = {"N": ("Roll", 6.0), "Y": ("Roll", 6.0), "L": ("Fix", 2.0), "W": (None, 0.0)}
    return Planned(items, acts, "N", plan, plan_mean=11.0)


def test_no_recipe_within_the_share_is_said_plainly():
    r = recipe_beside(twin_world())
    assert isinstance(r, NoShortRecipe)
    assert r.over_plan is not None and math.isclose(r.over_plan, 15.0 / 11.0 - 1)
    assert "15.00 c" in r.reason and "36.4% over the full plan" in r.reason and "within 25%" in r.reason
    assert r.searched  # what the search did, in words
    # the same recipe is offered when the share asked allows it
    ok = recipe_beside(twin_world(), max_over=0.5)
    assert isinstance(ok, ShortRecipe) and math.isclose(ok.mean, 15.0)


def test_a_search_out_of_time_says_so_and_gives_no_price():
    r, note = find_recipe(four_fixes(), seconds=0.0)
    assert isinstance(r, NoShortRecipe) and r.over_plan is None
    assert "found no recipe" in r.reason and note.best is None


def imprint_world():
    """Start N (Normal). 'Imprint' (1 c): N to N* (an imprint kept). 'Exalt' (1 c) on N*: W a third; B* a third (a bad mod, the imprint
    still kept); C a third (a bad mod, the imprint lost). 'Restore' (0.5 c) gives B* back as N, the imprint used up; it is refused where no
    imprint is kept. C is bought again (start over, 5 c). B* and C differ only by the imprint kept.
    The plan: V(N*) = 1 + 1/3 (0.5 + V(N)) + 1/3 (5 + V(N)), V(N) = 1 + V(N*): V(N*) = 10.5, V(N) = 11.5; with the start, 16.5 c."""
    items = {"N": (look([0], rarity="normal"), False), "N*": (look([0], rarity="normal", flags=("imprint",)), False),
             "W": (look([2]), True), "B*": (look([0], op=0, flags=("imprint",)), False), "C": (look([0], op=0), False)}
    acts = {("N", "Imprint"): (1.0, [("N*", 1)]), ("N*", "Exalt"): (1.0, [("W", 1), ("B*", 1), ("C", 1)]), ("B*", "Restore"): (0.5, [("N", 1)])}
    plan = {"N": ("Imprint", 11.5), "N*": ("Exalt", 10.5), "B*": ("Restore", 12.0), "C": ("restart", 16.5), "W": (None, 0.0)}
    w = Planned(items, acts, "N", plan, plan_mean=16.5)
    w.restart_price = 5.0
    return w


def test_the_line_names_the_imprint_the_decision_turns_on():
    # #1984: after the Exalted Orb, a bad item goes to 'restore the imprint' or is bought again, and only the imprint kept tells them
    # apart. The recipe costs the plan (16.5 c) and the Exalt step's line says that sign, not a refusal chain through 'Restore'.
    r = recipe_beside(imprint_world())
    assert isinstance(r, ShortRecipe) and math.isclose(r.mean, 16.5)
    exalt = next(s for s in r.steps if s.action == "Exalt")
    named = [g for c in exalt.catches for g in c.signs]
    assert named and all(g == Sign("flag", value="imprint", present=g.present) for g in named)
    assert exalt.refused is None and all(s.refused is None for s in r.steps)
    restore = next(s for s in r.steps if s.action == "Restore")
    to_restore = [c for c in exalt.catches if c.to == restore.number] or ([exalt.otherwise] if exalt.otherwise.to == restore.number else [])
    assert to_restore and math.isclose(to_restore[0].chance, 1 / 3)
    start_over = [c for c in exalt.catches if c.to == RECIPE_START_OVER] + ([exalt.otherwise] if exalt.otherwise.to == RECIPE_START_OVER else [])
    assert start_over and math.isclose(start_over[0].chance, 1 / 3)


@pytest.mark.parametrize("catches", [3, 5])
def test_the_number_of_checks_is_a_setting(catches):
    r = recipe_beside(four_fixes(), catches=catches)
    assert isinstance(r, ShortRecipe) and r.catches_cap == catches


# ------------------------------------------------------------------------------------------------- a real plan: R10, as the search reads it
HERE = Path(__file__).parent / "fixtures" / "short_recipe"


def recorded(signs):
    with gzip.open(HERE / f"R10-search-A{signs}.json.gz", "rt", encoding="utf-8") as fh:
        return RecordedWorld(json.load(fh))


def test_r10_search_on_the_recorded_plan():
    # `R10-search-A*.json.gz`: the saved R10 plan (38.80 c, launchfinal) as far as the search reads it (`tests/short_recipe_record.py`).
    # One sign a catch: 39.97 c (+3.0%, the essence and the bench craft); two signs: 38.80 c, the plan itself (essence, bench craft and
    # the Beastcraft, as the hand prototype's recipe of #1816).
    one = recipe_beside(recorded(1), catches=3, signs=1)
    two = recipe_beside(recorded(2), catches=3, signs=2)
    assert isinstance(one, ShortRecipe) and isinstance(two, ShortRecipe)
    assert round(one.mean, 2) == 39.97 and round(100 * one.over_plan, 1) == 3.0
    assert round(two.mean, 2) == 38.80 and abs(two.over_plan) < 1e-9
    assert two.steps[0].action == "Shrieking Essence of Spite"
    assert {s.action for s in two.steps} == {"Shrieking Essence of Spite", "Bench craft (21-25)% chance to Avoid Elemental Ailments",
                                            "Beastcraft Add Prefix Remove Suffix"}
    for r, cap in ((one, 1), (two, 2)):
        for st in r.steps:
            assert len(st.catches) <= 3 and all(1 <= len(c.signs) <= cap for c in st.catches)
            assert st.otherwise is None or not st.otherwise.not_all  # every otherwise line is said by signs
    assert one.searched and "round 1" in " ".join(one.searched)


def test_r10_search_record_is_the_saved_plan_kernel():
    plans = Path(PLANS) / "craftboard-out-1130/plans.json"
    if not plans.exists():
        pytest.skip("the saved plans live on the owner's server only")
    from crafting_system.cli._plan_file import load_plan
    from crafting_system.data import load_game_data
    from crafting_system.planner import record_world

    plan = load_plan(Path(PLANS) / json.loads(plans.read_text())["R10"], load_game_data(), check_code=False).plan
    for signs in (1, 2):
        fresh = json.loads(json.dumps(record_world(plan, None, catches=3, signs=signs, seconds=3600.0)))
        with gzip.open(HERE / f"R10-search-A{signs}.json.gz", "rt", encoding="utf-8") as fh:
            assert fresh == json.load(fh)


def test_an_iterated_solve_prices_as_the_factored_one(monkeypatch):
    # every reach above DIRECT_NODES is solved by iteration (restarted GMRES): at 0 the toys go that way and keep their hand-worked prices
    from crafting_system.planner import _recipe

    monkeypatch.setattr(_recipe, "DIRECT_NODES", 0)
    for k, mean in ((5, 7.25), (3, 7.5)):
        r = recipe_beside(four_fixes(), catches=k)
        assert isinstance(r, ShortRecipe) and math.isclose(r.mean, mean, rel_tol=1e-9)


def test_an_iterated_solve_that_does_not_agree_with_itself_gives_no_price(monkeypatch):
    # the visits half of every iterated solve is made 0.1% wrong: its cost from the expected uses no longer equals the values' cost, so
    # nothing is priced (audit 150: no cost from an iterated solve whose two halves disagree past 1e-6)
    from crafting_system.planner import _recipe

    real = _recipe._iterate
    calls = []

    def skewed(A, b):
        calls.append(1)
        x = real(A, b)
        return x * 1.001 if len(calls) % 2 == 0 else x

    monkeypatch.setattr(_recipe, "DIRECT_NODES", 0)
    monkeypatch.setattr(_recipe, "_iterate", skewed)
    r, note = find_recipe(four_fixes(), catches=5)
    assert isinstance(r, NoShortRecipe) and note.best is None
    assert "does not agree with itself" in r.reason


def test_a_recipe_too_large_for_the_memory_limit_says_so_and_gives_no_price():
    # a memory limit of 1 MB: the first weighing finds the process over it, the search stops and says so (never killed, never a price),
    # and the words say what the search did before it stopped
    from crafting_system.cli._recipe_text import recipe_text

    r = recipe_beside(four_fixes(), catches=3, memory_mb=1.0)
    assert isinstance(r, NoShortRecipe)
    assert r.reason == "too large for the memory limit (1 MB)"
    text = recipe_text(r)
    assert text.startswith("No short recipe for this plan: too large for the memory limit (1 MB). Follow the full plan (7.25 c")
    assert "What the search did:" in text and "the search stopped: too large for the memory limit (1 MB)" in text
    # the same plan with room finds its recipe
    assert isinstance(recipe_beside(four_fixes(), catches=3, memory_mb=1e9), ShortRecipe)
