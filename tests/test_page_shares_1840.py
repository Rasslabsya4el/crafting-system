"""Two page rules the crafter asked on R06 (#1840; OR-18, OR-46):

1. a loss line ("On failure") says the share of the uses that lose a wanted mod and, where uses that lose none go to the same step too,
   that share and the sum, so that it adds up with the step's list, whose rows count every use that goes there (R06 step 6: the
   Annulment's "≈23% of uses" lose the Attributes mod or the essence's Strength, while the rows sending to step 2 read 17% and 17%: the
   other ≈11% take off an Attributes mod under the asked roll, or the item held none; the saved plan's edges to step 2 are 22.9% losing
   and 11.5% not, 34.4% in all, the rows' sum);
2. a step only some runs reach says the uses of a run that reaches it, beside the mean over every run (R06 step 5: "≈2 uses (reached in
   ≈67% of runs)" where a player who comes needs about 3 Divine Orbs).
"""

from types import SimpleNamespace

from crafting_system.cli._route_flow import Edge
from crafting_system.cli._route_view import _View


def test_a_partly_reached_step_says_the_uses_of_a_run_that_reaches_it():
    # R06's Divine Orb: 2 uses over every run, 67% of runs reach it, a third of the uses leave it: about 3 each time it is reached
    assert _View.uses_text(2.0, 2 / 3, False, 1 / 3) == "2 uses in a whole craft on average: 3 uses each time you reach it"
    # most runs never come: the share of runs first, then the uses of one that comes, then the mean
    assert _View.uses_text(0.6, 0.2, False, 1 / 3) == "20% of runs come to this step, 3 uses each time; 0.6 in a run on average"
    # every run comes, or each use leaves the step: the mean is the count of one that comes
    assert _View.uses_text(3.0, 1.0, False, 1 / 3) == "3"
    assert _View.uses_text(0.67, 0.67, False, 1.0) == "0.67 uses in a whole craft on average: 1 use each time you reach it"
    assert _View.uses_text(0.6, 0.6, False, 0.97) == "0.6 uses in a whole craft on average: 1 use each time you reach it"  # never "1 uses"
    # an item sent back to it: the times are those of a run that reaches it, never read against the mean over every run (R06 step 6:
    # "≈4.7 uses ... you come ≈6.35 times, ≈1.04 uses each time (reached in ≈71% of runs)")
    from crafting_system.cli._route_view import _uses_words

    said = _uses_words(_View.uses_text(4.7, 0.71, False, 0.96))
    assert said.startswith("4.7 uses in a whole craft on average: you come to this step ≈6.35 times on average in a run that reaches it, ≈1.04 uses each time"), said


def _step(*edges: Edge):
    return SimpleNamespace(number=6, edges=edges)


def test_a_loss_line_adds_up_with_the_uses_that_go_to_the_same_step_losing_nothing():
    losing = Edge("failure", 2, 0.229, (), ("Attributes", "Strength"))
    alike = Edge("forward", 2, 0.11, ())
    elsewhere = Edge("forward", 3, 0.49, ())
    said = _View.loss_share(None, _step(losing, alike, elsewhere), losing)
    assert said == "≈23% of uses; another 11% of uses go to step 3 losing no wanted mod at the tier or roll the target asks, ≈34% of uses to step 3 in all"
    # two loss lines to one step: the share losing nothing and the sum said once, on the larger, and the sum counts both
    first, second = Edge("failure", 2, 0.2, (), ("Attributes",)), Edge("failure", 2, 0.1, (), ("Strength",))
    both = _step(first, second, alike)
    assert _View.loss_share(None, both, first).endswith("41% of uses to step 3 in all") and _View.loss_share(None, both, second) == "10% of uses"
    # nothing else goes there: the share alone, as before
    assert _View.loss_share(None, _step(losing, elsewhere), losing) == "≈23% of uses"
    # a loss back into the same step is said where it is ("this step again"), never summed with the step's own repeats
    again = Edge("failure", 6, 0.1, (), ("Attributes",))
    assert _View.loss_share(None, _step(again, Edge("again", 6, 0.3, ())), again) == "10% of uses"
