"""A run with no plan to show answers in a player's words (#1760, OR-13, OR-59): what happened, why as far as the search's own record
says it, what the user can change where it is true, and the search's own account after it, word for word.

The results are built by hand and go through the planner's entry (`plan_target`, its `plan_with_starts` replaced by the hand-built
outcome), as the command line and the site meet them; the odds of the wanted mods are read from a hand-built growth table on the game
data's own mods and tiers.
"""

import dataclasses
from fractions import Fraction
from types import SimpleNamespace

import pytest
from cli_support import R12, TODAY, price_file
from targets_support import DATA
from test_usable_plan_1628 import STOPPED, essence_spam

import crafting_system.cli._main as main_module
import crafting_system.planner._entry as entry_module
from crafting_system.budget import NO_PLAN
from crafting_system.cli import main
from crafting_system.planner import (
    DETAIL_HEADING,
    NotPlannedYet,
    PlanError,
    PlanSettings,
    UnusablePlan,
    WantedOdds,
    chance_words,
    no_plan_answer,
    no_plan_words,
    plan_target,
    wanted_odds,
)
from crafting_system.planner._no_plan import MORE_TIME, NO_PLAN_YET, NOT_PLANNED_YET, REFUSED, UNUSABLE
from crafting_system.targets import PlainQualityRequirement, load_target

PAUA = next(key for key, base in DATA.base_items.items() if base.name == "Paua Amulet")
LIFE = WantedOdds("+(25-39) to maximum Life (tier 2 or better)", 1 / 4300, "Orb of Alchemy", 3, True, "prefix")
RESIST = WantedOdds("+(46-48)% to Lightning Resistance (tier 1)", 1 / 40, "Chaos Orb", 12, False, "suffix")
FORCED = WantedOdds("+1 to Level of all Lightning Skill Gems", 1.0, "Essence of Insanity", 1, False, None)


def _through_entry(monkeypatch, outcome, settings=PlanSettings()):
    """What `plan_target` raises when its search hands over `outcome` (a plan, or a refusal to raise)."""

    def search(*_args, **_kwargs):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(entry_module, "plan_with_starts", search)
    with pytest.raises(PlanError) as raised:
        plan_target(DATA, None, None, settings)
    return raised.value


def _target(fractured: bool = False):
    mods = (SimpleNamespace(fractured=True),) if fractured else ()
    return SimpleNamespace(start_item=SimpleNamespace(mods=mods))


def test_an_unusable_plan_says_what_happened_why_and_what_to_change_then_the_search_s_own_account(monkeypatch):
    # Essence of Horror once in 1,368,925 uses (the R20 plan of #1628), the net having left groups of methods untried
    plan = essence_spam(Fraction(1, 1_368_925), 25.61, label="Essence of Horror", limits=STOPPED)
    plan.wanted = (LIFE, RESIST)
    error = _through_entry(monkeypatch, plan)
    assert isinstance(error, UnusablePlan)
    answer = no_plan_answer(error, _target())
    assert answer.kind == UNUSABLE and answer.longer
    assert answer.said == (
        "No usable plan was found: the best plan found would need about 1,368,925 uses of Essence of Horror on one step, more than a player "
        "can follow (the line is 100,000), so it is not shown."
    )
    why = "\n".join(answer.why)
    # the hardest wanted mod first, by the table's best single craft; the others after it; the plan's biggest step and its count
    assert "The hardest wanted mod is +(25-39) to maximum Life (tier 2 or better): in the search's first reading of the crafts, the best single craft for it, Orb of Alchemy, gives it about 1 time in 4,300" in why
    assert "+(46-48)% to Lightning Resistance (tier 1): about 1 time in 40 (Chaos Orb)" in why
    assert "its step with the most uses is Essence of Horror, about 1,368,925 uses" in why
    to_do = "\n".join(answer.to_do)
    assert "Ask for fewer wanted mods: this target asks for 2" in to_do
    assert "Accept a lower tier of +(25-39) to maximum Life (tier 2 or better)" in to_do
    assert "already has +(25-39) to maximum Life (tier 2 or better) as a fractured mod" in to_do
    assert answer.to_do[-1].startswith(MORE_TIME)
    # today's text stays, word for word, after the plain part
    assert answer.detail == f"Proof: {error.words.sentence}\nError: no usable plan found within the limit"
    text = answer.text(how_longer="on the command line: --time-limit SECONDS")
    assert text.startswith(answer.said) and text.index("Why:") < text.index("What you can change:") < text.index(DETAIL_HEADING)
    assert "a longer run may find a usable plan. (on the command line: --time-limit SECONDS)" in text
    assert text.endswith(answer.detail)


def test_each_change_is_offered_only_where_it_is_true(monkeypatch):
    # one wanted mod (no "fewer"), no lower tier on the base, no side (no fractured base), a start that holds a fractured mod already,
    # and a plan proved the cheapest (no "more time")
    proved = essence_spam(Fraction(1, 1_368_925), 25.61, label="Essence of Horror")
    proved.wanted = (dataclasses.replace(RESIST, side=None),)
    answer = no_plan_answer(_through_entry(monkeypatch, proved), _target())
    assert answer.to_do == () and not answer.longer
    assert answer.said.startswith("No usable plan: the cheapest plan among the crafts this planner can use on this item would need about 1,368,925 uses")
    assert any(line.startswith("The search finished over the crafts this planner can use") for line in answer.why)
    # a prefix or suffix, but the start item already holds a fractured mod: no fractured base is offered
    proved.wanted = (RESIST, FORCED)
    to_do = "\n".join(no_plan_answer(_through_entry(monkeypatch, proved), _target(fractured=True)).to_do)
    assert "fractured" not in to_do and "fewer wanted mods" in to_do and "lower tier" not in to_do  # RESIST asks tier 1 of a base whose tier 1 is its top


def test_a_plan_whose_search_read_no_table_says_so_and_names_no_mod(monkeypatch):
    plan = essence_spam(Fraction(1, 1_368_925), 25.61, label="Essence of Horror", limits=STOPPED)
    answer = no_plan_answer(_through_entry(monkeypatch, plan), _target())
    assert "The search kept no reading of which wanted mod is the hard one for this target." in answer.why
    assert not any("wanted mod is" in line and "hardest" in line for line in answer.why)
    assert [line for line in answer.to_do if not line.startswith(MORE_TIME)] == []


def test_no_plan_in_the_time_given_says_so_with_the_hard_mod_and_more_time_first(monkeypatch):
    stop = PlanError(f"stopped after 600 s, {NO_PLAN}: no round of the methods made a plan before the search stopped")
    stop.wanted, stop.seconds = (FORCED, LIFE), 600.4
    error = _through_entry(monkeypatch, stop)
    answer = no_plan_answer(error, _target())
    assert answer.kind == NO_PLAN_YET and answer.longer
    assert answer.said == (
        "No plan was found after 10 minutes of search: it stopped at its time limit before any way to make this item was complete. That does "
        "not mean there is none."
    )
    assert answer.why[0].startswith("The hardest wanted mod is +(25-39) to maximum Life (tier 2 or better)")  # hardest first, whatever the order kept
    assert "+1 to Level of all Lightning Skill Gems: every time (Essence of Insanity)" in answer.why[1]
    assert answer.to_do[0].startswith(MORE_TIME)
    assert answer.detail == f"Proof: {no_plan_words().sentence}\nError: {error}"


def test_a_method_not_planned_yet_names_it_and_what_to_do_instead():
    target = load_target(R12, DATA)
    target = dataclasses.replace(target, implicits=(*target.implicits, SimpleNamespace(corrupted=True, mod_ids=frozenset({"IncreasedLife1"}))))
    with pytest.raises(NotPlannedYet) as raised:
        plan_target(DATA, target, price_file(), PlanSettings(today=TODAY))
    error = raised.value
    # the refusal's own text is as it was; the type and its words are new
    assert str(error).startswith("the target asks for a corrupted implicit, which the planner cannot plan yet")
    answer = no_plan_answer(error, target)
    assert answer.kind == NOT_PLANNED_YET
    assert answer.said == "This item needs a corrupted implicit (a Vaal Orb's corruption), which the planner cannot plan yet."
    assert "asks for a corrupted implicit: +(10-24) to maximum Life." in answer.why[0]
    assert answer.to_do[0].startswith("Take the corrupted implicit") and "Vaal Orb" in answer.to_do[1]
    assert answer.detail == f"Error: {error}"


def test_a_refusal_crosses_a_process_whole():
    import pickle

    error = NotPlannedYet("the text", "a method", ("why",), ("do this",))
    again = pickle.loads(pickle.dumps(error))
    assert (str(again), again.method, again.why, again.to_do) == ("the text", "a method", ("why",), ("do this",))
    plan = essence_spam(Fraction(1, 1_368_925), 25.61, label="Essence of Horror", limits=STOPPED)
    plan.wanted = (LIFE,)
    with pytest.raises(UnusablePlan) as raised:
        entry_module.check_usable(plan, 100_000)
    unusable = raised.value
    assert unusable.longer  # read when it was raised, as its cost and its proof are
    unusable.plan = None  # a record of the refusal holds its facts, not its plan
    again = pickle.loads(pickle.dumps(unusable))
    assert isinstance(again, UnusablePlan) and str(again) == str(unusable) and (again.step, again.cost, again.wanted) == (unusable.step, unusable.cost, (LIFE,))
    assert no_plan_answer(again, _target()).text() == no_plan_answer(unusable, _target()).text()


def test_any_other_refusal_says_plainly_that_the_target_cannot_be_made_and_keeps_its_cause():
    answer = no_plan_answer(PlanError("no item the offered actions make can hold the Eldritch implicits the target asks for: one per side"))
    assert answer.kind == REFUSED and answer.said == "The planner cannot make this target as it is written."
    assert answer.why == ("No item the offered actions make can hold the Eldritch implicits the target asks for: one per side.",)


def test_the_wanted_odds_are_read_from_the_growth_table_hardest_first():
    life, resist = (
        SimpleNamespace(tier_ok=frozenset({"IncreasedLife2", "IncreasedLife3"}), mod_ids=frozenset({"IncreasedLife1", "IncreasedLife2", "IncreasedLife3"})),
        SimpleNamespace(tier_ok=frozenset({"LightningResist8"}), mod_ids=frozenset(f"LightningResist{n}" for n in range(1, 9))),
    )
    entries = [
        SimpleNamespace(label="Orb of Alchemy", chance={("normal", 0): Fraction(1, 50), ("normal", 1): Fraction(1, 400)}),
        SimpleNamespace(label="Chaos Orb", chance={("rare", 0): Fraction(1, 80), ("rare", 1): Fraction(1, 300), ("magic", 1): Fraction(0)}),
        SimpleNamespace(label="Orb of Scouring", chance={}),
    ]
    table = SimpleNamespace(open=(0, 1), goal=SimpleNamespace(leaves=(life, resist)), entries=entries)
    hard, easy = wanted_odds(table, DATA, PAUA)
    assert hard == WantedOdds("+(46-48)% to Lightning Resistance (tier 1)", pytest.approx(1 / 300), "Chaos Orb", 2, True, "suffix")
    assert easy == WantedOdds("+(25-39) to maximum Life (tier 2 or better)", pytest.approx(1 / 50), "Orb of Alchemy", 2, True, "prefix")


@pytest.mark.parametrize(
    ("chance", "words"),
    [(0.0, "never"), (1.0, "every time"), (0.6, "60% of the time"), (1 / 3, "about 1 time in 3"), (1 / 4321, "about 1 time in 4,300"), (1 / 1_843_787, "about 1 time in 1,800,000")],
)
def test_a_chance_is_said_as_a_player_reads_it(chance, words):
    assert chance_words(chance) == words


def test_the_command_prints_the_plain_answer_before_its_own_lines_and_the_site_sends_it_whole(tmp_path, monkeypatch, capsys):
    plan = essence_spam(Fraction(1, 1_368_925), 25.61, label="Essence of Horror", limits=STOPPED)
    plan.wanted = (LIFE, RESIST)
    with pytest.raises(UnusablePlan) as raised:
        entry_module.check_usable(plan, 100_000)
    monkeypatch.setattr(main_module, "plan_target", lambda *args, **kwargs: (_ for _ in ()).throw(raised.value))
    code = main([str(R12), "--json", str(tmp_path / "plan.json")], data=DATA, prices=price_file(), env={}, today=TODAY)
    out, err = capsys.readouterr()
    assert code == 1 and out.startswith("No usable plan was found: the best plan found would need about 1,368,925 uses of Essence of Horror")
    assert out.index("What you can change:") < out.index(DETAIL_HEADING) < out.index(f"Proof: {raised.value.words.sentence}")
    assert "(on the command line: --time-limit SECONDS)" in out and "Error: no usable plan found within the limit" in err
    # the site's worker sends the same answer, its own account included, as the job's error
    from crafting_system.web import _work

    sent = []
    monkeypatch.setattr(_work, "parse_request", lambda *args: SimpleNamespace(key="k", target=_target()))
    _work.run_job(lambda: None, lambda *args: (_ for _ in ()).throw(raised.value), {}, "poe1", sent.append)
    ((state, text),) = sent
    assert state == "failed" and text.startswith("No usable plan was found") and text.endswith("Error: no usable plan found within the limit")


def test_a_stop_at_the_memory_limit_asks_for_more_memory_not_more_time(monkeypatch):
    stop = PlanError(f"the search stopped at the memory limit of 4,096 MB (4,100 MB held): {NO_PLAN}")
    answer = no_plan_answer(_through_entry(monkeypatch, stop), _target())
    assert answer.said.startswith("No plan was found before the search reached its memory limit")
    assert answer.to_do[0].startswith("Give the search more memory") and not any(line.startswith(MORE_TIME) for line in answer.to_do)
    stop = PlanError(f"stopped after 30 s, {NO_PLAN}: no round of the methods made a plan")
    stop.stopped_by, stop.seconds = "memory", 30.0  # the net's own binding, as `widened_plan` keeps it
    assert no_plan_answer(stop).said.startswith("No plan was found before the search reached its memory limit")


def test_when_every_wanted_mod_comes_every_time_no_mod_is_called_the_hard_one(monkeypatch):
    stop = PlanError(f"stopped after 600 s, {NO_PLAN}: x")
    stop.wanted = (FORCED, dataclasses.replace(FORCED, mod="+(36-40) to maximum Mana", method="Bench craft", side="prefix", lower_tier=True))
    answer = no_plan_answer(_through_entry(monkeypatch, stop), _target())
    assert answer.why[0].startswith("In the search's first reading of the crafts, each wanted mod alone comes every time from one craft") and "hard part is having all of them" in answer.why[0]
    to_do = "\n".join(answer.to_do)
    assert "fewer wanted mods" in to_do and "lower tier" not in to_do and "fractured" not in to_do


@pytest.mark.parametrize(
    ("change", "said", "line"),
    [
        (lambda target: dataclasses.replace(target, enchantment=SimpleNamespace(mod_ids=frozenset({"IncreasedLife1"}))), "This item needs an enchantment, which", "`enchantment:`"),
        (lambda target: dataclasses.replace(target, quality=PlainQualityRequirement(20)), "This item needs quality on a weapon or armour", "`quality:`"),
    ],
)
def test_each_method_not_planned_yet_names_its_target_line(change, said, line):
    target = change(load_target(R12, DATA))
    with pytest.raises(NotPlannedYet) as raised:
        plan_target(DATA, target, price_file(), PlanSettings(today=TODAY))
    answer = no_plan_answer(raised.value, target)
    assert answer.kind == NOT_PLANNED_YET and answer.said.startswith(said) and line in answer.why[0] and line in answer.to_do[0]


def test_an_answer_that_cannot_be_made_leaves_the_refusal_as_it_was(monkeypatch):
    import crafting_system.planner._no_plan as no_plan_module
    from crafting_system.planner import answer_of

    monkeypatch.setattr(no_plan_module, "no_plan_answer", lambda *args: 1 / 0)
    assert answer_of(PlanError(f"stopped after 600 s, {NO_PLAN}: x")) is None and answer_of(ValueError("not a planner refusal")) is None
