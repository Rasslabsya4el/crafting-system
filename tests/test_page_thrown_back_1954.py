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

import re

from items_support import DATA, roll
from route_view_support import COLD_REQ, FRACTURED_COLD, HYSTERIA_REQ, LIFE, belt, crafted_damage, hand_input

from crafting_system.cli._route_view import build_section
from crafting_system.targets import KOfN, Requirement

FIRE, COLD, LIGHT = "FireResist1", "ColdResist1", "LightningResist1"


def remove_then_essence(state, ab):
    return "Remove Crafted Mods" if state.crafted else "Essence of Hysteria"


def _notes(row) -> list[str]:
    return next((list(line.text for line in field.lines) for field in row.player if field.label == "Note"), [])


def test_a_step_that_sends_the_item_to_a_reroll_names_the_wanted_mods_it_throws_away_there():
    start = crafted_damage(belt(FRACTURED_COLD, roll("IncreasedLife3")))
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    thrown = [note for note in _notes(remove) if "and loses that mod there" in note or "and lose that mod there" in note or "and it loses that mod there" in note]
    assert len(thrown) == 1, _notes(remove)
    note = thrown[0]
    assert note.startswith(f"100% of the items go on to step {essence.number} (Essence of Hysteria), which rerolls the item; every item sent there holds "), note  # #2116
    assert "+# to maximum Life · any tier" in note and "Cold Resistance" not in note and note.endswith("; a fractured mod stays")  # it holds one
    assert not [note for note in _notes(essence) if "and loses that mod there" in note or "and lose that mod there" in note or "and it loses that mod there" in note]  # a step that rerolls says so itself


def test_a_step_whose_next_step_keeps_what_it_holds_says_nothing():
    start = crafted_damage(belt(FRACTURED_COLD))  # no Life held: the essence throws away nothing wanted (the Cold Resistance is fractured)
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    assert not [note for row in section.rows for note in _notes(row) if "and loses that mod there" in note or "and lose that mod there" in note or "and it loses that mod there" in note]


def _group_notes(*held: str) -> list[str]:
    group = KOfN(2, tuple(Requirement(None, mod, frozenset({mod})) for mod in (FIRE, COLD, LIGHT)))
    section = build_section(hand_input(crafted_damage(belt(*(roll(mod) for mod in held))), (group, HYSTERIA_REQ), remove_then_essence), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    return [note for note in _notes(remove) if "and loses that mod there" in note or "and lose that mod there" in note or "and it loses that mod there" in note]


def test_a_k_of_n_group_is_read_by_the_count_held_and_said_as_the_targets_mods_of_the_group():
    """Two of Fire, Cold and Lightning Resistance: the abstraction holds the group's members alike (R13: a Fire Resistance read as a Cold
    one after a Remove Crafted Mods), so what the essence throws away is read by how many members the item meets, never by which, and said
    as the group's mods, whether the item holds one, two or all three."""
    for held in ((FIRE,), (FIRE, COLD), (FIRE, COLD, LIGHT)):
        notes = _group_notes(*held)
        assert len(notes) == 1, (held, notes)
        assert "holds the target's " in notes[0] and "Resistance" in notes[0] and " mods" in notes[0], notes[0]


def test_the_note_says_a_fractured_mod_stays_only_where_an_item_holds_one():
    start = crafted_damage(belt(roll("IncreasedLife3")))  # nothing fractured (crafter on R20: the clause was noise there)
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    notes = [note for note in _notes(remove) if "and loses that mod there" in note or "and lose that mod there" in note or "and it loses that mod there" in note]
    assert len(notes) == 1 and "fractured" not in notes[0], notes


def test_an_essence_used_again_says_the_share_of_uses_that_lose_a_wanted_mod_it_held():
    """#2104: "that mod usually goes (≈X% of uses lose one)" is the share of the step's uses, by visits, on which a use rerolls away a
    wanted mod the item held, read from the chain, not the sum of the failure lines. Hand-worked: every item comes to the essence once,
    holding Life (the Remove Crafted Mods kept it); a use loses it on the essence's "none" roll of Life (the Tier odds' none, ≈16%); an
    item without Life holds nothing wanted to lose but the fractured Cold Resistance, which stays; an item with Life is done (the essence
    always makes its own mod). So the share is ≈16% over the ≈1.19 uses a run makes: ≈13%."""
    start = crafted_damage(belt(FRACTURED_COLD, roll("IncreasedLife3")))
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    note = next(note for note in _notes(essence) if note.startswith("Each use rerolls the mods"))
    share = float(re.search(r"\(≈?([\d.]+)% of uses lose one\)", note).group(1))
    tiers = next(" ".join(line.text for line in field.lines) for field in essence.player if field.label.startswith("Tier odds"))
    none = float(re.search(r"none ≈?([\d.]+)%", tiers).group(1))
    assert share > 0
    assert abs(share - none / 1.19) < 2.0, (share, none, note)  # the items that come with Life (1 of ≈1.19 uses a run) lose it on a 'none' roll
