"""#1655 point 2 and the crafter's R17 read of 2026-12-03: an imprint step names no planner slot number where the item holds one imprint
("replacing imprint 1", "Restore imprint 1" were the planner's index); a restore says which steps made the imprint. Worked on the real
imprint actions with a stand-in plan; R17's page is the check (steps 9 to 11).

Rules: OR-15, OR-46.
"""

from types import SimpleNamespace

from crafting_system.actions.imprint import Imprint, Restore
from crafting_system.cli._route_view import _View


def view(limit=1):
    actions = [Imprint("magic", limit=limit), Imprint("rare_talisman", limit=limit), Imprint("rare_talisman", limit=limit, replaces=0), Restore(0)]
    offers = [SimpleNamespace(offer=SimpleNamespace(action=action), label=action.label()) for action in actions]
    steps = [SimpleNamespace(number=n, action=SimpleNamespace(label=offer.label)) for n, offer in zip((3, 8, 9, 10), offers)]
    plan = SimpleNamespace(offers=offers, offer_of=lambda action: next(offer for offer in offers if offer.label == action.label))
    return SimpleNamespace(plan=plan, flow=SimpleNamespace(steps=steps)), actions


def test_an_item_of_one_imprint_says_no_slot_number():
    fake, (_, _, replacing, restore) = view()
    assert _View.imprint_title(fake, replacing.label(), replacing.imprint_move()) == "Imprint with the Fenumal Plagued Arachnid again (a new imprint; this route only ever restores the newest one)"
    assert _View.imprint_title(fake, restore.label(), restore.imprint_move()) == "Restore the item to its imprint (the one you last made, at step 4, 9 or 10)"


def test_an_item_of_several_imprints_keeps_their_numbers():
    fake, (_, _, replacing, restore) = view(limit=2)
    assert _View.imprint_title(fake, restore.label(), restore.imprint_move()) == "Restore imprint 1"


def test_the_block_against_the_guide_counts_a_restore_as_one_kind_whatever_steps_made_its_imprint():
    from crafting_system.cli._route_view import spend_kind

    assert spend_kind("Restore the item to its imprint (made at steps 4, 9 and 10)") == spend_kind("Restore the item to its imprint (made at steps 5 and 11)")


def test_a_restore_of_an_imprint_one_step_makes_names_that_step():
    fake, (_, _, _, restore) = view()
    fake.flow.steps = [fake.flow.steps[0], fake.flow.steps[3]]
    assert _View.imprint_title(fake, restore.label(), restore.imprint_move()) == "Restore the item to its imprint (made at step 4)"
    from crafting_system.cli._route_view import spend_kind

    assert spend_kind("Restore the item to its imprint (made at step 4)") == spend_kind("Restore the item to its imprint (the one you last made, at step 4, 9 or 10)")


def test_an_item_of_one_imprint_rests_on_no_claim_of_several_imprints():
    # crafter on R17: the note "an item can carry several imprints of different states" contradicted a plan whose item holds one
    assert "imprint.several_per_item" not in Imprint("rare_talisman", limit=1, replaces=0).claims()
    assert "imprint.several_per_item" in Imprint("rare_talisman", limit=2).claims()


def test_an_imprint_over_the_one_held_is_the_same_kind_as_the_first_in_the_block_against_the_guide():
    # #1655 comment 1: step 10 (the same beast, replacing) fell into "the other kinds" beside step 9's ≈435 uses
    from crafting_system.cli._route_view import spend_kind

    assert spend_kind("Imprint with the Fenumal Plagued Arachnid again (a new imprint; this route only ever restores the newest one)") == "Imprint with the Fenumal Plagued Arachnid"
