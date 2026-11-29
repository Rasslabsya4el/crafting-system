"""An essence step's "What it does" follows the rarity of the items the plan uses it on (#1773, #1762 point 6; OR-16).

R04's step 2 is an Essence of Insanity used first on the bought Normal quiver and then on the rare items it sends back; its page read
"Rerolls every mod ... No Scouring needed; the item stays rare", false for the Normal use, and two readers took the corrupted essence for
one a Normal item refuses. On the fixture belt, with the corrupted Essence of Hysteria (`route_view_support`), worked by hand:

- started Normal and the rare results given to a Chaos Orb: the essence step holds the Normal belt only, so it makes the item rare;
- started Rare: the step holds rare belts only, so it rerolls and the item stays rare;
- started Normal and the essence used again on its results: the step holds both, and says both, the Normal case first;
- each of them, the essence being corrupted, says in one line that it works on a normal or a rare item and leaves it uncorrupted
  (claim `essence.higher_levels_also_reforge_rares`: "a normal or rare item"; the records' own texts, beside the Vaal Orb's);
- an essence that is not corrupted has no such line: the real goldens of R05 and R10 (Deafening, Shrieking) hold none.
"""

from route_view_support import HYSTERIA_REQ, LIFE, belt, hand_input

from crafting_system.cli._route_view import build_section
from crafting_system.items import Rarity
from items_support import DATA

HYSTERIA = "Essence of Hysteria"
GIVES = "Damage Penetrates 5% Elemental Resistances during any Flask Effect"
CORRUPTED = (
    "Essence of Hysteria is a corrupted essence, but it does not corrupt the item: like a Deafening essence it takes a normal or a rare item "
    'and leaves it rare (its game text: "Upgrades a normal item to rare or reforges a rare item"; a Vaal Orb\'s reads "Corrupts an item").'
)


def does_of(start_rarity: Rarity, choose) -> list[str]:
    """The "What it does" lines of the essence step of the hand-made plan, and the rarities of the items it holds."""
    plan_input = hand_input(belt(rarity=start_rarity), (HYSTERIA_REQ, LIFE), choose)
    rows = [row for row in build_section(plan_input, DATA).rows if row.title.startswith(HYSTERIA) or HYSTERIA in row.title]
    assert rows, "the plan has an essence step"
    field = next(field for field in rows[0].player if field.label == "What it does")
    return [line.text for line in field.lines]


def essence_always(state, ab):
    return HYSTERIA


def essence_then_chaos(state, ab):
    return HYSTERIA if state.flags.rarity is Rarity.NORMAL else "Chaos Orb"


def test_a_step_used_on_the_normal_item_only_makes_it_rare_and_never_says_it_stays_rare():
    does = does_of(Rarity.NORMAL, essence_then_chaos)
    assert does == [f"Makes the item rare with new random mods and always gives {GIVES}.", CORRUPTED]
    assert not any("stays rare" in line or "Rerolls" in line for line in does)


def test_a_step_used_on_rare_items_only_rerolls_and_the_item_stays_rare():
    does = does_of(Rarity.RARE, essence_always)
    assert does == [f"Rerolls every mod and always gives {GIVES}.", "No Scouring needed; the item stays rare.", CORRUPTED]


def test_a_step_used_on_the_normal_item_and_on_rare_ones_says_both_the_normal_case_first():
    does = does_of(Rarity.NORMAL, essence_always)
    assert does == [
        f"On a normal item it makes the item rare with new random mods; on a rare item it rerolls every mod. Either way it always gives {GIVES}.",
        "On a rare item no Scouring is needed; it stays rare.",
        CORRUPTED,
    ]

