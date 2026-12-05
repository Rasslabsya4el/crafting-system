"""#2112: a card slot that says "one of" hybrid mods (each of two stat lines, joined by " / ") gives each member its note, in the cards' one
format "<mod> · T1"; one note after the last member read as that member's alone.

The crafter on R20 step 8, Result 1 (#2109's branch): one joined card said "one of: (31-35)% increased Burning Damage / Socketed Gems are
Supported by Level 20 Burning Damage; (31-35)% increased Mine Damage / Socketed Gems are Supported by Level 20 Trap And Mine Damage · T1":
two formats in one slot, the Burning line without its tier. Its "holds 4 to 5 mods" is the items' own count (#1912), inside the span its
slots allow (three sure slots and two "or empty"): not a contradiction, so it stays. Rules: OR-15, OR-18.
"""

from crafting_system.cli._route_card import _count_property, one_of, one_of_members, one_of_noted
from crafting_system.cli._route_card import ANY_MOD, ANY_OR_EMPTY, EMPTY, Slot

BURNING = "(31-35)% increased Burning Damage / Socketed Gems are Supported by Level 20 Burning Damage"
MINE = "(31-35)% increased Mine Damage / Socketed Gems are Supported by Level 20 Trap And Mine Damage"


def test_a_hybrid_one_of_line_notes_each_member():
    text, note = one_of_noted([BURNING, MINE], "T1")
    assert (text, note) == (f"one of: {BURNING} · T1; {MINE} · T1", "")
    assert one_of_members(text) == [BURNING, MINE]  # the members read back without their notes (the group rule reads them so)


def test_a_one_of_line_of_one_line_mods_keeps_its_one_note():
    assert one_of_noted(["+# to maximum Life", "+# to maximum Mana"], "T1") == (one_of(["+# to maximum Life", "+# to maximum Mana"]), "T1")
    assert one_of_noted([BURNING, MINE], "") == (one_of([BURNING, MINE]), "")


def test_the_count_of_r20s_joined_card_lies_inside_the_span_its_slots_allow():
    hybrid = Slot(one_of_noted([BURNING, MINE], "T1")[0], "wanted")
    sides = {side: rows for side, rows in zip(("prefix", "suffix"), ((ANY_MOD, ANY_MOD, ANY_OR_EMPTY), (hybrid, ANY_OR_EMPTY, EMPTY)))}
    import crafting_system.cli._route_card as card

    (said,) = _count_property([4, 5], {side: sides[side.value] for side in card.SIDES})
    assert said == "holds 4 to 5 mods"  # three sure slots, two "or empty": 3 to 5; the items hold 4 or 5
