"""A step that sends the item on to a step that rerolls it says which wanted mods the item holds that are thrown away there (#1954).

The crafter read R24 and R10 (checkpoint 2026-12-03): R24's Exalted Orb sends about 67% of uses back to the essence of step 2, and R10's
Beastcraft a third of its uses back to the Shrieking essence; neither step said that the essence rerolls the resistance (R24) or the Life
(R10) the item holds. Only an "On failure" line said a loss, and only the use's own. Now a step whose uses go on to a step that rerolls
the item (or surely takes mods off it) says once, in a note, which wanted mods the items it sends there hold and lose there, read from
the plan's own outcomes of that step's action on each item: a mod the reroll always keeps (a fractured one, the essence's own) is not
named. A step that rerolls the item itself already says so, and a bought listing's draw has no progress to lose.

Hand-worked case (the fixture belt): the start holds a fractured Cold Resistance (wanted, kept by any reroll), a Life mod (wanted) and a
crafted All Damage (not wanted). Step 2 takes the crafted mod off (Remove Crafted Mods, one outcome), and every item goes to step 3, the
Essence of Hysteria, which rerolls it: some of its outcomes lack Life, none lacks the fractured Cold Resistance. So step 2 says that 100%
of its uses send the item to step 3, where the Life it holds is thrown away, and names no Cold Resistance.
"""

from __future__ import annotations

from items_support import DATA, roll
from route_view_support import COLD_REQ, FRACTURED_COLD, HYSTERIA_REQ, LIFE, belt, crafted_damage, hand_input

from crafting_system.cli._route_view import build_section


def remove_then_essence(state, ab):
    return "Remove Crafted Mods" if state.crafted else "Essence of Hysteria"


def _notes(row) -> list[str]:
    return next((list(line.text for line in field.lines) for field in row.player if field.label == "Note"), [])


def test_a_step_that_sends_the_item_to_a_reroll_names_the_wanted_mods_it_throws_away_there():
    start = crafted_damage(belt(FRACTURED_COLD, roll("IncreasedLife3")))
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    thrown = [note for note in _notes(remove) if "the item loses what it holds of" in note]
    assert len(thrown) == 1, _notes(remove)
    note = thrown[0]
    assert note.startswith(f"100% of uses send the item to step {essence.number} (Essence of Hysteria), which rerolls the item: there the item loses what it holds of "), note
    assert "+# to maximum Life · any tier" in note and "Cold Resistance" not in note and note.endswith("; a fractured mod stays")
    assert not [note for note in _notes(essence) if "the item loses what it holds of" in note]  # a step that rerolls says so itself


def test_a_step_whose_next_step_keeps_what_it_holds_says_nothing():
    start = crafted_damage(belt(FRACTURED_COLD))  # no Life held: the essence throws away nothing wanted (the Cold Resistance is fractured)
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    assert not [note for row in section.rows for note in _notes(row) if "the item loses what it holds of" in note]
