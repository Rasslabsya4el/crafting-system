"""The route page's `fills` line of a crafted mod the target does not ask (#1745).

On the generated w0227 target (Hunter one-hand axe, `.claude/scratch/wide2/C/`) the plan crafts Cannot roll Attack Modifiers, then uses an
Exalted Orb. The walk of the saved plan's policy: 1,393 item states take the craft; on 1,240 of them it takes the last open suffix, on 153
(the items from the Orb of Annulment, ≈14% of the step's visits) a suffix stays open, and the Exalted Orb's miss there is a suffix. The page
said "it fills the last open suffix: a mod added next can only be a prefix" bare, so two readers took the Exalted Orb's "use it again" row
for a use on a full item. The line now counts the step's items by their visits and says the share when it is not all of them.
"""

from types import SimpleNamespace

from crafting_system.abstraction import Slot
from crafting_system.cli._route_purpose import fills
from crafting_system.items import Side

KIND = "CannotRollAttack"
CRAFT = Slot(Side.SUFFIX, KIND, (), crafted=True)
OTHER = Slot(Side.SUFFIX, "", ())


def _item(open_suffixes: int, crafted: bool = False):
    return SimpleNamespace(slots=(CRAFT,) if crafted else (), open=(1, open_suffixes))


def _step(items, weights):
    landing = SimpleNamespace(kind="forward", states=(SimpleNamespace(slots=(CRAFT, OTHER)),))
    return SimpleNamespace(states=tuple(items), weights=tuple(weights), edges=(landing,))


VIEW = SimpleNamespace(_free_slots=lambda state: state.open)


def test_a_craft_that_fills_the_side_on_every_item_says_it_bare():
    assert fills(VIEW, _step([_item(1), _item(1)], [3.0, 1.0]), KIND) == "it fills the last open suffix: a mod added next can only be a prefix"


def test_a_craft_that_leaves_a_slot_open_on_some_items_says_the_share():
    # w0227's step 5: most of the visits are of items with one open suffix, the rest (from the Orb of Annulment) hold two
    said = fills(VIEW, _step([_item(1), _item(2)], [85.7, 14.3]), KIND)
    assert said == "on ≈86% of the items it is made on, it fills the last open suffix: a mod added next can only be a prefix; the others keep an open suffix"


def test_the_share_is_of_the_visits_not_of_the_item_states():
    # many item states of little weight that keep a suffix open do not make the bare sentence true, nor do few heavy ones make it false
    assert fills(VIEW, _step([_item(1)] + [_item(2)] * 9, [10.0] + [0.1] * 9), KIND).startswith("on ≈92%")
    assert fills(VIEW, _step([_item(2)] + [_item(1)] * 9, [10.0] + [0.1] * 9), KIND) is None


def test_items_that_already_hold_the_craft_are_not_counted():
    assert fills(VIEW, _step([_item(1), _item(0, crafted=True)], [1.0, 5.0]), KIND) == "it fills the last open suffix: a mod added next can only be a prefix"
