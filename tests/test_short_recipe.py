"""The short recipe (#1816) on small invented worlds, one complication at a time, each mean worked by hand in its test.

A world here is a handful of named items: each has a look (what a player sees), a goal mark, and for each action its price and outcome
chances; an action an item does not list is refused by the game on it. Every test goes through the planner's entry `short_recipe`; the
printed text through `cli`'s `recipe_text`. The rule numbers are the ones of #1816's comments.
"""

from __future__ import annotations

import math

import pytest

from crafting_system.cli._recipe_text import recipe_text
from crafting_system.planner import (
    RECIPE_AGAIN,
    RECIPE_START_OVER,
    RECIPE_WIPE,
    DraftLine,
    DraftStep,
    FinishLine,
    Guarantee,
    Look,
    PriceNote,
    RecipeDraft,
    RecipeRefused,
    NoShortRecipe,
    RecordedWorld,
    ShortRecipe,
    recipe_beside,
    Sign,
    StartItem,
    WantedMod,
    record_world,
    short_recipe,
)

AGAIN, START_OVER = RECIPE_AGAIN, RECIPE_START_OVER


def look(status, op=1, os_=1, rarity="rare", flags=()):
    return Look(rarity, tuple(status), op, os_, frozenset(flags))


class Toy:
    """An invented world. `items`: name -> (look, goal); `acts`: (item, action) -> (price, [(item, chance)])."""

    def __init__(self, items, acts, start, start_price=5.0, plan_mean=None, finish=(), guarantees=None, wanted=None, prices=(), start_item=None):
        self.items, self.acts = items, acts
        self.start = start
        self.start_price = start_price
        self.restart_price = start_price
        self.finish = tuple(finish)
        self.wanted = tuple(wanted or (WantedMod("+(100-114) to maximum Life (T1)", "+# to maximum Life", "prefix"),
                                       WantedMod("+(43-50) to Intelligence (T2)", "+# to Intelligence", "suffix"),
                                       WantedMod("bench craft (21-25)% chance to Avoid Elemental Ailments", "Avoid Elemental Ailments", "suffix")))
        self.start_item = start_item or StartItem("Sorcerer Boots", "normal", 86, (), (), "none", start_price)
        self.price_day = "2026-11-29"
        self._prices = dict(prices)
        self._g = guarantees or {}
        self.plan_mean = plan_mean if plan_mean is not None else 0.0

    def use(self, state, action):
        return self.acts.get((state, action))

    def is_goal(self, state):
        return self.items[state][1]

    def look(self, state):
        return self.items[state][0]

    def guarantee(self, action):
        return self._g.get(action)

    def flag_words(self, flag):
        return {"fractured:MovementVelocity5": "fractured 30% increased Movement Speed (T1)"}.get(flag, flag)

    def prices_of(self, actions):
        return tuple(self._prices[a] for a in actions if a in self._prices)


LIFE_PASS = Sign("mod", leaf=0, state="pass")
LIFE_PRESENT = Sign("mod", leaf=0, state="present")
LIFE_ABSENT = Sign("mod", leaf=0, state="absent")
LIFE_NOTPASS = Sign("mod", leaf=0, state="notpass")
INT_PASS = Sign("mod", leaf=1, state="pass")
NO_OPEN_PREFIX = Sign("open prefixes", op="=", n=0)


def roll_world(**kw):
    """Start N (no mods). 'Roll' (1 c): W the target 1/4, L Life below its tier 1/4, X junk 1/2, from any of N, L, X.
    'Fix' (2 c): L -> W for certain; refused on N and X."""
    items = {"N": (look([0]), False), "W": (look([2]), True), "L": (look([1]), False), "X": (look([0], op=0), False)}
    roll = (1.0, [("W", 1), ("L", 1), ("X", 2)])
    acts = {(s, "Roll"): roll for s in ("N", "L", "X")}
    acts[("L", "Fix")] = (2.0, [("W", 1)])
    return Toy(items, acts, "N", **kw)


def roll_draft(**fix):
    return RecipeDraft((
        DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), 1),), AGAIN),
        DraftStep(1, "Fix", (), None, **fix),
    ), 0)


def test_mean_is_solved_on_the_recipe_own_reach():
    # V0 = 1 + 1/4 V1 + 1/2 V0 with V1 = 2: V0 = 3; + start 5 = 8. The plan is said to cost 7.5: the recipe is 1/15 dearer.
    r = short_recipe(roll_world(plan_mean=7.5), roll_draft())
    assert math.isclose(r.mean, 8.0)
    assert math.isclose(r.over_plan, 8.0 / 7.5 - 1)
    s1, s2 = r.steps
    assert (s1.number, s1.action, s2.number, s2.action) == (1, "Roll", 2, "Fix")
    assert math.isclose(s1.uses, 2.0) and math.isclose(s1.cost, 2.0) and math.isclose(s2.uses, 0.5)
    assert math.isclose(s1.done_chance, 0.25) and s1.catches[0].to == 2 and math.isclose(s1.catches[0].chance, 0.25)


def test_rule_2_every_outcome_has_a_line_and_the_chances_add_to_one():
    r = short_recipe(roll_world(), roll_draft())
    for s in r.steps:
        total = s.done_chance + sum(c.chance for c in s.catches) + (s.otherwise.chance if s.otherwise else 0.0)
        assert math.isclose(total, 1.0)
    no_else = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), 1),), None), DraftStep(1, "Fix", (), None)), 0)
    with pytest.raises(RecipeRefused, match="outcome with no line"):
        short_recipe(roll_world(), no_else)


def test_rule_1_a_refused_action_is_never_hidden():
    # 'no Life -> Fix': the game refuses Fix on N and X. Without a refused line the draft is refused.
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_ABSENT,), 1),), AGAIN), DraftStep(1, "Fix", (), AGAIN)), 0)
    with pytest.raises(RecipeRefused, match="hidden refusal"):
        short_recipe(roll_world(), draft)


def test_rule_10_a_line_whose_items_are_all_refused_points_at_the_refused_step():
    # 'no Life -> Fix' sends only items Fix refuses; its refused line leads back to Roll. The line is pointed straight at Roll: the same
    # recipe as 'Life low -> Fix, rest again', so the same price, 8; no refused line is left to read.
    draft = RecipeDraft((
        DraftStep(0, "Roll", (DraftLine((LIFE_ABSENT,), 1),), 1),
        DraftStep(1, "Fix", (), AGAIN, refused=0),
    ), 0)
    r = short_recipe(roll_world(), draft)
    assert math.isclose(r.mean, 8.0)
    assert r.steps[0].catches[0].to == AGAIN and r.normalised
    assert r.steps[1].refused is None


def test_rule_10_a_line_refused_in_part_gets_its_own_catch():
    # Roll's otherwise goes to Fix; Fix is refused on X (0 open prefixes), whose refused line leads back to Roll. The one sign that
    # tells X from L (the first in the fixed order: no Life) becomes a catch to Roll: same price, 8.
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_ABSENT, Sign("open prefixes", op=">=", n=1)), AGAIN),), 1),
                         DraftStep(1, "Fix", (), AGAIN, refused=0)), 0)
    r = short_recipe(roll_world(), draft, signs=2)
    assert math.isclose(r.mean, 8.0)
    new = r.steps[0].catches[-1]
    assert new.signs == (LIFE_ABSENT,) and new.to == AGAIN and r.normalised
    assert r.steps[1].refused is None  # Fix no longer meets an item it refuses


def test_refused_line_is_visible_and_costs_nothing():
    # Fix refused on X: 'Fix' entered by X goes by its line to Roll. V0 = 1 + 1/4 V1(L) + 1/2 V1(X); V1(L) = 2, V1(X) = V0 -> V0 = 3 again.
    draft = RecipeDraft((DraftStep(0, "Roll", (), 1), DraftStep(1, "Fix", (DraftLine((NO_OPEN_PREFIX,), 0),), None, refused=0)), 0)
    world = roll_world()
    # the otherwise of Roll sends L and X to Fix; X is refused, a line no rule-10 split removes here because Fix has no catch room issue:
    r = short_recipe(world, draft)
    assert math.isclose(r.mean, 8.0)


def test_caps_three_catches_and_one_sign_by_default():
    many = RecipeDraft((DraftStep(0, "Roll", tuple(DraftLine((s,), AGAIN) for s in (LIFE_ABSENT, LIFE_PASS, NO_OPEN_PREFIX, INT_PASS)), 1),
                        DraftStep(1, "Fix", (), None)), 0)
    with pytest.raises(RecipeRefused, match="too many catches"):
        short_recipe(roll_world(), many)
    two = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT, Sign("open prefixes", op=">=", n=1)), 1),), AGAIN),
                       DraftStep(1, "Fix", (), None)), 0)
    with pytest.raises(RecipeRefused, match="too many signs"):
        short_recipe(roll_world(), two)
    assert math.isclose(short_recipe(roll_world(), two, signs=2).mean, 8.0)


def test_catches_never_overlap():
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_NOTPASS,), AGAIN), DraftLine((LIFE_PRESENT,), 1)), AGAIN),
                         DraftStep(1, "Fix", (), None)), 0)
    with pytest.raises(RecipeRefused, match="catches overlap"):
        short_recipe(roll_world(), draft)


def test_a_recipe_that_never_finishes_is_refused():
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), AGAIN),), AGAIN),), 0)
    world = roll_world()
    world.items["W"] = (look([2]), False)  # nothing is the target: Roll forever
    world.acts[("W", "Roll")] = world.acts[("N", "Roll")]
    with pytest.raises(RecipeRefused, match="never finishes"):
        short_recipe(world, draft)


def test_rule_3_an_otherwise_says_what_the_player_sees():
    r = short_recipe(roll_world(), roll_draft())
    assert r.steps[0].otherwise.seen == (LIFE_ABSENT,)
    text = recipe_text(r)
    assert "otherwise (no +# to maximum Life) -> step 1 again" in text


def test_rule_3_a_catch_of_two_signs_is_reduced_by_what_is_known():
    # catches 'Life low -> again' then 'Life at tier AND 0 open prefixes -> ...': an item that matched neither has Life at its tier
    # (not low) and so at least 1 open prefix.
    from crafting_system.planner._recipe import known_after

    seen, left = known_after([(LIFE_NOTPASS,), (LIFE_PASS, NO_OPEN_PREFIX)])
    assert seen == (LIFE_PASS, Sign("open prefixes", op=">=", n=1)) and left == ()


def two_mod_world():
    """Start N. 'Roll' (1 c): AB (Life and Int at tier) 1/2, NONE 1/2. 'Craft' (2 c): AB -> the target. Craft is refused on NONE."""
    items = {"N": (look([0, 0, 0]), False), "AB": (look([2, 2, 0]), False), "NONE": (look([0, 0, 0]), False), "T": (look([2, 2, 2]), True)}
    acts = {(s, "Roll"): (1.0, [("AB", 1), ("NONE", 1)]) for s in ("N", "NONE", "AB")}
    acts[("AB", "Craft")] = (2.0, [("T", 1)])
    return Toy(items, acts, "N")


def test_rule_4_a_catch_names_every_mod_the_next_step_relies_on():
    one = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0)
    with pytest.raises(RecipeRefused, match="does not name"):
        short_recipe(two_mod_world(), one)
    both = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS, INT_PASS), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0)
    # V0 = 1 + 1/2 V0 + 1/2 * 2 -> V0 = 4; + 5 = 9
    assert math.isclose(short_recipe(two_mod_world(), both, signs=2).mean, 9.0)


def test_rule_4_holds_where_the_action_always_leaves_the_mod():
    # an essence that always gives Int: a catch on Life alone is enough, every outcome has Int
    w = two_mod_world()
    w.acts = {(s, "Roll"): (1.0, [("AB", 1), ("I", 1)]) for s in ("N", "I", "AB")}
    w.items["I"] = (look([0, 2, 0]), False)
    w.acts[("AB", "Craft")] = (2.0, [("T", 1)])
    w._g = {"Roll": Guarantee("+(43-50) to Intelligence (T2)", "suffix", True)}
    r = short_recipe(w, RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0))
    assert math.isclose(r.mean, 9.0)
    # rule 6 and 12: what the essence always gives, and its side, is said on its step
    assert r.steps[0].guarantee.side == "suffix"
    assert "Roll always gives +(43-50) to Intelligence (T2) (a suffix); every other mod is rolled anew" in recipe_text(r)


def stay_world():
    """Start P2 (2 open prefixes). 'Exalt' (1 c) adds a prefix or a suffix: from P2 -> P1 1/2, P2s (2 open prefixes, a suffix more) 1/2;
    from P1 -> T 1/2, P1s 1/2 ... kept small: P2s looks exactly like P2 to a player (same signs)."""
    items = {"P2": (look([0], op=2), False), "P1": (look([0], op=1), False), "T": (look([2], op=0), True), "Q": (look([0], op=0), False)}
    acts = {("P2", "Exalt"): (1.0, [("P1", 1), ("P2", 1)]), ("P1", "Exalt"): (1.0, [("T", 1), ("Q", 1)]),
            ("Q", "Scour"): (0.5, [("P2", 1)]), ("P2", "Scour"): (0.5, [("P2", 1)]), ("P1", "Scour"): (0.5, [("P2", 1)])}
    return Toy(items, acts, "P2")


def test_rule_7_a_stay_catch_is_not_narrower_than_the_items_that_enter():
    narrow = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((Sign("open prefixes", op="=", n=1),), AGAIN),), 1),
                          DraftStep(1, "Scour", (), 0)), 0)
    with pytest.raises(RecipeRefused, match="stay line narrower"):
        short_recipe(stay_world(), narrow)
    wide = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((NO_OPEN_PREFIX,), 1),), AGAIN), DraftStep(1, "Scour", (), 0)), 0)
    # V(P2) = 1 + 1/2 V(P1) + 1/2 V(P2); V(P1) = 1 + 1/2 * (0.5 + V(P2)) -> V(P2) = 2 + V(P1) = 2 + 1.25 + V(P2)/2 -> V(P2) = 6.5
    assert math.isclose(short_recipe(stay_world(), wide).mean, 6.5 + 5.0)


def test_rule_5_and_15_the_finish_is_a_step_and_done_leads_to_it():
    fin = FinishLine("Intrinsic Catalyst", "20% Intrinsic quality", 9.5, 2.0, "the gain law of a catalyst is the wiki's formula")
    r = short_recipe(roll_world(finish=[fin]), roll_draft())
    assert math.isclose(r.mean, 8.0 + 19.0)
    assert r.finish == ((3, fin),) and r.steps[0].done_to == "step 3" and r.steps[1].done_to == "step 3"
    text = recipe_text(r)
    assert "- if the item is the target (it now has +(100-114) to maximum Life (T1) and +(43-50) to Intelligence (T2) and bench craft (21-25)% chance to Avoid Elemental Ailments) -> step 3 (25% a use)" in text
    assert "Step 3: Intrinsic Catalyst (the finish)" in text


def test_rule_6_and_11_the_start_item_is_an_instruction():
    r = short_recipe(roll_world(), roll_draft())
    assert "Buy: Sorcerer Boots, Normal, no mods, item level 86 or more. Price 5.00 c." in recipe_text(r)
    frac = StartItem("Sorcerer Boots", "rare", 85, ("hunter",), ("30% increased Movement Speed (T1)",), "none", 17.0)
    r = short_recipe(roll_world(start_item=frac), roll_draft())
    assert ("Buy: Sorcerer Boots, Rare, item level 85 or more, Hunter influence, 30% increased Movement Speed (T1) · fractured, "
            "no other mods. Price 17.00 c.") in recipe_text(r)


def chain_world(n=11):
    """Steps 'Craft 0' ... 'Craft n-1' each move item i to i+1 for certain (1 c each); item n is the target."""
    items = {i: (look([1 if i < n else 2], op=i % 3), i == n) for i in range(n + 1)}
    acts = {(i, f"Craft {i}"): (1.0, [(i + 1, 1)]) for i in range(n)}
    return Toy(items, acts, 0)


def test_rule_8_and_14_a_long_recipe_has_an_outline_and_a_finder():
    n = 11
    draft = RecipeDraft(tuple(DraftStep(i, f"Craft {i}", (), i + 1 if i + 1 < n else None) for i in range(n)), 0)
    r = short_recipe(chain_world(n), draft)
    assert math.isclose(r.mean, n + 5.0)
    assert 1 <= len(r.outline) <= 5 and len(r.finder) == n
    assert r.finder[3].came_from == (3,) and r.finder[0].came_from == ()
    text = recipe_text(r)
    assert "The idea:" in text and "Where is my item" in text
    short = short_recipe(chain_world(3), RecipeDraft(tuple(DraftStep(i, f"Craft {i}", (), i + 1 if i < 2 else None) for i in range(3)), 0))
    assert short.outline == () and short.finder == ()


def test_rule_9_no_planner_words_in_the_text():
    fin = FinishLine("Intrinsic Catalyst", "20% Intrinsic quality", 9.5, 2.0)
    r = short_recipe(roll_world(finish=[fin]), roll_draft())
    text = recipe_text(r)
    for word in ("RANGE", "COUNT", "unopened", "names no sign", "crafted: no", "notpass", "leaf", "free prefixes", "free suffixes",
                 "family ", "pairs", "state", "kernel", "else"):
        assert word not in text, word


def test_rule_13_percents_rare_lines_folded_and_a_craft_said_once():
    # Roll: target 1/2000, L 1/2000, X the rest
    w = roll_world()
    w.acts = {(s, "Roll"): (1.0, [("W", 1), ("L", 1), ("X", 1998)]) for s in ("N", "L", "X")}
    w.acts[("L", "Fix")] = (2.0, [("W", 1)])
    r = short_recipe(w, roll_draft())
    text = recipe_text(r)
    # the finished item is always checked first and never folded (R09's crafter: folded last, it read as "roll the finished item again")
    lines = [x for x in text.split("Step 1: Roll")[1].splitlines() if x.startswith("- ")]
    assert lines[0].startswith("- if the item is the target") and lines[0].endswith("-> done (0.05% a use)")
    assert "- very rare, under 0.10% a use each: if has +# to maximum Life · any tier -> step 2" in text
    assert "otherwise (no +# to maximum Life) -> step 1 again (100% a use)" in text
    assert text.count("a craft =") == 1
    assert "Very rare steps" not in text  # Fix is used once a craft
    w.acts = {(s, "Roll"): (1.0, [("W", 199), ("L", 1)]) for s in ("N", "L", "X")}
    w.acts[("L", "Fix")] = (2.0, [("W", 1)])
    assert "Very rare steps (used under 0.01 times a craft):" in recipe_text(short_recipe(w, roll_draft()))


def test_rule_16_the_price_list_has_its_day_and_marks():
    p = {"Roll": PriceNote("Chaos Orb", 1.0), "Fix": PriceNote("Fixing Orb", 2.0, ("price of a wider item; the exact item has 3 listings at 2.5",))}
    r = short_recipe(roll_world(prices=p), roll_draft())
    text = recipe_text(r)
    assert "Prices of 2026-11-29:" in text
    assert "- Fixing Orb: 2.000 c (approximate: price of a wider item; the exact item has 3 listings at 2.5)" in text


def test_price_of_simplicity_said_beside_the_price():
    r = short_recipe(roll_world(plan_mean=6.0), roll_draft())
    assert "The full plan costs 6.00 c: this recipe is 33% dearer (the full plan 25% cheaper)" in recipe_text(r)
    assert math.isclose(r.over_plan, 8.0 / 6.0 - 1)
    same = short_recipe(roll_world(plan_mean=8.0), roll_draft())
    assert "the same as the full plan" in recipe_text(same)


def test_start_over_line():
    # 'otherwise -> start over' pays a new start item (5 c): V = 1 + 1/4*2 + 1/2*(5 + V) -> V = 8; + 5 = 13
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), 1),), START_OVER), DraftStep(1, "Fix", (), None)), 0)
    r = short_recipe(roll_world(), draft)
    assert math.isclose(r.mean, 13.0)
    assert "start over with a new start item" in recipe_text(r)


def test_a_recorded_world_prices_the_same():
    world = roll_world(prices={"Roll": PriceNote("Chaos Orb", 1.0)})
    d = record_world(world, roll_draft())
    import json

    again = short_recipe(RecordedWorld(json.loads(json.dumps(d))), roll_draft())
    assert again == short_recipe(world, roll_draft())


def test_draft_from_the_prototype_file():
    d = {"start_step": 0, "steps": [
        {"id": 0, "action": "Roll", "catches": [{"when": [{"sign": "mod", "leaf": 0, "state": "present", "text": "x"}], "next": 1}],
         "else": {"do": "again"}, "refused": None},
        {"id": 1, "action": "Fix", "catches": [], "else": {"do": "none: every use finishes the item"}, "refused": None}]}
    assert math.isclose(short_recipe(roll_world(), RecipeDraft.from_dict(d)).mean, 8.0)
    d["steps"][0]["catches"][0]["when"] = [{"sign": "wanted mods at tier", "op": "=", "n": 1, "text": "x"}]
    with pytest.raises(RecipeRefused, match="not a sign"):
        RecipeDraft.from_dict(d)


def test_rule_7_judges_where_an_outcome_ends_up_through_refusals():
    # the P2-looking outcome goes by the otherwise line to 'Bench', which the game refuses on every item and whose refused line leads
    # back: the item stays in fact, so the stay line is not narrower. Rule 10 then points the otherwise line straight back. Same 11.5.
    draft = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((NO_OPEN_PREFIX,), 1), DraftLine((Sign("open prefixes", op="=", n=1),), AGAIN)), 2),
                         DraftStep(1, "Scour", (), 0), DraftStep(2, "Bench", (), AGAIN, refused=0)), 0)
    r = short_recipe(stay_world(), draft)
    assert math.isclose(r.mean, 11.5)
    assert r.steps[0].otherwise.to == AGAIN and [s.action for s in r.steps] == ["Exalt", "Scour"]


def test_an_unused_catch_before_a_used_one_is_dropped_and_the_rest_kept():
    # 'Life at its tier -> again' is never taken (an item with Life at its tier is the target, done first): dropped; the catch after
    # it keeps its meaning (checker of PR 1: the line keys once shifted after the drop)
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), AGAIN), DraftLine((LIFE_PRESENT,), 1)), AGAIN),
                         DraftStep(1, "Fix", (), None)), 0)
    r = short_recipe(roll_world(), draft)
    assert math.isclose(r.mean, 8.0) and [c.signs for c in r.steps[0].catches] == [(LIFE_PRESENT,)]


def test_a_draft_naming_a_step_twice_is_refused():
    draft = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT,), 1),), AGAIN), DraftStep(1, "Fix", (), None), DraftStep(1, "Roll")), 0)
    with pytest.raises(RecipeRefused, match="step twice"):
        short_recipe(roll_world(), draft)


def test_rule_6_a_start_item_the_first_step_rerolls_may_hold_any_mods():
    frac = StartItem("Sorcerer Boots", "rare", 85, (), ("30% increased Movement Speed (T2)",), "none", 17.0)
    w = roll_world(start_item=frac, guarantees={"Roll": Guarantee("+(43-50) to Intelligence (T2)", "suffix", True)})
    assert "30% increased Movement Speed (T2) · fractured, any other mods (step 1, Roll, rolls them anew)" in recipe_text(short_recipe(w, roll_draft()))


def test_the_entry_says_plainly_when_a_plan_has_no_short_recipe():
    # no draft (the search is not built), a draft that breaks a rule, a recipe dearer than the plan by more than the share: each is a
    # typed answer with its reason beside the full plan, never an empty value or an error
    none = recipe_beside(roll_world(plan_mean=8.0), None)
    assert isinstance(none, NoShortRecipe) and "looked for" in none.reason and none.plan_mean == 8.0
    two = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PRESENT, Sign("open prefixes", op=">=", n=1)), 1),), AGAIN), DraftStep(1, "Fix", (), None)), 0)
    broke = recipe_beside(roll_world(plan_mean=8.0), two)
    assert isinstance(broke, NoShortRecipe) and broke.rule == "too many signs"
    dear = recipe_beside(roll_world(plan_mean=6.0), roll_draft())  # 8 against 6: +33%, over the +25% share
    assert isinstance(dear, NoShortRecipe) and math.isclose(dear.over_plan, 1 / 3) and "33.3% over the full plan" in dear.reason
    assert isinstance(recipe_beside(roll_world(plan_mean=6.0), roll_draft(), max_over=0.5), ShortRecipe)
    assert recipe_text(dear) == f"No short recipe for this plan: {dear.reason}. Follow the full plan (6.00 c a craft).\n"


# --- rule 4 read by what the player held (#2135, H103): a wanted mod on every item entering the step is known on every line of it ----------
A_PRESENT = Sign("mod", leaf=0, state="present")
A_ABSENT = Sign("mod", leaf=0, state="absent")
B_PASS = Sign("mod", leaf=1, state="pass")
NO_BENCH = Sign("flag", value="crafted", present=False)


def annul_world():
    """Start E: wanted A and B at their tier and a bench craft C. 'Annul' (1 c) takes one of the three, 1/3 each: RA (A gone), RB (B gone),
    RC (C gone). 'Craft' (2 c) puts C back on RC: the target. Every item that reaches 'Craft' holds A and B."""
    bench = frozenset({"crafted", "crafted:C"})
    items = {"E": (look([2, 2, 0], flags=bench), False), "RA": (look([0, 2, 0], flags=bench), False),
             "RB": (look([2, 0, 0], flags=bench), False), "RC": (look([2, 2, 0]), False), "T": (look([2, 2, 2], flags=bench), True)}
    acts = {("E", "Annul"): (1.0, [("RA", 1), ("RB", 1), ("RC", 1)]), ("RC", "Craft"): (2.0, [("T", 1)])}
    return Toy(items, acts, "E")


def test_rule_4_a_mod_held_on_every_entering_item_need_not_be_named():
    # 'the bench craft is gone -> Craft' names neither A nor B, which every item at Craft holds and the Annulment does not always leave;
    # both were on every item entering the Annulment, so the player knows them. V0 = 1 + 1/3 * 2 + 2/3 * (5 + V0) -> V0 = 15; + 5 = 20.
    draft = RecipeDraft((DraftStep(0, "Annul", (DraftLine((NO_BENCH,), 1),), START_OVER), DraftStep(1, "Craft", (), None)), 0)
    r = short_recipe(annul_world(), draft)
    assert math.isclose(r.mean, 20.0)
    assert r.signs_cap == 1 and all(len(c.signs) == 1 for s in r.steps for c in s.catches)


def exalt_world():
    """Start S, no A. 'Exalt' (1 c): AT (A at its tier, the target) 1/3, AL (A below its tier) 1/3, BB (B, no A) 1/3. 'Divine' (1 c) on AL:
    AT 1/2, AL 1/2. The Divine step stands on A; A is on no item entering the Exalt: the Exalt may ADD it."""
    items = {"S": (look([0, 0]), False), "AT": (look([2, 0]), True), "AL": (look([1, 0]), False), "BB": (look([0, 2]), False)}
    acts = {("S", "Exalt"): (1.0, [("AT", 1), ("AL", 1), ("BB", 1)]), ("AL", "Divine"): (1.0, [("AT", 1), ("AL", 1)])}
    return Toy(items, acts, "S")


def test_rule_4_a_mod_the_action_may_add_must_be_named():
    # the 3 Dec case: 'otherwise (no B at its tier) -> Divine' does not say the item has A, which the Exalt may have added: refused
    silent = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((B_PASS,), START_OVER),), 1), DraftStep(1, "Divine", (), AGAIN)), 0)
    with pytest.raises(RecipeRefused, match="does not name wanted mod 1"):
        short_recipe(exalt_world(), silent)
    # the same routing worded 'no A -> start over': the otherwise line now says 'has A'. V_D = 2; V0 = 1 + 1/3 (5 + V0) + 1/3 * 2 -> V0 = 5
    named = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((A_ABSENT,), START_OVER),), 1), DraftStep(1, "Divine", (), AGAIN)), 0)
    r = short_recipe(exalt_world(), named)
    assert math.isclose(r.mean, 10.0)
    assert r.steps[0].otherwise.seen == (A_PRESENT,)


def split_world():
    """Start S. 'Roll' (1 c): P (A below its tier, a prefix) 1/2, Q (nothing) 1/2. 'Bset' (1 c) adds B at its tier, never touches A:
    P -> PB, Q -> QB. 'Fix' (1 c) on PB: the target. Only some items entering 'Bset' hold A."""
    items = {"S": (look([0, 0], op=1), False), "P": (look([1, 0], op=0), False), "Q": (look([0, 0], op=1), False),
             "PB": (look([1, 2], op=0), False), "QB": (look([0, 2], op=1), False), "T": (look([2, 2], op=0), True)}
    acts = {("S", "Roll"): (1.0, [("P", 1), ("Q", 1)]), ("P", "Bset"): (1.0, [("PB", 1)]), ("Q", "Bset"): (1.0, [("QB", 1)]),
            ("PB", "Fix"): (1.0, [("T", 1)])}
    return Toy(items, acts, "S")


def test_rule_4_a_mod_only_some_entering_items_hold_must_be_named():
    # '0 open prefixes -> Fix': every item on this line holds A, but A was not on every item entering 'Bset': refused
    silent = RecipeDraft((DraftStep(0, "Roll", (), 1), DraftStep(1, "Bset", (DraftLine((NO_OPEN_PREFIX,), 2),), START_OVER),
                          DraftStep(2, "Fix", (), None)), 0)
    with pytest.raises(RecipeRefused, match="does not name wanted mod 1"):
        short_recipe(split_world(), silent)
    named = RecipeDraft((DraftStep(0, "Roll", (), 1), DraftStep(1, "Bset", (DraftLine((A_PRESENT,), 2),), START_OVER),
                         DraftStep(2, "Fix", (), None)), 0)
    # V0 = 1 + VB; VB = 1 + 1/2 * 1 + 1/2 * (5 + V0) -> V0 = 1 + 1.5 + 2.5 + V0/2 -> V0 = 10; + 5 = 15
    assert math.isclose(short_recipe(split_world(), named).mean, 15.0)


def test_rule_4_the_reading_refuses_nothing_accepted_before_and_keeps_prices():
    # drafts that passed before the reading pass with the same price; the one refused for a mod the action may add stays refused
    assert math.isclose(short_recipe(roll_world(), roll_draft()).mean, 8.0)
    both = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS, INT_PASS), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0)
    assert math.isclose(short_recipe(two_mod_world(), both, signs=2).mean, 9.0)
    wide = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((NO_OPEN_PREFIX,), 1),), AGAIN), DraftStep(1, "Scour", (), 0)), 0)
    assert math.isclose(short_recipe(stay_world(), wide).mean, 11.5)
    one = RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0)
    with pytest.raises(RecipeRefused, match="does not name"):
        short_recipe(two_mod_world(), one)


# --- the recipe's words (#2135): each a rule of the printer, on invented worlds ----------------------------------------------------------
def test_a_mod_or_bench_craft_every_entering_item_held_reads_gone_or_still_there():
    w = annul_world()
    w.flag_words = lambda f: {"crafted:C": "C · crafted", "crafted": "a bench-crafted mod"}.get(f, f)
    draft = RecipeDraft((DraftStep(0, "Annul", (DraftLine((NO_BENCH,), 1), DraftLine((A_ABSENT,), START_OVER)), START_OVER),
                         DraftStep(1, "Craft", (), None)), 0)
    text = recipe_text(short_recipe(w, draft))
    assert "- if C · crafted is gone -> step 2" in text  # not "if not a bench-crafted mod": what is gone, by its name (a)
    assert "- if +# to maximum Life is gone -> start over with a new start item" in text
    assert "otherwise (C · crafted is still there; +# to maximum Life is still there) -> start over" in text


def test_a_count_of_open_slots_is_said_as_the_mod_it_picks_or_as_a_mod_gone():
    # an Exalt-like roll whose 'no open suffix' outcome is exactly the one with Int at its tier: the line names Int (h)
    items = {"S": (look([0, 0], op=1, os_=1), False), "SA": (look([2, 0], op=0, os_=1), True), "SB": (look([0, 2], op=1, os_=0), False)}
    w = Toy(items, {("S", "Exalt"): (1.0, [("SA", 1), ("SB", 1)])}, "S")
    r = short_recipe(w, RecipeDraft((DraftStep(0, "Exalt", (DraftLine((Sign("open suffixes", op="=", n=0),), START_OVER),), None),), 0))
    assert math.isclose(r.mean, 12.0)  # V = 1 + 1/2 (5 + V) -> V = 7; + 5 = 12
    assert r.steps[0].catches[0].said_as == (INT_PASS,)
    assert "- if has +(43-50) to Intelligence (T2) -> start over with a new start item" in recipe_text(r)
    # an Annulment (every outcome one mod fewer): '3 open prefixes' is 'a prefix is gone'
    bench = frozenset({"crafted", "crafted:C"})
    items = {"E": (look([2, 2, 0], op=2, os_=1, flags=bench), False), "RA": (look([0, 2, 0], op=3, os_=1, flags=bench), False),
             "RB": (look([2, 0, 0], op=2, os_=2, flags=bench), False), "RC": (look([2, 2, 0], op=2, os_=2), False),
             "T": (look([2, 2, 2], flags=bench), True)}
    w = Toy(items, {("E", "Annul"): (1.0, [("RA", 1), ("RB", 1), ("RC", 1)]), ("RC", "Craft"): (2.0, [("T", 1)])}, "E")
    draft = RecipeDraft((DraftStep(0, "Annul", (DraftLine((Sign("open prefixes", op="=", n=3),), START_OVER), DraftLine((NO_BENCH,), 1)),
                                   START_OVER), DraftStep(1, "Craft", (), None)), 0)
    r = short_recipe(w, draft)
    assert math.isclose(r.mean, 20.0) and r.steps[0].catches[0].slot_change == ("prefix", 1)
    assert "- if a prefix is gone (3 open prefixes) -> start over" in recipe_text(r)


def test_a_line_names_what_the_action_may_have_added():
    # the 3 Dec case worded so rule 4 passes: 'no A -> start over', otherwise -> Divine; the otherwise line's items hold A, which no item
    # entering the Exalt held: the line says the item then has it, below its tier
    named = RecipeDraft((DraftStep(0, "Exalt", (DraftLine((A_ABSENT,), START_OVER),), 1), DraftStep(1, "Divine", (), AGAIN)), 0)
    r = short_recipe(exalt_world(), named)
    assert r.steps[0].otherwise.then_has == ()  # 'has A' is the line's own sign: nothing more to say
    split = short_recipe(split_world(), RecipeDraft((DraftStep(0, "Roll", (), 1), DraftStep(1, "Bset", (DraftLine((A_PRESENT,), 2),), START_OVER),
                                                     DraftStep(2, "Fix", (), None)), 0))
    # Bset always adds Int at its tier, which no entering item held: each line says so
    assert split.steps[1].catches[0].then_has == (INT_PASS,)
    assert "the item then has +(43-50) to Intelligence (T2)" in recipe_text(split)


def wipe_world():
    """Start N (Normal, as bought). 'Roll' (1 c): M1 (Magic, A at its tier) 1/4, M0 (Magic, nothing) 3/4; 'Alt' (1 c) on M0 the same;
    'Regal' (1 c) on M1: R1 (Rare, 2 open prefixes) 1/2, R0 (Rare, a junk prefix) 1/2; 'Scour' (1 c) on R0: N2 (Normal); 'Trans' (1 c)
    on N2: as 'Roll'; 'Finish' (1 c) on R1: the target."""
    items = {"N": (look([0, 0], op=0, os_=0, rarity="normal", flags=("unopened",)), False), "N2": (look([0, 0], op=0, os_=0, rarity="normal"), False),
             "M1": (look([2, 0], rarity="magic"), False), "M0": (look([0, 0], rarity="magic"), False),
             "R1": (look([2, 0], op=2, rarity="rare"), False), "R0": (look([2, 0], op=1, rarity="rare"), False), "T": (look([2, 2], rarity="rare"), True)}
    roll = (1.0, [("M1", 1), ("M0", 3)])
    acts = {("N", "Roll"): roll, ("M0", "Alt"): roll, ("N2", "Trans"): roll, ("M1", "Regal"): (1.0, [("R1", 1), ("R0", 1)]),
            ("R0", "Scour"): (1.0, [("N2", 1)]), ("R1", "Finish"): (1.0, [("T", 1)])}
    return Toy(items, acts, "N")


def test_play_order_phases_and_a_wipe_folded_into_one_start_over_line():
    draft = RecipeDraft((
        DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 2),), 1),
        DraftStep(1, "Alt", (DraftLine((LIFE_PASS,), 2),), AGAIN),
        DraftStep(2, "Regal", (DraftLine((Sign("open prefixes", op="=", n=1),), 3),), 5),
        DraftStep(3, "Scour", (), 4),
        DraftStep(4, "Trans", (DraftLine((LIFE_PASS,), 2),), 1),
        DraftStep(5, "Finish", (), None),
    ), 0)
    r = short_recipe(wipe_world(), draft)
    # V_M1 = 1 + 1/2 + 1/2 (2 + 1/4 V_M1 + 3/4 V_M0), V_M0 = 4 + V_M1 -> V_M1 = 8, V_N = 1 + 2 + 9 = 12; + 5 = 17
    assert math.isclose(r.mean, 17.0)
    assert [s.action for s in r.steps] == ["Roll", "Alt", "Regal", "Finish"]  # Scour and Trans only start the item over
    assert r.start_over is not None and r.start_over.actions == ("Scour", "Trans") and r.start_over.then == 1
    assert math.isclose(r.start_over.uses, 1.0) and math.isclose(r.start_over.cost, 2.0)
    assert r.steps[2].catches[0].to == RECIPE_WIPE
    p1, p2 = r.phases
    assert p1.steps == (1, 2) and p1.loops and LIFE_PASS in p1.makes
    assert p2.steps == (3, 4) and p2.last and not p2.loops
    text = recipe_text(r)
    assert "-> start over with this item" in text
    assert "Start over with this item (where a line says so): Scour, then Trans (2.000 c), then go on by the lines of step 1." in text


def test_rows_of_where_is_my_item_cannot_both_fit_or_the_tie_is_said():
    # chain_world: items 0, 3, 6 and 9 look alike; rows of steps 1, 4, 7 and 10 cannot be told apart by any sign, and say so
    n = 11
    r = short_recipe(chain_world(n), RecipeDraft(tuple(DraftStep(i, f"Craft {i}", (), i + 1 if i + 1 < n else None) for i in range(n)), 0))
    rows = {f.step: f for f in r.finder}
    assert rows[1].ties == (4, 7, 10) and rows[2].ties == (5, 8, 11)
    text = recipe_text(r)
    assert "an item that also fits steps 4, 7 and 10: the step it came from decides" in text


def test_a_step_says_what_one_use_takes_and_the_header_the_guide_and_price_source():
    from crafting_system.cli._recipe_text import RecipeGuide

    w = roll_world(plan_mean=7.5)
    w.needs = lambda a: "1 × Farric Wolf Alpha and 3 × rare beast of any kind" if a == "Fix" else ""
    w.price_words = "league Allflame, fetched 2026-07-31"
    r = short_recipe(w, roll_draft())
    guide = RecipeGuide("Reddit guide", 16.0, "its steps as written do not finish on this item", False, ("Fix: this recipe 1 c, the guide's route 9 c",))
    text = recipe_text(r, guide)
    assert "Step 2: Fix, 2.000 c a use (one use takes 1 × Farric Wolf Alpha and 3 × rare beast of any kind)" in text
    assert "Prices (league Allflame, fetched 2026-07-31):" in text
    assert ("The guide's route (Reddit guide): 16.00 c a craft, priced on these prices (its steps as written do not finish on this item)."
            in text)
    assert "This recipe costs 0.50 times as much as the guide's route, the full plan 0.47 times." in text
    assert "- Fix: this recipe 1 c, the guide's route 9 c" in text


def test_a_wipe_of_two_ways_is_not_folded():
    # 'Scour' and 'Annul' both lead to the start step's twin: a player does one or the other, never both, so no one start over line says
    # them (checker of #2135); each stays a step of its own
    w = wipe_world()
    w.items["RJ"] = (look([2, 0], op=0, rarity="rare"), False)
    w.acts[("M1", "Regal")] = (1.0, [("R1", 2), ("R0", 1), ("RJ", 1)])
    w.acts[("RJ", "Annul")] = (1.0, [("N2", 1)])
    draft = RecipeDraft((
        DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 2),), 1),
        DraftStep(1, "Alt", (DraftLine((LIFE_PASS,), 2),), AGAIN),
        DraftStep(2, "Regal", (DraftLine((Sign("open prefixes", op="=", n=1),), 3), DraftLine((NO_OPEN_PREFIX,), 6)), 5),
        DraftStep(3, "Scour", (), 4),
        DraftStep(4, "Trans", (DraftLine((LIFE_PASS,), 2),), 1),
        DraftStep(5, "Finish", (), None),
        DraftStep(6, "Annul", (), 4),
    ), 0)
    r = short_recipe(w, draft)
    assert r.start_over is None and {"Scour", "Annul", "Trans"} <= {s.action for s in r.steps}


def test_a_mod_is_said_once_and_a_guarantee_not_repeated_on_its_lines():
    # the essence always gives Int: its lines do not add "the item then has Int"; a fractured Life held at its tier is one line, not two
    w = two_mod_world()
    w.acts = {(s, "Roll"): (1.0, [("AB", 1), ("I", 1)]) for s in ("N", "I", "AB")}
    w.items["I"] = (look([0, 2, 0], flags=("fractured", "fractured:Life")), False)
    w.items["AB"] = (look([2, 2, 0], flags=("fractured", "fractured:Life")), False)
    w.acts[("AB", "Craft")] = (2.0, [("T", 1)])
    w.wanted = (WantedMod("+(100-114) to maximum Life · T1", "+# to maximum Life", "prefix"),
                WantedMod("+(43-50) to Intelligence · T2", "+# to Intelligence", "suffix"), w.wanted[2])
    w.flag_words = lambda f: {"fractured:Life": "+(100-114) to maximum Life · T1 · fractured"}.get(f, f)
    w._g = {"Roll": Guarantee("+(43-50) to Intelligence · T2", "suffix", True)}
    text = recipe_text(short_recipe(w, RecipeDraft((DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 1),), AGAIN), DraftStep(1, "Craft", (), None)), 0)))
    assert "the item then has +(43-50) to Intelligence" not in text
    craft = text.split("Step 2: Craft")[1].splitlines()[1]
    assert craft.count("+(100-114) to maximum Life") == 1, craft


def test_a_finder_row_says_exactly_one_of_two_mods():
    from crafting_system.cli._recipe_text import _row_mods
    from crafting_system.planner._recipe import _finder

    rows = _finder([(1, "Exalt", [look([2, 0]), look([0, 2])], (), False), (2, "Annul", [look([1, 0])], (1,), False)])
    assert rows[0].one_of and not rows[1].one_of
    r = short_recipe(roll_world(), roll_draft())
    assert _row_mods(r, rows[0]) == ["exactly one of: +(100-114) to maximum Life (T1); +(43-50) to Intelligence (T2)"]


def loop_world(tie=False):
    """A chain 'Craft 0' ... 'Craft 9' (1 c each) brings the start to A (no Life, 2 open prefixes); then a loop of three actions.
    'Exalt' (1 c) on A: T1 (Life at its tier, 1 open prefix) 1/4, B (Life below its tier) 1/4, C (no Life, 1 open prefix) 1/2.
    'Annul' (2 c) on B: A for certain (with `tie`: A 1/2 and C2, which looks like C, 1/2; 'Exalt' on C2 is as on A).
    'Scour' (1 c) on C: A. 'Finish' (1 c) on T1: the target."""
    n = 10
    items = {i: (look([0], op=0), False) for i in range(n)}
    items.update({"A": (look([0], op=2), False), "T1": (look([2], op=1), False), "B": (look([1], op=1), False), "C": (look([0], op=1), False),
                  "C2": (look([0], op=1), False), "G": (look([2], op=0), True)})
    acts = {(i, f"Craft {i}"): (1.0, [(i + 1 if i + 1 < n else "A", 1)]) for i in range(n)}
    exalt = (1.0, [("T1", 1), ("B", 1), ("C", 2)])
    acts.update({("A", "Exalt"): exalt, ("C2", "Exalt"): exalt, ("C", "Scour"): (1.0, [("A", 1)]), ("T1", "Finish"): (1.0, [("G", 1)]),
                 ("B", "Annul"): (2.0, [("A", 1), ("C2", 1)] if tie else [("A", 1)])})
    return Toy(items, acts, 0)


def loop_draft():
    chain = tuple(DraftStep(i, f"Craft {i}", (), i + 1) for i in range(10))
    return RecipeDraft(chain + (
        DraftStep(10, "Exalt", (DraftLine((LIFE_PASS,), 13), DraftLine((LIFE_ABSENT,), 12)), 11),
        DraftStep(11, "Annul", (), 10),
        DraftStep(12, "Scour", (), 10),
        DraftStep(13, "Finish", (), None),
    ), 0)


def test_a_long_recipe_loop_is_written_as_one_table_at_the_recipe_price():
    r = short_recipe(loop_world(), loop_draft())
    # V_A = 1 + 1/4 (1) + 1/4 (2 + V_A) + 1/2 (1 + V_A) -> V_A = 9; the chain 10 c, the start 5 c
    assert math.isclose(r.mean, 24.0)
    (t,) = r.tables
    by_action = {s.action: s.number for s in r.steps}
    assert set(t.steps) == {by_action["Exalt"], by_action["Annul"], by_action["Scour"]} and t.entries == (by_action["Exalt"],)
    w = loop_world()

    def row(item):
        return next(x for x in t.rows if all(g.holds(w.look(item)) for g in x.signs))
    assert row("A").action == "Exalt" and row("B").action == "Annul" and row("C").action == "Scour"
    assert row("T1").action == "" and row("T1").to == by_action["Finish"]
    assert t.rows[-1].signs == () and all(len(x.signs) <= 2 for x in t.rows)
    assert math.isclose(row("A").times, 4.0) and math.isclose(row("B").times, 1.0) and math.isclose(row("C").times, 2.0)
    assert math.isclose(row("A").cost + row("B").cost + row("C").cost, 9.0 - 1.0)  # the loop's 9 c less the Finish
    assert math.isclose(row("T1").times, 1.0)
    text = recipe_text(r)
    assert "take the FIRST row that fits" in text
    assert f"-> phase {t.phase}: its table" in text  # the chain's last line leads into the table, not to a step of it
    exit_row = next(n for n, x in enumerate(t.rows, 1) if x.to == by_action["Finish"])
    assert f"Row A{exit_row} leaves the table for step {by_action['Finish']}; from there follow the steps' own lines" in text
    assert text.count("leaves the table") + text.count("leave the table") == 1
    assert "Step {}: Annul".format(by_action["Annul"]) not in text and "Step {}: Finish".format(by_action["Finish"]) in text


def test_a_loop_whose_same_look_goes_two_ways_stays_as_steps():
    # C (after an Exalt) is scoured, C2 (after an Annul) looks the same and is exalted: the step it came from decides, so no table
    # (C2 shares C's look on purpose: with a look of its own the loop would also stay as steps, for its 5 rows against 5 lines)
    r = short_recipe(loop_world(tie=True), loop_draft())
    assert r.tables == ()
    assert "Step" in recipe_text(r) and "FIRST row" not in recipe_text(r)


def test_a_loop_that_finishes_items_stays_as_steps():
    # the goal item has no look in the walk, so a table could not tell it from an item that goes on: the loop ending in the target stays steps
    w = loop_world()
    w.acts[("T1", "Exalt")] = (1.0, [("G", 1)])
    chain = tuple(DraftStep(i, f"Craft {i}", (), i + 1) for i in range(10))
    draft = RecipeDraft(chain + (
        DraftStep(10, "Exalt", (DraftLine((LIFE_ABSENT,), 12),), 11),
        DraftStep(11, "Annul", (), 10),
        DraftStep(12, "Scour", (), 10),
    ), 0)
    w.acts[("A", "Exalt")] = (1.0, [("G", 1), ("B", 1), ("C", 2)])
    r = short_recipe(w, draft)
    assert r.tables == ()


UNOPENED = Sign("flag", value="unopened")


def test_the_item_as_bought_is_the_first_row_of_its_table():
    """Start N (Normal, as bought) 'Roll' (1 c): P (Magic, a prefix, 1 open suffix) 1/2, Q (Magic, a suffix) 1/4, W (Life at its tier)
    1/4; 'Aug' (1 c) P -> Q; 'Alt' (1 c) on Q as 'Roll' on N but P 1/2, Q 1/4, W 1/4; then a chain of ten 'Craft' steps (1 c) to the target."""
    items = {"N": (look([0], op=0, os_=0, rarity="normal", flags=("unopened",)), False), "P": (look([0], op=0, os_=1, rarity="magic"), False),
             "Q": (look([0], op=1, os_=0, rarity="magic"), False), "W": (look([2], op=1, os_=0, rarity="magic"), False)}
    items.update({i: (look([2], op=0, os_=i % 2), i == 10) for i in range(1, 11)})
    law = [("P", 2), ("Q", 1), ("W", 1)]
    acts = {("N", "Roll"): (1.0, law), ("Q", "Alt"): (1.0, law), ("P", "Aug"): (1.0, [("Q", 1)]), ("W", "Craft 0"): (1.0, [(1, 1)])}
    acts.update({(i, f"Craft {i}"): (1.0, [(i + 1, 1)]) for i in range(1, 10)})
    one_open = Sign("open suffixes", op="=", n=1)
    draft = RecipeDraft((
        DraftStep(0, "Roll", (DraftLine((LIFE_PASS,), 10), DraftLine((one_open,), 1)), 2),
        DraftStep(1, "Aug", (), 2),
        DraftStep(2, "Alt", (DraftLine((LIFE_PASS,), 10), DraftLine((one_open,), 1)), AGAIN),
    ) + tuple(DraftStep(10 + i, f"Craft {i}", (), 11 + i if i < 9 else None) for i in range(10)), 0)
    r = short_recipe(Toy(items, acts, "N"), draft)
    # V_Q = 1 + 1/2 (1 + V_Q) + 1/4 V_Q + 1/4 * 10 -> V_Q = 16; V_N = 1 + 1/2 * 17 + 1/4 * 16 + 1/4 * 10 = 16; + the start 5
    assert math.isclose(r.mean, 21.0)
    (t,) = r.tables
    assert t.rows[0].signs == (UNOPENED,) and t.rows[0].action == "Roll" and math.isclose(t.rows[0].times, 1.0)
    assert all(UNOPENED not in x.signs for x in t.rows[1:])
    assert "Short recipe: 10 steps and 1 table, in 2 phases." in recipe_text(r)


def test_an_item_a_refused_line_brings_into_the_table_is_labelled_by_the_step_it_lands_on():
    """'Craft 8' makes 9a or 9b (1/2 each, alike to the eye: no mod, no open slot); 'Polish' (1 c) takes 9a to A and is refused on 9b,
    whose refused line leads to 'Exalt'; 9b is exalted as A is. 'Annul' gives A or A2 (A with two open suffixes, exalted as A), a line each: the line it
    adds is what lets the table hold the extra row 9b needs (a table takes fewer rows than its steps have lines). Learned from
    the other looks alone, the rows would send 9b to 'Scour' (it holds no Life, its prefixes are not open): the row that exalts it
    exists only because its look is labelled by the step its refused line lands on."""
    w = loop_world()
    w.items.update({"9a": (look([0], op=0, os_=0), False), "9b": (look([0], op=0, os_=0), False), "A2": (look([0], op=2, os_=2), False)})
    w.acts[(8, "Craft 8")] = (1.0, [("9a", 1), ("9b", 1)])
    w.acts[("9a", "Polish")] = (1.0, [("A", 1)])
    w.acts[("9b", "Exalt")] = w.acts[("A", "Exalt")]
    w.acts[("A2", "Exalt")] = w.acts[("A", "Exalt")]
    w.acts[("B", "Annul")] = (2.0, [("A", 1), ("A2", 1)])
    two_open = Sign("open suffixes", op="=", n=2)
    d = RecipeDraft(tuple(DraftStep(9, "Polish", (), 10, 10) if s.id == 9 else DraftStep(11, "Annul", (DraftLine((two_open,), 10),), 10)
                          if s.id == 11 else s for s in loop_draft().steps), 0)
    r = short_recipe(w, d)
    # the chain 9 c, then 1/2 (Polish 1 c + V_A 9) + 1/2 (refused, 0 c, + V_9b 9), A2 as A; the start 5
    assert math.isclose(r.mean, 5 + 9 + 0.5 * 10 + 0.5 * 9)
    (t,) = r.tables
    nine_b = w.look("9b")
    row = next(x for x in t.rows if all(g.holds(nine_b) for g in x.signs))
    assert row.action == "Exalt"


def test_a_long_recipe_of_one_phase_has_no_table():
    """'Roll' (1 c) on the start: item i (1 to 11, each of its own look) 1/11 each; 'Craft i' (1 c) on item i: the target 1/2, the start
    1/2. Every step is in the one phase that starts at 'Roll', and the loop finishes items: no phase and no table is printed, the steps
    are. It fails only without both the one-phase guard and the guard against a loop that finishes items (the latter alone is pinned by
    test_a_loop_that_finishes_items_stays_as_steps): a loop that finishes no item leaves by a line to a later step every finished item
    passes, a road step, which is a phase of its own, so a one-phase long loop always finishes items."""
    n = 11
    items = {0: (look([0], op=3, os_=3), False), 99: (look([2], op=3, os_=3), True)}
    items.update({i: (look([1], op=i % 4, os_=i // 4), False) for i in range(1, n + 1)})
    acts = {(0, "Roll"): (1.0, [(i, 1) for i in range(1, n + 1)])}
    acts.update({(i, f"Craft {i}"): (1.0, [(99, 1), (0, 1)]) for i in range(1, n + 1)})
    sign_of = {i: (Sign("open prefixes", op="=", n=i % 4), Sign("open suffixes", op="=", n=i // 4)) for i in range(1, n + 1)}
    roll = DraftStep(0, "Roll", tuple(DraftLine(sign_of[i], i) for i in range(1, n)), n)
    draft = RecipeDraft((roll,) + tuple(DraftStep(i, f"Craft {i}", (), 0) for i in range(1, n + 1)), 0)
    r = short_recipe(Toy(items, acts, 0), draft, catches=n, signs=2)
    assert len(r.steps) > 10 and len(r.phases) == 1
    # each round: 1 (Roll) + 1 (a craft), the target 1/2 -> 4 c; + the start 5
    assert math.isclose(r.mean, 9.0)
    text = recipe_text(r)
    assert r.tables == () and "FIRST row" not in text and "Phase" not in text


def test_a_road_step_a_later_loop_sends_items_back_to_joins_its_table_and_its_phase_is_said_by_it():
    """Chain 'Craft 0..8' (1 c) to item 9; 'Reroll' (1 c) on 9: A0 (2 open prefixes, no open suffix) 1/2, else 9 again; 'Bench' (1 c)
    on A0 or A3 (the same look): A; the loop on A: 'Exalt' (1 c): T1 (Life at tier) 1/4, B 1/4, C 1/2; 'Annul' (2 c) B -> A; 'Scour'
    (1 c) C -> A3, which goes back to 'Bench'; 'Finish' (1 c) T1 -> the target. 'Bench' is a road step (its own phase) that the loop's
    table takes in: that phase is said by the table (#2170)."""
    items = {i: (look([0], op=0), False) for i in range(9)}
    items.update({9: (look([0], op=0, os_=0), False), "A": (look([0], op=2), False), "A3": (look([0], op=2, os_=0), False),
                  "A0": (look([0], op=2, os_=0), False), "T1": (look([2], op=1), False), "B": (look([1], op=1), False),
                  "C": (look([0], op=1), False), "G": (look([2], op=0), True)})
    acts = {(i, f"Craft {i}"): (1.0, [(i + 1, 1)]) for i in range(9)}
    acts.update({(9, "Reroll"): (1.0, [("A0", 1), (9, 1)]), ("A0", "Bench"): (1.0, [("A", 1)]), ("A3", "Bench"): (1.0, [("A", 1)]),
                 ("A", "Exalt"): (1.0, [("T1", 1), ("B", 1), ("C", 2)]), ("C", "Scour"): (1.0, [("A3", 1)]), ("T1", "Finish"): (1.0, [("G", 1)]),
                 ("B", "Annul"): (2.0, [("A", 1)])})
    two = Sign("open prefixes", op="=", n=2)
    draft = RecipeDraft(tuple(DraftStep(i, f"Craft {i}", (), i + 1) for i in range(9)) + (
        DraftStep(9, "Reroll", (DraftLine((two,), 14),), AGAIN),
        DraftStep(10, "Exalt", (DraftLine((LIFE_PASS,), 13), DraftLine((LIFE_ABSENT,), 12)), 11),
        DraftStep(11, "Annul", (DraftLine((two,), 10),), 10),
        DraftStep(12, "Scour", (DraftLine((two,), 14),), 14),
        DraftStep(13, "Finish", (), None),
        DraftStep(14, "Bench", (), 10),
    ), 0)
    r = short_recipe(Toy(items, acts, 0), draft)
    # V_A = 1 + 1/4 (1) + 1/4 (2 + V_A) + 1/2 (1 + 1 + V_A) -> V_A = 11; the chain 9, Reroll 2 uses, Bench 1, the start 5
    assert math.isclose(r.mean, 28.0)
    (t,) = r.tables
    bench = next(s.number for s in r.steps if s.action == "Bench")
    alone = next(p for p in r.phases if p.steps == (bench,))
    assert bench in t.steps and alone.number != t.phase
    text = recipe_text(r)
    assert f"Phase {alone.number} (Bench): " in text and f"its steps are rows of the table of phase {t.phase}" in text
    assert f"Step {bench}: Bench" not in text
