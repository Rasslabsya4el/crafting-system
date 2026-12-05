"""#2014: R17's hinted page said one plan's cost and its proof two ways. Its last note gave the search's figure, "it costs 28,108.61 Chaos on
average after the start item", the mods alone, while the plan's 28,666.16 c also holds the catalyst step's 24.56 c and the start item's 533 c;
and its "How sure" line said the search stopped on time or memory while the plan's proof says why it is not proved (the imprints it left out,
or the group of methods it was asked to search first).

* the search's notes of a plan with finish steps (`_plan.finished_figures`, through `with_finishes`) say that their figures are of the mods,
  name each finish step with its cost, and give the whole craft's cost, which is the plan's own mean (`Plan.craft_mean`): the parts add up;
* "How sure" says the proof's own reason (`proof_words`): "time or memory" only where the search ran out of them.

On the fixture amulet of `test_finish_steps_1234` (a bench craft of 3 c, then Intrinsic Catalysts at 2 c, about 13.35 of them) and the
fixture belt of `test_proof_words`. Rules: OR-7, OR-46, OR-59.
"""

import dataclasses
import re

from test_finish_steps_1234 import CRAFTED, DATA, IMPLICIT, _plan
from test_planner_blocking_crafts import _prices, data, every_shared_kernel_checked  # noqa: F401 (fixtures)
from test_proof_words import rounds  # noqa: F401 (fixture)
from test_stop_is_not_unreachable import _settings, _target

from crafting_system.cli._route_player import how_sure
from crafting_system.planner import PROOF_BEST_FOUND, plan_target, proof_words
from crafting_system.planner._envelope_plan import EnvelopeInfo, envelope_limits
from crafting_system.planner._limits import IMPRINTS, SOLVE, Limit
from crafting_system.planner._plan import with_finishes


def test_the_search_s_note_names_the_finish_step_and_adds_up_to_the_plans_cost():
    plan = _plan(CRAFTED, ("bench-craft", "catalyst"))
    (step,) = plan.finish_steps
    mods = plan.solution.values[plan.start]
    assert mods == 3.0 and plan.craft_mean == mods + step.value  # the bench craft, then the catalysts: the plan's own mean
    stopped = EnvelopeInfo(False, "the time limit of 600 seconds was reached", 2.5, mods, 4, 30, 20, 25, 60, 0, False, None, 9, 0.0, 0.0, None, restarts=False)
    bare = dataclasses.replace(plan, quality_finish=None, limits=envelope_limits(stopped))
    finished = with_finishes(bare, plan.quality_finish, None)
    (note,) = (limit for limit in finished.limits if limit.kind == SOLVE)
    assert "it costs 3.00 Chaos on average after the start item" in note.guarantee  # the search's figure, as before
    assert note.guarantee.endswith(
        f" These figures are of the mods alone: the last step after them (Intrinsic Catalyst) adds {step.value:,.2f} Chaos on average, so the "
        f"whole craft costs {plan.craft_mean:,.2f} Chaos on average after the start item."
    )
    assert f"{3.0 + step.value:,.2f}" == f"{plan.craft_mean:,.2f}"  # the parts named add up to the plan's mean, to the digits shown
    # a plan with no finish step: the note is the search's own
    assert with_finishes(dataclasses.replace(bare), None, None).limits == bare.limits


def test_two_finish_steps_are_each_named_with_their_cost_and_add_up():
    text = CRAFTED.replace("start_item:", f"implicits:\n  - family: {DATA.mods[IMPLICIT].families[0]}\n    min_roll: 30\nstart_item:")
    plan = _plan(text, ("bench-craft", "catalyst", "blessed-orb"))
    catalysts, orbs = plan.finish_steps
    mods = plan.solution.values[plan.start]
    stopped = EnvelopeInfo(False, "the time limit of 600 seconds was reached", 2.5, mods, 4, 30, 20, 25, 60, 0, False, None, 9, 0.0, 0.0, None, restarts=False)
    bare = dataclasses.replace(plan, quality_finish=None, implicit_finish=None, limits=envelope_limits(stopped))
    (note,) = (limit for limit in with_finishes(bare, plan.quality_finish, plan.implicit_finish).limits if limit.kind == SOLVE)
    added = catalysts.value + orbs.value
    assert note.guarantee.endswith(
        f" These figures are of the mods alone: the last steps after them (Intrinsic Catalyst, {catalysts.value:,.2f} Chaos; {orbs.label}, "
        f"{orbs.value:,.2f} Chaos) add {added:,.2f} Chaos on average, so the whole craft costs {mods + added:,.2f} Chaos on average after the start item."
    )
    assert f"{mods + added:,.2f}" == f"{plan.craft_mean:,.2f}"


def test_how_sure_says_the_proofs_own_reason_and_time_or_memory_only_when_they_ran_out(tmp_path, data, rounds):
    plan = plan_target(data, _target(tmp_path, data), _prices(), _settings(None))
    limit = Limit(IMPRINTS, "Imprinted only when the item is worth coming back to", "why", "The plan is the best found.", labels=("Imprint",))
    imprints = dataclasses.replace(plan, limits=(*plan.limits, limit))
    assert proof_words(imprints).case == PROOF_BEST_FOUND
    said = how_sure(imprints)
    # what was checked by the methods, not by the planner's count of its crafts (#2069)
    assert said == f"How sure: {proof_words(imprints).sentence}"  # the planner's one sentence, word for word (#2147)
    assert said.startswith("How sure: Best plan found, not proved to be the cheapest: the search checked every method offered on this item together"), said
    assert not re.search(r"\d crafts", said)
    assert "it would imprint only an item worth coming back to" in said
    assert "time or memory" not in said and "stopped" not in said
    ran_out = plan_target(data, _target(tmp_path, data), _prices(), _settings(15))  # a group stopped by the net of 15 states
    said = how_sure(ran_out)
    assert "ran out of time or memory before it finished checking every method" in said and not re.search(r"\d", said)  # no count (#2069)
